"""Protect group selection, display-only controls and exports on older review pages."""

from dataclasses import replace
from hashlib import sha256
from unittest.mock import Mock

import pandas as pd
import pytest

from e3app import pocket_review as review
from e3app.alphafold_confidence import AlphaFoldConfidence
from e3app.config import AppConfig
from e3app.errors import AppError
from test_pocket_review import make_pocket_review


@pytest.mark.parametrize("table,field,value,message", [
    ("supplementary_group_sequences", "review_rank", "1.5", "integers"),
    ("supplementary_group_sequences", "review_rank", "2", "absent review ranks"),
    ("supplementary_group_sequences", "sequence_length", "x", "integer lengths"),
    ("supplementary_group_sequences", "sequence_length", "3", "length does not match"),
    ("supplementary_group_sequences", "sequence_sha256", "bad", "checksum does not match"),
    ("supplementary_group_sequences", None, None, "sequences must be unique"),
    ("structural_alignment_viewers", "review_rank", "0.2", "integers"),
    ("structural_alignment_viewers", "review_rank", "4", "absent review ranks"),
    ("structural_alignment_viewers", "viewer_source_sha256", "old", "checksum does not match"),
    ("structural_alignment_viewers", None, None, "pages must be unique"),
    ("review_report_index", None, None, "group pages must be unique"),
])
def test_invalid_group_coordinates_are_explained(tmp_path, table, field, value, message):
    """Return a specific reason when the review cannot safely identify the selected group."""
    root = make_pocket_review(parent=tmp_path)
    target = root / "tables" / f"{table}.tsv"
    if table == "supplementary_group_sequences":
        frame = pd.read_table(root / "tables/prioritised_group_sequences.tsv", dtype=str).head(1)
        frame = frame.assign(sequence_length="4", structural_assessment_note="unreviewed",
                             sequence_sha256=sha256(b"ACDE").hexdigest())
    else:
        frame = pd.read_table(target, dtype=str)
    if field is None:
        extra = frame.copy()
        if table == "review_report_index":
            extra["review_rank"] = "2"
        frame = pd.concat([frame, extra])
    else:
        frame[field] = value
    frame.to_csv(path_or_buf=target, sep="\t", index=False)
    config = AppConfig(human_plant_review_dir=root)
    bundle = review.prepare_human_plant_review(config=config)
    assert not bundle.available
    assert message in bundle.reason


def test_missing_files_and_unreadable_tables_are_distinguished(tmp_path):
    """An optional overlay can be absent while a damaged sequence table needs repair."""
    config = AppConfig(resource_duckdb=tmp_path / "missing" / "db")
    assert review.discover_pocket_review_dir(config=config) is None
    root = make_pocket_review(parent=tmp_path)
    (root / "tables/structural_alignment_viewers.tsv").unlink()
    legacy = review.load_pocket_review(review_dir=root)
    assert legacy.available
    assert review.selected_structural_viewers(bundle=legacy, review_rank=1).empty
    (root / "tables/prioritised_group_sequences.tsv").write_bytes(b"\xff")
    with pytest.raises(AppError, match="Could not read pocket-review table"):
        review.load_pocket_review(review_dir=root)


def test_missing_or_malformed_sequence_downloads_are_explained(tmp_path, monkeypatch):
    """Downloads must never silently use an alignment or sequence from another group."""
    bundle = review.load_pocket_review(review_dir=make_pocket_review(parent=tmp_path))
    alignment = review.selected_group_alignment_fasta_bytes
    supplement = review.selected_group_supplementary_fasta_bytes
    with pytest.raises(AppError, match="does not contain aligned"):
        alignment(bundle=replace(bundle, sequences=pd.DataFrame()), review_rank=1)
    with pytest.raises(AppError, match="no published alignment"):
        alignment(bundle=bundle, review_rank=99)
    with pytest.raises(AppError, match="no supplementary"):
        supplement(bundle=bundle, review_rank=1)
    bundle = replace(bundle, supplementary_sequences=bundle.sequences.copy())
    monkeypatch.setattr(review, "dataframe_to_fasta_bytes", Mock(side_effect=ValueError("bad ID")))
    for export in (alignment, supplement):
        with pytest.raises(AppError, match="Could not export.*bad ID"):
            export(bundle=bundle, review_rank=1)


def test_legacy_fragment_only_offers_controls_that_fit_its_markup():
    """Repair a fragment without a body tag and avoid duplicate PDF and trim buttons."""
    fragment = (
        '<canvas id="viewer"></canvas><script id="reviewData">{}</script>'
        'Pocket-annotated MAFFT sequence alignment'
    )
    repair = review.repair_pocket_review_viewer_controls
    with pytest.raises(AppError, match="must be text"):
        repair(document=None)
    assert "downloadViewPdf" not in repair(document=fragment)
    fragment += '<div><button id="fit" type="button">Fit structure</button></div>'
    upgraded = repair(document=fragment)
    assert upgraded.count('id="downloadViewPdf"') == 1
    assert upgraded.count('data-e3-terminal-trimming="true"') == 1
    assert upgraded.count('data-e3-pdf-compatibility="true"') == 1
    assert repair(document=upgraded) == upgraded


@pytest.mark.parametrize("payload", ["[]", "{", "{}", '{"metadata":[]}', "null"])
def test_unknown_pair_formats_are_left_unchanged(payload):
    """Avoid overlaying confidence on incompatible or damaged viewer data."""
    pair = f'<script id="alignmentData">{payload}</script>'
    group = '<script id="reviewData">{"proteins":[]}</script>'
    assert review.merge_pair_viewer_plddt(pair_document=pair, group_document=group) == pair
    assert review.merge_downloaded_pair_plddt(pair_document=pair, confidence_records=()) == pair


def test_unmapped_confidence_leaves_the_original_view_unchanged():
    """Reject unrecognised atom records, invalid scores and absent sequence positions."""
    pair = (
        '<script id="alignmentData">{"metadata":{"reference":"A","mobile":"B"},'
        '"reference":[null,{"resi":3}],"mobile":[]}</script>'
    )
    group = (
        '<script id="reviewData">{"proteins":[{"accession":"A","atoms":'
        '[{"resi":3,"plddt":"unmeasured"}]},{"accession":"B"}]}</script>'
    )
    confidence = AlphaFoldConfidence(
        accession="A", model_url="local", quality_by_residue=(("1", 95.0),),
    )
    assert review.merge_pair_viewer_plddt(pair_document=pair, group_document=group) == pair
    assert review.merge_downloaded_pair_plddt(
        pair_document=pair, confidence_records=(confidence,),
    ) == pair


@pytest.mark.parametrize("loader,reason", [
    (review._terminal_trimming_compatibility_script, "terminal trimming"),
    (review._pocket_review_pdf_compatibility_script, "PDF compatibility"),
])
def test_missing_viewer_assets_identify_the_affected_action(monkeypatch, loader, reason):
    """Identify the missing feature if the installation has incomplete browser assets."""
    loader.cache_clear()
    monkeypatch.setattr(review, "files", Mock(side_effect=OSError("unavailable")))
    with pytest.raises(AppError, match=reason):
        loader()
