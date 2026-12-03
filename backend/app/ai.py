from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings
from .models import Candidate, GeneInfo, PocketInfo, ValidationReport


logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AIEnrichment:
    summary: str
    evidence_by_candidate: dict[str, str]
    mode: str


def _fallback(
    gene: GeneInfo,
    pockets: list[PocketInfo],
    candidates: list[Candidate],
    validation: ValidationReport | None,
) -> AIEnrichment:
    top = candidates[0] if candidates else None
    pocket_text = pockets[0].name if pockets else "未识别到可用口袋"
    if top:
        validation_text = (
            f"共晶配体重新对接 RMSD 为 {validation.rmsd:.2f} Å，"
            "对接协议通过。"
            if validation and validation.passed and validation.rmsd is not None
            else "本次对接协议未通过共晶配体 RMSD 验证，结果需谨慎解释。"
            if validation and validation.status == "failed"
            else "该结构没有可用的共晶配体对照。"
        )
        summary = (
            f"{gene.symbol}（{gene.full_name}）已通过 UniProt、ChEMBL 与 "
            f"AutoDock Vina 流程完成计算分析。首选结合口袋为 {pocket_text}；"
            f"{validation_text}"
            f"在完成分子对接的候选化合物中，{top.name} 的 Vina 对接评分最优，"
            f"为 {top.affinityScore:.2f} kcal/mol。该结果属于计算预测证据，"
            "仍需通过独立重对接、分子动力学和湿实验验证。"
        )
    else:
        summary = (
            f"{gene.symbol} 已完成靶点与结构信息获取，但当前没有形成可报告的"
            "分子对接结果。请检查 ChEMBL 生物活性记录与计算工具日志。"
        )
    return AIEnrichment(
        summary=summary,
        evidence_by_candidate={
            candidate.id: (
                f"ChEMBL 实验活性记录：{candidate.activityEvidence or '未匹配'}；"
                f"AutoDock Vina 最优对接评分：{candidate.affinityScore:.2f} kcal/mol。"
                "综合排序仅代表计算预测证据，需进一步实验验证。"
            )
            for candidate in candidates
        },
        mode="deterministic-fallback",
    )


async def enrich_with_deepseek(
    settings: Settings,
    gene: GeneInfo,
    pockets: list[PocketInfo],
    candidates: list[Candidate],
    validation: ValidationReport | None = None,
) -> AIEnrichment:
    if not settings.deepseek_api_key:
        return _fallback(gene, pockets, candidates, validation)

    candidate_rows: list[dict[str, Any]] = []
    for candidate in candidates:
        candidate_rows.append(
            {
                "id": candidate.id,
                "name": candidate.name,
                "chembl_id": candidate.chemblId,
                "vina_score_kcal_mol": candidate.affinityScore,
                "pchembl": candidate.pchemblValue,
                "activity": candidate.activityEvidence,
                "molecular_weight": candidate.properties.mw,
                "logp": candidate.properties.logP,
                "tpsa": candidate.properties.tpsa,
            }
        )

    payload = {
        "model": settings.deepseek_model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是计算药物化学与分子互作分析助手。只能解释输入中的结构化数据，"
                    "不得编造未提供的活性、靶点、临床试验或文献结论。"
                    "明确区分 Vina 计算分数、ChEMBL 实验活性与推断。"
                    "输出严格 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    "请为以下靶标计算筛选结果生成中文科研摘要和逐候选化合物证据摘要。"
                    "JSON 格式为 "
                    '{"summary":"...","candidate_evidence":{"候选ID":"..."}}。'
                    "摘要不超过 220 个汉字，单个候选解释不超过 120 个汉字。\n\n"
                    + json.dumps(
                        {
                            "gene": {
                                "symbol": gene.symbol,
                                "full_name": gene.full_name,
                                "uniprot_id": gene.uniprot_id,
                                "disease_association": gene.diseaseAssociation,
                            },
                            "pockets": [
                                {
                                    "name": pocket.name,
                                    "detector": pocket.detector,
                                    "score": pocket.score,
                                    "probability": pocket.probability,
                                    "residues": pocket.residues,
                                }
                                for pocket in pockets[:3]
                            ],
                            "candidates": candidate_rows,
                            "docking_tool": "AutoDock Vina 1.2.7",
                            "docking_validation": (
                                validation.model_dump()
                                if validation
                                else None
                            ),
                        },
                        ensure_ascii=False,
                    )
                ),
            },
        ],
    }

    base_url = settings.deepseek_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.deepseek_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.startswith("json"):
                content = content[4:].strip()
        parsed = json.loads(content)
        summary = str(parsed.get("summary", "")).strip()
        evidence = parsed.get("candidate_evidence") or {}
        if not summary:
            raise ValueError("DeepSeek returned an empty summary")
        return AIEnrichment(
            summary=summary,
            evidence_by_candidate={
                str(key): str(value) for key, value in evidence.items()
            },
            mode=f"deepseek:{settings.deepseek_model}",
        )
    except Exception as exc:
        logger.warning("DeepSeek request failed, using deterministic fallback: %s", exc)
        fallback = _fallback(gene, pockets, candidates, validation)
        fallback.mode = "deterministic-fallback:deepseek-error"
        return fallback
