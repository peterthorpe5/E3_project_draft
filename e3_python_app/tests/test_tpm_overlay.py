"""Cover read-only HOG overlays, both heatmap pages and complete expression exports."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app import tpm_recovery as ui
from e3app import tpm_overlay as tp
from e3app.config import AppConfig
from e3app.data import collect_expression_heatmap, list_relations
from e3app.errors import AppError
from e3app.navigation import CANDIDATE_STAGE
from e3app.result_queries import resource_schema

HOG = "N0.HOG0001"
APP = Path(__file__).resolve().parents[1] / "src/e3app/streamlit_app.py"


def evidence(*, value="0", copies=1, checksum=True, study="GSE1", hog=HOG):
    """Build a verified miniature result with two protein accessions sharing one gene."""
    tables = {
        "contexts.tsv": (
            "species\tgene\tstudy\tgroup\tcontext\tassays\tn_assays\tmedian_tpm\n"
            + f"Oryza_sativa\tLOC1\tGSE1\tg1\tLeaf LD\tA;B\t2\t{value}\n" * copies
            + "Oryza_sativa\tLOC1\tGSE1\tg2\tLeaf SD\tC;D\t2\t10\n"
        ),
        "members.tsv": "species\taccession\nOryza_sativa\tRICE1\nOryza_sativa\tRICE2\n",
        "recovery.tsv": (
            "species\taccession\tgene\tstatus\tmatch\tmeasured_contexts\n"
            "Oryza_sativa\tRICE1\tLOC1\tMEASURED\tverified\t2\n"
            "Oryza_sativa\tRICE2\tLOC1\tMEASURED\tverified\t2\n"
        ),
        "sources_used.tsv": (
            f"species\tstudy\tkind\turl\nOryza_sativa\t{study}\tleaf\t"
            "https://ftp.ncbi.nlm.nih.gov/expression.gz\n"
        ),
    }
    files = {k: sha256(v.encode()).hexdigest() if checksum else "wrong" for k, v in tables.items()}
    run = dict(
        hog=hog, status="complete", files=files, mode="public_tpm", new_locus_contexts=1 + copies,
        measured=2, cutoff_tpm=0.5
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, text in tables.items():
            archive.writestr(name, text)
        archive.writestr("run.json", json.dumps(run))
    return buffer.getvalue()


def test_tissue_labels_and_context_integrity():
    """Use known anatomy, retain unknowns and check both treatment designs."""
    for study, label, tissue in [
        ("E-MTAB-4484", "late; leaf", "leaf"),
        ("E-MTAB-8628", "field; root; soil", "root"),
        ("E-MTAB-552", "tuber", "tuber"),
        ("E-OTHER", "low temperature", ""),
    ]:
        assert tp.tissue_label(kind="atlas", study=study, label=label) == tissue
    for invalid in [
        dict(value="-1"), dict(value="inf"), dict(copies=2), dict(copies=0),
        dict(study="GSE2"), dict(checksum=False), dict(hog="N0.HOG2"),
    ]:
        with pytest.raises(ValueError):
            tp.recovery_rows(hog=HOG, archive=evidence(**invalid))
    item = tp.recovery_rows(hog=HOG, archive=evidence())
    assert len(item.rows) == 4 and item.rows.expression_positive.sum() == 2
    assert item.rows.expression_context.nunique() == 2
    assert set(item.rows.organism_part) == {"leaf"}


def test_session_view_precedence_and_zero(resource_db):
    """Hide stale unmapped summaries, preserve other units and avoid duplicated heat cells."""
    item = tp.recovery_rows(hog=HOG, archive=evidence())
    with duckdb.connect(str(resource_db)) as db:
        db.execute("ALTER TABLE candidate_expression_summary ADD COLUMN context_count INT")
        db.execute("INSERT INTO candidate_expression_summary VALUES "
                   "('c','RICE1','Oryza_sativa','NOT_MAPPED',NULL,NULL),"
                   "('c','RICE2','Oryza_sativa','MAPPED_UNIQUE',NULL,1)")
        db.execute("CREATE TABLE candidate_expression_mapping AS SELECT "
                   "member_accession, species_column, mapping_status "
                   "FROM candidate_expression_summary")
    old = sha256(resource_db.read_bytes()).hexdigest()
    options = dict(
        relation=tp.CONTEXT, candidate_column="primary_group_id", candidate_ids=[HOG],
        context_column="expression_context", expression_unit="TPM",
    )
    with duckdb.connect(str(resource_db), read_only=True) as db:
        tp.attach_recoveries(connection=db, items=[])
        with pytest.raises(AppError, match="single HOG"):
            collect_expression_heatmap(connection=db, **options, per_member=True)
        with pytest.raises(ValueError, match="single recovery"):
            tp.attach_recoveries(connection=db, items=[item, item])
        tp.attach_recoveries(connection=db, items=[item])
        assert list_relations(db).count(tp.SUMMARY) == 1
        schema = resource_schema(connection=db)
        assert schema[tp.SUMMARY].count("member_accession") == 1
        assert "tpm_origin" in schema[tp.SUMMARY]
        assert db.sql(f"SELECT count(*) FROM {tp.SUMMARY}").fetchone()[0] == 4
        assert db.sql(f"SELECT count(*) FROM {tp.MAPPING}").fetchone()[0] == 3
        assert db.sql(f"SELECT count(*) FROM {tp.SUMMARY} "
                      "WHERE tpm_origin='Recovered' AND broad_expression_supported"
                      ).fetchone()[0] == 2
        cells = collect_expression_heatmap(connection=db, **options)
        added = cells[cells.tpm_origin == "Recovered"]
        assert added.median_expression.tolist() == [0, 10]
        assert added.context_row_count.tolist() == [1, 1]
        assert added.mapped_member_count.tolist() == [2, 2]
        proteins = collect_expression_heatmap(connection=db, **options, per_member=True)
        assert set(proteins.candidate_id) == {"Q9SA03", "RICE1", "RICE2"}
        assert len(proteins) == 6
    assert sha256(resource_db.read_bytes()).hexdigest() == old


def test_missing_relations_and_conflicts():
    """An empty release can show recovered tables and a conflicting one remains intact."""
    item = tp.recovery_rows(hog=HOG, archive=evidence())
    with duckdb.connect() as db:
        tp.attach_recoveries(connection=db, items=[item])
        assert set(list_relations(db)) == {tp.SUMMARY, tp.MAPPING, tp.CONTEXT}
        with pytest.raises(ValueError, match="already"):
            tp.attach_recoveries(connection=db, items=[item])
    with duckdb.connect() as db:
        db.execute(f"CREATE TABLE {tp.CONTEXT} (unknown_column INT)")
        with pytest.raises(ValueError, match="identify"):
            tp.attach_recoveries(connection=db, items=[item])
    for conflict in [
        f"CREATE TABLE {tp.MAPPING} AS SELECT 'AMBIGUOUS' mapping_status, ",
        f"CREATE TABLE {tp.CONTEXT} AS SELECT 0.0 expression_value, 'TPM' expression_unit, ",
    ]:
        with duckdb.connect() as db:
            db.execute(conflict + "'Oryza_sativa' species_column, 'RICE1' member_accession")
            with pytest.raises(ValueError, match="conflict"):
                tp.attach_recoveries(connection=db, items=[item])
            assert tp.SUMMARY not in list_relations(db)


def test_bad_archives_and_failures_clear_stale_results(resource_db):
    """Protect other databases, retain only the latest HOG and drop prepared downloads."""
    config = AppConfig(resource_duckdb=resource_db)
    with patch.object(ui, "st") as st:
        st.session_state = {"e3_recovery_result": "previous"}
        ui.remember_recovery(identity="x", hog=HOG, archive=b"damaged")
        assert not st.session_state and st.error.called
        st.session_state["expression_exact_export_prepared"] = "old"
        for hog in [HOG, "N0.HOG2", HOG]:
            ui.remember_recovery(identity="x", hog=hog, archive=evidence(hog=hog))
        assert "expression_exact_export_prepared" not in st.session_state
        assert list(st.session_state[tp.STATE][1]) == ["N0.HOG2", HOG]
        ui.show_session(connection=None, config=config)
        assert not st.session_state
        ui.remember_recovery(identity="x", hog=HOG, archive=evidence())
        st.button.return_value = False
        with (
            patch("e3app.resource_browser.source_identity", return_value="x"),
            patch.object(ui, "attach_recoveries", side_effect=ValueError("conflict")),
        ):
            ui.show_session(connection=None, config=config)
        assert "original release" in st.error.call_args.args[0]
        assert not st.session_state


def test_streamlit_overlay_to_tables_heatmaps_and_exports(resource_db, monkeypatch):
    """Check both pages and the ZIP export using the actual Streamlit entry point."""
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    app = AppTest.from_file(str(APP), default_timeout=50)
    page_key = f"e3_navigation_page_{CANDIDATE_STAGE}"
    app.session_state["e3_navigation_stage"] = CANDIDATE_STAGE
    app.session_state[page_key] = "Expression"
    app.run()
    next(item for item in app.radio if item.label == "Look up by").set_value("HOG / OG")
    next(item for item in app.text_input if item.label.startswith("Exact accession")).set_value(HOG)
    next(item for item in app.button if item.label == "Find RNA-seq evidence").click().run()
    frame = pd.DataFrame({"status": ["MEASURED", "MEASURED"]})
    with patch.object(ui, "fetch_gaps", return_value=(frame, evidence())) as fetch:
        next(item for item in app.button if item.label == "Find missing TPM").click().run()
        assert fetch.call_count == 1 and not app.exception and not app.error
    assert app.multiselect(key="expression_section_heatmap_candidates").value == [HOG]
    assert app.text_input(key="expression_context_search").value == HOG
    counts = next(f.value for f in app.dataframe if "without_measurements" in f.value)
    assert counts.measured_proteins.sum() == 3
    cells = next(f.value for f in app.dataframe if "context_row_count" in f.value)
    assert set(cells.tpm_origin) == {"Release", "Recovered"}
    app.radio(key="expression_section_heatmap_rows").set_value("Protein accession").run()
    assert not app.exception
    cells = next(f.value for f in app.dataframe if "context_row_count" in f.value)
    assert set(cells.candidate_id) == {"Q9SA03", "RICE1", "RICE2"}
    app.button(key="expression_exact_export_prepare").click().run()
    with ZipFile(BytesIO(app.session_state["expression_exact_export_prepared"][1])) as archive:
        result = next(n for n in archive.namelist() if n.endswith(tp.CONTEXT + ".tsv"))
        rows = pd.read_csv(BytesIO(archive.read(result)), sep="\t")
        assert len(rows) == 6 and rows.tpm_origin.eq("Recovered").sum() == 4
    app.radio(key=page_key).set_value("Visual explorer").run()
    assert not app.exception and not app.error
    assert app.multiselect(key="visual_heatmap_candidates").value == [HOG]
    assert any("tpm_origin" in f.value and "median_expression" in f.value for f in app.dataframe)
    app.radio(key=page_key).set_value("Expression").run()
    app.button(key="e3_clear_tpm").click().run()
    assert not app.exception and tp.STATE not in app.session_state
    counts = next(f.value for f in app.dataframe if "without_measurements" in f.value)
    assert counts.measured_proteins.sum() == 1
    assert "expression_exact_export_prepared" not in app.session_state
