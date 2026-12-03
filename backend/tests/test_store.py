from pathlib import Path

from backend.app.models import JobState, PipelineRequest
from backend.app.store import JobStore


def test_job_store_persists_and_recovers(tmp_path: Path) -> None:
    database = tmp_path / "jobs.sqlite3"
    store = JobStore(database)
    request = PipelineRequest(gene_symbol="EGFR", preferred_pdb_id="1M17")
    job = JobState(
        job_id="testjob123",
        status="queued",
        step="IDLE",
        progress=0,
        logs=[],
    )
    store.save(job, request)

    loaded = store.load("testjob123")
    assert loaded is not None
    loaded_job, loaded_request = loaded
    assert loaded_job.status == "queued"
    assert loaded_request.gene_symbol == "EGFR"

    loaded_job.status = "running"
    loaded_job.progress = 40
    loaded_job.logs.append("working")
    store.save(loaded_job, loaded_request)

    reopened = JobStore(database)
    assert reopened.mark_interrupted_jobs() == 1
    recovered = reopened.load("testjob123")
    assert recovered is not None
    assert recovered[0].status == "failed"
    assert recovered[0].error
    assert reopened.delete("testjob123") is True
    assert reopened.load("testjob123") is None
