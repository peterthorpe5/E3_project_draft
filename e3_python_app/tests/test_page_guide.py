"""Unit and end-to-end checks for guided navigation and evidence labels."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app import page_guide
from e3app.errors import AppError
from e3app.expression_plots import coverage_figure, tissue_figure
from e3app.navigation import (
    CANDIDATE_STAGE,
    DEEPCLUST_STAGE,
    NAVIGATION_STAGES,
    navigation_page_titles,
)
from e3app.page_guide import SHORTCUTS, TASKS, open_group_expression, open_page, task_label

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "e3app"
SCRIPT = str(PACKAGE / "streamlit_app.py")


def test_tasks_cover_every_route_and_retain_shared_context(monkeypatch):
    """Every page resolves, including shared destinations from either menu."""
    assert set(TASKS) == set(navigation_page_titles())
    assert len({task_label(page) for page in TASKS}) == len(TASKS)
    assert all(title in TASKS for _, title, _ in SHORTCUTS)
    state = {}
    monkeypatch.setattr(page_guide, "st", SimpleNamespace(session_state=state))
    for stage in NAVIGATION_STAGES:
        for page in stage.pages:
            state["e3_navigation_stage"] = stage.label
            open_page(title=page.title)
            assert state["e3_navigation_stage"] == stage.label
            assert state[f"e3_navigation_page_{stage.label}"] == page.title
    with pytest.raises(AppError, match="Unknown application page"):
        open_page(title="Unknown")
    state.clear()
    page_guide._choose_task()
    assert state == {}
    state["e3_task_finder"] = "Expression"
    page_guide._choose_task()
    assert state["e3_navigation_stage"] == CANDIDATE_STAGE
    assert state["e3_task_finder"] is None
    open_group_expression(identity="release", group_id="N0.HOG0001")
    assert state["expression_exact"] == ("release", "HOG / OG", "N0.HOG0001")


def test_each_analysis_input_has_local_help():
    """Catch missing tooltips throughout the app, including the workbench."""
    controls = {
        "selectbox", "radio", "checkbox", "slider", "number_input", "multiselect",
        "text_input", "text_area", "file_uploader", "toggle", "pills", "segmented_control",
        "select_slider", "date_input", "color_picker", "time_input",
    }
    missing = []
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in controls:
                continue
            tips = [kw.value for kw in node.keywords if kw.arg == "help"]
            if not tips or (
                isinstance(tips[0], ast.Constant) and not str(tips[0].value or "").strip()
            ):
                missing.append(f"{path.name} line {node.lineno}")
    assert not missing


def test_species_figure_labels_counts_without_summing_subsets():
    """Plot exact counts with informative legends even for small samples."""
    frame = pd.DataFrame({
        "species": ["Arabidopsis_thaliana", None],
        "recorded_proteins": [1, 2], "measured_proteins": [0, 1],
    })
    figure = coverage_figure(counts=frame)
    assert [bar.name for bar in figure.data] == ["Recorded proteins", "With measurements"]
    assert figure.layout.xaxis.title.text == "Number of distinct proteins"
    assert figure.layout.xaxis.dtick == 1
    assert figure.layout.yaxis.ticktext == ("Arabidopsis thaliana", "Unassigned")
    assert figure.layout.barmode == "group"
    assert list(figure.data[1].x) == [0, 1]
    frame["recorded_proteins"] = 500
    assert coverage_figure(counts=frame).layout.xaxis.dtick is None
    with pytest.raises(AppError, match="both protein counts"):
        coverage_figure(counts=frame.drop(columns="measured_proteins"))


@pytest.mark.parametrize("unit", ["TPM", "FPKM", "", "<unknown>"])
def test_tissue_chart_records_unit_zero_and_both_denominators(unit):
    """Display recorded units safely, retaining measured zeros and counts."""
    profile = pd.DataFrame({
        "tissue": ["leaf", "root"], "proteins": [2, 1],
        "observations": [3, 2], "median_of_recorded_values": [0.0, 4.2],
    })
    figure = tissue_figure(profile=profile, unit=unit)
    expected = {"": "unit unreported", "<unknown>": "&lt;unknown&gt;"}.get(unit, unit)
    assert figure.layout.xaxis.title.text == f"Median expression ({expected})"
    assert list(figure.data[0].x) == [0.0, 4.2]
    assert list(figure.data[0].customdata[0]) == [2, 3]
    assert "Observations" in figure.data[0].hovertemplate
    with pytest.raises(AppError, match="observation counts"):
        tissue_figure(profile=profile.iloc[:0], unit=unit)


def test_overview_to_search_to_expression_and_clear(resource_db, monkeypatch):
    """Open the saved HOG from search, then clear it without leaving stale plots."""
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    app = AppTest.from_file(SCRIPT, default_timeout=40).run()
    assert not app.exception
    finder = app.selectbox(key="e3_task_finder")
    assert len(finder.options) == len(TASKS)
    assert any("RNA-seq" in option for option in finder.options)
    assert all(app.button(key=f"e3_start_{icon}").help for _, _, icon in SHORTCUTS)
    app.button(key="e3_start_search").click().run()
    assert not app.exception
    next(area for area in app.text_area if area.label == "Search term(s)").set_value("N0.HOG0001")
    next(btn for btn in app.button if btn.label.startswith("Search the complete")).click().run()
    assert not app.exception
    app.button(key="dossier_open_expression").click().run()
    assert not app.exception
    assert app.radio(key="e3_navigation_stage").value == CANDIDATE_STAGE
    assert app.radio(key=f"e3_navigation_page_{CANDIDATE_STAGE}").value == "Expression"
    assert next(box for box in app.radio if box.label == "Look up by").value == "HOG / OG"
    entry = next(box for box in app.text_input if box.label.startswith("Exact accession"))
    assert entry.value == "N0.HOG0001"
    charts = [chart.proto.spec for chart in app.get("plotly_chart")]
    assert "Number of distinct proteins" in charts[0]
    assert "Median expression (TPM)" in charts[1]
    assert "streamlit-generated" not in "".join(charts)
    entry.set_value("   ")
    next(btn for btn in app.button if btn.label == "Find RNA-seq evidence").click().run()
    assert not app.exception
    assert any("Enter one complete" in item.value for item in app.warning)
    assert not any("Number of distinct proteins" in c.proto.spec for c in app.get("plotly_chart"))


def test_expression_switch_release_and_unquantified(resource_db, monkeypatch):
    """Drop a stale lookup from another source and explain unquantified contexts."""
    with duckdb.connect(str(resource_db)) as connection:
        connection.execute("UPDATE candidate_expression_context_summary SET expression_value=NULL")
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    app = AppTest.from_file(SCRIPT, default_timeout=40).run()
    app.session_state["expression_exact"] = ("previous", "Atlas gene", "stale")
    app.button(key="e3_start_bar_chart").click().run()
    assert not app.exception
    entry = next(box for box in app.text_input if box.label.startswith("Exact accession"))
    assert entry.value == ""
    entry.set_value("Q9SA03")
    next(btn for btn in app.button if btn.label == "Find RNA-seq evidence").click().run()
    assert not app.exception
    assert any("No quantified tissue values" in item.value for item in app.info)


def test_every_task_opens_the_correct_page_with_help(resource_db, monkeypatch):
    """Exercise all pages through the public finder with a small read-only release."""
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    app = AppTest.from_file(SCRIPT, default_timeout=60).run()
    assert not app.exception
    for title in navigation_page_titles():
        app.selectbox(key="e3_task_finder").set_value(title).run()
        assert not app.exception, (title, app.exception)
        assert app.selectbox(key="e3_task_finder").value is None
        stage = app.radio(key="e3_navigation_stage").value
        assert app.radio(key=f"e3_navigation_page_{stage}").value == title
        assert sum(item.label == "❓ How to use this tab" for item in app.expander) == 1
        assert any(TASKS[title] in item.value for item in app.caption)
    app.radio(key="e3_navigation_stage").set_value(DEEPCLUST_STAGE).run()
    app.selectbox(key="e3_task_finder").set_value("Protein feature browser").run()
    assert app.radio(key="e3_navigation_stage").value == DEEPCLUST_STAGE
    assert not app.exception
