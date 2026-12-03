from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
PipelineStep = Literal[
    "IDLE",
    "TARGET_VALIDATION",
    "STRUCTURE_PREDICTION",
    "POCKET_ANALYSIS",
    "VIRTUAL_SCREENING",
    "VISUAL_VALIDATION",
    "COMPLETED",
]


class PipelineRequest(BaseModel):
    gene_symbol: str = Field(min_length=1, max_length=32)
    preferred_pdb_id: str | None = Field(default=None, min_length=4, max_length=4)

    @field_validator("gene_symbol")
    @classmethod
    def normalize_gene(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized.replace("-", "").isalnum():
            raise ValueError("Gene symbol must contain only letters, numbers, or hyphens")
        return normalized

    @field_validator("preferred_pdb_id")
    @classmethod
    def normalize_pdb(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else None


class GeneInfo(BaseModel):
    symbol: str
    uniprot_id: str | None = None
    uniprotId: str | None = None
    full_name: str
    fullName: str
    description: str
    sequence_length: int | None = None
    sequenceLength: int | None = None
    chembl_target_id: str | None = None
    chemblTargetId: str | None = None
    disease_association: list[str] = Field(default_factory=list)
    diseaseAssociation: list[str] = Field(default_factory=list)


class PocketInfo(BaseModel):
    id: str
    name: str
    description: str
    center: tuple[float, float, float]
    size: tuple[float, float, float] = (24.0, 24.0, 24.0)
    score: float | None = None
    probability: float | None = None
    volume: float | None = None
    druggability: float | None = None
    residues: list[str] = Field(default_factory=list)
    detector: str


class DrugProperties(BaseModel):
    mw: float = 0
    logP: float = 0
    hbd: int = 0
    hba: int = 0
    tpsa: float = 0


class Candidate(BaseModel):
    id: str
    name: str
    source: str = "ChEMBL"
    affinityScore: float = 0
    similarity: float = 0
    type: str = "Small molecule"
    evidence: str = ""
    activityEvidence: str = ""
    dockingEvidence: str = ""
    properties: DrugProperties
    cid: str | None = None
    imageUrl: str | None = None
    chemblId: str | None = None
    smiles: str | None = None
    pchemblValue: float | None = None
    standardValue: float | None = None
    standardUnits: str | None = None
    standardType: str | None = None
    maxPhase: float | None = None
    clusterId: int | None = None
    vinaLog: str | None = None


class ValidationReport(BaseModel):
    status: str
    ligandName: str | None = None
    vinaScore: float | None = None
    rmsd: float | None = None
    passed: bool = False
    notes: str = ""


class AnalysisResult(BaseModel):
    jobId: str | None = None
    gene: GeneInfo
    pockets: list[str] = Field(default_factory=list)
    pocketDetails: list[PocketInfo] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    summary: str
    structureUrl: str | None = None
    timestamp: int
    pdbId: str | None = None
    reportUrl: str | None = None
    reportMarkdown: str | None = None
    validation: ValidationReport | None = None
    complexStructureUrl: str | None = None
    structureScore: float | None = None
    structureReason: str | None = None
    hasCocrystal: bool = False
    aiMode: str = "fallback"
    pipelineVersion: str = "3.0"
    provenance: dict[str, str] = Field(default_factory=dict)


class JobState(BaseModel):
    job_id: str
    status: JobStatus
    step: PipelineStep = "IDLE"
    progress: int = 0
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    result: AnalysisResult | None = None
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class HealthResponse(BaseModel):
    status: str
    deepseek_configured: bool
    tools: dict[str, str | None]


class ErrorResponse(BaseModel):
    detail: str
