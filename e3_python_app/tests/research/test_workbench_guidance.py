"""Confirm control guidance, empty states and fallbacks in the research workbench."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pandas as pd
import pytest

from e3app import external_hog
from e3app.config import AppConfig
from e3app.errors import AppError
from e3app.research import expansion_ui as panel
from e3app.research import ui, workspace_storage
from e3app.research.common import ResearchError


@pytest.fixture
def screen(monkeypatch):
    """Replace Streamlit with a shared record of the visible choices and messages."""
    surface = MagicMock()
    surface.session_state = {}
    monkeypatch.setattr(ui, "st", surface)
    monkeypatch.setattr(panel, "st", surface)
    return surface


def test_invalid_input_routes_leave_active_job_unchanged(screen):
    """Reject incompatible sources before replacing the user's selected workbench task."""
    screen.session_state["job"] = "current"
    fasta = ("example", ">a\nACDE\n")
    with pytest.raises(ResearchError, match="does not accept"):
        ui.navigate_research(section="Jobs", prepared_fasta=fasta)
    with pytest.raises(ResearchError, match="one protein input"):
        ui.navigate_research(section="Models", input_route="Upload FASTA", prepared_fasta=fasta)
    assert screen.session_state == {"job": "current"}


def test_workspace_preview_rechecks_and_never_reuses_an_old_selection(
    screen, research_config, monkeypatch,
):
    """Report a partial cleanup, an empty list, an inaccessible job and a failed recheck."""
    preview = Mock(side_effect=[
        OSError("unavailable"), [], [SimpleNamespace(size=9, job_id="example", name="index")],
    ])
    clear = Mock(side_effect=ResearchError("selection changed"))
    monkeypatch.setattr(workspace_storage, "preview_job_cleanup", preview)
    monkeypatch.setattr(workspace_storage, "clear_job_intermediates", clear)
    screen.number_input.return_value = 30
    scope = (research_config.workspace, 30)
    screen.session_state["research_cleanup_result"] = (scope, 1, 10, 2)
    screen.session_state["research_cleanup_preview"] = (scope, ["old"])
    ui.render_workspace_storage(config=research_config)
    assert "2 previewed" in screen.info.call_args.args[0]
    assert "unavailable" in screen.error.call_args.args[0]
    assert "research_cleanup_preview" not in screen.session_state
    ui.render_workspace_storage(config=research_config)
    assert "no eligible" in screen.info.call_args.args[0]
    clear.assert_not_called()
    ui.render_workspace_storage(config=research_config)
    assert "selection changed" in screen.error.call_args.args[0]
    assert clear.call_args.kwargs["preview"][0].job_id == "example"
    assert "research_cleanup_result" not in screen.session_state


def test_tree_actions_explain_missing_inputs_and_tools(screen, research_config, monkeypatch):
    """Show different guidance for missing alignments, failed jobs and unavailable software."""
    monkeypatch.setattr(ui, "completed_manifests", Mock(return_value={}))
    next_action = Mock()
    monkeypatch.setattr(ui, "render_next_action", next_action)
    screen.radio.return_value = "Completed alignment job"
    ui.render_alignments(config=research_config, dedicated=True)
    assert next_action.call_args.kwargs["analysis_task"] == "Alignment and tree"
    ui.render_tree_request(
        config=research_config, alignment_job="a", count=2,
        jobs=[{"status": "FAILED", "error": "workers unavailable"}],
    )
    assert "workers unavailable" in screen.error.call_args.args[0]
    assert "three proteins" in screen.caption.call_args.args[0]
    monkeypatch.setattr(ui, "shutil", Mock(which=Mock(return_value=None)))
    ui.render_tree_request(config=research_config, alignment_job="a", count=3, jobs=[])
    assert "FastTree is unavailable" in screen.warning.call_args.args[0]
    assert "fasttree" in screen.code.call_args.args[0]
    screen.button.assert_not_called()


def test_saved_tree_formats_offer_only_available_downloads(
    screen, research_config, tmp_path, monkeypatch,
):
    """A damaged JSON export cannot open a viewer or stand in for a missing Newick tree."""
    data = tmp_path / "auspice.json"
    data.write_text("{", encoding="utf-8")
    monkeypatch.setattr(ui, "artifact_path", Mock(return_value=data))
    viewer = Mock()
    monkeypatch.setattr(ui, "components", viewer)
    config = replace(research_config, auspice_url="https://example.org/trees")
    args = dict(config=config, job_id="a" * 32, artifacts={"auspice.json"})
    with pytest.raises(ResearchError, match="saved Auspice dataset"):
        ui.render_saved_tree(**args)
    viewer.iframe.assert_not_called()
    data.write_text('{"version":"v2","tree":{"name":"root"}}', encoding="utf-8")
    ui.render_saved_tree(**args)
    assert "a" * 32 in viewer.iframe.call_args.args[0]
    screen.download_button.assert_called_once()
    assert screen.download_button.call_args.kwargs["file_name"].endswith(".json")


def test_hog_alignment_limits_keep_portable_export_available(screen, research_config, monkeypatch):
    """Explain sampling and missing software without hiding the alternative export."""
    fasta = ">a\nACDE\n>b\nACDF\n>c\nACDG\n>d\nACDH\n"
    config = replace(research_config, max_alignment_sequences=3)
    data = {"e3_hog_id": "N0.HOG1"}
    monkeypatch.setattr(panel, "render_hog_alignment_input", Mock(return_value=(data, fasta)))
    monkeypatch.setattr(ui, "render_protein_analysis_links", Mock())
    monkeypatch.setattr(ui, "shutil", Mock(which=Mock(side_effect=[None, "mafft"] * 2)))
    export = Mock()
    monkeypatch.setattr(ui, "render_portable_job", export)
    screen.selectbox.return_value = "a"
    screen.checkbox.side_effect = [False, True, True, False]
    screen.number_input.return_value = 3
    controls = [Mock(), Mock(), Mock()]
    for control in controls:
        control.button.return_value = False
    screen.columns.return_value = controls
    ui.render_new_hog_alignment(config=config, connection=Mock())
    assert controls[0].button.call_args.kwargs["disabled"]
    assert controls[1].button.call_args.kwargs["disabled"]
    assert any("enable sampling" in call.args[0] for call in screen.info.call_args_list)
    assert "FastTree" in screen.info.call_args.args[0]
    screen.session_state[f"msa_alignment_job_{config.workspace}_N0.HOG1"] = "failed"
    monkeypatch.setattr(ui, "get_job", Mock(return_value={"status": "FAILED", "error": "no job"}))
    ui.render_new_hog_alignment(config=config, connection=Mock())
    assert not controls[0].button.call_args.kwargs["disabled"]
    assert export.call_args.kwargs["parameters"]["sample_size"] == 3
    assert export.call_args.kwargs["fasta"] == fasta
    screen.error.assert_called_once_with("no job")


def test_pairwise_comparison_uses_explicit_protein_rows(
    screen, research_config, tmp_path, monkeypatch,
):
    """Submit only the chosen alignment identifiers and retain the source job."""
    alignment = tmp_path / "alignment.fasta"
    alignment.write_text(">a\nAC-D\n>b\nACED\n>c\nAG-D\n", encoding="utf-8")
    manifests = {"chosen": {"operation": "align", "artifacts": {"alignment.fasta": {}}}}
    monkeypatch.setattr(ui, "completed_manifests", Mock(side_effect=[manifests, {}]))
    monkeypatch.setattr(ui, "job_label", Mock(return_value="Example alignment"))
    monkeypatch.setattr(panel, "artifact_path", Mock(return_value=alignment))
    queue = Mock()
    monkeypatch.setattr(ui, "queue_action", queue)
    screen.selectbox.return_value = "chosen"
    screen.multiselect.return_value = ["b", "c"]
    panel.render_comparisons(config=research_config)
    assert screen.multiselect.call_args.kwargs["options"] == ["a", "b", "c"]
    queue.assert_called_once_with(
        config=research_config, operation="compare",
        parameters={"kind": "alignment", "source_job": "chosen", "sequence_ids": ["b", "c"]},
    )


def test_feature_fallbacks_and_ambiguous_searches(screen, research_config, monkeypatch):
    """Offer an upload when coordinates are absent and label broad search results."""
    args = dict(config=research_config, connection=Mock())
    monkeypatch.setattr(panel, "published_hog_ids", Mock(side_effect=AppError("no groups")))
    rows = pd.DataFrame([("P1", f"H{i}", "Rice") for i in range(101)])
    monkeypatch.setattr(panel, "feature_contexts", Mock(side_effect=[
        ResearchError("no features"), rows.head(0), rows,
    ]))
    screen.form_submit_button.return_value = False
    screen.selectbox.return_value = None
    assert panel.select_recorded_feature_context(**args) is None
    assert "Upload annotation" in screen.info.call_args.args[0]
    assert panel.select_recorded_feature_context(**args) is None
    assert "No recorded coordinates" in screen.info.call_args.args[0]
    assert panel.select_recorded_feature_context(**args) is None
    assert len(screen.selectbox.call_args.kwargs["options"]) == 100
    assert "first 100" in screen.caption.call_args.args[0]
    screen.session_state.clear()
    monkeypatch.setattr(panel, "published_hog_ids", Mock(return_value=("H1",)))
    monkeypatch.setattr(panel, "hog_feature_contexts", Mock(side_effect=AppError("unreadable")))
    screen.radio.return_value = "HOG"
    screen.selectbox.return_value = "H1"
    assert panel.select_recorded_feature_context(**args) is None
    screen.info.assert_called_with("unreadable")


def test_no_alignment_members_suggests_a_fasta_upload(screen, research_config, monkeypatch):
    """Distinguish absent HOG membership from a data source error."""
    monkeypatch.setattr(external_hog, "published_hog_ids", Mock(side_effect=[
        AppError("HOG unavailable"), (),
    ]))
    args = dict(config=research_config, connection=Mock(), browse=True, key="msa")
    assert panel.render_hog_alignment_input(**args) is None
    screen.info.assert_called_with("HOG unavailable")
    assert panel.render_hog_alignment_input(**args) is None
    assert "FASTA" in screen.info.call_args.args[0]


def test_model_inventory_errors_do_not_block_retrieval(
    screen, tmp_path, monkeypatch,
):
    """Permit retrieval when an inventory fails and respect the include-traces option."""
    config = AppConfig(pocket_review_dir=tmp_path)
    inventory = tmp_path / "tables/protein_model_inventory.tsv"
    with pytest.raises(AppError, match="bound"):
        panel.published_model_members(inventory=inventory, modified_ns=0, size=32_000_001)
    with pytest.raises(AppError, match="could not be read"):
        panel.published_model_members(inventory=inventory, modified_ns=0, size=0)
    retrieve = Mock()
    monkeypatch.setattr(panel, "render_alphafold_retrieval", retrieve)
    members = pd.DataFrame({"member_parsed_accession": ["P1"], "member_species": ["Rice"]})
    args = dict(members=members, group_id="H1", app_config=config, key="test", scope="release")
    panel.render_hog_alignment_models(**args)
    retrieve.assert_called_once()
    inventory.parent.mkdir()
    inventory.write_text(
        "primary_group_id\tcandidate_accession\tspecies_column\tmodel_status\n"
        "H1\tP1\tRice\tMODEL_AVAILABLE\n", encoding="utf-8",
    )
    screen.checkbox.return_value = False
    panel.render_hog_alignment_models(**args)
    retrieve.assert_called_once()
    screen.checkbox.return_value = True
    panel.render_hog_alignment_models(**args)
    assert retrieve.call_count == 2
    assert retrieve.call_args.kwargs["members"].equals(members)
