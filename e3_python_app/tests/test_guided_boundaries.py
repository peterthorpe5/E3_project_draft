"""Check the guidance shown for partial releases, unavailable options and offline models."""

from dataclasses import replace
from unittest.mock import MagicMock, Mock

import duckdb
import pandas as pd
import pytest

from e3app import streamlit_app as ui
from e3app.config import AppConfig
from e3app.errors import AppError
from test_pocket_review import load_pocket_review, make_pocket_review


@pytest.fixture
def surface(monkeypatch):
    """Isolate display calls so tests can inspect the exact fallback offered to a user."""
    screen = MagicMock()
    screen.session_state = {}
    screen.radio.return_value = "hierarchical_orthogroup"
    screen.columns.return_value = [MagicMock(), MagicMock()]
    screen.tabs.return_value = [MagicMock(), MagicMock()]
    screen.slider.return_value = 0.5
    monkeypatch.setattr(ui, "st", screen)
    monkeypatch.setattr(ui, "components", MagicMock())
    return screen


@pytest.fixture
def release(tmp_path):
    """Represent a readable release with no optional evidence tables."""
    with duckdb.connect() as connection:
        yield dict(connection=connection, config=AppConfig(resource_duckdb=tmp_path / "test.db"))


@pytest.mark.parametrize("render,message", [
    (ui._render_orthofinder_explorer, "selected OrthoFinder"),
    (ui._render_deepclust_onekp_explorer, "DeepClust/1KP"),
    (ui._render_terminal_conservation, "sequence"),
    (ui._render_prestructure_ranked_hogs, "pre-structure"),
    (ui._render_seed_group_explorer, "seed search"),
    (ui._render_seed_catalogue, "seed-level"),
    (ui._render_human_hog_explorer, "Missing fields"),
    (ui._render_within_hog_ranking, "hierarchical membership"),
    (ui._render_hog_model_comparison, "hierarchical membership"),
    (ui._render_visual_explorer, "candidate-level"),
    (ui._render_ranking_sensitivity, "weight sensitivity"),
    (ui._render_final_druggability_sensitivity, "evolutionary-group relation"),
])
def test_partial_release_does_not_offer_invented_results(
    surface, release, monkeypatch, render, message,
):
    """Explain why each route is unavailable and never offer an empty evidence export."""
    fallback = Mock()
    monkeypatch.setattr(ui, "_render_section", fallback)
    if render is ui._render_human_hog_explorer:
        release["plant_required"] = True
    render(**release)
    alerts = surface.warning.call_args_list + surface.info.call_args_list
    assert any(message in call.args[0] for call in alerts), alerts
    surface.download_button.assert_not_called()
    assert fallback.called == (render is ui._render_orthofinder_explorer)
    if render is ui._render_final_druggability_sensitivity:
        assert surface.session_state["recommendation_druggability_threshold"] == 0.5


@pytest.mark.parametrize("render", [ui._render_within_hog_ranking, ui._render_hog_model_comparison])
def test_missing_or_inaccessible_member_records(surface, release, monkeypatch, render):
    """Distinguish an empty cohort, an unreadable release and a missing membership table."""
    monkeypatch.setattr(ui, "enriched_hog_capability", Mock(return_value={
        "membership_available": True,
    }))
    table = pd.DataFrame([{"hog_id": "H", "hog_member_count": 0}])
    monkeypatch.setattr(ui, "collect_enriched_hog_results",
                        Mock(side_effect=[AppError("access failed"), table]))
    render(**release)
    surface.warning.assert_called_with("access failed")
    render(**release)
    assert "No root HOG" in surface.info.call_args.args[0]
    surface.selectbox.assert_not_called()


@pytest.mark.parametrize("render,selector,reader", [
    (ui._render_orthofinder_explorer, "select_orthology_relation", "collect_orthology_metrics"),
    (ui._render_deepclust_onekp_explorer, "select_deepclust_relation", "collect_deepclust_metrics"),
    (ui._render_terminal_conservation, "terminal_sequence_capability", "load_taxonomy_authority"),
])
def test_unreadable_tables_explain_the_failed_step(
    surface, release, monkeypatch, render, selector, reader,
):
    """Show the reason supplied by the data layer and stop before drawing charts."""
    monkeypatch.setattr(ui, selector, Mock(return_value=Mock(available=True)))
    monkeypatch.setattr(ui, reader, Mock(side_effect=AppError("invalid source")))
    render(**release)
    surface.warning.assert_called_with("invalid source")
    surface.plotly_chart.assert_not_called()


@pytest.mark.parametrize("render", [
    ui._render_expression_heatmap, ui._render_species_tissue_profiles,
])
def test_expression_links_require_a_group_identifier_and_units(surface, release, render):
    """Discard repeated or absent identifiers and give actionable guidance for missing units."""
    connection = release["connection"]
    connection.execute("CREATE TABLE expr(expression_unit VARCHAR, species_column VARCHAR)")
    frame = pd.DataFrame({"_candidate_key": ["q", "r", "s"], "cluster_id": ["", "A", "A"]})
    args = dict(connection=connection, frame=frame, selected_key="q", rank_column=None,
                expression_relation="expr")
    render(**args)
    assert "no shared exact" in surface.info.call_args.args[0]
    connection.execute("ALTER TABLE expr ADD COLUMN cluster_id VARCHAR")
    if render is ui._render_expression_heatmap:
        surface.multiselect.return_value = []
        render(**args)
        assert "Select at least one" in surface.info.call_args.args[0]
        assert surface.multiselect.call_args.args[1] == ["A"]
        surface.multiselect.return_value = [str(index) for index in range(26)]
    render(**args)
    assert "unit" in surface.info.call_args.args[0]
    if render is ui._render_expression_heatmap:
        assert "first 25" in surface.warning.call_args.args[0]
    else:
        assert surface.session_state["visual_profile_candidate"] == "A"
    surface.plotly_chart.assert_not_called()


def test_expression_plot_requires_mapped_candidates(surface, release, monkeypatch):
    """An empty group list and a missing group column each have their own explanation."""
    connection = release["connection"]
    monkeypatch.setattr(ui, "_render_volcano_view", Mock())
    connection.execute("CREATE TABLE exp_data(expression_unit VARCHAR)")
    for message in ("no stable candidate", "No mapped candidate"):
        surface.info.reset_mock()
        ui._render_expression_section_visualisations(
            connection=connection, expression_relation="exp_data",
        )
        assert any(message in entry.args[0] for entry in surface.info.call_args_list)
        if "stable" in message:
            connection.execute("ALTER TABLE exp_data ADD COLUMN cluster_id VARCHAR")
    assert ui._filter_hog_frame(frame=pd.DataFrame({"value": ["A"]}), query="A").empty


def test_external_pair_retains_success_and_retries_only_missing_models(
    surface, tmp_path, monkeypatch,
):
    """Keep valid downloads available when the second model is temporarily unavailable."""
    bundle = load_pocket_review(make_pocket_review(parent=tmp_path))
    models = [
        ui.AlphaFoldConfidence(accession=value, model_url="local", quality_by_residue=(),
                               coordinate_bytes=value.encode())
        for value in ("P1", "P2")
    ]
    fetch = Mock(side_effect=[models[0], AppError("offline"), models[1]])
    monkeypatch.setattr(ui, "retrieve_alphafold_confidence", fetch)
    monkeypatch.setattr(ui, "selected_pair_fasta_bytes", Mock(side_effect=AppError("no pair")))
    cache = {str(index): object() for index in range(8)}
    surface.session_state["review_alphafold_confidence_cache"] = cache
    args = dict(bundle=bundle, key_prefix="review", review_rank=1, reference_accession="P1",
                comparison_accession="P2")
    assert ui._render_external_pair_actions(**args) == (models[0],)
    assert "P2: offline" in surface.warning.call_args.args[0]
    assert ui._render_external_pair_actions(**args) == tuple(models)
    assert len(cache) == 8 and "0" not in cache
    assert [call.kwargs["accession"] for call in fetch.call_args_list] == ["P1", "P2", "P2"]
    assert any("no pair" in call.args[0] for call in surface.caption.call_args_list)


def test_pair_view_labels_missing_overlays_and_rejects_stale_paths(surface, tmp_path, monkeypatch):
    """Expose unavailable overlays without opening an unrelated group's model."""
    bundle = load_pocket_review(make_pocket_review(parent=tmp_path))
    args = dict(group_page=bundle.index.iloc[0]["group_review_html"], key_prefix="p",
                heading="Pair")
    ui._render_structural_superposition(
        bundle=replace(bundle, structural_viewers=pd.DataFrame()), **args,
    )
    assert "predates" in surface.info.call_args.args[0]
    surface.selectbox.return_value = "old/path"
    with pytest.raises(AppError, match="Unknown structural"):
        ui._render_structural_superposition(bundle=bundle, **args)
    monkeypatch.setattr(ui, "selected_structural_viewers", Mock(return_value=pd.DataFrame()))
    ui._render_structural_superposition(bundle=bundle, **args)
    assert "No pairwise" in surface.info.call_args.args[0]


def test_pair_view_transfers_only_visible_full_coordinates(surface, tmp_path, monkeypatch):
    """Disallow quality transfer for empty or unverified downloads even when cached."""
    bundle = load_pocket_review(make_pocket_review(parent=tmp_path))
    surface.selectbox.return_value = bundle.structural_viewers.iloc[0]["interactive_view_html"]
    model = ui.AlphaFoldConfidence(accession="P1", model_url="local", quality_by_residue=())
    models = [model, replace(model, accession="P2", coordinate_bytes=b"old"),
              replace(model, coordinate_bytes=b"verified")]
    monkeypatch.setattr(ui, "_render_external_pair_actions", Mock(return_value=models))
    monkeypatch.setattr(ui, "render_whatres", Mock())
    monkeypatch.setattr(ui, "show_full_model", Mock(side_effect=[False, True]))
    parse = Mock(return_value=[])
    monkeypatch.setattr(ui, "full_model_atoms", parse)
    overlay = Mock(side_effect=lambda **kwargs: kwargs["document"])
    monkeypatch.setattr(ui, "review_model_quality", overlay)
    ui._render_structural_superposition(
        bundle=bundle, group_page=bundle.index.iloc[0]["group_review_html"],
        key_prefix="test", heading="Pair",
    )
    parse.assert_called_once_with(content=b"verified", filename="model.pdb")
    overlay.assert_called_once()
    assert overlay.call_args.kwargs["accession"] == "P1"
    ui.components.html.assert_called_once()
