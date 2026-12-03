from pathlib import Path

import pytest
from rdkit import Chem

from backend.app.tools import (
    ToolExecutionError,
    _ensure_single_ligand_pdbqt,
    _select_largest_sdf_fragment,
    calculate_pdbqt_rmsd,
)


def _pdbqt_atom(serial: int, x: float, y: float, z: float, element: str) -> str:
    return (
        f"ATOM  {serial:5d}  {element:<2s} UNL     1"
        f"{x:11.3f}{y:8.3f}{z:8.3f}  0.00  0.00    +0.000 {element:<2s}"
    )


def test_calculate_pdbqt_rmsd_identity(tmp_path: Path) -> None:
    reference = tmp_path / "reference.pdbqt"
    docked = tmp_path / "docked.pdbqt"
    atoms = [
        _pdbqt_atom(1, 0.0, 0.0, 0.0, "C"),
        _pdbqt_atom(2, 1.5, 0.0, 0.0, "C"),
        _pdbqt_atom(3, 0.0, 1.4, 0.0, "N"),
        _pdbqt_atom(4, 0.0, 0.0, 1.3, "O"),
    ]
    reference.write_text("\n".join(atoms) + "\n", encoding="utf-8")
    docked.write_text(
        "\n".join(["MODEL 1", *atoms, "ENDMDL"]) + "\n",
        encoding="utf-8",
    )
    assert calculate_pdbqt_rmsd(reference, docked) < 1e-6


def test_select_largest_sdf_fragment_removes_isolated_atom(tmp_path: Path) -> None:
    sdf_path = tmp_path / "mixed.sdf"
    molecule = Chem.MolFromSmiles("CCO.[Na+]")
    assert molecule is not None
    sdf_path.write_text(
        Chem.MolToMolBlock(molecule) + "$$$$\n",
        encoding="ascii",
    )
    _select_largest_sdf_fragment(sdf_path)
    cleaned = Chem.MolFromMolFile(str(sdf_path), removeHs=False, sanitize=False)
    assert cleaned is not None
    assert cleaned.GetNumHeavyAtoms() == 3


def test_ligand_pdbqt_rejects_multiple_roots(tmp_path: Path) -> None:
    pdbqt_path = tmp_path / "invalid.pdbqt"
    pdbqt_path.write_text(
        "ROOT\nATOM      1  C   UNL     1       0.000   0.000   0.000  1.00  0.00     0.000 C\n"
        "ENDROOT\nTORSDOF 0\nROOT\nATOM      2  H   UNL     1       0.000   0.000   0.000  1.00  0.00     0.000 H\n"
        "ENDROOT\nTORSDOF 0\n",
        encoding="ascii",
    )
    with pytest.raises(ToolExecutionError):
        _ensure_single_ligand_pdbqt(pdbqt_path)
