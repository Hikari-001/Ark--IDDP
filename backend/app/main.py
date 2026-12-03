from __future__ import annotations

import csv
import io
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response

from .config import JOBS_DIR, get_settings
from .manager import JobManager
from .models import HealthResponse, JobState, PipelineRequest
from .tools import tool_status


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    settings = get_settings()
    manager = JobManager(settings)
    application.state.job_manager = manager
    logger.info("Tool status: %s", tool_status(settings))
    logger.info(
        "DeepSeek configured: %s",
        bool(settings.deepseek_api_key),
    )
    await manager.start()
    yield
    await manager.stop()


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="3.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        deepseek_configured=bool(settings.deepseek_api_key),
        tools=tool_status(settings),
    )


@app.post("/api/pipeline", response_model=JobState, status_code=202)
async def start_pipeline(request: PipelineRequest) -> JobState:
    return await app.state.job_manager.create_job(request)


@app.get("/api/jobs/{job_id}", response_model=JobState)
async def read_job(job_id: str) -> JobState:
    job = await app.state.job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    return job


@app.get("/api/jobs", response_model=list[JobState])
async def list_jobs(limit: int = 20) -> list[JobState]:
    return await app.state.job_manager.list_jobs(max(1, min(100, limit)))


@app.post("/api/jobs/{job_id}/cancel", response_model=JobState)
async def cancel_job(job_id: str) -> JobState:
    job = await app.state.job_manager.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    return job


@app.delete("/api/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str) -> Response:
    deleted = await app.state.job_manager.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    return Response(status_code=204)


@app.get("/api/jobs/{job_id}/report")
async def download_report(job_id: str) -> FileResponse:
    job = await app.state.job_manager.get_job(job_id)
    job_dir = JOBS_DIR / job_id
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    report_path = job_dir / "report.md"
    if job.status != "completed" or not report_path.exists():
        raise HTTPException(status_code=409, detail="Report is not ready")
    return FileResponse(
        report_path,
        media_type="text/markdown; charset=utf-8",
        filename=f"{job.result.gene.symbol if job.result else 'ark'}_report.md",
    )


@app.get("/api/jobs/{job_id}/report.md", response_class=PlainTextResponse)
async def preview_report(job_id: str) -> PlainTextResponse:
    job = await app.state.job_manager.get_job(job_id)
    job_dir = JOBS_DIR / job_id
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    report_path = job_dir / "report.md"
    if job.status != "completed" or not report_path.exists():
        raise HTTPException(status_code=409, detail="Report is not ready")
    return PlainTextResponse(
        report_path.read_text(encoding="utf-8"),
        media_type="text/markdown; charset=utf-8",
    )


@app.get("/api/jobs/{job_id}/complex.pdb")
async def download_complex(job_id: str) -> FileResponse:
    job = await app.state.job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    complex_path = JOBS_DIR / job_id / "complex.pdb"
    if job.status != "completed" or not complex_path.exists():
        raise HTTPException(status_code=409, detail="Receptor-ligand complex is not ready")
    return FileResponse(
        complex_path,
        media_type="chemical/x-pdb",
        filename=f"{job.result.gene.symbol if job.result else 'ark'}_complex.pdb",
    )


@app.get("/api/jobs/{job_id}/results.csv")
async def download_csv(job_id: str) -> Response:
    job = await app.state.job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Analysis job not found")
    if job.status != "completed" or not job.result:
        raise HTTPException(status_code=409, detail="Results are not ready")
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(
        [
            "Rank",
            "Name",
            "ChEMBL ID",
            "PubChem CID",
            "Vina Score (kcal/mol)",
            "pChEMBL",
            "MW",
            "LogP",
            "HBD",
            "HBA",
            "TPSA",
            "SMILES",
            "ChEMBL Activity Evidence",
            "Vina Docking Evidence",
            "Computational Interpretation",
        ]
    )
    for rank, candidate in enumerate(job.result.candidates, start=1):
        writer.writerow(
            [
                rank,
                candidate.name,
                candidate.chemblId or candidate.id,
                candidate.cid or "",
                f"{candidate.affinityScore:.3f}",
                candidate.pchemblValue or "",
                candidate.properties.mw,
                candidate.properties.logP,
                candidate.properties.hbd,
                candidate.properties.hba,
                candidate.properties.tpsa,
                candidate.smiles or "",
                candidate.activityEvidence,
                candidate.dockingEvidence,
                candidate.evidence,
            ]
        )
    return Response(
        content="\ufeff" + stream.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{job.result.gene.symbol}_screening_results.csv"'
            )
        },
    )
