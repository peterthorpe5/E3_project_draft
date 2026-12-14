"""Exercise guided analysis and download routes with realistic release schemas."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from test_human_hogs import human_hog_connection
from test_prestructure_hogs import prestructure_hog_connection
from test_ranking import _ranking_frame
from test_seed_catalogue import seed_connection
from test_thresholds import threshold_db

SCRIPT = str(Path(__file__).resolve().parents[1] / "src" / "e3app" / "streamlit_app.py")


def _open(*, database: Path, monkeypatch: pytest.MonkeyPatch, title: str) -> AppTest:
    """Open a named task against a test release through the visible page finder."""
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(database))
    app = AppTest.from_file(SCRIPT, default_timeout=60).run()
    assert not app.exception
    app.selectbox(key="e3_task_finder").set_value(title).run()
    assert not app.exception
    return app


def _persist(*, connection: duckdb.DuckDBPyConnection, folder: Path) -> Path:
    """Save an in-memory fixture as a read-only app input in the test folder."""
    database = folder / "guided.duckdb"
    with duckdb.connect(str(database)) as output:
        for (name,) in connection.execute("SHOW TABLES").fetchall():
            rows = connection.table(name).df()
            output.register("fixture_rows", rows)
            output.execute(f'CREATE TABLE "{name}" AS SELECT * FROM fixture_rows')
            output.unregister("fixture_rows")
    return database


def test_ranked_review_filters_keep_prestructure_order(
    prestructure_hog_connection, tmp_path, monkeypatch,
):
    """Filtering for a passing HOG retains its recorded rank and hides structural fields."""
    app = _open(
        database=_persist(connection=prestructure_hog_connection, folder=tmp_path),
        monkeypatch=monkeypatch, title="Independent structural-review shortlist",
    )
    assert app.number_input(key="prestructure_hog_top_n").help
    app.checkbox(key="prestructure_hog_passes_only").check()
    app.text_input(key="prestructure_hog_filter").set_value("N0.HOG3").run()
    assert not app.exception
    assert any(button.label == "Download shortlist as TSV" for button in app.get("download_button"))
    table = app.dataframe[0].value
    assert table["primary_group_id"].tolist() == ["N0.HOG3"]
    assert "selected_pocket_count" not in table


@pytest.mark.parametrize("title,stem", [
    ("Human HOGs", "human_hogs"), ("Plant & human HOGs", "plant_and_human_hogs"),
])
def test_human_group_composition_and_member_downloads(
    human_hog_connection, tmp_path, monkeypatch, title, stem,
):
    """Follow both membership routes through selection, composition and member exports."""
    app = _open(
        database=_persist(connection=human_hog_connection, folder=tmp_path),
        monkeypatch=monkeypatch, title=title,
    )
    app.checkbox(key=f"{stem}_load").check().run()
    assert not app.exception
    app.selectbox(key=f"{stem}_species_group").set_value("N0.HOG1")
    app.text_input(key=f"{stem}_filter").set_value("N0.HOG1").run()
    assert not app.exception
    assert any("N0.HOG1" in item.value for item in app.caption)
    labels = {button.label for button in app.get("download_button")}
    assert {"Download every HOG member as TSV", "Download human members as TSV"} <= labels
    app.text_input(key=f"{stem}_filter").set_value("nonexistent").run()
    assert not app.exception
    assert app.dataframe[0].value.empty


def test_seed_catalogue_and_empty_filter(seed_connection, tmp_path, monkeypatch):
    """Verify the catalogue export, then apply a filter without any matches."""
    app = _open(
        database=_persist(connection=seed_connection, folder=tmp_path),
        monkeypatch=monkeypatch, title="E3 seed catalogue",
    )
    assert not app.dataframe[0].value.empty
    assert any(b.label == "Download seed catalogue as TSV" for b in app.get("download_button"))
    app.text_area(key="seed_catalogue_filter").set_value("unknown-test-seed").run()
    assert not app.exception
    assert app.dataframe[0].value.empty


def test_seed_to_group_to_selected_members(resource_db, monkeypatch):
    """Follow a recorded seed, retain a species and offer FASTA for that subset."""
    app = _open(database=resource_db, monkeypatch=monkeypatch, title="Seed & HOG explorer")
    app.multiselect(key="seed_explorer_selected_seeds").select("Q9SA03").run()
    assert not app.exception
    app.multiselect(key="seed_explorer_species").set_value(["Arabidopsis_thaliana"]).run()
    assert not app.exception
    assert any(button.key == "seed_group_members_fasta_download"
               for button in app.get("download_button"))
    app.multiselect(key="seed_explorer_selected_groups").set_value([]).run()
    assert not app.exception
    assert any("No members match" in item.value for item in app.info)


def test_expression_volcano_and_tissue_filter_are_independent(resource_db, monkeypatch):
    """A contrast table enables the volcano and leaves the tissue preview independent."""
    with duckdb.connect(str(resource_db)) as connection:
        connection.execute(
            "CREATE TABLE differential_expression AS SELECT 'gene1' AS gene_id, "
            "2.0::DOUBLE AS log2_fold_change, 0.002::DOUBLE AS adjusted_p_value"
        )
    app = _open(database=resource_db, monkeypatch=monkeypatch, title="Expression")
    app.selectbox(key="expression_context_tissue").set_value("root").run()
    assert not app.exception
    assert [tab.label for tab in app.tabs[:3]] == [
        "Protein, HOG or gene", "Browse the full release", "Heatmap & volcano",
    ]
    assert any("Significance threshold" in item.label for item in app.number_input)
    assert len(app.dataframe[0].value) == 1
    assert any("gene1" in chart.proto.spec for chart in app.get("plotly_chart"))
    app.multiselect(key="expression_context_columns").set_value([]).run()
    assert not app.exception
    assert any("Select at least one column" in item.value for item in app.warning)


def test_legacy_expression_has_mapping_and_lookup(resource_db, monkeypatch):
    """Keep earlier summaries accessible even without tissue measurements."""
    with duckdb.connect(str(resource_db)) as connection:
        connection.execute("DROP TABLE candidate_expression_context_summary")
    app = _open(database=resource_db, monkeypatch=monkeypatch, title="Expression")
    assert [tab.label for tab in app.tabs[:2]] == [
        "Protein, HOG or gene", "Browse the full release",
    ]
    assert "Heatmap & volcano" not in {tab.label for tab in app.tabs}
    assert any("candidate-by-tissue" in item.value for item in app.warning)
    assert any(item.label == "Look up by" for item in app.radio)


def test_interactive_weight_controls_and_reset_leave_saved_ranks_unchanged(
    resource_db, monkeypatch,
):
    """Exercise the weighting tab and check the authoritative source after resetting."""
    with duckdb.connect(str(resource_db)) as connection:
        connection.register("rank_fixture", _ranking_frame())
        connection.execute(
            "CREATE TABLE final_evolutionary_candidate_prioritisation AS SELECT * FROM rank_fixture"
        )
    app = _open(
        database=resource_db, monkeypatch=monkeypatch, title="Computational recommendations",
    )
    assert [tab.label for tab in app.tabs[:4]] == [
        "Recorded recommendations", "Test a druggability cut-off",
        "Try alternative weights", "How ranks are calculated",
    ]
    slider = "ranking_weight_prestructure_expression"
    assert app.slider(key=slider).value == 0.35
    app.slider(key=slider).set_value(0.9).run()
    assert not app.exception
    assert any("exploratory_rank" in table.value for table in app.dataframe)
    assert any("Download exploratory ranking" in btn.label for btn in app.get("download_button"))
    app.button(key="ranking_reset_weights").click().run()
    assert not app.exception
    assert app.slider(key=slider).value == 0.35
    with duckdb.connect(str(resource_db), read_only=True) as connection:
        assert connection.execute(
            "SELECT primary_group_id FROM final_evolutionary_candidate_prioritisation "
            "ORDER BY final_evolutionary_rank"
        ).fetchall() == [("A",), ("B",)]


def test_threshold_controls_stay_synchronised_in_both_directions(threshold_db, monkeypatch):
    """A precise input, slider and reset agree on the active expression threshold."""
    app = _open(database=threshold_db, monkeypatch=monkeypatch, title="Threshold explorer")
    prefix = "threshold_expression_species_fraction"
    app.number_input(key=f"{prefix}_number").set_value(0.62).run()
    assert app.slider(key=f"{prefix}_slider").value == 0.62
    app.slider(key=f"{prefix}_slider").set_value(0.88).run()
    assert app.number_input(key=f"{prefix}_number").value == 0.88
    app.button(key="threshold_reset").click().run()
    assert not app.exception
    assert app.number_input(key=f"{prefix}_number").value == 0.8
    assert app.slider(key=f"{prefix}_slider").value == 0.8
