"""Test provenance, recovery guidance and consent in the real Streamlit panel."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app import tpm_recovery as tr

HOG = "N0.HOG0006943"
ROOT = Path(__file__).resolve().parents[2] / "expression_downloader" / "inst"
SOURCES = (
    "species\tstudy\tkind\turl\n"
    "A_b\tE-1\tatlas\thttps://ftp.ebi.ac.uk/test.tsv\n"
    "A_b\tE-1\tgroups\thttps://ftp.ebi.ac.uk/test.xml\n"
    "M_t\tGSE1\troot\thttps://ftp.ncbi.nlm.nih.gov/test.xlsx\n"
    "M_t\tMt4.0\tprotein_reference\thttps://ftp.ensemblgenomes.ebi.ac.uk/pep.gz\n"
)
CONTEXTS = (
    "species\tstudy\tgene\tgroup\tmedian_tpm\n"
    "M_t\tGSE1\tGene1\troot\t0\n"
    "M_t\tGSE1\tGene1\tleaf\t3\n"
    "M_t\tGSE1\tGene2\tleaf\t0\n"
)


def test_directory_selection(monkeypatch, tmp_path):
    """Resolve defaults and honour the same operator settings as the CLI."""
    monkeypatch.delenv("E3_TPM_CACHE", raising=False)
    monkeypatch.delenv("E3_TPM_DOWNLOADER", raising=False)
    assert tr.cache_directory() == (Path.home() / ".cache/e3/tpm").resolve()
    assert tr.downloader_directory() == ROOT / "python"
    monkeypatch.setenv("E3_TPM_CACHE", str(tmp_path / "with spaces"))
    monkeypatch.setenv("E3_TPM_DOWNLOADER", str(tmp_path / "scripts"))
    assert tr.cache_directory() == tmp_path.resolve() / "with spaces"
    assert tr.downloader_directory() == tmp_path.resolve() / "scripts"


def test_study_table_and_sources():
    """Keep studies separate from annotations, count zeros and reject unrelated sources."""
    files = pd.read_csv(BytesIO(SOURCES.encode()), sep="\t")
    rows = pd.read_csv(BytesIO(CONTEXTS.encode()), sep="\t")
    catalogue = tr.study_table(sources=files)
    assert catalogue["Study"].tolist() == ["E-1", "GSE1"]
    assert catalogue["TPM source"].tolist() == ["EMBL-EBI Expression Atlas", "NCBI GEO"]
    assert catalogue["Plant"].tolist() == ["A b", "M t"]
    run = tr.study_table(sources=files, contexts=rows)
    assert run["Measurements"].tolist() == [0, 3]
    assert run["Genes"].tolist() == [0, 2]
    for invalid in (
        pd.concat([files, files]),
        files.assign(kind="unknown"),
        files.assign(url="https://untrusted.invalid/"),
    ):
        with pytest.raises(ValueError, match="Unexpected TPM"):
            tr.study_table(sources=invalid)
    with pytest.raises(ValueError, match="no matching"):
        tr.study_table(sources=files, contexts=rows.assign(species="Other"))


def test_empty_or_unreadable_sources(monkeypatch, tmp_path):
    """Allow access to the rest of the page if the local catalogue is unavailable."""
    monkeypatch.setenv("E3_TPM_DOWNLOADER", str(tmp_path))
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("sources_used.tsv", SOURCES.splitlines()[0] + "\n")
        archive.writestr("contexts.tsv", CONTEXTS.splitlines()[0] + "\n")
    with patch.object(tr, "st") as ui:
        tr.show_studies()
        assert ui.warning.called
        tr.show_studies(archive=stream.getvalue())
        assert "No TPM matrix" in ui.info.call_args.args[0]
        tr.show_studies(archive=b"invalid")
        assert ui.warning.call_count == 2


def test_cache_errors_distinct_from_other_failures(monkeypatch, tmp_path):
    """Do not offer a network retry when an online or unrelated command fails."""
    monkeypatch.setenv("E3_TPM_DOWNLOADER", str(tmp_path))
    (tmp_path / "recover_missing_tpm.py").touch()
    args = dict(database=tmp_path / "example.duckdb", hog=HOG)
    response = SimpleNamespace(returncode=3, stderr="")
    with patch.object(tr.subprocess, "run", return_value=response):
        with pytest.raises(tr.OfflineCacheError, match="Offline data"):
            tr.fetch_gaps(online=False, **args)
        with pytest.raises(ValueError) as caught:
            tr.fetch_gaps(online=True, **args)
        assert not isinstance(caught.value, tr.OfflineCacheError)


def test_panel_consent_and_actual_sources(tmp_path, monkeypatch):
    """Reproduce the Medicago cache miss, retry once and check the study display."""
    monkeypatch.setenv("E3_TPM_CACHE", str(tmp_path / "empty dir"))
    monkeypatch.setenv("E3_TPM_DOWNLOADER", str(ROOT / "python"))
    database = tmp_path / "example.duckdb"
    with duckdb.connect(str(database)) as connection:
        connection.execute(
            "CREATE TABLE hierarchical_membership AS SELECT ? group_id, "
            "'Medicago_truncatula' species, 'Q2HSX6' parsed_accession",
            [HOG],
        )
    script = f"""
from pathlib import Path
from e3app.tpm_recovery import show_recovery
from e3app.config import AppConfig
show_recovery(config=AppConfig(resource_duckdb=Path({str(database)!r})),
              hog={HOG!r}, identity='test')
"""
    app = AppTest.from_string(script, default_timeout=30).run()
    assert not app.exception
    assert any("Expression Atlas" in m.value and "GEO" in m.value for m in app.markdown)
    assert any("Offline mode" in m.value for m in app.caption)
    assert any("No local cache folder" in m.value for m in app.info)
    catalogue = app.dataframe[0].value
    assert len(catalogue) == 15 and "GSE118893" in catalogue["Study"].values
    app.button(key=f"tpm_lookup_test_{HOG}").click().run()
    assert not app.exception
    assert "Medicago truncatula" in app.warning[0].value
    assert "Mt4.0" in app.warning[0].value and "usage:" not in app.warning[0].value
    assert not (tmp_path / "empty dir").exists()
    result = BytesIO()
    with ZipFile(result, "w") as archive:
        archive.writestr("sources_used.tsv", SOURCES)
        archive.writestr("contexts.tsv", CONTEXTS)
    frame = pd.DataFrame({"status": ["MEASURED"]})
    with patch.object(tr, "fetch_gaps", return_value=(frame, result.getvalue())) as fetch:
        app.button(key=f"tpm_retry_test_{HOG}").click().run()
        assert not app.exception and not app.warning
        assert fetch.call_count == 1 and fetch.call_args.kwargs["online"] is True
        assert app.dataframe[-1].value["Measurements"].tolist() == [0, 3]
        assert any("1 of 2 studies" in m.value for m in app.caption)
        assert app.checkbox[0].value is False
        app.run()
        assert fetch.call_count == 1
        app.button(key=f"tpm_lookup_test_{HOG}").click().run()
        assert fetch.call_count == 2 and fetch.call_args.kwargs["online"] is False
        app.checkbox[0].check().run()
        assert fetch.call_count == 2
        app.button(key=f"tpm_lookup_test_{HOG}").click().run()
        assert fetch.call_count == 3 and fetch.call_args.kwargs["online"] is True
        assert not app.exception
