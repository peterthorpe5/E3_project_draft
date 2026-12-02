"""Unit and application tests for native coordinates and archived model identity."""

from hashlib import sha256
import json
import math

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app.errors import AppError
from e3app.full_models import (
    atom_figure,
    full_model_atoms,
    review_inventory,
    review_model_quality,
    reviewed_document,
    terminal_bounds,
)
from e3app.whatres import recorded_whatres_targets
from test_whatres import PDB, make_mmcif


@pytest.mark.parametrize("filename", ["model.pdb", "model.mmcif"])
def test_full_model_renders_side_chains_and_native_confidence(filename):
    """Both coordinate formats include all atoms and expose local confidence."""
    content = PDB if filename.endswith(".pdb") else make_mmcif()
    atoms = full_model_atoms(content=content, filename=filename)
    assert len(atoms) == 9 and atoms.atom.tolist().count("CB") == 1
    assert atoms.loc[atoms.atom.eq("CA"), "plddt"].tolist() == [80, 60]
    fig = atom_figure(atoms=atoms, confidence=True)
    assert len(fig.data[0].x) == 9
    assert len(set(fig.data[0].marker.color)) == 2
    assert len(set(atom_figure(atoms=atoms, confidence=False).data[0].marker.color)) == 3
    for invalid in (b"", b"invalid"):
        with pytest.raises(AppError):
            full_model_atoms(content=invalid, filename=filename)


def test_suggested_trim_stops_at_missing_scores_and_retains_a_residue():
    """Recommendations hide only qualifying consecutive terminal residues."""
    assert terminal_bounds(scores=[20, 60, 80, 50, 49], threshold=70, minimum=2) == (2, 2)
    assert terminal_bounds(scores=[20, math.nan, 90, 60], threshold=70, minimum=2) == (0, 0)
    assert terminal_bounds(scores=[20, 20, 20], threshold=70, minimum=2) == (2, 0)
    assert terminal_bounds(scores=[], threshold=70, minimum=2) == (0, 0)


def test_review_inventory_and_cached_confidence_require_matching_native_model(monkeypatch):
    """A loaded model enriches just its archived trace and leaves a changed release alone."""
    digest = sha256(PDB).hexdigest()
    atoms = full_model_atoms(content=PDB, filename="input.pdb")
    protein = {
        "accession": "Q5E916",
        "species": "Arabidopsis",
        "model_sha256": digest,
        "atoms": [
            {"resn": "ALA", "x": 2, "y": 2, "z": 3},
            {"resn": "GLY", "x": 4, "y": 3, "z": 3},
        ],
    }
    text = (
        '<script id="reviewData" type="application/json">'
        + json.dumps({"proteins": [protein]})
        + "</script>"
    )
    inventory = review_inventory(document=text, rank=2, group_id="H", inventory=pd.DataFrame())
    assert inventory.candidate_accession.tolist() == ["Q5E916"]
    assert review_inventory(document=text, rank=2, group_id="H", inventory=inventory) is inventory
    assert (
        review_inventory(document="old", rank=2, group_id="H", inventory=inventory) is inventory
    )
    common = dict(document=text, accession="Q5E916", species="Arabidopsis", atoms=atoms)
    assert review_model_quality(**common, digest="mismatch") == text
    equivalent = review_model_quality(**common, digest="public", allow_equivalent_trace=True)
    assert "complete native" in equivalent
    assert (
        review_model_quality(
            **{**common, "atoms": atoms.assign(x=0)}, digest="public", allow_equivalent_trace=True
        )
        == text
    )
    assert '"plddt":80' in review_model_quality(**common, digest=digest)
    assert review_model_quality(**{**common, "atoms": atoms.assign(x=0)}, digest=digest) == text
    import e3app.full_models as models

    monkeypatch.setattr(
        models.st,
        "session_state",
        {"verified_review_models": {("H", "Q5E916", "Arabidopsis", digest): ("test.pdb", PDB)}},
    )
    assert '"plddt":60' in reviewed_document(document=text, group_id="H")
    assert reviewed_document(document=text, group_id="other") == text
    legacy = recorded_whatres_targets(
        inventory=pd.DataFrame(),
        review_rank=1,
        group_id="H",
        pair_members={"mobile": ("local_id", "plant")},
        allow_unverified_upload=True,
    )
    assert legacy[0].review_accession == "local_id" and not legacy[0].model_sha256


def test_full_model_controls_work_without_whatres_and_export_original(tmp_path, monkeypatch):
    """Exercise the native viewer, quality and manual trim through Streamlit."""
    path = tmp_path / "input.pdb"
    path.write_bytes(PDB)
    monkeypatch.setenv("TEST_NATIVE_COORDINATES", str(path))
    monkeypatch.delenv("E3_WHATRES_DIR", raising=False)
    app = AppTest.from_string("""
import os
from pathlib import Path
from e3app.whatres import WhatResTarget
from e3app.whatres_ui import render_whatres
data = Path(os.environ["TEST_NATIVE_COORDINATES"]).read_bytes()
render_whatres(models=[WhatResTarget(label="prediction",content=data,filename="input.pdb",
                                     predicted_confidence=True)], key="native")
""").run()
    assert not app.exception
    assert any(
        getattr(button, "label", "") == "Download full coordinate file"
        for button in app.get("download_button")
    )
    colour = next(box for box in app.checkbox if box.label == "Colour atoms by pLDDT")
    assert colour.value
    radio = next(box for box in app.radio if box.label == "Terminal display")
    assert "Suggested pLDDT trim" in radio.options
    radio.set_value("Manual trim").run()
    next(iter(app.slider)).set_value((2, 2)).run()
    spec = json.loads(app.get("plotly_chart")[0].proto.spec)
    assert spec["data"][0]["customdata"][0][1] == "GLY"
    assert not app.exception


@pytest.mark.parametrize(
    "payload", ["missing", "{", "[]", '{"proteins":null}', '{"proteins":[{},{"atoms":[]}]}']
)
def test_legacy_reviews_tolerate_missing_and_incomplete_payloads(payload, monkeypatch):
    """Empty or corrupt historical pages still open and other cached groups stay isolated."""
    import e3app.full_models as models

    document = (
        '<script type="application/json" id="reviewData">' + payload + "</script>"
        if payload != "missing"
        else payload
    )
    atoms = full_model_atoms(content=PDB, filename="test.pdb")
    assert (
        review_model_quality(
            document=document, accession="P1", species="plant", digest="x", atoms=atoms
        )
        == document
    )
    inventory = pd.DataFrame()
    assert (
        review_inventory(document=document, rank=1, group_id="H", inventory=inventory)
        is inventory
    )
    monkeypatch.setattr(
        models.st,
        "session_state",
        {"verified_review_models": {("H", "P1", "plant", "x"): ("bad.pdb", b"bad", True)}},
    )
    assert reviewed_document(document=document, group_id="H") == document


def test_identity_checks_reject_ambiguous_atoms_and_confidence():
    """Changed or incomplete native coordinates cannot colour a recorded alignment."""
    import e3app.full_models as models

    atoms = full_model_atoms(content=PDB, filename="m.pdb")
    ca = {"resn": "ALA", "x": 2.0, "y": 2.0, "z": 3.0}
    scores = dict(accession="P1", species="plant", digest="x", atoms=atoms)
    for points, source in (
        ([None], atoms),
        ([{"resn": "ALA"}], atoms),
        ([ca, ca], atoms),
        ([ca], atoms.assign(plddt=math.nan)),
        ([ca], pd.concat([atoms, atoms], ignore_index=True)),
    ):
        document = (
            '<script id="reviewData">'
            + json.dumps(
                {
                    "proteins": [
                        {
                            "accession": "P1",
                            "species": "plant",
                            "model_sha256": "x",
                            "atoms": points,
                        }
                    ]
                }
            )
            + "</script>"
        )
        assert review_model_quality(**{**scores, "atoms": source}, document=document) == document
    with pytest.raises(AppError):
        full_model_atoms(content=PDB.replace(b"   1.000", b"     nan"), filename="m.pdb")
    with pytest.raises(AppError):
        full_model_atoms(content=b"MODEL        1\nENDMDL\nEND\n", filename="m.pdb")
    assert "plddt" in models.ATOM_FIELDS


def test_unverified_local_upload_and_guided_trimming_in_application(monkeypatch):
    """Load coordinates for a legacy trace without a digest, confirm pLDDT and trim."""
    import streamlit as st
    from test_whatres_ui import uploaded_file

    monkeypatch.delenv("E3_WHATRES_DIR", raising=False)
    monkeypatch.setattr(
        st, "file_uploader", lambda *args, **kwargs: uploaded_file(content=PDB, name="local.pdb")
    )
    app = AppTest.from_string("""
from e3app.whatres import WhatResTarget
from e3app.whatres_ui import render_whatres
target = WhatResTarget(label="unmapped", group_id="hog", species="plant", review_accession="local")
render_whatres(models=(target,), recorded=True, key="just_a_trace")
""").run()
    assert not app.exception
    assert any("no file checksum" in text.value for text in app.caption)
    next(box for box in app.checkbox if "stores pLDDT" in box.label).check().run()
    next(box for box in app.radio if box.label == "Terminal display").set_value(
        "Suggested pLDDT trim"
    ).run()
    assert any("Median residue pLDDT 70.0" in text.value for text in app.caption)
    assert any("N-terminal" in text.value for text in app.caption)
    assert "verified_review_models" not in app.session_state
    assert not app.exception


def test_verified_group_download_enriches_mobile_pair_in_native_coordinates(
    monkeypatch, tmp_path
):
    """Retrieve the full CIF in Streamlit and project pLDDT onto a transformed pair."""
    from e3app.research import retrieval_ui
    from test_whatres_ui import model_bundle

    cif = make_mmcif()
    digest = sha256(cif).hexdigest()
    monkeypatch.delenv("E3_WHATRES_DIR", raising=False)
    monkeypatch.setenv("NATIVE_TEST_DIGEST", digest)
    monkeypatch.setattr(
        retrieval_ui,
        "build_alphafold_hog_bundle",
        lambda **opts: model_bundle(content=cif, accession="Q5E916", hog_id="H"),
    )
    path = tmp_path / "group.html"
    path.write_text(
        '<script id="reviewData">'
        + json.dumps(
            {
                "proteins": [
                    {
                        "accession": "Q5E916",
                        "species": "Arabidopsis",
                        "model_sha256": digest,
                        "atoms": [
                            {"resn": "ALA", "resi": 1, "chain": "A", "x": 2, "y": 2, "z": 3},
                            {"resn": "GLY", "resi": 2, "chain": "A", "x": 4, "y": 3, "z": 3},
                        ],
                    }
                ]
            }
        )
        + "</script>"
    )
    monkeypatch.setenv("MODEL_TEST_REVIEW", str(path))
    app = AppTest.from_string("""
import os
from pathlib import Path
import streamlit as st
from e3app.full_models import reviewed_document
from e3app.pocket_review import merge_pair_viewer_plddt
from e3app.whatres import WhatResTarget
from e3app.whatres_ui import render_whatres
target = WhatResTarget(label="Q5E916", group_id="H", species="Arabidopsis",
    alphafold_accession="Q5E916", review_accession="Q5E916",
    model_sha256=os.environ["NATIVE_TEST_DIGEST"])
render_whatres(models=(target,), recorded=True, key="pair")
group = reviewed_document(document=Path(os.environ["MODEL_TEST_REVIEW"]).read_text(), group_id="H")
pair = ('<script id="alignmentData">{"metadata":{"mobile":"Q5E916"},'
        '"mobile":[{"chain":"A","resi":2,"x":100}]}</script>')
st.text(merge_pair_viewer_plddt(pair_document=pair, group_document=group))
""").run()
    next(btn for btn in app.button if "Retrieve full model" in btn.label).click().run()
    assert not app.exception
    assert app.session_state["verified_review_models"]
    assert '"x":100,"plddt":60' in app.text[0].value
