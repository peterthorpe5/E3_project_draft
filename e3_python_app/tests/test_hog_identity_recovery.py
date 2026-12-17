"""Regression checks for the aligned medoid, reference panel and RNA-seq retrieval."""

import csv
from io import BytesIO
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app import hog_identity as ai, hog_medoid as hm, hog_roles as roles, tpm_recovery as tr
from e3app.config import AppConfig
from e3app.research.comparisons import alignment_comparison
from test_hog_medoid import database, HOG  # noqa: F401

GROUP = "N0.HOG1"
PROTEINS = [("A", "alpha", "X", "AAC"), ("A", "beta", "Y", "AT"), ("B", "c", "Z", "AXC")]
ALIGNMENT = {"m0": "AAC", "m1": "AT-", "m2": "AXC"}


def test_identity_and_denominators():
    """Check the exact comparable counts and independently reproduce workbench identity."""
    with patch.object(ai, "run_mafft", return_value=(ALIGNMENT, "fixture")):
        result = ai.aligned_medoid(hog=HOG, members=PROTEINS, audit=True)
    control = alignment_comparison(records=ALIGNMENT)
    with ZipFile(BytesIO(result.audit)) as archive:
        pairs = list(
            csv.DictReader(archive.read("pairs.tsv").decode().splitlines(), delimiter="\t")
        )
        assert "fixture" in archive.read("method.txt").decode()
        assert archive.read("alignment.fasta").count(b">") == 3
        assert len(pairs) == 3
        for row in pairs:
            key = row["label_a"], row["label_b"]
            assert int(row["comparable"]) == control.denominators.loc[key]
            assert float(row["identity_percent"]) == 100 * control.similarity.loc[key]
    assert [r.accession for r in result.distances if r.medoid] == ["Z"]
    assert result.distances[0].distance_sum == 0
    with patch.object(ai, "run_mafft", return_value=({"m0": "A-", "m1": "-T"}, "x")):
        bad = ai.aligned_medoid(hog=HOG, members=PROTEINS[:2], audit=False)
        assert bad.status == "INCOMPLETE" and not bad.distances
    assert ai.aligned_medoid(hog=HOG, members=PROTEINS[:1], audit=True).members == 1


def test_protect_aligner_inputs():
    """Reject missing tools, timeouts, truncated identifiers and changed sequences."""
    seqs = {"m0": "ACL", "m1": "CL"}
    with patch.object(ai.shutil, "which", return_value=None), pytest.raises(ValueError):
        ai.run_mafft(sequences=seqs)
    with patch.object(ai.shutil, "which", return_value="mafft"):
        with patch.object(ai.subprocess, "run", side_effect=OSError()), pytest.raises(ValueError):
            ai.run_mafft(sequences=seqs)
        for body in [">m0\nACL", ">m0\nACL\n>m1\nCT-", ">m0\nACL\n>m1\nCL"]:
            response = SimpleNamespace(stdout=body, stderr="")
            with (
                patch.object(ai.subprocess, "run", return_value=response),
                pytest.raises(ValueError),
            ):
                ai.run_mafft(sequences=seqs)
        ok = SimpleNamespace(stdout=">m1\n-CL\n>m0\nACL\n", stderr="")
        with patch.object(ai.subprocess, "run", return_value=ok):
            assert list(ai.run_mafft(sequences=seqs)[0]) == ["m0", "m1"]


def test_reference_order(database):
    """The best fixed model and the highest druggability member can differ."""
    with duckdb.connect(str(database)) as con:
        con.execute("""
            CREATE TABLE candidate_evidence AS
                SELECT 'C' representative_id, 'scaffold' representative_original_id;
            CREATE TABLE selected_pockets AS SELECT * FROM (VALUES
                ('N0.HOG1','C','A','X','SELECTED_HIGH_CONFIDENCE',true,1.0,0.95,0.45),
                ('N0.HOG1','C','B','Y','SELECTED_HIGH_CONFIDENCE',true,1.0,0.80,0.90),
                ('N0.HOG1','C','C','Z','SELECTED_HIGH_CONFIDENCE',true,1.0,0.95,0.55),
                ('N0.HOG2','C','D','W','SELECTED_HIGH_CONFIDENCE',true,1.0,0.95,0.90))
            p(primary_group_id,cluster_id,species_column,candidate_accession,
              structural_evidence_status,predictor_agreement,mapping_fraction,
              conservative_fraction_plddt_ge_70,druggability_score);
        """)
        assert roles.structural_order(connection=con, hog=HOG).candidate_accession.tolist() == [
            "Z",
            "X",
            "Y",
        ]
        assert (
            "scaffold" in roles.recorded_roles(connection=con, hog=HOG, first="Y").Identifier.values
        )
        with patch.object(roles, "st") as ui:
            ui.button.return_value = False
            ui.session_state = {}
            roles.show_roles(connection=con, hog=HOG, first="Y", identity="db")
            assert ui.dataframe.call_count == 2


def test_export_modes(database, tmp_path):
    """Test the batch TSV, individual alignment bundle and incomplete group handling."""
    path = tmp_path / "audit.zip"
    with pytest.raises(ValueError):
        hm.calculate(records=[], metric="not a metric")
    with pytest.raises(ValueError):
        hm.export(database=database, output=path, hog=None)
    with pytest.raises(ValueError, match="Incomplete identity"):
        hm.export(database=database, output=path, hog="N0.HOG2", metric="identity")
    with patch.object(ai, "run_mafft", return_value=(ALIGNMENT, "mock")):
        assert hm.export(database=database, output=path, hog=HOG, metric="identity") == 1
        assert ZipFile(path).testzip() is None
        table = tmp_path / "summary.tsv"
        assert hm.export(database=database, output=table, hog=None, metric="identity") == 2
        assert "MAFFT" in table.read_text()
    with duckdb.connect(str(database)) as con:
        group = next(hm.member_groups(connection=con, hog=HOG))
        limited = hm.calculate(records=group, max_pairs=2, metric="identity")
        assert limited.status == "USE_BATCH"
    with patch.object(roles, "st") as ui:
        roles.display_medoid(result=limited)
        assert "--metric identity" in ui.info.call_args.args[0]
        roles.display_medoid(result=ai.aligned_medoid(hog=HOG, members=PROTEINS[:1], audit=True))
        assert ui.download_button.call_count == 2


def test_streamlit_method_change(database):
    """Changing the metric invalidates the previous result before a new calculation."""
    script = f"""
import duckdb
from e3app.hog_roles import show_roles
with duckdb.connect({str(database)!r}, read_only=True) as connection:
    show_roles(connection=connection, hog="N0.HOG1", first="Y", identity="fixture")
"""
    app = AppTest.from_string(script).run(timeout=20)
    app.button[0].click().run(timeout=20)
    assert app.success
    app.radio[0].set_value("MAFFT aligned identity").run(timeout=20)
    assert not app.success
    with patch.object(ai, "run_mafft", return_value=(ALIGNMENT, "fixture")):
        app.button[0].click().run(timeout=20)
    assert not app.exception and "mean_identity_percent" in app.dataframe[1].value


def test_application_download_contract(tmp_path, monkeypatch):
    """The app passes only configured paths and explicit identifiers to the CLI."""
    monkeypatch.setenv("E3_TPM_DOWNLOADER", str(tmp_path))
    opts = dict(database=tmp_path / "with space.db", hog=GROUP, online=False)
    with pytest.raises(ValueError, match="exact root"):
        tr.fetch_gaps(database=opts["database"], hog="N0.HOG1;foo", online=False)
    with pytest.raises(ValueError, match="E3_TPM_DOWNLOADER"):
        tr.fetch_gaps(**opts)
    (tmp_path / "recover_missing_tpm.py").touch()
    for message in ["offline", ""]:
        with (
            patch.object(
                tr.subprocess,
                "run",
                return_value=SimpleNamespace(
                    returncode=1,
                    stderr=message,
                ),
            ) as cmd,
            pytest.raises(ValueError),
        ):
            tr.fetch_gaps(**opts)
        assert "--fetch-public" not in cmd.call_args.args[0]

    def simulated(command, **kwargs):
        """Write a synthetic command result to the app's ephemeral destination."""
        assert "--fetch-public" in command and kwargs["timeout"] > 0
        folder = Path(command[command.index("--output-dir") + 1])
        folder.mkdir()
        for filename in tr.FILES:
            (folder / filename).write_text("status\taccession\nMEASURED\tP1\n")
        (folder / "run.json").write_text(json.dumps(dict(status="complete", hog=group)))
        return SimpleNamespace(returncode=0)

    opts["online"] = True
    with patch.object(tr.subprocess, "run", side_effect=simulated):
        group = "other"
        with pytest.raises(ValueError, match="this group"):
            tr.fetch_gaps(**opts)
        group = GROUP
        frame, data = tr.fetch_gaps(**opts)
        assert frame.iloc[0].status == "MEASURED"
        assert set(ZipFile(BytesIO(data)).namelist()) == set(tr.FILES)


def test_recovery_panel(tmp_path, monkeypatch):
    """Show offline evidence, avoid cross-HOG leakage and discard failed reruns."""
    ui = MagicMock()
    ui.session_state = {}
    monkeypatch.setattr(tr, "st", ui)
    opts = dict(config=AppConfig(resource_duckdb=tmp_path / "db"), hog=GROUP, identity="v1")
    tr.show_recovery(config=AppConfig(), hog=GROUP, identity="v1")
    ui.button.return_value = False
    tr.show_recovery(**opts)
    assert not ui.success.called
    ui.button.return_value = True
    for report in (pd.DataFrame(), pd.DataFrame({"status": ["MEASURED", "UNKNOWN"]})):
        with patch.object(tr, "fetch_gaps", return_value=(report, b"x")):
            tr.show_recovery(**opts)
    assert ui.success.called and ui.info.called and ui.download_button.called
    with patch.object(tr, "fetch_gaps", side_effect=subprocess.TimeoutExpired("cli", 1)):
        tr.show_recovery(**opts)
    assert ui.warning.called and not ui.session_state
