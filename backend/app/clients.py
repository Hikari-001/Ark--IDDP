from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator

from .models import Candidate, DrugProperties, GeneInfo


logger = logging.getLogger(__name__)


class ExternalServiceError(RuntimeError):
    def __init__(self, service: str, message: str) -> None:
        self.service = service
        super().__init__(f"{service} 服务暂时不可用：{message}")


@dataclass(slots=True)
class StructureRecord:
    pdb_id: str
    pdb_path: Path
    source: str
    score: float | None = None
    reason: str = ""
    has_cocrystal: bool = False
    resolution: float | None = None


class ExternalDataClient:
    def __init__(self, timeout: float = 45.0) -> None:
        self.timeout = timeout

    async def _get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        retryable_statuses = {429, 500, 502, 503, 504}
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout,
                    follow_redirects=True,
                    headers={"User-Agent": "Ark-Drug-Discovery/3.0"},
                ) as client:
                    response = await client.get(url, params=params, headers=headers)
                    if response.status_code in retryable_statuses and attempt < 2:
                        await asyncio.sleep(0.8 * (2 ** attempt))
                        continue
                    response.raise_for_status()
                    return response
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.8 * (2 ** attempt))
                    continue
                break
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if (
                    exc.response.status_code in retryable_statuses
                    and attempt < 2
                ):
                    await asyncio.sleep(0.8 * (2 ** attempt))
                    continue
                break
        service = (
            "ChEMBL"
            if "ebi.ac.uk/chembl" in url
            else "UniProt"
            if "uniprot.org" in url
            else "PubChem"
            if "pubchem.ncbi.nlm.nih.gov" in url
            else "RCSB PDB"
            if "rcsb.org" in url
            else "外部数据库"
        )
        detail = str(last_error) if last_error else "重试后仍未获得有效响应"
        raise ExternalServiceError(service, detail)

    async def fetch_gene(self, gene_symbol: str) -> GeneInfo:
        query = (
            f"gene_exact:{gene_symbol} AND organism_id:9606 AND reviewed:true"
        )
        response = await self._get(
            "https://rest.uniprot.org/uniprotkb/search",
            params={"query": query, "format": "json", "size": 1},
        )
        payload = response.json()
        results = payload.get("results", [])
        if not results:
            raise ValueError(f"UniProt did not return a reviewed human entry for {gene_symbol}")

        entry = results[0]
        protein_description = entry.get("proteinDescription", {})
        recommended = protein_description.get("recommendedName", {})
        full_name = (
            recommended.get("fullName", {}).get("value")
            or protein_description.get("submissionNames", [{}])[0]
            .get("fullName", {})
            .get("value")
            or gene_symbol
        )
        comments = entry.get("comments", [])
        function_text = next(
            (
                comment.get("texts", [{}])[0].get("value", "")
                for comment in comments
                if comment.get("commentType") == "FUNCTION"
            ),
            "",
        )
        diseases: list[str] = []
        for comment in comments:
            if comment.get("commentType") != "DISEASE":
                continue
            disease = comment.get("disease", {}).get("diseaseId")
            if disease:
                diseases.append(disease.replace("_", " ").title())
        if not diseases:
            diseases = ["No curated disease association returned by UniProt"]

        accession = entry.get("primaryAccession")
        sequence_length = entry.get("sequence", {}).get("length")
        chembl_target_id = next(
            (
                cross_reference.get("id")
                for cross_reference in entry.get("uniProtKBCrossReferences", [])
                if cross_reference.get("database") == "ChEMBL"
            ),
            None,
        )
        return GeneInfo(
            symbol=gene_symbol,
            uniprot_id=accession,
            uniprotId=accession,
            full_name=full_name,
            fullName=full_name,
            description=function_text[:1000] or "No function annotation available.",
            sequence_length=sequence_length,
            sequenceLength=sequence_length,
            chembl_target_id=chembl_target_id,
            chemblTargetId=chembl_target_id,
            disease_association=diseases[:10],
            diseaseAssociation=diseases[:10],
        )

    async def download_structure(
        self,
        gene: GeneInfo,
        output_path: Path,
        preferred_pdb_id: str | None = None,
    ) -> StructureRecord | None:
        candidates = (
            await self._fetch_pdb_candidates(gene.uniprot_id)
            if gene.uniprot_id
            else []
        )
        if preferred_pdb_id:
            selected = next(
                (
                    candidate
                    for candidate in candidates
                    if candidate["pdb_id"] == preferred_pdb_id
                ),
                {"pdb_id": preferred_pdb_id, "resolution": None},
            )
            scored = await self._score_structure(
                selected["pdb_id"],
                selected.get("resolution"),
                gene.sequence_length,
            )
            scored.reason = "用户指定 PDB；" + scored.reason
        else:
            scored_candidates = await self._score_candidates(
                candidates[:12],
                gene.sequence_length,
            )
            if not scored_candidates:
                return await self._download_alphafold(gene, output_path)
            scored = scored_candidates[0]

        try:
            response = await self._get(
                f"https://files.rcsb.org/download/{scored.pdb_id}.pdb"
            )
            output_path.write_bytes(response.content)
            scored.pdb_path = output_path
            return scored
        except Exception as exc:
            logger.warning("PDB download failed for %s: %s", scored.pdb_id, exc)
            return await self._download_alphafold(gene, output_path)

    async def _score_candidates(
        self,
        candidates: list[dict[str, Any]],
        sequence_length: int | None,
    ) -> list[StructureRecord]:
        semaphore = asyncio.Semaphore(4)

        async def score(candidate: dict[str, Any]) -> StructureRecord | None:
            async with semaphore:
                try:
                    return await self._score_structure(
                        candidate["pdb_id"],
                        candidate.get("resolution"),
                        sequence_length,
                    )
                except Exception as exc:
                    logger.info(
                        "RCSB scoring failed for %s: %s",
                        candidate["pdb_id"],
                        exc,
                    )
                    return None

        results = await asyncio.gather(*(score(item) for item in candidates))
        structures = [item for item in results if item is not None]
        structures.sort(key=lambda item: item.score or 0, reverse=True)
        return structures

    async def _score_structure(
        self,
        pdb_id: str,
        resolution_fallback: float | None,
        sequence_length: int | None,
    ) -> StructureRecord:
        response = await self._get(
            f"https://data.rcsb.org/rest/v1/core/entry/{pdb_id}"
        )
        entry = response.json()
        info = entry.get("rcsb_entry_info", {})
        resolutions = info.get("resolution_combined") or []
        resolution = (
            float(resolutions[0])
            if resolutions
            else resolution_fallback
        )
        nonpolymer_count = int(info.get("nonpolymer_entity_count") or 0)
        polymer_monomer_count = int(
            info.get("polymer_monomer_count_maximum")
            or info.get("deposited_modeled_polymer_monomer_count")
            or info.get("polymer_monomer_count")
            or 0
        )
        coverage = min(
            1.0,
            polymer_monomer_count / max(1, sequence_length or polymer_monomer_count),
        )
        method = " ".join(
            entry.get("exptl", [{}])[0].get("method", "").split()
        ).upper()
        resolution_score = 25.0 / max(1.0, resolution or 10.0)
        ligand_score = 14.0 if nonpolymer_count else 0.0
        coverage_score = coverage * 28.0
        method_score = 5.0 if "X-RAY" in method else 3.0 if method else 0.0
        total = round(
            resolution_score + ligand_score + coverage_score + method_score,
            2,
        )
        reasons = []
        if resolution:
            reasons.append(f"分辨率 {resolution:.2f} Å")
        reasons.append(f"序列覆盖约 {coverage * 100:.0f}%")
        reasons.append("含共晶配体" if nonpolymer_count else "无共晶配体")
        if method:
            reasons.append(method.title())
        return StructureRecord(
            pdb_id=pdb_id,
            pdb_path=Path(),
            source="RCSB PDB",
            score=total,
            reason="；".join(reasons),
            has_cocrystal=nonpolymer_count > 0,
            resolution=resolution,
        )

    async def _download_alphafold(
        self,
        gene: GeneInfo,
        output_path: Path,
    ) -> StructureRecord | None:
        if not gene.uniprot_id:
            return None
        response = await self._get(
            f"https://alphafold.ebi.ac.uk/api/prediction/{quote(gene.uniprot_id)}"
        )
        predictions = response.json()
        if not predictions:
            return None
        prediction = predictions[0]
        pdb_url = prediction.get("pdbUrl")
        if not pdb_url:
            return None
        file_response = await self._get(pdb_url)
        output_path.write_bytes(file_response.content)
        return StructureRecord(
            pdb_id=f"AF-{gene.uniprot_id}",
            pdb_path=output_path,
            source="AlphaFold DB",
            score=0,
            reason=(
                "未检索到适用实验结构，使用 AlphaFold DB 预测模型；"
                "该结构不含实验共晶配体。"
            ),
            has_cocrystal=False,
        )

    async def _fetch_pdb_candidates(
        self, uniprot_id: str
    ) -> list[dict[str, Any]]:
        response = await self._get(
            f"https://rest.uniprot.org/uniprotkb/{quote(uniprot_id)}.json"
        )
        entry = response.json()
        candidates: list[tuple[float, str]] = []
        for cross_reference in entry.get("uniProtKBCrossReferences", []):
            if cross_reference.get("database") != "PDB":
                continue
            pdb_id = cross_reference.get("id", "").upper()
            if len(pdb_id) != 4:
                continue
            resolution = 99.0
            for prop in cross_reference.get("properties", []):
                if prop.get("key") == "Resolution":
                    try:
                        resolution = float(prop.get("value", "99").split()[0])
                    except (TypeError, ValueError):
                        pass
            candidates.append((resolution, pdb_id))
        candidates.sort(key=lambda item: (item[0], item[1]))
        return [
            {"pdb_id": pdb_id, "resolution": resolution}
            for resolution, pdb_id in candidates
        ]

    async def fetch_chembl_candidates(
        self,
        uniprot_id: str,
        chembl_target_id: str | None = None,
        activity_limit: int = 100,
        molecule_fetch_limit: int = 20,
    ) -> tuple[list[Candidate], dict[str, str]]:
        target: dict[str, Any] | None = None
        if chembl_target_id:
            try:
                target_response = await self._get(
                    f"https://www.ebi.ac.uk/chembl/api/data/target/{quote(chembl_target_id)}.json"
                )
                target = target_response.json()
            except Exception as exc:
                logger.warning(
                    "Direct ChEMBL target lookup failed for %s: %s",
                    chembl_target_id,
                    exc,
                )

        if not target:
            try:
                target_response = await self._get(
                    "https://www.ebi.ac.uk/chembl/api/data/target.json",
                    params={
                        "target_components__accession": uniprot_id,
                        "limit": 50,
                    },
                )
                targets = target_response.json().get("targets", [])
            except Exception as exc:
                logger.warning(
                    "ChEMBL target filter failed for %s, trying search fallback: %s",
                    uniprot_id,
                    exc,
                )
                targets = []
            if not targets:
                try:
                    search_response = await self._get(
                        "https://www.ebi.ac.uk/chembl/api/data/target/search.json",
                        params={"q": uniprot_id, "limit": 50},
                    )
                    targets = search_response.json().get("targets", [])
                except Exception as exc:
                    raise ExternalServiceError(
                        "ChEMBL",
                        f"无法解析靶点 {uniprot_id}，请稍后重试",
                    ) from exc
            targets.sort(
                key=lambda item: (
                    item.get("target_type") != "SINGLE PROTEIN",
                    uniprot_id
                    not in {
                        component.get("accession")
                        for component in item.get("target_components", [])
                    },
                    "." in (item.get("pref_name") or ""),
                    len(item.get("pref_name") or ""),
                )
            )
            if targets:
                target = targets[0]
        if not target:
            raise ValueError(f"ChEMBL did not return a target for {uniprot_id}")
        target_chembl_id = target["target_chembl_id"]

        activity_response = await self._get(
            "https://www.ebi.ac.uk/chembl/api/data/activity.json",
            params={
                "target_chembl_id": target_chembl_id,
                "standard_type__in": "IC50,Ki,Kd,EC50",
                "pchembl_value__gte": 5,
                "limit": activity_limit,
                "order_by": "-pchembl_value",
            },
        )
        activities = activity_response.json().get("activities", [])

        best_by_molecule: dict[str, dict[str, Any]] = {}
        for activity in activities:
            molecule_id = activity.get("molecule_chembl_id")
            pchembl = activity.get("pchembl_value")
            if not molecule_id or pchembl is None:
                continue
            current = best_by_molecule.get(molecule_id)
            if current is None or float(pchembl) > float(current.get("pchembl_value", 0)):
                best_by_molecule[molecule_id] = activity

        ordered = sorted(
            best_by_molecule.values(),
            key=lambda item: float(item.get("pchembl_value", 0)),
            reverse=True,
        )[:molecule_fetch_limit]

        semaphore = asyncio.Semaphore(5)

        async def fetch_one(activity: dict[str, Any]) -> Candidate | None:
            async with semaphore:
                try:
                    return await self._fetch_chembl_molecule(activity)
                except Exception as exc:
                    logger.warning(
                        "Unable to fetch ChEMBL molecule %s: %s",
                        activity.get("molecule_chembl_id"),
                        exc,
                    )
                    return None

        molecules = await asyncio.gather(*(fetch_one(item) for item in ordered))
        candidates = [item for item in molecules if item is not None]
        provenance = {
            "target_chembl_id": target_chembl_id,
            "target_name": target.get("pref_name") or "Unknown ChEMBL target",
        }
        return candidates, provenance

    async def _fetch_chembl_molecule(
        self, activity: dict[str, Any]
    ) -> Candidate | None:
        molecule_id = activity["molecule_chembl_id"]
        response = await self._get(
            f"https://www.ebi.ac.uk/chembl/api/data/molecule/{molecule_id}.json"
        )
        molecule = response.json()
        structures = molecule.get("molecule_structures") or {}
        smiles = structures.get("canonical_smiles")
        inchi_key = structures.get("standard_inchi_key")
        if not smiles:
            return None

        properties_raw = molecule.get("molecule_properties") or {}
        properties = DrugProperties(
            mw=float(properties_raw.get("full_mwt") or 0),
            logP=float(properties_raw.get("alogp") or 0),
            hbd=int(properties_raw.get("hbd") or 0),
            hba=int(properties_raw.get("hba") or 0),
            tpsa=float(properties_raw.get("psa") or 0),
        )
        synonyms = molecule.get("molecule_synonyms") or []
        name = (
            molecule.get("pref_name")
            or (synonyms[0].get("molecule_synonym") if synonyms else None)
            or molecule_id
        )
        standard_type = activity.get("standard_type") or "Activity"
        standard_value = activity.get("standard_value")
        standard_units = activity.get("standard_units")
        pchembl = activity.get("pchembl_value")
        evidence = (
            f"ChEMBL {standard_type}: {standard_value} {standard_units or ''}; "
            f"pChEMBL {pchembl}."
        ).strip()

        candidate = Candidate(
            id=molecule_id,
            name=name,
            source="ChEMBL",
            affinityScore=0,
            similarity=0,
            evidence=evidence,
            activityEvidence=evidence,
            properties=properties,
            chemblId=molecule_id,
            smiles=smiles,
            pchemblValue=float(pchembl) if pchembl is not None else None,
            standardValue=float(standard_value) if standard_value else None,
            standardUnits=standard_units,
            standardType=standard_type,
            maxPhase=(
                float(molecule.get("max_phase"))
                if molecule.get("max_phase") is not None
                else None
            ),
        )
        if inchi_key:
            candidate = await self.enrich_with_pubchem(candidate, inchi_key)
        return candidate

    async def enrich_with_pubchem(
        self, candidate: Candidate, inchi_key: str
    ) -> Candidate:
        try:
            response = await self._get(
                "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/inchikey/"
                f"{quote(inchi_key)}/property/"
                "MolecularWeight,XLogP,HBondDonorCount,HBondAcceptorCount,TPSA/JSON"
            )
            props = response.json().get("PropertyTable", {}).get("Properties", [])
            if not props:
                return candidate
            prop = props[0]
            candidate.properties = DrugProperties(
                mw=float(prop.get("MolecularWeight") or 0),
                logP=float(prop.get("XLogP") or 0),
                hbd=int(prop.get("HBondDonorCount") or 0),
                hba=int(prop.get("HBondAcceptorCount") or 0),
                tpsa=float(prop.get("TPSA") or 0),
            )
            cid = str(prop.get("CID"))
            candidate.cid = cid
            candidate.imageUrl = (
                "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/"
                f"{cid}/PNG?record_type=2d&image_size=large"
            )
        except Exception as exc:
            logger.info("PubChem enrichment failed for %s: %s", candidate.id, exc)
        return candidate


def filter_dockable_candidates(
    candidates: list[Candidate], limit: int
) -> list[Candidate]:
    filtered = [
        candidate
        for candidate in candidates
        if candidate.smiles
        and 100 <= candidate.properties.mw <= 900
        and candidate.properties.hbd <= 8
        and candidate.properties.hba <= 16
        and candidate.properties.tpsa <= 260
    ]
    fingerprint_generator = rdFingerprintGenerator.GetMorganGenerator(
        radius=2,
        fpSize=2048,
    )
    clusters: list[dict[str, Any]] = []
    for candidate in filtered:
        molecule = Chem.MolFromSmiles(candidate.smiles or "")
        if molecule is None:
            continue
        fingerprint = fingerprint_generator.GetFingerprint(molecule)
        best_cluster = None
        best_similarity = 0.0
        for cluster in clusters:
            similarity = DataStructs.TanimotoSimilarity(
                fingerprint,
                cluster["centroid"],
            )
            if similarity > best_similarity:
                best_similarity = similarity
                best_cluster = cluster
        candidate_priority = -(candidate.pchemblValue or 0)
        if best_cluster is None or best_similarity < 0.55:
            clusters.append(
                {
                    "centroid": fingerprint,
                    "members": [candidate],
                    "priority": candidate_priority,
                    "approved": (candidate.maxPhase or 0) >= 4,
                }
            )
        else:
            best_cluster["members"].append(candidate)

    for cluster_id, cluster in enumerate(clusters):
        cluster["members"].sort(
            key=lambda candidate: (
                -((candidate.maxPhase or 0) >= 4),
                -(candidate.pchemblValue or 0),
                candidate.properties.mw,
            )
        )
        for candidate in cluster["members"]:
            candidate.clusterId = cluster_id
    clusters.sort(
        key=lambda cluster: (
            not cluster["approved"],
            cluster["priority"],
        )
    )

    selected: list[Candidate] = []
    depth = 0
    while len(selected) < limit:
        added = False
        for cluster in clusters:
            if depth < len(cluster["members"]):
                selected.append(cluster["members"][depth])
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
        depth += 1
    return selected
