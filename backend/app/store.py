from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import AnalysisResult, JobState, PipelineRequest


class JobStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _initialize(self) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    step TEXT NOT NULL,
                    progress INTEGER NOT NULL,
                    logs_json TEXT NOT NULL,
                    error TEXT,
                    result_json TEXT,
                    request_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_updated_at ON jobs(updated_at DESC)"
            )

    def save(self, job: JobState, request: PipelineRequest) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO jobs (
                    job_id, status, step, progress, logs_json, error, result_json,
                    request_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    step=excluded.step,
                    progress=excluded.progress,
                    logs_json=excluded.logs_json,
                    error=excluded.error,
                    result_json=excluded.result_json,
                    request_json=excluded.request_json,
                    updated_at=excluded.updated_at
                """,
                (
                    job.job_id,
                    job.status,
                    job.step,
                    job.progress,
                    json.dumps(job.logs, ensure_ascii=False),
                    job.error,
                    job.result.model_dump_json() if job.result else None,
                    request.model_dump_json(),
                    job.created_at,
                    job.updated_at,
                ),
            )

    def load(self, job_id: str) -> tuple[JobState, PipelineRequest] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        if not row:
            return None
        result = (
            AnalysisResult.model_validate_json(row["result_json"])
            if row["result_json"]
            else None
        )
        job = JobState(
            job_id=row["job_id"],
            status=row["status"],
            step=row["step"],
            progress=row["progress"],
            logs=json.loads(row["logs_json"]),
            error=row["error"],
            result=result,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        request = PipelineRequest.model_validate_json(row["request_json"])
        return job, request

    def list_recent(self, limit: int = 20) -> list[JobState]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        jobs: list[JobState] = []
        for row in rows:
            result = (
                AnalysisResult.model_validate_json(row["result_json"])
                if row["result_json"]
                else None
            )
            jobs.append(
                JobState(
                    job_id=row["job_id"],
                    status=row["status"],
                    step=row["step"],
                    progress=row["progress"],
                    logs=json.loads(row["logs_json"]),
                    error=row["error"],
                    result=result,
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                )
            )
        return jobs

    def delete(self, job_id: str) -> bool:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM jobs WHERE job_id = ?",
                (job_id,),
            )
            return cursor.rowcount > 0

    def mark_interrupted_jobs(self) -> int:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT job_id, logs_json FROM jobs WHERE status IN ('queued', 'running')"
            ).fetchall()
            now = datetime.now(timezone.utc).isoformat()
            for row in rows:
                logs = json.loads(row["logs_json"])
                logs.append(
                    f"[{datetime.now().strftime('%H:%M:%S')}] "
                    "[ERROR] 后端服务重启，上一进程中的任务已终止，请重新提交。"
                )
                connection.execute(
                    """
                    UPDATE jobs SET
                        status='failed',
                        error='后端服务重启导致任务中断',
                        logs_json=?,
                        updated_at=?
                    WHERE job_id=?
                    """,
                    (json.dumps(logs[-200:], ensure_ascii=False), now, row["job_id"]),
                )
            return len(rows)

    def prune(self, retention_days: int) -> int:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=retention_days)
        ).isoformat()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM jobs WHERE updated_at < ?",
                (cutoff,),
            )
            return cursor.rowcount
