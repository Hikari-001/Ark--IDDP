from __future__ import annotations

import asyncio
import logging
import uuid

from .config import DATABASE_PATH, JOBS_DIR, Settings
from .models import JobState, PipelineRequest
from .pipeline import JobCancelled, execute_job
from .store import JobStore


logger = logging.getLogger(__name__)


class JobManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = JobStore(DATABASE_PATH)
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.workers: list[asyncio.Task[None]] = []
        self.cancel_events: dict[str, asyncio.Event] = {}
        self._stopping = False

    async def start(self) -> None:
        interrupted = self.store.mark_interrupted_jobs()
        pruned = self.store.prune(self.settings.job_retention_days)
        logger.info(
            "Job store ready; interrupted=%s pruned=%s workers=%s",
            interrupted,
            pruned,
            self.settings.max_concurrent_jobs,
        )
        self._stopping = False
        self.workers = [
            asyncio.create_task(self._worker(index), name=f"ark-job-worker-{index}")
            for index in range(max(1, self.settings.max_concurrent_jobs))
        ]

    async def stop(self) -> None:
        self._stopping = True
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers.clear()

    async def create_job(self, request: PipelineRequest) -> JobState:
        job_id = uuid.uuid4().hex[:12]
        job = JobState(
            job_id=job_id,
            status="queued",
            step="IDLE",
            progress=0,
            logs=[],
        )
        job_dir = JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=False)
        self.cancel_events[job_id] = asyncio.Event()
        self.store.save(job, request)
        await self.queue.put(job_id)
        return job

    async def get_job(self, job_id: str) -> JobState | None:
        loaded = self.store.load(job_id)
        return loaded[0] if loaded else None

    async def list_jobs(self, limit: int = 20) -> list[JobState]:
        return self.store.list_recent(limit)

    async def delete_job(self, job_id: str) -> bool:
        loaded = self.store.load(job_id)
        if not loaded:
            return False
        if loaded[0].status in {"queued", "running"}:
            await self.cancel_job(job_id)
        self.cancel_events.pop(job_id, None)
        return self.store.delete(job_id)

    async def cancel_job(self, job_id: str) -> JobState | None:
        loaded = self.store.load(job_id)
        if not loaded:
            return None
        job, request = loaded
        if job.status in {"completed", "failed", "cancelled"}:
            return job
        cancel_event = self.cancel_events.setdefault(job_id, asyncio.Event())
        cancel_event.set()
        if job.status == "queued":
            job.status = "cancelled"
            job.error = "用户取消了任务"
            job.logs.append("[CANCEL] 用户取消了排队中的任务。")
            self.store.save(job, request)
        return job

    def _persist(self, job: JobState, request: PipelineRequest) -> None:
        self.store.save(job, request)

    async def _worker(self, index: int) -> None:
        while not self._stopping:
            job_id = await self.queue.get()
            try:
                loaded = self.store.load(job_id)
                if not loaded:
                    continue
                job, request = loaded
                cancel_event = self.cancel_events.setdefault(job_id, asyncio.Event())
                if job.status == "cancelled":
                    continue
                await execute_job(
                    job,
                    request,
                    JOBS_DIR / job_id,
                    self.settings,
                    self._persist,
                    cancel_event,
                )
            except asyncio.CancelledError:
                raise
            except JobCancelled:
                loaded = self.store.load(job_id)
                if loaded:
                    job, request = loaded
                    job.status = "cancelled"
                    job.error = "用户取消了任务"
                    job.logs.append("[CANCEL] 任务已停止。")
                    job.progress = min(job.progress, 99)
                    self.store.save(job, request)
            except Exception:
                logger.exception("Job worker %s failed for %s", index, job_id)
            finally:
                self.cancel_events.pop(job_id, None)
                self.queue.task_done()
