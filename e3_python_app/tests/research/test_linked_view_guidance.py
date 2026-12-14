"""Guard the mapping behind the protein, pocket and model shortcuts."""

import pandas as pd
import pytest

from e3app.config import AppConfig
from e3app.errors import AppError
from e3app.research import linked_features as linked
from e3app.research.common import ResearchError
from test_linked_features import ACCESSION, HOG, SEQUENCE, SPECIES, linked_review, write_group


def test_review_links_distinguish_missing_duplicate_and_broken_indexes(linked_review):
    """A missing index is unavailable, while incompatible or ambiguous indexes are errors."""
    root, _ = linked_review
    index = root / "tables/review_report_index.tsv"
    original = index.read_text(encoding="utf-8")
    index.write_text(original + f"{HOG}\tgroups/other.html\n", encoding="utf-8")
    args = dict(review_dir=root, group_id=HOG)
    with pytest.raises(AppError, match="multiple pages"):
        linked.read_group_evidence(**args)
    index.write_text("wrong\nfield\n", encoding="utf-8")
    with pytest.raises(AppError, match="group index"):
        linked.read_group_evidence(**args)
    index.unlink()
    assert linked.read_group_evidence(**args) is None


def test_unavailable_and_malformed_group_pages_have_different_outcomes(linked_review):
    """Protect the selected accession from missing or structurally invalid review data."""
    root, group = linked_review
    args = dict(accession=ACCESSION, species=SPECIES, config=AppConfig(pocket_review_dir=root))
    assert linked.linked_review_evidence(**args, group_id=HOG, sequence="") is None
    assert linked.linked_review_evidence(**args, group_id="absent", sequence=SEQUENCE) is None
    write_group(root=root, group={**group, "proteins": {}})
    with pytest.raises(AppError, match="residue data"):
        linked.read_group_evidence(review_dir=root, group_id=HOG)
    write_group(root=root, group={**group, "proteins": [{}]})
    with pytest.raises(AppError, match="could not be mapped"):
        linked.linked_review_evidence(**args, group_id=HOG, sequence=SEQUENCE)


def test_only_residues_with_matching_identifiers_can_be_highlighted(linked_review):
    """Do not colour a mismatch or an unresolved insertion as a mapped pocket residue."""
    root, group = linked_review
    annotations = group["alignment"]["records"][0]["pocket_annotations"]
    annotations[0]["fasta_residue"] = "A"
    annotations[1]["structure_insertion_code"] = "B"
    write_group(root=root, group=group)
    data = linked.linked_review_evidence(
        config=AppConfig(pocket_review_dir=root), accession=ACCESSION, group_id=HOG,
        species=SPECIES, sequence=SEQUENCE,
    )
    assert data["model"]
    assert data["pockets"] == []


def test_sequence_limit_applies_to_both_released_and_portable_views(linked_review):
    """Long sequences are bounded consistently regardless of their source."""
    root, group = linked_review
    sequence = "A" * (linked.MAX_LINKED_RESIDUES + 1)
    args = dict(accession=ACCESSION, species=SPECIES)
    with pytest.raises(ResearchError, match="residue limit"):
        linked.linked_review_evidence(
            **args, config=AppConfig(pocket_review_dir=root), group_id=HOG, sequence=sequence,
        )
    group["alignment"]["records"][0]["sequence"] = sequence
    with pytest.raises(ResearchError, match="residue limit"):
        linked.review_member_evidence(**args, source="example", group=group, expected_sequence="")


def test_ambiguous_trace_cannot_be_used_for_a_position_lookup():
    """Reject a missing chain and an ambiguous amino acid at a requested position."""
    with pytest.raises(ResearchError, match="unique chain"):
        linked.model_residues(atoms=[], sequence="A")
    atom = {"chain": "A", "resi": 1, "resn": "ASX", "x": 0, "y": 1, "z": 2}
    with pytest.raises(ResearchError, match="ambiguous"):
        linked.model_residues(atoms=[atom], sequence="B")


@pytest.mark.parametrize("number", [None, 6.5, 10000])
def test_missing_coordinate_labels_never_replace_a_valid_sequence_position(number):
    """Suppress non-integral or unavailable PDB labels without losing measured confidence."""
    frame = pd.DataFrame([{
        "chain_id": "A", "residue_index": 1, "residue": "A", "confidence_b_factor": 0,
        "x": 0, "y": 1, "z": 2,
    }])
    if number is not None:
        frame["pdb_residue_number"] = number
    model = linked.monomer_view_payload(residues=frame)["model"][0]
    assert model["position"] == 1 and model["plddt"] == 0
    assert "coordinate_number" not in model
