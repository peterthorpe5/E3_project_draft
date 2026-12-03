"""Test candidate catalogue specificity and replay of a completed domain stage."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
import yaml

from e3workflow.config import load_config
from e3workflow.domain_catalogue_audit import LOGGER, compare_catalogue, main
from e3workflow.io_utils import read_tsv, sha256_file
from e3workflow.prioritisation import score_candidate
from e3workflow.production import (
    DOMAIN_HIT_FIELDS,
    DOMAIN_SUMMARY_FIELDS,
    _downloaded_domain_records,
    load_domain_catalogue,
)
from e3workflow.tabular import write_records

DATA = Path(__file__).resolve().parents[1] / "data"
ORIGINAL = DATA / "e3_domain_catalogue_20261202.tsv"
PILOT = DATA / "e3_domain_catalogue_pilot_20261203.tsv"


def test_catalogue_retains_reference_and_specific_receptors():
    """Keep every baseline row and exclude weak motifs from automatic support."""
    original = load_domain_catalogue(path=ORIGINAL)
    updated = load_domain_catalogue(path=PILOT)
    assert all(updated[k] == row for k, row in original.items())
    for accession in ("PF18511", "IPR033270", "IPR033312", "IPR045005", "IPR034750"):
        assert updated[accession]["evidence_role"] == "substrate_receptor_support"
    assert {"PF13639", "PF12861", "IPR044066", "PF11793", "IPR051031"} <= updated.keys()
    assert {"PF01485", "PF00400", "PF00651", "PF03226", "IPR013083"}.isdisjoint(updated)


@pytest.fixture
def domain_run(synthetic_config):
    """Write production-shaped Stage 06 files from cached-style protein annotations."""
    a, b, c = "Arabidopsis_thaliana", "Oryza_sativa", "Zea_mays"
    data = yaml.safe_load(synthetic_config.read_text())
    data["analysis"] = {"prioritisation": {"target_species": [a, b, c], "mandatory_species": [a]}}
    synthetic_config.write_text(yaml.safe_dump(data))
    config = load_config(path=synthetic_config)
    entries = [
        ("A", "G", a, "TIR1", "ANNOTATED", [("PF18511.2", "IPR041567")] * 2),
        ("A", "G", a, "FB", "ANNOTATED", [("PF99999", "IPR001810.9")]),
        ("A", "G", b, "OLD", "ANNOTATED", [("PF00646", "IPR001810")]),
        ("A", "G", c, "GAP", "NOT_FOUND", []),
        ("B", "H", a, "CRBN", "ANNOTATED", [("IPR034750", "")]),
        ("B", "H", b, "WD40", "ANNOTATED", [("PF00400", "IPR001680")]),
        ("B", "H", c, "EMPTY", "PROTEIN_WITHOUT_ENTRIES", []),
        ("C", "J", b, "UNSEEN", "CACHE_UNAVAILABLE", []),
        ("D", "G", a, "TIR1", "ANNOTATED", [("PF18511.2", "IPR041567")] * 2),
        ("E", "K", "Homo_sapiens", "OTHER", "ANNOTATED", [("PF18511", "")]),
    ]
    members, payloads = [], {}
    for cluster, group, species, accession, status, pairs in entries:
        members.append(dict(cluster_id=cluster, primary_group_type="HOG", primary_group_id=group,
                            member_accession=accession, species_column=species,
                            raw_identifier=accession, identifier_mapping_status="MAPPED"))
        payloads[accession] = {
            "retrieval_status": status, "release": {"interpro_version": "109.0"},
            "results": [
                {"metadata": {"source_database": "interpro" if pf.startswith("IPR") else "pfam",
                              "accession": pf, "integrated": ipr}} for pf, ipr in pairs
            ],
        }
    hits, rows = _downloaded_domain_records(
        members=members, payloads=payloads, catalogue=load_domain_catalogue(path=ORIGINAL)
    )
    tables = config.run_root / "06_domains/tables"
    for name, fields, records in (
        ("domain_hits", DOMAIN_HIT_FIELDS, hits), ("domain_summary", DOMAIN_SUMMARY_FIELDS, rows)
    ):
        write_records(tsv_path=tables / (name + ".tsv"), parquet_path=tables / (name + ".parquet"),
                      records=records, fieldnames=fields)
    return config, members, payloads, rows


def test_end_to_end_cli_matches_production_scoring(domain_run, tmp_path):
    """Compare native cached evidence, CLI TSVs and the independent production scorer."""
    config, members, payloads, original_rows = domain_run
    output = tmp_path / "O'Brien audit"
    command = [sys.executable, "-m", "e3workflow.domain_catalogue_audit", "--config",
               str(config.source_path), "--catalogue", str(PILOT), "--output-dir", str(output)]
    subprocess.run(args=command, check=True, capture_output=True, text=True)
    groups = {row["cluster_id"]: row for row in read_tsv(path=output / "group_support.tsv")[1]}
    assert set(groups) == {"A", "B", "C", "D"}
    row = groups["A"]
    assert (row["recorded_supported_species"], row["proposed_supported_species"]) == ("1", "2")
    assert (row["assessed_species"], row["present_species"]) == ("2", "3")
    assert (row["recorded_domain_gate_pass"], row["proposed_domain_gate_pass"]) == ("false", "true")
    assert groups["C"]["proposed_fraction"] == groups["C"]["proposed_domain_gate_pass"] == ""
    assert groups["B"]["proposed_fraction"] == str(1 / 3)
    _, new_rows = _downloaded_domain_records(
        members=members, payloads=payloads, catalogue=load_domain_catalogue(path=PILOT)
    )
    args = dict(config=config, candidate={"cluster_id": "A"}, primary=None,
                full_species=set(config.analysis.prioritisation.target_species),
                expression_rows=[], expression_available_species=set())
    before, after = [
        score_candidate(**args, domain_rows=[r for r in rows if r["cluster_id"] == "A"])
        for rows in (original_rows, new_rows)
    ]
    assert float(row["delta_weighted_prestructure_domain"]) == pytest.approx(
        after["prestructure_score"] - before["prestructure_score"]
    )
    changed = read_tsv(path=output / "member_changes.tsv")[1]
    assert {(r["cluster_id"], r["member_accession"], r["matched_accessions"]) for r in changed} == {
        ("A", "TIR1", "PF18511"), ("A", "FB", "IPR001810"), ("D", "TIR1", "PF18511")
    }
    species = read_tsv(path=output / "species_support.tsv")[1]
    assert any(r["assessed_members"] == "0" for r in species)
    assert all(sha256_file(path=Path(r["path"])) == r["sha256"]
               for r in read_tsv(path=output / "inputs.tsv")[1])


@pytest.mark.parametrize("fault", ["lost_hit", "duplicate", "no_summary", "inside", "existing"])
def test_audit_rejects_inconsistent_or_unsafe_inputs(domain_run, tmp_path, fault):
    """Reject mismatched or absent tables and preserve existing outputs."""
    config, _, _, rows = domain_run
    tables = config.run_root / "06_domains/tables"
    output = tmp_path / "audit"
    if fault == "inside":
        output = config.run_root / "audit"
    elif fault == "existing":
        output.mkdir()
    elif fault == "no_summary":
        (tables / "domain_summary.parquet").unlink()
    else:
        invalid = rows + [rows[0]] if fault == "duplicate" else rows[1:]
        write_records(
            tsv_path=tables / "invalid.tsv", parquet_path=tables / "domain_summary.parquet",
            fieldnames=DOMAIN_SUMMARY_FIELDS, records=invalid,
        )
    with pytest.raises((ValueError, OSError)):
        compare_catalogue(config=config, catalogue_path=PILOT, output_dir=output)
    assert not (output / "group_support.tsv").exists()


def test_main_returns_error_for_missing_catalogue(domain_run, tmp_path):
    """Expose a diagnostic and non-zero status for a bad command-line input."""
    config, _, _, _ = domain_run
    with patch.object(LOGGER, "error") as diagnostic:
        result = main(argv=["--config", str(config.source_path), "--catalogue",
                            str(tmp_path / "absent"), "--output-dir", str(tmp_path / "out")])
    assert result == 1
    assert "comparison failed" in diagnostic.call_args.args[0]


def test_main_preserves_empty_annotations_and_unknowns(domain_run, tmp_path):
    """Score a valid stage with an empty hit Parquet and two distinct evidence states."""
    config, _, _, rows = domain_run
    tables = config.run_root / "06_domains/tables"
    for name, fields, records in (
        ("domain_hits", DOMAIN_HIT_FIELDS, []),
        ("domain_summary", DOMAIN_SUMMARY_FIELDS,
         [r for r in rows if r["member_accession"] in {"EMPTY", "UNSEEN"}]),
    ):
        write_records(tsv_path=tables / (name + ".tsv"), parquet_path=tables / (name + ".parquet"),
                      fieldnames=fields, records=records)
    out = tmp_path / "empty_hits"
    assert main(argv=["--config", str(config.source_path), "--catalogue", str(PILOT),
                      "--output-dir", str(out)]) == 0
    groups = {r["cluster_id"]: r for r in read_tsv(path=out / "group_support.tsv")[1]}
    assert groups["B"]["proposed_fraction"] == "0.0"
    assert groups["C"]["proposed_fraction"] == ""
    assert read_tsv(path=out / "member_changes.tsv")[1] == []


@pytest.mark.parametrize("use_pilot", [False, True])
def test_fresh_release_launcher_passes_selected_catalogue(tmp_path, use_pilot):
    """Exercise the real launcher and capture its conda command without submitting jobs."""
    stub = tmp_path / "conda"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$E3_TEST_CAPTURE"\n', encoding="utf-8")
    stub.chmod(0o755)
    root = DATA.parent
    capture = tmp_path / "arguments"
    env = {**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
           "E3_REPO": str(root.parent), "E3_TEST_CAPTURE": str(capture)}
    env.pop("E3_DOMAIN_CATALOGUE", None)
    if use_pilot:
        env["E3_DOMAIN_CATALOGUE"] = str(PILOT)
    subprocess.run(args=["bash", str(root / "scripts/rebuild_full_release_dundee.sh"), "prepare"],
                   check=True, env=env, capture_output=True)
    args = capture.read_text().splitlines()
    expected = PILOT if use_pilot else DATA / "e3_domain_catalogue.tsv"
    assert args[args.index("--catalogue") + 1] == str(expected)
