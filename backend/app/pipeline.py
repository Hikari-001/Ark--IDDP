from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .ai import enrich_with_deepseek
from .clients import ExternalDataClient, filter_dockable_candidates
from .config import Settings
from .models import AnalysisResult, JobState, PipelineRequest
from .tools import (
    ToolExecutionError,
    build_receptor_ligand_complex,
    detect_pockets,
    dock_ligand,
    prepare_ligand,
    prepare_receptor,
    validate_docking_protocol,
)


logger = logging.getLogger(__name__)


class JobCancelled(Exception):
    pass


@dataclass(slots=True)
class JobRuntime:
    request: PipelineRequest
    persist: Callable[[JobState, PipelineRequest], None]
    cancel_event: asyncio.Event


JOB_RUNTIME: dict[str, JobRuntime] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update(
    job: JobState,
    *,
    step: str | None = None,
    progress: int | None = None,
    log: str | None = None,
) -> None:
    runtime = JOB_RUNTIME.get(job.job_id)
    if runtime and runtime.cancel_event.is_set():
        raise JobCancelled(job.job_id)
    if step is not None:
        job.step = step  # type: ignore[assignment]
    if progress is not None:
        job.progress = max(job.progress, min(100, progress))
    if log:
        timestamp = datetime.now().strftime("%H:%M:%S")
        job.logs.append(f"[{timestamp}] {log}")
        job.logs = job.logs[-200:]
    job.updated_at = _now()
    if runtime:
        runtime.persist(job, runtime.request)
        if runtime.cancel_event.is_set():
            raise JobCancelled(job.job_id)


async def execute_job(
    job: JobState,
    request: PipelineRequest,
    job_dir: Path,
    settings: Settings,
    persist: Callable[[JobState, PipelineRequest], None],
    cancel_event: asyncio.Event,
) -> None:
    JOB_RUNTIME[job.job_id] = JobRuntime(
        request=request,
        persist=persist,
        cancel_event=cancel_event,
    )
    job.status = "running"
    job.updated_at = _now()
    persist(job, request)
    data_client = ExternalDataClient()
    try:
        _update(
            job,
            step="TARGET_VALIDATION",
            progress=5,
            log=f"创建分析任务 {job.job_id}，目标基因 {request.gene_symbol}",
        )
        gene = await data_client.fetch_gene(request.gene_symbol)
        _update(
            job,
            progress=15,
            log=(
                f"UniProt 靶标注释确认: {gene.fullName} "
                f"({gene.uniprotId})"
            ),
        )

        _update(
            job,
            step="STRUCTURE_PREDICTION",
            progress=22,
            log="检索 RCSB PDB 实验结构...",
        )
        pdb_path = job_dir / "structure.pdb"
        structure = await data_client.download_structure(
            gene,
            pdb_path,
            request.preferred_pdb_id,
        )
        if not structure or not pdb_path.exists():
            raise ValueError("没有可用于后续口袋检测与对接的 PDB 结构")
        pdb_id = structure.pdb_id
        structure_source = structure.source
        _update(
            job,
            progress=32,
            log=(
                f"结构已选择: {structure_source} {pdb_id}；"
                f"评分 {structure.score:.2f}；{structure.reason}"
            ),
        )

        _update(
            job,
            step="POCKET_ANALYSIS",
            progress=38,
            log="启动结合口袋几何检测...",
        )
        pockets, pocket_detector = await detect_pockets(settings, pdb_path, job_dir)
        _update(
            job,
            progress=45,
            log=(
                f"{pocket_detector} 检测到 {len(pockets)} 个结合口袋；"
                f"首选 {pockets[0].name}"
            ),
        )

        _update(
            job,
            progress=48,
            log="截取结合口袋邻近区域并预处理受体结构，pH 7.4 条件下加氢。",
        )
        receptor_path = await prepare_receptor(
            settings,
            pdb_path,
            job_dir,
            pockets[0].center,
        )
        _update(job, progress=52, log="受体结构预处理完成，开始共晶配体重对接验证。")
        validation = await validate_docking_protocol(
            settings,
            pdb_path,
            receptor_path,
            pockets[0],
            job_dir,
        )
        validation_log = (
            f"RMSD {validation.rmsd:.2f} Å"
            if validation.rmsd is not None
            else validation.notes
        )
        validation_label = {
            "passed": "通过",
            "failed": "未通过",
            "not_available": "无可用对照",
        }.get(validation.status, validation.status)
        _update(
            job,
            progress=57,
            log=f"重对接验证结果: {validation_label}；{validation_log}",
        )

        _update(
            job,
            step="VIRTUAL_SCREENING",
            progress=60,
            log="查询 ChEMBL 靶标生物活性记录...",
        )
        chembl_candidates, provenance = await data_client.fetch_chembl_candidates(
            gene.uniprotId or "",
            chembl_target_id=gene.chemblTargetId,
            activity_limit=settings.activity_limit,
            molecule_fetch_limit=max(12, settings.max_docking_candidates * 3),
        )
        candidates = filter_dockable_candidates(
            chembl_candidates,
            settings.max_docking_candidates,
        )
        if not candidates:
            raise ValueError("ChEMBL 有生物活性记录，但没有通过理化性质预筛选的候选化合物")
        _update(
            job,
            progress=65,
            log=(
                f"ChEMBL 靶点 {provenance['target_chembl_id']} 返回 "
                f"{len(chembl_candidates)} 个可解析化合物；"
                f"结构去冗余后保留 {len(candidates)} 个候选化合物进入分子对接。"
            ),
        )

        docked_candidates = []
        docked_paths: dict[str, Path] = {}
        start_progress = 68
        progress_span = 23
        for index, candidate in enumerate(candidates):
            candidate_progress = start_progress + round(
                progress_span * index / max(1, len(candidates))
            )
            _update(
                job,
                progress=candidate_progress,
                log=f"配体结构制备 {index + 1}/{len(candidates)}: {candidate.name}",
            )
            try:
                ligand_path = await prepare_ligand(
                    settings,
                    candidate.chemblId or candidate.id,
                    candidate.smiles or "",
                    job_dir,
                )
                score, vina_log, docked_path = await dock_ligand(
                    settings,
                    receptor_path,
                    ligand_path,
                    pockets[0],
                    job_dir,
                )
                candidate.affinityScore = score
                candidate.vinaLog = str(docked_path.relative_to(job_dir))
                docked_paths[candidate.id] = docked_path
                candidate.similarity = 0
                candidate.dockingEvidence = (
                    f"AutoDock Vina 预测评分：{score:.2f} kcal/mol；"
                    "已生成最优对接构象。"
                )
                docked_candidates.append(candidate)
                _update(
                    job,
                    progress=min(92, candidate_progress + 2),
                    log=f"{candidate.name} 对接完成: {score:.3f} kcal/mol",
                )
            except Exception as exc:
                logger.warning("Docking failed for %s: %s", candidate.id, exc)
                _update(
                    job,
                    progress=candidate_progress,
                    log=f"{candidate.name} 对接失败，已跳过: {exc}",
                )

        if not docked_candidates:
            raise ToolExecutionError("全部候选化合物均未产生有效 Vina 对接构象")
        docked_candidates.sort(key=lambda item: item.affinityScore)

        complex_path = job_dir / "complex.pdb"
        await build_receptor_ligand_complex(
            settings,
            job_dir / "receptor_clean.pdb",
            docked_paths[docked_candidates[0].id],
            complex_path,
        )

        _update(
            job,
            step="VISUAL_VALIDATION",
            progress=94,
            log="整合计算证据并排序候选化合物...",
        )
        ai_result = await enrich_with_deepseek(
            settings,
            gene,
            pockets,
            docked_candidates,
            validation,
        )
        for candidate in docked_candidates:
            candidate.evidence = ai_result.evidence_by_candidate.get(
                candidate.id,
                candidate.evidence,
            )

        structure_url = (
            f"https://cdn.rcsb.org/images/structures/{pdb_id.lower()}_assembly-1.jpeg"
        )
        result = AnalysisResult(
            jobId=job.job_id,
            gene=gene,
            pockets=[pocket.name for pocket in pockets],
            pocketDetails=pockets,
            candidates=docked_candidates,
            summary=ai_result.summary,
            structureUrl=structure_url,
            timestamp=int(datetime.now().timestamp() * 1000),
            pdbId=pdb_id,
            reportUrl=f"/api/jobs/{job.job_id}/report",
            complexStructureUrl=f"/api/jobs/{job.job_id}/complex.pdb",
            validation=validation,
            structureScore=structure.score,
            structureReason=structure.reason,
            hasCocrystal=structure.has_cocrystal,
            aiMode=ai_result.mode,
            provenance={
                "target": "UniProt",
                "structure": structure_source,
                "pocket_detector": pocket_detector,
                "activity": "ChEMBL",
                "chemical_properties": "ChEMBL + PubChem",
                "preparation": "Open Babel",
                "docking": "AutoDock Vina 1.2.7",
                **provenance,
            },
        )
        report = build_markdown_report(result)
        result.reportMarkdown = report
        report_path = job_dir / "report.md"
        report_path.write_text(report, encoding="utf-8")
        (job_dir / "result.json").write_text(
            result.model_dump_json(indent=2),
            encoding="utf-8",
        )

        job.result = result
        job.status = "completed"
        _update(
            job,
            step="COMPLETED",
            progress=100,
            log=f"分析完成，报告已生成: {report_path.name}",
        )
    except JobCancelled:
        raise
    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job.job_id)
        job.status = "failed"
        job.error = str(exc)
        _update(
            job,
            progress=job.progress,
            log=f"[ERROR] {type(exc).__name__}: {exc}",
        )
    finally:
        JOB_RUNTIME.pop(job.job_id, None)


def build_markdown_report(result: AnalysisResult) -> str:
    lines = [
        f"# 方舟智药分析报告：{result.gene.symbol}",
        "",
        f"- 生成时间：{datetime.fromtimestamp(result.timestamp / 1000).isoformat()}",
        f"- UniProt：{result.gene.uniprotId or 'N/A'}",
        f"- PDB：{result.pdbId or 'N/A'}",
        f"- 结构适用性评分：{result.structureScore or 'N/A'}",
        f"- 结构选择理由：{result.structureReason or 'N/A'}",
        f"- 解释生成模式：{result.aiMode}",
        f"- 计算流程版本：{result.pipelineVersion}",
        "",
        "## 靶标摘要",
        "",
        result.gene.fullName,
        "",
        result.summary,
        "",
        "## 疾病关联",
        "",
        ", ".join(result.gene.diseaseAssociation) or "未返回",
        "",
        "## 对接协议自验证",
        "",
    ]
    if result.validation:
        lines.extend(
            [
                f"- 状态：{result.validation.status}",
                f"- 对照配体：{result.validation.ligandName or 'N/A'}",
                f"- 对照 Vina 对接评分：{result.validation.vinaScore or 'N/A'}",
                f"- Pose RMSD："
                f"{result.validation.rmsd:.2f} Å"
                if result.validation.rmsd is not None
                else "- Pose RMSD：N/A",
                f"- 是否通过：{'是' if result.validation.passed else '否'}",
                f"- 说明：{result.validation.notes}",
                "",
            ]
        )
    else:
        lines.extend(["未执行对接验证。", ""])
    lines.extend(
        [
        "## 结合口袋分析",
        "",
        ]
    )
    for pocket in result.pocketDetails:
        lines.extend(
            [
                f"### {pocket.name}",
                "",
                pocket.description,
                f"- 检测器：{pocket.detector}",
                f"- 对接盒中心：{pocket.center}",
                f"- 对接盒尺寸：{pocket.size}",
                f"- 关键残基：{', '.join(pocket.residues) or 'N/A'}",
                "",
            ]
        )
    lines.extend(
        [
            "## 候选化合物",
            "",
            "| 排序 | 候选化合物 | ChEMBL ID | Vina 对接评分 (kcal/mol) | pChEMBL | MW | LogP | TPSA |",
            "|---:|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for index, candidate in enumerate(result.candidates, start=1):
        lines.append(
            "| {rank} | {name} | {chembl} | {score:.3f} | {pchembl} | {mw:.1f} | "
            "{logp:.2f} | {tpsa:.1f} |".format(
                rank=index,
                name=candidate.name.replace("|", "/"),
                chembl=candidate.chemblId or candidate.id,
                score=candidate.affinityScore,
                pchembl=(
                    f"{candidate.pchemblValue:.2f}"
                    if candidate.pchemblValue is not None
                    else "N/A"
                ),
                mw=candidate.properties.mw,
                logp=candidate.properties.logP,
                tpsa=candidate.properties.tpsa,
            )
        )
    lines.extend(["", "## 候选化合物证据摘要", ""])
    for candidate in result.candidates:
        lines.extend(
            [
                f"### {candidate.name}",
                "",
                f"**ChEMBL 实验活性记录**：{candidate.activityEvidence or '未匹配'}",
                "",
                f"**AutoDock Vina 对接预测**："
                f"{candidate.dockingEvidence or f'{candidate.affinityScore:.2f} kcal/mol'}",
                "",
                f"**计算解释**：{candidate.evidence}",
                "",
            ]
        )
    lines.extend(
        [
            "## 数据来源与工具",
            "",
        ]
    )
    for key, value in result.provenance.items():
        lines.append(f"- {key}: {value}")
    lines.extend(
        [
            "",
            "## 适用性与局限",
            "",
            "本报告中的 Vina 对接评分属于分子对接预测值，不等同于实验测定结合亲和力或临床疗效。",
            "ChEMBL 生物活性记录与 PubChem 理化性质来源于公共数据库，仍需核对原始实验条件与数据质量。",
            "候选化合物仍需经过独立重对接、分子动力学模拟、ADMET 性质预测和体外实验验证。",
        ]
    )
    return "\n".join(lines) + "\n"
