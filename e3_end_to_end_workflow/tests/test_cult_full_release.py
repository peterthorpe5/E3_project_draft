"""Exercise CULT classification through scoring and the full-resource build contract."""

from pathlib import Path

import duckdb
import pytest
import yaml

from e3workflow.config import ExpressionAnalysisConfig, load_config
from e3workflow.errors import ConfigurationError, StageError
from e3workflow.full_release import (
    AUDIT,
    CONTEXT,
    EXPECTED,
    audit_full_release,
    main,
    prepare_full_release,
    relation_inventory,
    write_rank_changes,
)
from e3workflow.io_utils import write_tsv
from e3workflow.prioritisation import score_candidate
from e3workflow.production import _downloaded_domain_records, load_domain_catalogue
from e3workflow.resources import RESOURCE_COLUMNS, resource_record

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "data/e3_domain_catalogue.tsv"
SOURCE = (
    ROOT
    / "config/grant_aligned_corrected_expression_all1972_lolalign_v0_17_0_20261027.cluster.yaml"
)


@pytest.mark.parametrize(
    ("direct", "integrated", "credit"),
    [
        ("IPR034750", "", True),
        ("PF99999", "IPR034750", True),
        ("PF03226", "IPR004910", False),
        ("PF02190", "", False),
        ("IPR004910", "", False),
        ("PF00646", "", True),
    ],
)
def test_cult_hit_is_carried_from_cache_into_domain_score(direct, integrated, credit):
    """Prove the scored unit is an assessed species from an actual catalogue-supported hit."""
    catalogue = load_domain_catalogue(path=CATALOGUE)
    species = "Arabidopsis_thaliana"
    member = dict(
        cluster_id="cluster",
        primary_group_type="HOG",
        primary_group_id="N0.HOG0003902",
        member_accession="Q5E916",
        species_column=species,
        raw_identifier="Q5E916",
        identifier_mapping_status="MAPPED",
    )
    annotation = dict(
        source_database="interpro" if direct.startswith("IPR") else "pfam",
        accession=direct,
        integrated=integrated,
    )
    payload = {"Q5E916": {"retrieval_status": "ANNOTATED", "results": [{"metadata": annotation}]}}
    hits, rows = _downloaded_domain_records(
        members=[member], payloads=payload, catalogue=catalogue
    )
    assert hits[0]["catalogue_match"] is credit
    if credit:
        assert hits[0]["evidence_role"] == "substrate_receptor_support"
    config = load_config(path=SOURCE)
    args = dict(
        config=config,
        candidate={"cluster_id": "cluster"},
        primary=None,
        full_species={species},
        expression_rows=[],
        expression_available_species=set(),
    )
    result = score_candidate(**args, domain_rows=rows)
    assert result["domain_assessed_species_count"] == 1
    assert result["domain_supported_species_count"] == int(credit)
    assert result["domain_score"] == float(credit)
    negative = score_candidate(
        **args,
        domain_rows=[{**rows[0], "domain_support_status": "ANNOTATED_NO_CATALOGUED_E3_DOMAIN"}],
    )
    assert result["prestructure_score"] - negative["prestructure_score"] == pytest.approx(
        config.analysis.prioritisation.domain_weight * credit
    )
    _, unavailable = _downloaded_domain_records(
        members=[member], payloads={}, catalogue=catalogue
    )
    assert score_candidate(**args, domain_rows=unavailable)["domain_assessed_species_count"] == 0


@pytest.fixture
def release_inputs(tmp_path):
    """Build an existing production configuration and valid Atlas input manifest."""
    data = yaml.safe_load(SOURCE.read_text())
    data["run"]["output_root"] = str(tmp_path / "runs")
    source = tmp_path / "base.yaml"
    source.write_text(yaml.safe_dump(data))
    manifest = tmp_path / "atlas.tsv"
    records = []
    for kind in ("atlas_expression_long", "atlas_sample_metadata_wide"):
        part = tmp_path / (kind + ".parquet")
        with duckdb.connect() as conn:
            conn.execute("COPY (SELECT 1 AS value) TO ? (FORMAT PARQUET)", [str(part)])
        records.append(
            resource_record(
                resource_id=kind,
                resource_type=kind,
                species_column="plant",
                dataset=kind,
                path=part,
            )
        )
    write_tsv(path=manifest, rows=records, columns=RESOURCE_COLUMNS)
    return source, manifest, tmp_path / "new.yaml"


def test_prepare_uses_fresh_stages_and_preserves_weights(release_inputs):
    """The full build reclassifies source annotations while preserving the experimental design."""
    source, manifest, output = release_inputs
    original = source.read_bytes()
    args = dict(
        source=source,
        output=output,
        run_name="corrected",
        catalogue=CATALOGUE,
        expression_manifest=manifest,
        with_human_review=True,
    )
    assert prepare_full_release(**args) == output
    new, old = load_config(path=output), load_config(path=source)
    assert old.analysis.prioritisation == new.analysis.prioritisation
    assert new.stage("06_domains").evidence_mode == "download"
    assert new.stage("07_expression").evidence_mode == "derive"
    expression = new.stage("07_expression")
    budget = (expression.threads, expression.memory_mb, expression.runtime_minutes)
    assert budget == (8, 256000, 1440)
    assert AUDIT in new.stage("10_integrated_resource").expected_outputs
    extension = yaml.safe_load(output.read_text())["human_plant_extension"]
    assert extension["parent_workflow_config"] == str(output) and extension["enabled"]
    assert new.run_root in Path(extension["output_root"]).parents
    assert source.read_bytes() == original
    with pytest.raises(FileExistsError):
        prepare_full_release(**args)
    with pytest.raises(ValueError, match="unused"):
        prepare_full_release(**{**args, "run_name": old.run_name})
    with pytest.raises(ValueError, match="beside"):
        prepare_full_release(**{**args, "output": source})
    with pytest.raises(ValueError, match="positive integer"):
        prepare_full_release(**args, expression_memory_mb=0)
    assert (
        main(
            argv=[
                "prepare",
                "--source",
                str(source),
                "--output",
                str(output.with_suffix(".yml")),
                "--run-name",
                "second",
                "--expression-memory-mb",
                "128000",
                "--catalogue",
                str(CATALOGUE),
                "--expression-manifest",
                str(manifest),
            ]
        )
        == 0
    )
    custom = load_config(path=output.with_suffix(".yml"))
    assert custom.stage("07_expression").memory_mb == 128000
    manifest.write_text(manifest.read_text().replace("atlas_sample_metadata_wide", "excluded"))
    assert (
        main(
            argv=[
                "prepare",
                "--source",
                str(source),
                "--output",
                str(output),
                "--run-name",
                "third",
                "--catalogue",
                str(CATALOGUE),
                "--expression-manifest",
                str(manifest),
            ]
        )
        == 2
    )


@pytest.fixture
def full_database(tmp_path):
    """Create populated relations for both the audit and command-line acceptance tests."""
    path = tmp_path / "full.duckdb"
    specifications = {
        CONTEXT: "0.0 AS expression_value, false AS expression_positive, 'leaf' AS organism_part, "
        "'MAPPED_WITH_TISSUE' AS metadata_status",
        "domain_summary": "'c1' AS cluster_id, 'N0.HOG0003902' AS primary_group_id, "
        "'Q5E916' AS member_accession, 'Arabidopsis' AS species_column, "
        "'SUPPORTED' AS domain_support_status",
        "domain_hits": "'c1' AS cluster_id, 'N0.HOG0003902' AS primary_group_id, "
        "'Q5E916' AS member_accession, 'Arabidopsis' AS species_column, "
        "'IPR034750' AS entry_accession, '' AS integrated_interpro_accession, "
        "true AS catalogue_match, 'substrate_receptor_support' AS evidence_role",
        "resource_relation_catalog": "'domain_hits' AS relation_name",
        "final_evolutionary_candidate_prioritisation": "'H1' AS evolutionary_group_key, "
        "'N0.HOG0003902' AS primary_group_id, 416 AS final_evolutionary_rank, "
        "1 AS domain_supported_species_count",
        "evolutionary_candidate_group_ranking": "'H1' AS evolutionary_group_key",
    }
    with duckdb.connect(str(path)) as conn:
        for name in EXPECTED:
            conn.execute(f"CREATE TABLE {name} AS SELECT " + specifications.get(name, "1 AS x"))
    return path


@pytest.mark.parametrize(("original", "override", "expected"),
                         [(0, None, 0.5), (0, 1, 1), (2, None, 2), (2, 0, None)])
def test_prepare_expression_cutoff_from_legacy_source(release_inputs, original, override, expected):
    """Freeze a positive cutoff in a new derived stage and retain the old release."""
    source, manifest, output = release_inputs
    data = yaml.safe_load(source.read_bytes())
    data["analysis"]["expression"]["minimum_expression_value"] = original
    source.write_text(yaml.safe_dump(data))
    baseline = source.read_bytes()
    args = ["prepare", "--source", str(source), "--output", str(output),
            "--run-name", "positive", "--catalogue", str(CATALOGUE),
            "--expression-manifest", str(manifest)]
    if override is not None:
        args.extend(["--minimum-expression-value", str(override)])
    if expected is None:
        assert main(argv=args) == 2 and not output.exists()
    else:
        assert main(argv=args) == 0
        child = load_config(path=output)
        assert child.analysis.expression == ExpressionAnalysisConfig(expected, 0.5)
        assert child.stage("07_expression").evidence_mode == "derive"
        assert child.stage("08_shortlist_gate").evidence_mode == "derive"
    assert source.read_bytes() == baseline


@pytest.mark.parametrize(
    ("cutoff", "breadth"),
    [(0, 0.5), (-1, 0.5), (float("nan"), 0.5), (0.5, 0), (1, 1.01), (True, 0.5)],
)
def test_scoring_rejects_invalid_thresholds(cutoff, breadth):
    """Reject settings that would mark zero or missing breadth as qualifying evidence."""
    with pytest.raises(ConfigurationError):
        ExpressionAnalysisConfig(cutoff, breadth).validate_for_scoring()
    ExpressionAnalysisConfig(0.5, 1).validate_for_scoring()


def test_release_audit_checks_measured_zero_and_cutoff_boundary(full_database, tmp_path):
    """Validate stored flags against the requested cutoff, including a measured zero."""
    args = ["audit", "--database", str(full_database), "--report", str(tmp_path / "audit.tsv"),
            "--expression-config", str(SOURCE)]
    with duckdb.connect(str(full_database)) as conn:
        conn.execute(f"INSERT INTO {CONTEXT} VALUES (0.5, true, 'leaf', 'MAPPED_WITH_TISSUE')")
    assert main(argv=args) == 0
    with duckdb.connect(str(full_database)) as conn:
        conn.execute(f"UPDATE {CONTEXT} SET expression_positive=true WHERE expression_value=0")
    assert main(argv=args) == 2
    assert "mismatch" in (tmp_path / "audit.tsv").read_text()
    with duckdb.connect(str(full_database)) as conn:
        conn.execute(f"ALTER TABLE {CONTEXT} DROP COLUMN expression_positive")
    assert main(argv=args) == 2


def test_audit_exercises_data_values_and_prevents_incomplete_handoff(full_database, tmp_path):
    """A successful census and CLI comparison detect lost groups, columns and evidence."""
    old = tmp_path / "old.duckdb"
    old.write_bytes(full_database.read_bytes())
    report = tmp_path / "audit.tsv"
    args = [
        "audit",
        "--database",
        str(full_database),
        "--baseline-database",
        str(old),
        "--report",
        str(report),
    ]
    assert main(argv=args) == 0
    assert "measured_tissue_rows\t1" in report.read_text()
    assert "Q5E916_CULT_credit_in_member_and_HOG\t1" in report.read_text()
    assert (
        main(argv=["audit", "--database", str(full_database), "--report", str(full_database)])
        == 2
    )
    with duckdb.connect(str(full_database)) as conn:
        assert relation_inventory(connection=conn)[CONTEXT] == 1
        conn.execute("UPDATE domain_hits SET catalogue_match=false")
        conn.execute(f"UPDATE {CONTEXT} SET organism_part=''")
        conn.execute(
            "UPDATE final_evolutionary_candidate_prioritisation SET evolutionary_group_key='H2'"
        )
        conn.execute("ALTER TABLE structural_alignments RENAME COLUMN x TO y")
        conn.execute("DELETE FROM ranked_member_pockets")
        conn.execute("DROP TABLE structural_pocket_sensitivity_member_summary")
        with pytest.raises(StageError, match="CULT"):
            audit_full_release(connection=conn, report=report, baseline=old)
    assert "1 missing, 1 unlinked" in report.read_text()
    assert "structural_alignments columns" in report.read_text()
    assert main(argv=args) == 2


def test_rank_comparison_tracks_changes_by_group_identity(full_database, tmp_path):
    """The corrected rank and the direction of change always refer to the same group."""
    original = tmp_path / "original.duckdb"
    original.write_bytes(full_database.read_bytes())
    output = tmp_path / "changes.tsv"
    with duckdb.connect(str(full_database)) as conn:
        conn.execute(
            "UPDATE final_evolutionary_candidate_prioritisation SET final_evolutionary_rank=410"
        )
        write_rank_changes(connection=conn, baseline=original, output=output)
        row = conn.execute(
            "SELECT final_rank_gain, final_evolutionary_rank_previous, "
            "final_evolutionary_rank_corrected FROM read_csv(?, delim='\t')",
            [str(output)],
        ).fetchone()
        assert row == (6, 416, 410)
    assert (
        main(
            argv=[
                "audit",
                "--database",
                str(full_database),
                "--baseline-database",
                str(original),
                "--report",
                str(tmp_path / "audit.tsv"),
                "--rank-changes",
                str(output),
            ]
        )
        == 0
    )


def test_dundee_wrapper_keeps_sources_separate_and_requests_both_reviews(tmp_path):
    """Exercise the shell entry point with recorded commands in place of Slurm/conda."""
    import os
    import subprocess

    directory = tmp_path / "path with spaces"
    directory.mkdir()
    repo = tmp_path / "repo"
    (repo / "e3_end_to_end_workflow").mkdir(parents=True)
    log = tmp_path / "argv.log"
    current = tmp_path / "current"
    baseline = tmp_path / "baseline.duckdb"
    fake = directory / "conda"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$@" >> "$ARG_RECORD"\n'
        'if [[ " $* " == *" e3-workflow run-root "* ]]; then printf "%s\\n" "$NEW_DIR"; fi\n'
    )
    fake.chmod(0o755)
    (repo / "run_e3_pipeline.sh").write_text('printf "%s\\n" "$@" >> "$ARG_RECORD"\n')
    env = {
        **os.environ,
        "E3_PROJECT": str(tmp_path),
        "E3_REPO": str(repo),
        "E3_BASELINE_DB": str(baseline),
        "E3_RUN_NAME": "new_run",
        "ARG_RECORD": str(log),
        "NEW_DIR": str(current),
        "PATH": str(directory) + ":" + os.environ["PATH"],
    }
    command = ["bash", str(ROOT / "scripts/rebuild_full_release_dundee.sh")]
    for setting in ("E3_MAX_JOBS", "E3_EXPRESSION_THREADS", "E3_EXPRESSION_MEMORY_MB",
                    "E3_EXPRESSION_RUNTIME_MINUTES", "E3_MINIMUM_EXPRESSION_VALUE",
                    "E3_ATLAS_MANIFEST", "E3_BASE_CONFIG"):
        env.pop(setting, None)
    for action in ("prepare", "plan", "submit", "resume", "status", "help"):
        subprocess.run([*command, action], env=env, check=True, capture_output=True)
    arguments = log.read_text().splitlines()
    assert arguments.count("150") == 3
    assert arguments.count("run_expression=8") == 3
    assert arguments.count("run_expression:mem_mb=256000") == 3
    assert arguments.count("run_expression:runtime=1440") == 3
    assert "--expression-manifest" in arguments
    source = str(directory / "December config.yaml")
    inherited = {**env, "E3_BASE_CONFIG": source, "E3_MINIMUM_EXPRESSION_VALUE": "0.5"}
    log.write_text("")
    subprocess.run([*command, "prepare"], env=inherited, check=True, capture_output=True)
    prepare = log.read_text().splitlines()
    assert prepare[prepare.index("--source") + 1] == source
    assert prepare[prepare.index("--minimum-expression-value") + 1] == "0.5"
    assert "--expression-manifest" not in prepare
    log.write_text("")
    overrides = dict(
        env, E3_MAX_JOBS="200", E3_EXPRESSION_MEMORY_MB="128000",
        E3_EXPRESSION_THREADS="6", E3_EXPRESSION_RUNTIME_MINUTES="720",
    )
    for action in ("plan", "resume"):
        subprocess.run([*command, action], env=overrides, check=True, capture_output=True)
    forwarded = log.read_text().splitlines()
    assert forwarded.count("--cores") == 1
    for option in ("200", "run_expression:mem_mb=128000", "run_expression=6",
                   "run_expression:runtime=720"):
        assert forwarded.count(option) == 2
    refused = subprocess.run(
        [*command, "resume"], env={**env, "E3_MAX_JOBS": "0"}, capture_output=True,
    )
    assert refused.returncode == 2 and log.read_text().splitlines() == forwarded
    for option in ("--with-human-review", "--dry-run", "--resume", "--status", "sacct"):
        assert option in arguments
    assert (
        str(tmp_path / "analysis/e3_end_to_end_runs/workflow_configs/new_run.yaml") in arguments
    )
    assert subprocess.run([*command, "verify"], env=env, capture_output=True).returncode == 1
    assert subprocess.run([*command, "invalid"], env=env, capture_output=True).returncode == 2
    for item in (
        "11_app_ready/stage_manifest.json",
        "human_plant_structural_extension/plant_pocket_review/provenance/run_manifest.json",
        "human_plant_structural_extension/pocket_review/provenance/run_manifest.json",
    ):
        path = current / item
        path.parent.mkdir(parents=True)
        path.write_text("{}")
    result = subprocess.run(
        [*command, "verify"], env=env, check=True, capture_output=True, text=True
    )
    assert "full_release_rank_changes.tsv" in result.stdout
    assert str(baseline) in log.read_text().splitlines()
    assert "--expression-config" in log.read_text().splitlines()
