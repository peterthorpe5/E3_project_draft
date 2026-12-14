"""Exercise the labelled import, alignment and species review controls."""

from dataclasses import replace
from hashlib import sha256
from unittest.mock import MagicMock, Mock

import duckdb
import pandas as pd
import pytest

from e3app.research import expansion_ui as panel
from e3app.research import ui
from e3app.research.common import ResearchError
from test_structure_retrieval import _model_cif

SEQUENCES = ">a\nACDE\n>b\nACDF\n"
MAPPING = "sequence_id\tspecies\ttaxon_id\na\tHuman\t9606\nb\tRice\t4530\n"
TREE = "(9606:1,4530:1);"


def _upload(*, data: bytes, name: str = "example", size: int | None = None) -> Mock:
    """Provide the file attributes Streamlit normally populates after upload."""
    file = Mock(size=len(data) if size is None else size, file_id="first")
    file.name = name
    file.getvalue.return_value = data
    return file


@pytest.fixture
def surface(monkeypatch):
    """Replace the display boundary, retaining real parsers and selection logic."""
    display = MagicMock()
    display.session_state = {}
    monkeypatch.setattr(panel, "st", display)
    return display


def test_bounded_uploads_and_hog_query_files(surface, resource_db, monkeypatch):
    """Prepare an uploaded or published query, checking rejected input and size limits."""
    surface.radio.return_value = "Upload FASTA files"
    surface.file_uploader.return_value = []
    panel.render_query_fasta(connection=None)
    surface.download_button.assert_not_called()
    surface.file_uploader.return_value = [_upload(data=b"\xff")]
    with pytest.raises(ResearchError, match="UTF-8"):
        panel.render_query_fasta(connection=None)
    surface.file_uploader.return_value = [_upload(data=b"", size=panel.UPLOAD_BYTES + 1)]
    with pytest.raises(ResearchError, match="20 MB"):
        panel.render_query_fasta(connection=None)
    surface.file_uploader.return_value = [_upload(data=SEQUENCES.encode())]
    surface.button.return_value = True
    panel.render_query_fasta(connection=None)
    assert surface.session_state.pop("research_prepared_fasta")[1] == SEQUENCES
    surface.radio.return_value = "Published HOG members"
    surface.text_input.return_value = "n0.hog0001"
    surface.form_submit_button.return_value = True
    surface.multiselect.return_value = []
    monkeypatch.setattr(panel, "render_species_counts", Mock())
    with duckdb.connect(str(resource_db), read_only=True) as connection:
        panel.render_query_fasta(connection=connection)
        surface.multiselect.return_value = surface.multiselect.call_args.args[1][:1]
        panel.render_query_fasta(connection=connection)
        filename, query = surface.session_state["research_prepared_fasta"]
        assert filename == "N0.HOG0001_deepclust_queries.fasta"
        assert query.count(">") == 1
        assert surface.download_button.call_args_list[-2].kwargs["file_name"].endswith(".tsv")
        monkeypatch.setattr(panel, "UPLOAD_BYTES", 1)
        with pytest.raises(ResearchError, match="fewer proteins"):
            panel.render_query_fasta(connection=connection)


def test_parquet_selection_download_and_invalidation(surface):
    """Export only one selected family and reject stale output after a selection change."""
    frame = pd.DataFrame({"id": ["a", "b"], "seq": ["ACDE", "ACDF"], "group": ["g", "h"]})
    upload = _upload(name="test.parquet", data=frame.to_parquet(index=False))
    surface.file_uploader.return_value = upload
    surface.selectbox.side_effect = ["id", "seq", "group"] * 2
    surface.text_input.return_value = "g"
    surface.form_submit_button.return_value = True
    surface.checkbox.return_value = False
    panel.render_deepclust_parquet()
    surface.download_button.assert_not_called()
    surface.checkbox.return_value = True
    panel.render_deepclust_parquet()
    assert surface.session_state["research_prepared_fasta"] == (upload.name, ">a\nACDE\n")
    surface.form_submit_button.return_value = False
    surface.text_input.return_value = "h"
    panel.render_deepclust_parquet()
    surface.download_button.assert_called_once()
    upload.size = panel.PARQUET_UPLOAD_BYTES + 1
    with pytest.raises(ResearchError, match="200 MB"):
        panel.render_deepclust_parquet()


@pytest.mark.parametrize("data,reason", [(b"12345678", "exceeds"), (b"\xff", "UTF-8")])
def test_viewer_import_rejects_bad_text(surface, data, reason):
    """Reject a failed upload before constructing the viewer."""
    surface.file_uploader.return_value = _upload(data=data)
    with pytest.raises(ResearchError, match=reason):
        panel.upload_text(label="Example", types=["txt"], key="example", maximum=5)


def test_annotation_import_validates_headers_and_hands_features_to_viewer(
    surface, research_config, monkeypatch,
):
    """Keep the chosen sequence and reject tables without normalised identifiers."""
    display = Mock()
    monkeypatch.setattr(panel, "show_features", display)
    surface.selectbox.return_value = "a"
    table = (
        "sequence_id\tsequence_sha256\tstart\tend\tdescription\n"
        f"a\t{sha256(b'ACDE').hexdigest()}\t1\t3\texample\n"
    )
    surface.file_uploader.side_effect = [
        _upload(data=SEQUENCES.encode()), _upload(data=b"bad\n"),
        _upload(data=SEQUENCES.encode()), _upload(data=table.encode()),
    ]
    with pytest.raises(ResearchError, match="normalised"):
        panel.render_uploaded_features(config=research_config)
    panel.render_uploaded_features(config=research_config)
    assert display.call_args.kwargs["payload"]["sequence"] == "ACDE"
    assert surface.selectbox.call_args.kwargs["help"]


@pytest.mark.parametrize("kind,tree,mapping", [
    ("No tree", "", ""),
    ("Protein tree", "(a:1,b:1);", ""),
    ("Reviewed species tree", TREE, MAPPING),
    ("Reviewed species tree", "", ""),
])
def test_uploaded_alignment_respects_tree_choice(
    surface, research_config, monkeypatch, kind, tree, mapping,
):
    """Render valid tree options and keep the alignment visible while uploads are incomplete."""
    viewer = Mock()
    monkeypatch.setattr(panel, "render_jbrowse", viewer)
    monkeypatch.setattr(panel, "render_species_counts", Mock())
    surface.radio.return_value = kind
    surface.file_uploader.side_effect = [
        _upload(data=SEQUENCES.encode()),
        _upload(data=mapping.encode()) if mapping else None,
        _upload(data=tree.encode()) if tree else None,
    ]
    panel.render_uploaded_alignment(config=research_config)
    assert set(viewer.call_args.kwargs["records"]) == {"a", "b"}
    assert bool(viewer.call_args.kwargs["tree"]) == bool(tree)
    if kind == "Reviewed species tree" and not tree:
        surface.info.assert_called_once()
    if mapping:
        assert surface.download_button.call_args.kwargs["file_name"] == "msa_species_mapping.tsv"


def test_species_backbone_sources_and_limits(surface, research_config, tmp_path, monkeypatch):
    """Check required metadata, its source, exact mapping, tree export and input limits."""
    manifests = {"job": {"artifacts": {}}}
    monkeypatch.setattr(ui, "completed_manifests", Mock(return_value=manifests))
    args = dict(config=replace(research_config, species_tree=""), job_id="job",
                records={"a": "ACDE", "b": "ACDF"}, default_tree="(a,b);")
    surface.radio.return_value = "Inferred protein tree"
    assert panel.species_view(**args) == "(a,b);"
    surface.radio.return_value = "Reviewed species tree"
    surface.file_uploader.return_value = None
    assert panel.species_view(**args) == ""
    surface.file_uploader.return_value = _upload(data=b"", size=2_000_001)
    with pytest.raises(ResearchError, match="tree exceeds"):
        panel.species_view(**args)
    tree = tmp_path / "review.nwk"
    tree.write_text(TREE, encoding="utf-8")
    args["config"] = replace(research_config, species_tree=str(tree))
    for data, size, reason in (
        ("", 20_000_001, "mapping exceeds"),
        ("incorrect\n", 10, "requires"),
        (MAPPING + "a\tRice\t4530\n", 100, "one reviewed"),
    ):
        surface.file_uploader.side_effect = [None, _upload(data=data.encode(), size=size)]
        with pytest.raises(ResearchError, match=reason):
            panel.species_view(**args)
    surface.file_uploader.side_effect = [None, None]
    assert panel.species_view(**args) == ""
    assert surface.warning.called
    surface.file_uploader.side_effect = [
        _upload(data=TREE.encode()), _upload(data=MAPPING.encode()),
    ]
    result = panel.species_view(**args)
    assert "a" in result and "b" in result
    assert surface.download_button.call_count == 2
    table = tmp_path / "member_taxonomy.tsv"
    table.write_text(MAPPING, encoding="utf-8")
    manifests["job"]["artifacts"] = {"member_taxonomy.tsv": {}}
    monkeypatch.setattr(panel, "artifact_path", Mock(return_value=table))
    surface.file_uploader.side_effect = [None, None]
    assert panel.species_view(**args) == result
    tree.write_bytes(b"a" * 2_000_001)
    surface.file_uploader.side_effect = [None]
    with pytest.raises(ResearchError, match="tree exceeds"):
        panel.species_view(**args)


def test_workbench_routes_keep_their_selected_group(surface, monkeypatch, research_config):
    """Preserve exact HOG context and prevent ambiguous hand-offs from navigation controls."""
    panel.open_e3_viewer(page="DeepClust workbench", group_id="N0.HOG1")
    assert surface.session_state["analyse_hog_input"] == "N0.HOG1"
    assert surface.session_state["research_analysis_task"] == "Alignment and tree"
    with pytest.raises(ResearchError, match="Unknown E3 viewer"):
        panel.open_e3_viewer(page="not a page", group_id="")
    monkeypatch.setattr(ui, "st", surface)
    for invalid in (
        {"section": "Start", "input_route": "Upload FASTA"},
        {"section": "Models", "prepared_fasta": ("seq", "AC"), "source_job": "1"},
        {"section": "Models", "prepared_hog": {}},
        {"section": "Models", "subcluster_id": "S1"},
    ):
        with pytest.raises(ResearchError):
            ui.navigate_research(**invalid)
    ui.render_start(config=research_config, connection=None, external_search=True)
    assert "Prepare FASTA" in str(surface.button.call_args)


def test_uploaded_model_checks_sequence_and_preserves_geometry_on_failure(
    surface, monkeypatch, research_config, model_pdb,
):
    """Match a PDB with its original input, falling back to geometry on sequence mismatch."""
    monkeypatch.setattr(ui, "st", surface)
    surface.selectbox.return_value = "a"
    score = Mock(return_value=Mock(residue_report=object()))
    geometry, trace = Mock(), Mock()
    monkeypatch.setattr(ui, "render_whatres", score)
    monkeypatch.setattr(ui, "show_geometry_view", geometry)
    monkeypatch.setattr(ui, "render_model_trace", trace)
    monkeypatch.setattr(panel, "select_linked_annotations", Mock(return_value=[]))
    model = _upload(data=model_pdb.encode(), name="monomer.pdb")
    surface.file_uploader.side_effect = [
        model, _upload(data=b">a\nAC\n"), model, _upload(data=b">a\nAA\n"),
        model, None, _upload(data=b"", size=ui.MAX_COORDINATE_BYTES + 1), None,
    ]
    ui.render_uploaded_model(config=research_config)
    assert trace.call_args.kwargs["payload"]["sequence"] == "AC"
    assert surface.selectbox.call_args.kwargs["help"]
    ui.render_uploaded_model(config=research_config)
    assert "Could not open" in surface.warning.call_args.args[0]
    ui.render_uploaded_model(config=research_config)
    assert geometry.call_count == 2
    ui.render_uploaded_model(config=research_config)
    assert "exceeds" in surface.warning.call_args.args[0]
    assert not score.call_args.kwargs["models"]
    trace.assert_called_once()


def test_review_and_retrieved_model_remain_separate_when_identity_differs(surface, monkeypatch):
    """The model switch cannot copy review pockets onto other coordinates."""
    content = _model_cif(sequence=("ALA", "CYS"))
    original = {"model_sha256": "other", "pockets": [{"number": 4}]}
    args = dict(review=original, content=content, sequence="AC", scope="example")
    surface.radio.return_value = "Retrieved AlphaFold Database model"
    current = panel._linked_trace_with_alphafold(**args)
    assert current["pockets"] == []
    assert current["model"][0]["plddt"] == 82
    assert surface.radio.call_args.kwargs["help"]
    surface.radio.return_value = "Reviewed model and pockets"
    assert panel._linked_trace_with_alphafold(**args) is original
    original["model_sha256"] = sha256(content).hexdigest()
    merge = Mock(side_effect=[ResearchError("coordinate mismatch"), original])
    monkeypatch.setattr(panel, "merge_review_plddt", merge)
    assert panel._linked_trace_with_alphafold(**args) is original
    assert surface.info.call_args.args[0] == "coordinate mismatch"
    assert panel._linked_trace_with_alphafold(**args) is original
    args["sequence"] = "AA"
    assert panel._linked_trace_with_alphafold(**args) is original
    assert "could not be used" in surface.info.call_args.args[0]


def test_linked_view_without_release_sequence(surface, monkeypatch, research_config):
    """Open an independent model when sequence and review information are missing."""
    content = _model_cif(sequence=("ALA", "CYS"))
    args = dict(
        config=research_config, app_config=Mock(), connection=Mock(),
        choice=("Q9SA03", "N0.HOG1", "plant", None), domains=pd.DataFrame(),
    )
    scores, display = Mock(return_value=None), Mock()
    monkeypatch.setattr(panel, "show_features", display)
    monkeypatch.setattr(panel, "render_whatres", scores)
    monkeypatch.setattr(panel, "hog_feature_contexts", Mock(return_value=[]))
    monkeypatch.setattr(panel, "render_sequence_retrieval", Mock(return_value={}))
    monkeypatch.setattr(panel, "select_linked_annotations", Mock(return_value=[]))
    models = Mock(return_value=(content, "https://example.org/model.cif"))
    monkeypatch.setattr(panel, "render_alphafold_retrieval", models)
    panel.render_linked_features(**args)
    payload = display.call_args.kwargs["payload"]
    assert payload["sequence"] == "AC"
    assert payload["pockets"] == []
    source = Mock(return_value={"Q9SA03": Mock(sequence="AC")})
    monkeypatch.setattr(panel, "render_sequence_retrieval", source)
    panel.render_linked_features(**args)
    assert "retrieved sequence" in display.call_args.kwargs["payload"]["coordinate_scope"]
    source.return_value["Q9SA03"].sequence = "AA"
    scores.return_value = Mock(residue_report=object())
    geometry = Mock()
    monkeypatch.setattr(panel, "show_geometry_view", geometry)
    panel.render_linked_features(**args)
    geometry.assert_called_once()
    assert "could not map" in surface.info.call_args.args[0]
    assert display.call_count == 2
