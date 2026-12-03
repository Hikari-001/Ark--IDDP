from __future__ import annotations

import asyncio
import csv
import logging
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from rdkit import Chem
from rdkit.Chem import AllChem

from .config import Settings
from .models import PocketInfo, ValidationReport


logger = logging.getLogger(__name__)


class ToolExecutionError(RuntimeError):
    pass


async def run_command(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 900,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    def _run() -> subprocess.CompletedProcess[str]:
        actual_command = command
        if os.name == "nt" and Path(command[0]).suffix.lower() in {".bat", ".cmd"}:
            actual_command = ["cmd.exe", "/c", *command]
        return subprocess.run(
            actual_command,
            cwd=str(cwd) if cwd else None,
            env=merged_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )

    try:
        result = await asyncio.to_thread(_run)
    except subprocess.TimeoutExpired as exc:
        raise ToolExecutionError(f"Command timed out after {timeout}s: {command[0]}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "No command output")[-4000:]
        raise ToolExecutionError(
            f"Command failed ({result.returncode}): {' '.join(command)}\n{detail}"
        )
    return result


def tool_status(settings: Settings) -> dict[str, str | None]:
    return {
        "vina": settings.resolved_vina_bin(),
        "fpocket": settings.resolved_fpocket_bin(),
        "p2rank": settings.resolved_p2rank_bin(),
        "obabel": settings.resolved_obabel_bin(),
        "java": settings.resolved_java_bin(),
    }


def clean_protein_pdb(
    input_path: Path,
    output_path: Path,
    pocket_center: tuple[float, float, float],
    radius: float = 32.0,
) -> Path:
    source_lines = input_path.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines()
    selected_residues: set[tuple[str, str, str]] = set()
    for line in source_lines:
        if not line.startswith("ATOM  "):
            continue
        alt_loc = line[16:17]
        if alt_loc not in {" ", "A"}:
            continue
        try:
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
        except ValueError:
            continue
        distance = math.dist(xyz, pocket_center)
        if distance <= radius:
            selected_residues.add((line[21:22], line[22:27], line[17:20]))

    cleaned_lines: list[str] = []
    if not selected_residues:
        selected_residues = {
            (line[21:22], line[22:27], line[17:20])
            for line in source_lines
            if line.startswith("ATOM  ") and line[16:17] in {" ", "A"}
        }
    for line in source_lines:
        if not line.startswith("ATOM  "):
            continue
        alt_loc = line[16:17]
        if alt_loc not in {" ", "A"}:
            continue
        residue_key = (line[21:22], line[22:27], line[17:20])
        if residue_key in selected_residues:
            cleaned_lines.append(line)
    cleaned_lines.append("TER")
    cleaned_lines.append("END")
    output_path.write_text("\n".join(cleaned_lines) + "\n", encoding="ascii")
    return output_path


async def prepare_receptor(
    settings: Settings,
    pdb_path: Path,
    job_dir: Path,
    pocket_center: tuple[float, float, float],
) -> Path:
    obabel = settings.resolved_obabel_bin()
    if not obabel:
        raise ToolExecutionError("Open Babel was not found; set OBABEL_BIN")
    receptor_pdb = clean_protein_pdb(
        pdb_path,
        job_dir / "receptor_clean.pdb",
        pocket_center,
    )
    receptor_pdbqt = job_dir / "receptor.pdbqt"
    result = await run_command(
        [
            obabel,
            str(receptor_pdb),
            "-O",
            str(receptor_pdbqt),
            "-xr",
            "-h",
            "-p",
            "7.4",
        ],
        timeout=settings.command_timeout_seconds,
    )
    if not receptor_pdbqt.exists() or receptor_pdbqt.stat().st_size == 0:
        raise ToolExecutionError(
            f"Open Babel did not produce receptor.pdbqt: {result.stderr[-1000:]}"
        )
    return receptor_pdbqt


async def prepare_ligand(
    settings: Settings,
    candidate_id: str,
    smiles: str,
    job_dir: Path,
) -> Path:
    obabel = settings.resolved_obabel_bin()
    if not obabel:
        raise ToolExecutionError("Open Babel was not found; set OBABEL_BIN")
    ligand_dir = job_dir / "ligands"
    ligand_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", candidate_id)
    smiles_path = ligand_dir / f"{safe_id}.smi"
    sdf_path = ligand_dir / f"{safe_id}.sdf"
    pdbqt_path = ligand_dir / f"{safe_id}.pdbqt"
    smiles_path.write_text(f"{smiles}\t{candidate_id}\n", encoding="utf-8")
    await asyncio.to_thread(_generate_ligand_sdf, smiles, sdf_path)
    await run_command(
        [obabel, str(sdf_path), "-O", str(pdbqt_path), "-h"],
        timeout=settings.command_timeout_seconds,
    )
    _ensure_single_ligand_pdbqt(pdbqt_path)
    if not pdbqt_path.exists() or pdbqt_path.stat().st_size == 0:
        raise ToolExecutionError(f"Open Babel did not produce a ligand for {candidate_id}")
    return pdbqt_path


async def validate_docking_protocol(
    settings: Settings,
    pdb_path: Path,
    receptor_path: Path,
    pocket: PocketInfo,
    job_dir: Path,
) -> ValidationReport:
    validation_dir = job_dir / "validation"
    if validation_dir.exists():
        shutil.rmtree(validation_dir)
    validation_dir.mkdir(parents=True, exist_ok=True)
    ligand_name, ligand_pdb = extract_cocrystal_ligand(
        pdb_path,
        validation_dir,
        pocket.center,
    )
    if not ligand_pdb:
        return ValidationReport(
            status="not_available",
            notes="该结构没有可用于重新对接验证的共晶配体。",
        )

    obabel = settings.resolved_obabel_bin()
    if not obabel:
        return ValidationReport(
            status="failed",
            ligandName=ligand_name,
            notes="缺少 Open Babel，无法执行共晶配体重新对接。",
        )

    reference_sdf = validation_dir / "reference_ligand.sdf"
    control_pdbqt = validation_dir / "control_ligand.pdbqt"
    try:
        await run_command(
            [obabel, str(ligand_pdb), "-O", str(reference_sdf)],
            timeout=settings.command_timeout_seconds,
        )
        _select_largest_sdf_fragment(reference_sdf)
        await run_command(
            [obabel, str(reference_sdf), "-O", str(control_pdbqt), "-h"],
            timeout=settings.command_timeout_seconds,
        )
        _ensure_single_ligand_pdbqt(control_pdbqt)
        score, _, docked_path = await dock_ligand(
            settings,
            receptor_path,
            control_pdbqt,
            pocket,
            validation_dir,
        )
        rmsd = await asyncio.to_thread(
            calculate_pdbqt_rmsd,
            control_pdbqt,
            docked_path,
        )
        passed = rmsd <= 2.0
        return ValidationReport(
            status="passed" if passed else "failed",
            ligandName=ligand_name,
            vinaScore=score,
            rmsd=rmsd,
            passed=passed,
            notes=(
                "共晶配体重新对接 RMSD ≤ 2.0 Å，对接协议通过。"
                if passed
                else "共晶配体重新对接 RMSD > 2.0 Å，候选结果需谨慎解释。"
            ),
        )
    except Exception as exc:
        logger.warning("Docking validation failed: %s", exc)
        return ValidationReport(
            status="failed",
            ligandName=ligand_name,
            passed=False,
            notes=_validation_failure_message(exc),
        )


def extract_cocrystal_ligand(
    pdb_path: Path,
    validation_dir: Path,
    pocket_center: tuple[float, float, float],
) -> tuple[str | None, Path | None]:
    ignored_residues = {
        "HOH",
        "WAT",
        "DOD",
        "SO4",
        "PO4",
        "GOL",
        "PEG",
        "EDO",
        "DMS",
        "ACT",
        "CL",
        "NA",
        "MG",
        "CA",
        "ZN",
    }
    groups: dict[tuple[str, str, str], list[str]] = {}
    serials_by_group: dict[tuple[str, str, str], set[int]] = {}
    centers: dict[tuple[str, str, str], list[tuple[float, float, float]]] = {}
    conect_lines: list[str] = []
    for line in pdb_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("CONECT"):
            conect_lines.append(line)
            continue
        if not line.startswith("HETATM"):
            continue
        residue_name = line[17:20].strip()
        if residue_name in ignored_residues:
            continue
        key = (residue_name, line[21:22], line[22:27].strip())
        groups.setdefault(key, []).append(line)
        try:
            serials_by_group.setdefault(key, set()).add(int(line[6:11]))
            centers.setdefault(key, []).append(
                (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            )
        except ValueError:
            pass
    usable = [
        (key, lines)
        for key, lines in groups.items()
        if len(lines) >= 6
    ]
    if not usable:
        return None, None
    def ligand_priority(item: tuple[tuple[str, str, str], list[str]]) -> float:
        key, lines = item
        coordinates = centers.get(key, [])
        if not coordinates:
            return float(len(lines))
        center = tuple(
            sum(point[index] for point in coordinates) / len(coordinates)
            for index in range(3)
        )
        return float(len(lines)) - 2.0 * math.dist(center, pocket_center)

    key, lines = max(usable, key=ligand_priority)
    selected_serials = serials_by_group.get(key, set())
    output_path = validation_dir / "control_ligand.pdb"
    selected_conect = []
    for line in conect_lines:
        try:
            serial = int(line[6:11])
        except ValueError:
            continue
        if serial in selected_serials:
            selected_conect.append(line)
    output_path.write_text(
        "\n".join([*lines, *selected_conect, "END"]) + "\n",
        encoding="ascii",
    )
    return key[0], output_path


def calculate_pose_rmsd(reference_sdf: Path, docked_sdf: Path) -> float:
    reference = Chem.MolFromMolFile(
        str(reference_sdf),
        removeHs=True,
        sanitize=True,
    )
    docked = Chem.MolFromMolFile(
        str(docked_sdf),
        removeHs=True,
        sanitize=True,
    )
    if reference is None or docked is None:
        raise ToolExecutionError("RDKit could not parse reference or docked ligand")
    if reference.GetNumAtoms() != docked.GetNumAtoms():
        raise ToolExecutionError(
            "Reference and docked ligand have different heavy-atom counts"
        )
    rmsd = AllChem.GetBestRMS(docked, reference)
    return float(rmsd)


def calculate_pdbqt_rmsd(reference_pdbqt: Path, docked_pdbqt: Path) -> float:
    import numpy as np

    def heavy_atom_coordinates(path: Path, first_model_only: bool) -> list[list[float]]:
        coordinates: list[list[float]] = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if first_model_only and line.startswith("ENDMDL"):
                break
            if not line.startswith("ATOM  "):
                continue
            element = line[76:78].strip().upper()
            atom_name = line[12:16].strip().upper()
            if element == "H" or atom_name.startswith("H"):
                continue
            try:
                coordinates.append(
                    [
                        float(line[30:38]),
                        float(line[38:46]),
                        float(line[46:54]),
                    ]
                )
            except ValueError:
                continue
        return coordinates

    reference = np.asarray(heavy_atom_coordinates(reference_pdbqt, False), dtype=float)
    docked = np.asarray(heavy_atom_coordinates(docked_pdbqt, True), dtype=float)
    if len(reference) == 0 or reference.shape != docked.shape:
        raise ToolExecutionError(
            "Reference and docked PDBQT files have incompatible heavy atoms"
        )

    reference_centered = reference - reference.mean(axis=0)
    docked_centered = docked - docked.mean(axis=0)
    covariance = reference_centered.T @ docked_centered
    u, _, vt = np.linalg.svd(covariance)
    determinant = np.linalg.det(vt.T @ u.T)
    correction = np.diag([1.0, 1.0, 1.0 if determinant >= 0 else -1.0])
    rotation = vt.T @ correction @ u.T
    aligned = docked_centered @ rotation.T
    return float(
        np.sqrt(np.mean(np.sum((aligned - reference_centered) ** 2, axis=1)))
    )


def _select_largest_sdf_fragment(path: Path) -> None:
    molecule = None
    last_error: Exception | None = None
    for _ in range(6):
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            if "M  END" in content:
                molecule = Chem.MolFromMolBlock(
                    content,
                    removeHs=False,
                    sanitize=False,
                )
            if molecule is not None:
                break
        except Exception as exc:
            last_error = exc
        time.sleep(0.2)
    if molecule is None:
        detail = f"：{last_error}" if last_error else ""
        raise ToolExecutionError(f"无法解析共晶配体 SDF 结构{detail}")
    fragments = Chem.GetMolFrags(
        molecule,
        asMols=True,
        sanitizeFrags=False,
    )
    if not fragments:
        raise ToolExecutionError("共晶配体未包含可解析的共价片段")
    largest = max(
        fragments,
        key=lambda fragment: (
            fragment.GetNumHeavyAtoms(),
            fragment.GetNumAtoms(),
        ),
    )
    largest.SetProp("_Name", "control_ligand")
    path.write_text(
        Chem.MolToMolBlock(largest) + "$$$$\n",
        encoding="ascii",
    )


def _ensure_single_ligand_pdbqt(path: Path) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    root_count = sum(1 for line in lines if line.strip() == "ROOT")
    torsdof_count = sum(1 for line in lines if line.strip().startswith("TORSDOF"))
    if root_count != 1 or torsdof_count != 1:
        raise ToolExecutionError(
            "配体 PDBQT 包含多个分子片段或拓扑不完整，无法执行 AutoDock Vina。"
        )


def _validation_failure_message(exc: Exception) -> str:
    detail = str(exc)
    if "PDBQT parsing error" in detail:
        return "对照配体 PDBQT 拓扑不符合 AutoDock Vina 格式要求。"
    if "timed out" in detail.lower():
        return "共晶配体重新对接超时。"
    if "No pocket detector" in detail:
        return "缺少可用于重对接验证的口袋信息。"
    return "共晶配体重新对接未完成，请检查对照配体结构与受体预处理结果。"


async def build_receptor_ligand_complex(
    settings: Settings,
    receptor_pdb: Path,
    docked_pdbqt: Path,
    output_path: Path,
) -> Path:
    obabel = settings.resolved_obabel_bin()
    if not obabel:
        raise ToolExecutionError("Open Babel was not found; set OBABEL_BIN")
    ligand_pdb = output_path.with_suffix(".ligand.pdb")
    await run_command(
        [obabel, str(docked_pdbqt), "-O", str(ligand_pdb)],
        timeout=settings.command_timeout_seconds,
    )
    receptor_lines = receptor_pdb.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines()
    ligand_lines = ligand_pdb.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines()
    complex_lines = [
        line for line in receptor_lines if line.startswith(("ATOM  ", "TER"))
    ]
    for line in ligand_lines:
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        padded = line.ljust(80)
        complex_lines.append(
            "HETATM"
            + padded[6:17]
            + "LIG"
            + padded[20:21]
            + "Z"
            + padded[22:80]
        )
    complex_lines.extend(["TER", "END"])
    output_path.write_text("\n".join(complex_lines) + "\n", encoding="ascii")
    ligand_pdb.unlink(missing_ok=True)
    return output_path


def _generate_ligand_sdf(smiles: str, output_path: Path) -> None:
    molecule = Chem.MolFromSmiles(smiles)
    if molecule is None:
        raise ToolExecutionError("RDKit could not parse the candidate SMILES")
    molecule = Chem.AddHs(molecule)

    for use_random_coords in (False, True):
        params = AllChem.ETKDGv3()
        params.randomSeed = 42
        params.useRandomCoords = use_random_coords
        if AllChem.EmbedMolecule(molecule, params) == 0:
            break
    else:
        raise ToolExecutionError("RDKit could not generate a 3D ligand conformer")

    try:
        AllChem.MMFFOptimizeMolecule(molecule, maxIters=300)
    except Exception:
        # A failed force-field cleanup should not discard a usable ETKDG conformer.
        pass
    # RDKit's C++ SDWriter does not reliably open Unicode Windows paths.
    # MolToMolBlock uses a Python string, so writing it here stays path-safe.
    mol_block = Chem.MolToMolBlock(molecule, confId=0)
    output_path.write_text(mol_block + "$$$$\n", encoding="ascii")


async def dock_ligand(
    settings: Settings,
    receptor_path: Path,
    ligand_path: Path,
    pocket: PocketInfo,
    job_dir: Path,
) -> tuple[float, str, Path]:
    vina = settings.resolved_vina_bin()
    if not vina:
        raise ToolExecutionError("AutoDock Vina was not found; set VINA_BIN")

    output_dir = job_dir / "docking"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{ligand_path.stem}_docked.pdbqt"
    log_path = output_dir / f"{ligand_path.stem}_vina.log"
    command = [
        vina,
        "--receptor",
        str(receptor_path),
        "--ligand",
        str(ligand_path),
        "--center_x",
        f"{pocket.center[0]:.4f}",
        "--center_y",
        f"{pocket.center[1]:.4f}",
        "--center_z",
        f"{pocket.center[2]:.4f}",
        "--size_x",
        f"{pocket.size[0]:.2f}",
        "--size_y",
        f"{pocket.size[1]:.2f}",
        "--size_z",
        f"{pocket.size[2]:.2f}",
        "--exhaustiveness",
        str(settings.docking_exhaustiveness),
        "--num_modes",
        "5",
        "--cpu",
        str(settings.docking_cpu),
        "--seed",
        "42",
        "--out",
        str(output_path),
    ]
    result = await run_command(
        command,
        timeout=settings.command_timeout_seconds,
    )
    log_text = (result.stdout or "") + (result.stderr or "")
    log_path.write_text(log_text, encoding="utf-8")
    if not output_path.exists():
        raise ToolExecutionError(f"Vina did not produce a docking pose for {ligand_path.name}")
    docked_text = output_path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"REMARK VINA RESULT:\s+(-?\d+(?:\.\d+)?)", docked_text)
    if not match:
        raise ToolExecutionError(f"Vina score was not found for {ligand_path.name}")
    return float(match.group(1)), log_text[-8000:], output_path


async def detect_pockets(
    settings: Settings,
    pdb_path: Path,
    job_dir: Path,
) -> tuple[list[PocketInfo], str]:
    fpocket = settings.resolved_fpocket_bin()
    if fpocket:
        try:
            return await _run_fpocket(
                fpocket,
                pdb_path,
                job_dir,
                settings.command_timeout_seconds,
            )
        except Exception as exc:
            logger.warning("fpocket failed, trying P2Rank: %s", exc)

    p2rank = settings.resolved_p2rank_bin()
    if p2rank:
        return await _run_p2rank(
            settings,
            p2rank,
            pdb_path,
            job_dir,
        )

    return _hetero_pocket_fallback(pdb_path), "PDB ligand fallback"


async def _run_fpocket(
    fpocket: str,
    pdb_path: Path,
    job_dir: Path,
    timeout: int,
) -> tuple[list[PocketInfo], str]:
    work_dir = job_dir / "fpocket"
    work_dir.mkdir(parents=True, exist_ok=True)
    local_pdb = work_dir / pdb_path.name
    local_pdb.write_bytes(pdb_path.read_bytes())
    await run_command([fpocket, "-f", str(local_pdb)], cwd=work_dir, timeout=timeout)
    output_root = work_dir / f"{local_pdb.stem}_out"
    pockets_dir = output_root / "pockets"
    pockets: list[PocketInfo] = []
    for info_path in sorted(pockets_dir.glob("pocket*_info.txt")):
        values: dict[str, str] = {}
        for line in info_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                values[key.strip()] = value.strip()
        pocket_id = info_path.stem.replace("_info", "")
        vertex_path = info_path.parent / f"{pocket_id}_vert.pqr"
        center = _parse_pqr_center(vertex_path)
        score = _float_or_none(values.get("Score"))
        druggability = _float_or_none(values.get("Druggability Score"))
        volume = _float_or_none(values.get("Volume"))
        pockets.append(
            PocketInfo(
                id=pocket_id,
                name=f"{pocket_id} (fpocket score {score or 0:.2f})",
                description=(
                    f"fpocket 检测口袋，体积 {volume or 0:.1f} A^3，"
                    f"可成药性 {druggability or 0:.2f}。"
                ),
                center=center,
                score=score,
                volume=volume,
                druggability=druggability,
                detector="fpocket",
            )
        )
    pockets.sort(key=lambda item: item.score or 0, reverse=True)
    if not pockets:
        raise ToolExecutionError("fpocket completed without producing pocket descriptors")
    return pockets[:5], "fpocket"


async def _run_p2rank(
    settings: Settings,
    p2rank: str,
    pdb_path: Path,
    job_dir: Path,
) -> tuple[list[PocketInfo], str]:
    output_dir = job_dir / "p2rank"
    output_dir.mkdir(parents=True, exist_ok=True)
    env: dict[str, str] = {}
    java = settings.resolved_java_bin()
    if java:
        java_home = str(Path(java).resolve().parents[1])
        env["JAVA_HOME"] = java_home
        env["PATH"] = str(Path(java).parent) + os.pathsep + os.environ.get("PATH", "")
    await run_command(
        [p2rank, "predict", "-f", str(pdb_path), "-o", str(output_dir)],
        env=env,
        timeout=settings.command_timeout_seconds,
    )
    prediction_files = sorted(output_dir.glob("*_predictions.csv"))
    if not prediction_files:
        raise ToolExecutionError("P2Rank completed without a predictions CSV")
    pockets = parse_p2rank_csv(prediction_files[0])
    if not pockets:
        raise ToolExecutionError("P2Rank predictions file contained no pockets")
    return pockets[:5], "P2Rank"


def parse_p2rank_csv(path: Path) -> list[PocketInfo]:
    pockets: list[PocketInfo] = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, skipinitialspace=True)
        for row in reader:
            normalized = {
                (key or "").strip(): (value or "").strip()
                for key, value in row.items()
            }
            residues = normalized.get("residue_ids", "").split()
            score = _float_or_none(normalized.get("score"))
            pockets.append(
                PocketInfo(
                    id=normalized.get("name", f"pocket{len(pockets) + 1}"),
                    name=(
                        f"{normalized.get('name', 'pocket')} "
                        f"(P2Rank {(score or 0):.2f})"
                    ),
                    description=(
                        "P2Rank 预测的结合口袋；关键残基 "
                        + ", ".join(residues[:10])
                        + ("..." if len(residues) > 10 else "")
                    ),
                    center=(
                        float(normalized.get("center_x", 0)),
                        float(normalized.get("center_y", 0)),
                        float(normalized.get("center_z", 0)),
                    ),
                    score=score,
                    probability=_float_or_none(normalized.get("probability")),
                    residues=residues,
                    detector="P2Rank",
                )
            )
    pockets.sort(key=lambda item: item.score or 0, reverse=True)
    return pockets


def _hetero_pocket_fallback(pdb_path: Path) -> list[PocketInfo]:
    groups: dict[str, list[tuple[float, float, float]]] = {}
    for line in pdb_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("HETATM"):
            continue
        residue_name = line[17:20].strip()
        if residue_name in {"HOH", "WAT", "DOD"}:
            continue
        try:
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
        except ValueError:
            continue
        groups.setdefault(residue_name, []).append(xyz)
    usable = [
        (residue_name, atoms)
        for residue_name, atoms in groups.items()
        if len(atoms) >= 6
    ]
    if not usable:
        raise ToolExecutionError(
            "No pocket detector is available and the PDB has no co-crystal ligand"
        )
    residue_name, atoms = max(usable, key=lambda item: len(item[1]))
    center = tuple(sum(atom[i] for atom in atoms) / len(atoms) for i in range(3))
    return [
        PocketInfo(
            id=f"ligand-{residue_name}",
            name=f"PDB ligand site ({residue_name})",
            description="Used the largest co-crystal HETATM group as the docking site.",
            center=center,
            size=(24.0, 24.0, 24.0),
            score=None,
            residues=[residue_name],
            detector="PDB ligand fallback",
        )
    ]


def _parse_pqr_center(path: Path) -> tuple[float, float, float]:
    coords: list[tuple[float, float, float]] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith(("ATOM", "HETATM")):
                continue
            try:
                coords.append(
                    (float(line[30:38]), float(line[38:46]), float(line[46:54]))
                )
            except ValueError:
                continue
    if not coords:
        return (0.0, 0.0, 0.0)
    return tuple(sum(point[i] for point in coords) / len(coords) for i in range(3))


def _float_or_none(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except ValueError:
        return None
