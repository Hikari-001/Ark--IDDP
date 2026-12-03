from pathlib import Path

from backend.app.tools import parse_p2rank_csv


def test_parse_p2rank_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "protein.pdb_predictions.csv"
    csv_path.write_text(
        "name,rank,score,probability,sas_points,surf_atoms,center_x,center_y,"
        "center_z,residue_ids\n"
        "pocket1,1,10.45,0.561,78,33,24.45,0.52,53.83,"
        "A_719 A_721 A_766\n",
        encoding="utf-8",
    )
    pockets = parse_p2rank_csv(csv_path)
    assert len(pockets) == 1
    assert pockets[0].detector == "P2Rank"
    assert pockets[0].center == (24.45, 0.52, 53.83)
    assert pockets[0].residues == ["A_719", "A_721", "A_766"]
