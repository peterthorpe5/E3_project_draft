"""Independent unit, Streamlit and end-to-end tests of the HOG audit."""

import csv
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from e3app import hog_roles
from e3app.hog_medoid import Result, calculate, export, main, member_groups

HOG = "N0.HOG1"


@pytest.fixture
def database(tmp_path: Path) -> Path:
    """Build an actual DuckDB with duplicated cluster evidence and missing sequences."""
    db = tmp_path / "release with spaces.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("""
            CREATE TABLE hierarchical_membership AS SELECT * FROM (VALUES
            ('N0.HOG1','A','x','X'), ('N0.HOG1','A','y','Y'), ('N0.HOG1','B','z','Z'),
            ('N0.HOG2','B','z','Z'), ('N1.HOG4','Z','ignored','I'))
            m(group_id,species,raw_identifier,parsed_accession);
            CREATE TABLE candidate_group_member_sequences AS SELECT * FROM (VALUES
            ('N0.HOG1','A','x','AAC','HIERARCHICAL_ORTHOGROUP'),
            ('N0.HOG1','A','x','AAC','HIERARCHICAL_ORTHOGROUP'),
            ('N0.HOG1','A','y','Aa*','HIERARCHICAL_ORTHOGROUP'),
            ('N0.HOG1','B','z','A T','HIERARCHICAL_ORTHOGROUP'),
            ('N0.HOG1','A','y','GH','ORTHOGROUP'),
            ('N0.HOG8','Q','x','TTT','HIERARCHICAL_ORTHOGROUP'))
            s(group_id,species,raw_identifier,protein_sequence,record_type);
            CREATE TABLE orthology_group_member_sequences (group_id VARCHAR);
            CREATE TABLE structural_representative_selection_audit AS SELECT * FROM (VALUES
            ('N0.HOG1','A','X',true), ('N0.HOG1','A','Y',false))
            r(primary_group_id,species_column,candidate_accession,representative_selected);
            CREATE TABLE structural_alignment_summary AS SELECT 'N0.HOG1' primary_group_id,
                'Z' reference_accession, 'C' cluster_id;
            CREATE TABLE structural_alignments (wrong VARCHAR);
            CREATE TABLE final_evolutionary_candidate_prioritisation AS
                SELECT 'N0.HOG1' primary_group_id, 1 final_evolutionary_rank,
                'C' lead_cluster_id, 'Y' lead_candidate_accessions;
        """)
    return db


def test_groups_and_calculation(database: Path) -> None:
    """Use an example with hand-calculated indels, substitution and a strict winner."""
    with duckdb.connect(str(database), read_only=True) as con:
        groups = list(member_groups(connection=con, hog=None))
        assert list(member_groups(connection=con, hog="' OR true --")) == []
        assert len(groups) == 2
        winner = calculate(records=groups[0])
        assert winner.members == 3
        assert winner.distances[0].accession == "Y"
        assert winner.distances[0].distance_sum == pytest.approx(1 / 3 + 1 / 2)
        assert winner.distances[0].mean_distance == pytest.approx(5 / 12)
        assert winner == calculate(records=groups[0][::-1])
        assert calculate(records=groups[0], max_pairs=2).status == "USE_BATCH"
        assert calculate(records=groups[1]).status == "INCOMPLETE"
        assert not calculate(records=groups[1]).distances
        assert calculate(records=groups[0] + [(HOG, "A", "x", "X", "T", "s")]).usable == 2
        assert calculate(records=groups[0] + [(HOG, "A", "x", "Q", "", "s")]).usable == 2
        with pytest.raises(ValueError):
            calculate(records=groups[0] + groups[1])
        with pytest.raises(ValueError):
            calculate(records=[(HOG, "A", "x", "Q", "Q", "s")])
    with duckdb.connect() as con, pytest.raises(ValueError):
        list(member_groups(connection=con, hog=None))


def test_identical_paralogues_keep_their_weight() -> None:
    """Two distinct IDs with identical sequence should be reported as co-medoids."""
    rows = []
    for raw, sequence in [("a", "T"), ("b", "T"), ("c", "V")]:
        rows.extend(
            [(HOG, "s", raw, "", "", "hierarchical_membership"), (HOG, "s", raw, "", sequence, "s")]
        )
    assert calculate(records=rows[:2]).distances[0].mean_distance == 0
    result = calculate(records=rows)
    assert [r.raw_identifier for r in result.distances if r.medoid] == ["a", "b"]
    assert [r.distance_sum for r in result.distances] == [1, 1, 2]
    assert not calculate(records=rows[:-1] + [(HOG, "s", "c", "", "G*H", "s")]).distances


def test_role_audit(database: Path) -> None:
    """Show distinct roles using only the selected group and published choices."""
    with duckdb.connect(str(database)) as con:
        frame = hog_roles.recorded_roles(connection=con, hog=HOG, first="Y")
        assert frame.Identifier.tolist() == ["Y", "C", "Y", "X", "Z"]
        con.execute(
            "ALTER TABLE structural_representative_selection_audit "
            "DROP COLUMN representative_selected"
        )
        assert len(hog_roles.recorded_roles(connection=con, hog=HOG, first="Y")) == 4
        assert len(hog_roles.recorded_roles(connection=con, hog="x", first="-")) == 1


def test_export_and_main(database: Path, tmp_path: Path) -> None:
    """Ensure atomic export, explicit absent groups, read-only CLI and input protection."""
    target = tmp_path / "out.tsv"
    with pytest.raises(ValueError):
        export(database=database, output=target, hog="missing")
    assert not target.exists()
    args = ["--database", str(database), "--output", str(target), "--all"]
    main(argv=args)
    with target.open() as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert rows[0]["accession"] == "Y" and rows[1]["status"] == "INCOMPLETE"
    with pytest.raises(SystemExit):
        main(argv=args)
    args[-1:] = ["--hog", HOG]
    args[3] = str(tmp_path / "single.tsv")
    original = database.read_bytes()
    subprocess.run([sys.executable, "-m", "e3app.hog_medoid", *args], check=True)
    assert Path(args[3]).read_text().count("\n") == 2
    assert database.read_bytes() == original


def test_live_panel(database: Path) -> None:
    """Exercise the Streamlit button, session rerun, results and TSV path."""
    script = f"""
import duckdb
from e3app.hog_roles import show_roles
with duckdb.connect({str(database)!r}, read_only=True) as connection:
    show_roles(connection=connection, hog="N0.HOG1", first="Y", identity="fixture")
"""
    app = AppTest.from_string(script).run(timeout=20)
    assert not app.exception and not app.success
    app.button[0].click().run(timeout=20)
    assert not app.exception and "1 medoid" in app.success[0].value
    assert app.dataframe[1].value.iloc[0].accession == "Y"


def test_withheld_and_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make missing, limited and incomplete cases visible without crashing the page."""
    ui = MagicMock()
    ui.session_state = {}
    monkeypatch.setattr(hog_roles, "st", ui)
    hog_roles.display_medoid(result=Result(HOG, 2, 1, "INCOMPLETE", issues=("X",)))
    ui.text.assert_called_once_with("X")
    hog_roles.display_medoid(result=Result(HOG, 2, 2, "USE_BATCH"))
    assert ui.info.called
    with duckdb.connect() as con:
        hog_roles.show_roles(connection=con, hog=HOG, first="X", identity="test")
    assert ui.warning.call_count == 2 and ui.caption.called
