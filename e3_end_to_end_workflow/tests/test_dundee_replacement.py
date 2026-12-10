"""Test catalogue adoption, RNA-seq reuse, Slurm scoping and the Dundee entry point."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

import duckdb
import pytest
import yaml

from e3workflow.config import ExpressionAnalysisConfig, load_config
from e3workflow.errors import StageError
from e3workflow.dundee_replacement import (
    CATALOGUE_DIGEST, main, prepare_replacement, snapshot_expression, stop_previous,
    verify_catalogue,
)
from e3workflow.io_utils import read_tsv, sha256_file, write_tsv
from e3workflow.parent_reuse import check_expression_qc, import_parent_stage
from e3workflow.production import (
    DOMAIN_HIT_FIELDS, _downloaded_domain_records, load_domain_catalogue,
)
from e3workflow.resources import RESOURCE_COLUMNS, resource_record
from e3workflow.tabular import write_records

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = ROOT / "data/e3_domain_catalogue.tsv"
FORMER = ROOT / "data/e3_domain_catalogue_20261202.tsv"
OLD = "grant_aligned_all1972_cult_rnaseq_20261202"
NEW = "grant_aligned_all1972_domains37_rnaseq_20261203"
UUID = "e3decea9-a5bb-4a3e-bdb0-0a01cda6a189"
JOB = "634817"


def test_approved_entries_reach_production_classifier():
    """Exercise all 27 additional accessions through the actual Stage 06 classifier."""
    extra = set("""PF12937 PF13013 PF15966 PF18511 IPR001810 IPR041567 PF13639 PF13920
        PF13923 PF14634 PF12678 IPR018957 IPR051031 PF12861 IPR024991 PF11793 IPR026850
        IPR044066 IPR000569 IPR003613 IPR001373 IPR019559 IPR044286 IPR049548 IPR045005
        IPR033270 IPR033312""".split())
    current = load_domain_catalogue(path=PRODUCTION)
    past = load_domain_catalogue(path=FORMER)
    assert len(current) == 37 and len(past) == 10 and set(current) - set(past) == extra
    assert all(current[k] == v for k, v in past.items())
    assert sha256_file(path=PRODUCTION) == CATALOGUE_DIGEST
    members, payloads = [], {}
    for accession in sorted(extra | {"PF01485", "PF00400"}):
        members.append(dict(cluster_id="C", primary_group_type="HOG", primary_group_id="G",
                            species_column="plant", member_accession=accession,
                            raw_identifier=accession, identifier_mapping_status="MAPPED"))
        payloads[accession] = {"retrieval_status": "ANNOTATED", "results": [{"metadata": {
            "accession": accession, "source_database": "pfam" if accession[0] == "P" else "interpro"
        }}]}
    _, rows = _downloaded_domain_records(members=members, payloads=payloads, catalogue=current)
    supported = {r["member_accession"] for r in rows if r["domain_support_status"] == "SUPPORTED"}
    assert supported == extra


@pytest.fixture
def campaign(tmp_path):
    """Set up a Dundee-like source configuration, Atlas manifest and controller receipt."""
    root = tmp_path / "project"
    runs = root / "analysis/e3_end_to_end_runs"
    settings = runs / "workflow_configs"
    settings.mkdir(parents=True)
    template = next((ROOT / "config").glob("*all1972_lolalign*"))
    data = yaml.safe_load(template.read_bytes())
    original_parent = root / "earlier"
    for name, spec in data["stages"].items():
        if spec.get("evidence_mode") == "parent_reuse":
            (original_parent / name).mkdir(parents=True)
    data["run"].update(name=OLD, output_root=str(runs), parent_run_root=str(original_parent))
    atlas = settings / "atlas.tsv"
    parts = []
    for kind in ("atlas_expression_long", "atlas_sample_metadata_wide"):
        source = settings / (kind + ".parquet")
        with duckdb.connect() as db:
            db.execute("COPY (SELECT 1 AS id) TO ? (FORMAT PARQUET)", [str(source)])
        parts.append(resource_record(resource_id=kind, resource_type=kind, species_column="plant",
                                     dataset="dataset", path=source))
    write_tsv(path=atlas, rows=parts, columns=RESOURCE_COLUMNS)
    data["inputs"].update(e3_domain_catalogue=str(FORMER), expression_manifest=str(atlas))
    data["stages"]["07_expression"]["evidence_mode"] = "derive"
    path = settings / (OLD + ".yaml")
    path.write_text(yaml.safe_dump(data))
    config = load_config(path=path)
    control = config.run_root / "workflow_control"
    logs = config.run_root / "workflow_logs"
    control.mkdir(parents=True)
    logs.mkdir()
    log = logs / f"controller_slurm_{JOB}.log"
    log.write_text(f"SLURM run ID: {UUID}\n")
    keys = ("job_id", "run_name", "configuration", "controller_log")
    write_tsv(path=control / "controller.slurm.tsv", rows=[dict(zip(keys, (JOB, OLD, path, log)))],
              columns=keys)
    return config, settings / (NEW + ".yaml")


@pytest.fixture
def completed(campaign):
    """Produce checksum-bound source expression tables with genuine labelled zero expression."""
    old, _ = campaign
    base = old.run_root / "07_expression"
    inventory = []
    for name in [*old.stage("07_expression").expected_outputs, "qc/extra.tsv"]:
        part = base / name
        part.parent.mkdir(parents=True, exist_ok=True)
        if part.suffix == ".parquet":
            with duckdb.connect() as db:
                db.execute("COPY (SELECT 0.0 AS expression_value, 'leaf' AS organism_part, "
                           "'MAPPED_WITH_TISSUE' AS metadata_status) TO ? (FORMAT PARQUET)",
                           [str(part)])
        elif name == "qc/expression_validation.tsv":
            part.write_text("minimum_median_expression_value\tminimum_positive_context_fraction\n"
                            "0.5\t0.5\n", encoding="utf-8")
        else:
            part.write_text("evidence\ncomplete\n")
        inventory.append({"path": name, "size_bytes": part.stat().st_size,
                          "sha256": sha256_file(path=part)})
    (base / "stage_manifest.json").write_text(json.dumps({
        "stage": "07_expression", "status": "complete", "configuration_digest": old.digest,
        "outputs": inventory,
    }))
    return campaign


def test_snapshot_and_sibling_survive_parent_retirement(completed):
    """Prepare twice, remove the source expression stage and import the original tissue rows."""
    old, path = completed
    assert prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION) == path
    child = load_config(path=path)
    assert child.stage("07_expression").evidence_mode == "parent_reuse"
    assert child.resources.expression_manifest == old.resources.expression_manifest
    assert child.stage("06_domains").evidence_mode == "download"
    assert child.stage("08_shortlist_gate").evidence_mode == "derive"
    assert child.analysis.prioritisation == old.analysis.prioritisation
    assert str(path) == yaml.safe_load(path.read_bytes())["human_plant_extension"][
        "parent_workflow_config"]
    assert child.resources.e3_domain_catalogue.parent == path.with_suffix(".inputs")
    assert sha256_file(path=child.resources.e3_domain_catalogue) == CATALOGUE_DIGEST
    shutil.rmtree(old.run_root / "07_expression")
    import_parent_stage(config=child, stage_name="07_expression", stage_root=child.run_root / "07")
    assert (child.run_root / "07/qc/extra.tsv").is_file()
    with duckdb.connect() as db:
        context = child.run_root / "07/tables/candidate_expression_context_summary.parquet"
        assert db.execute("SELECT organism_part, expression_value FROM read_parquet(?)",
                          [str(context)]).fetchone() == ("leaf", 0)
    assert prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION) == path
    path.unlink()
    assert prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION).is_file()
    path.write_text("altered")
    with pytest.raises(ValueError, match="changed|different"):
        prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION)


@pytest.mark.parametrize("defect", ["missing", "checksum", "identity", "no_tissue"])
def test_unusable_expression_falls_back_to_derivation(completed, tmp_path, defect):
    """Reject absent, changed, unrelated or tissue-free evidence and retain the original parent."""
    old, path = completed
    root = old.run_root / "07_expression"
    marker = root / "stage_manifest.json"
    if defect == "missing":
        marker.unlink()
    elif defect == "identity":
        doc = json.loads(marker.read_bytes())
        doc["configuration_digest"] = "different"
        marker.write_text(json.dumps(doc))
    elif defect == "no_tissue":
        file = root / "tables/candidate_expression_context_summary.parquet"
        with duckdb.connect() as db:
            db.execute("COPY (SELECT 0 AS expression_value, '' AS organism_part, "
                       "'UNMAPPED' AS metadata_status) TO ? (FORMAT PARQUET)", [str(file)])
        doc = json.loads(marker.read_bytes())
        for rec in doc["outputs"]:
            if rec["path"].endswith(file.name):
                rec.update(size_bytes=file.stat().st_size, sha256=sha256_file(path=file))
        marker.write_text(json.dumps(doc))
    else:
        (root / "qc/extra.tsv").write_text("changed\n")
    data = yaml.safe_load(old.source_path.read_bytes())
    staged = tmp_path / "staged"
    staged.mkdir()
    assert not snapshot_expression(old=old, data=data, staged=staged, final=staged)
    assert not (staged / "parent").exists()
    args = ["--action", "prepare", "--config", str(old.source_path), "--output", str(path),
            "--catalogue", str(PRODUCTION)]
    assert main(argv=args) == 0
    new = load_config(path=path)
    assert new.stage("07_expression").evidence_mode == "derive"
    assert new.stage("07_expression").memory_mb == 256000
    assert new.parent_run_root == old.parent_run_root


@pytest.mark.parametrize("values", ["0\t0.5", "0.5\t0.25", "nan\t0.5",
                                    "bad\t0.5", "", "0.5\t0.5\n0.5\t0.5"])
def test_reuse_requires_matching_quantification_and_breadth(values, tmp_path):
    """Reject stale, missing or ambiguous provenance when importing expression counts."""
    path = tmp_path / "qc.tsv"
    path.write_text("minimum_median_expression_value\tminimum_positive_context_fraction\n"
                    + values + "\n")
    with pytest.raises(StageError):
        check_expression_qc(report=path, expected=ExpressionAnalysisConfig(0.5, 0.5))


def test_replacement_will_derive_on_policy_mismatch(completed, tmp_path):
    """A perfectly checksummed parent scored at another cutoff must be re-derived."""
    old, _ = completed
    data = yaml.safe_load(old.source_path.read_bytes())
    data["analysis"]["expression"]["minimum_expression_value"] = 1.0
    assert not snapshot_expression(old=old, data=data, staged=tmp_path, final=tmp_path)
    assert not (tmp_path / "parent").exists()


def test_preparation_rejects_old_catalogue_and_foreign_yaml(campaign):
    """Refuse the ten-entry catalogue and an already occupied configuration."""
    old, path = campaign
    with pytest.raises(ValueError, match="37-entry"):
        prepare_replacement(source=old.source_path, output=path, catalogue=FORMER)
    path.write_text("foreign")
    with pytest.raises(FileExistsError):
        prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION)
    assert path.read_text() == "foreign"


@pytest.mark.parametrize("foreign", ["other_dir", "same_dir", "wrong_controller"])
def test_stop_scopes_controller_and_worker_cancellation(campaign, tmp_path, foreign):
    """Drain the exact controller and UUID, including a late worker, without touching others."""
    old, _ = campaign
    other_dir = tmp_path / "elsewhere" if foreign == "other_dir" else tmp_path
    unrelated = f"91|other|RUNNING|{other_dir}\n"
    name = "other" if foreign == "wrong_controller" else "e3ctl_" + OLD
    first = f"{JOB}|{name}|RUNNING|{tmp_path}\n17|{UUID}|PENDING|{tmp_path}\n"
    queues = iter([first + unrelated, f"18|{UUID}|RUNNING|{tmp_path}\n" + unrelated,
                   unrelated, unrelated])
    cancellations = []

    def fake_slurm(*, args, **options):
        """Return successive queue snapshots and record exact scancel arguments."""
        if args[0] == "squeue":
            return subprocess.CompletedProcess(args, 0, next(queues), "")
        cancellations.append((args[4], args[5:]))
        return subprocess.CompletedProcess(args, 0, "", "")

    module = "e3workflow.dundee_replacement"
    with patch(module + ".subprocess.run", side_effect=fake_slurm), patch(module + ".time.sleep"):
        if foreign == "other_dir":
            stop_previous(config=old, workflow=tmp_path, job_id=JOB)
        else:
            with pytest.raises(ValueError, match="different name|Other jobs"):
                stop_previous(config=old, workflow=tmp_path, job_id=JOB)
    if foreign == "wrong_controller":
        assert cancellations == []
    else:
        assert cancellations == [("e3ctl_" + OLD, [JOB]), (UUID, ["17"]), (UUID, ["18"])]


def test_stop_wrong_receipt_and_unavailable_scheduler(campaign, tmp_path):
    """Preserve jobs on a stale controller ID or unsuccessful queue lookup."""
    old, _ = campaign
    with pytest.raises(ValueError, match="does not match"):
        stop_previous(config=old, workflow=tmp_path, job_id="42")
    with patch("e3workflow.dundee_replacement.subprocess.run",
               side_effect=subprocess.TimeoutExpired("squeue", 30)) as command:
        assert main(argv=["--action", "stop", "--config", str(old.source_path),
                          "--workflow", str(tmp_path), "--controller-id", JOB]) == 1
    assert command.call_count == 1


@pytest.mark.parametrize("stale", [False, True])
def test_verify_checks_recorded_hits_and_reports_ibr(campaign, stale):
    """Check RING, TIR1, shared domains, integrated-only and architecture-only hits."""
    old, path = campaign
    prepare_replacement(source=old.source_path, output=path, catalogue=PRODUCTION)
    child = load_config(path=path)
    records = []
    current = load_domain_catalogue(path=PRODUCTION)
    for ac, integrated in (("PF18511", ""), ("PF12345", "IPR051031"), ("PF01485", "IPR002867"),
                           ("PF00400", "")):
        matched = current.get(ac, current.get(integrated, {}))
        records.append(dict(cluster_id="cluster", primary_group_id="HOG", member_accession=ac,
                            species_column="plant", entry_accession=ac,
                            integrated_interpro_accession=integrated, location_start=5,
                            location_end=31, catalogue_match=bool(matched),
                            e3_family=matched.get("e3_family"),
                            evidence_role=matched.get("evidence_role")))
    if stale:
        records[0]["catalogue_match"] = False
    tables = child.run_root / "06_domains/tables"
    write_records(tsv_path=tables / "hits.tsv", parquet_path=tables / "domain_hits.parquet",
                  records=records, fieldnames=DOMAIN_HIT_FIELDS)
    if stale:
        with pytest.raises(ValueError, match="1 mismatches"):
            verify_catalogue(config=child)
    else:
        assert main(argv=["--action", "verify", "--config", str(path)]) == 0
        report = verify_catalogue(config=child)
        rows = read_tsv(path=report)[1]
        assert len(rows) == 37
        observed = {r["entry_accession"] for r in rows if r["hit_rows"] == "1"}
        assert observed == {"PF18511", "IPR051031"}
        review = read_tsv(path=report.with_name("rbr_architecture_review.tsv"))[1]
        assert [(r["entry"], r["architecture"]) for r in review] == [
            ("PF01485", "INSPECT_RBR_ARCHITECTURE")]


def test_bundle_replaces_controller_once_and_retires_only_its_shards(completed, tmp_path):
    """Exercise the standalone bundle, both real launchers and scoped cleanup with fake Slurm."""
    old, config = completed
    repo = tmp_path / "checkout"
    workflow = repo / "e3_end_to_end_workflow"
    (workflow / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts/rebuild_full_release_dundee.sh", workflow / "scripts")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    launcher = bundle / "DUNDEE_BUILD.sh"
    shutil.copy2(ROOT / "scripts/replace_all1972_dundee.sh", launcher)
    shutil.copy2(ROOT / "src/e3workflow/dundee_replacement.py", bundle)
    deployed = bundle / "e3_domain_catalogue.tsv"
    shutil.copy2(FORMER, deployed)
    commands = tmp_path / "bin"
    commands.mkdir()
    queue = tmp_path / "queue"
    queue.write_text(f"{JOB}|e3ctl_{OLD}|RUNNING|{workflow}\n")
    events = tmp_path / "events"
    events.touch()
    simulated = {
        "conda": 'shift 4\nexec "$@"',
        "e3-workflow": 'if [ "$1" = diagnose-install ]; then exit 0; fi\nexec "$REAL_CLI" "$@"',
        "squeue": 'case "$*" in *--name*) exit 0;; esac\ncat "$QUEUE"',
        "scancel": 'printf "cancel %s\\n" "$*" >> "$EVENTS"\n: > "$QUEUE"',
        "sacct": 'printf "COMPLETED\\n"',
        "sbatch": 'exit 0',
        "snakemake": 'printf "unlock %s\\n" "$*" >> "$EVENTS"',
    }
    if sys.platform == "darwin":
        # The Dundee host provides util-linux, GNU coreutils and a real scheduler.
        simulated.update(flock="exit 0", timeout='shift\nexec "$@"',
                         rm='[ "$1" = -rf ] && [ "$2" = --one-file-system ] || exit 2\n'
                            'exec /bin/rm -rfx "$4"')
    for name, body in simulated.items():
        cmd = commands / name
        cmd.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        cmd.chmod(0o755)
    (workflow / "run_e3_end_to_end.sh").write_text(
        'printf "plan %s\\n" "$*" >> "$EVENTS"\n'
    )
    (repo / "run_e3_pipeline.sh").write_text(
        'case "$*" in *--status*) echo status >> "$EVENTS"; exit 0;; esac\n'
        'printf "submit %s\\n" "$*" >> "$EVENTS"\n'
        'dir="$E3_RUNS/$E3_RUN_NAME/workflow_control"\n'
        'mkdir -p "$dir" && echo accepted > "$dir/controller.slurm.tsv"\n'
    )
    payload = old.run_root / ".work_cache/09_ligandability/partial"
    payload.parent.mkdir(parents=True)
    payload.write_text("partial shards")
    keep = old.run_root / ".work_cache/keep"
    keep.write_text("unrelated")
    locks = workflow / ".snakemake/locks"
    locks.mkdir(parents=True)
    (locks / "0.output.lock").write_text(str(old.run_root / "09_ligandability/result") + "\n")
    env = {**os.environ, "PATH": os.pathsep.join((str(commands), os.path.dirname(sys.executable),
                                                 os.environ["PATH"])),
           "E3_REPO": str(repo), "E3_RUNS": str(old.output_root), "REAL_CLI":
           str(Path(sys.executable).with_name("e3-workflow")), "EVENTS": str(events),
           "QUEUE": str(queue), "SLURM_JOB_ID": "", "E3_MAX_JOBS": "150",
           "E3_EXPRESSION_MEMORY_MB": "256000", "E3_EXPRESSION_THREADS": "8",
           "E3_EXPRESSION_RUNTIME_MINUTES": "1440"}
    if os.environ.get("E3_TEST_COMPAT_SOURCE"):
        env["PYTHONPATH"] = os.environ["E3_TEST_COMPAT_SOURCE"]
    args = ["bash", str(launcher), "replace"]
    rejected = subprocess.run(args=args, env=env, capture_output=True, text=True, timeout=30)
    assert rejected.returncode and "37-entry" in rejected.stderr
    assert not events.read_text() and queue.read_text()
    shutil.copy2(PRODUCTION, deployed)
    subprocess.run(args=args, env=env, check=True, timeout=90)
    subprocess.run(args=args, env=env, check=True, timeout=30)
    lines = events.read_text().splitlines()
    assert [line.split()[0] for line in lines] == ["cancel", "unlock", "plan", "submit",
                                                   "status", "status"]
    assert "e3ctl_" + OLD in lines[0] and lines[0].endswith(JOB)
    assert "--unlock" in lines[1] and str(old.source_path) in lines[1]
    assert "--max-jobs 150" in lines[2] and "run_expression:mem_mb=256000" in lines[3]
    assert str(config) in lines[2] and str(config) in lines[3]
    child = load_config(path=config)
    assert sha256_file(path=child.resources.e3_domain_catalogue) == CATALOGUE_DIGEST
    assert child.stage("07_expression").evidence_mode == "parent_reuse"
    retired = old.run_root / f"workflow_control/retired_shards_{JOB}/09_ligandability"
    assert (retired / "partial").read_text() == "partial shards" and keep.exists()
    assert not payload.exists()
    subprocess.run(args=["bash", str(launcher), "purge-retired-shards"], env=env,
                   check=True, timeout=30)
    assert not retired.exists() and keep.exists()
    assert (old.run_root / "07_expression/stage_manifest.json").exists()


def test_budget_is_frozen_and_catalogue_cannot_be_substituted(campaign):
    """Keep the expression worker and scheduler budgets consistent and reject a changed input."""
    old, path = campaign
    with pytest.raises(ValueError, match="new production run"):
        prepare_replacement(source=old.source_path, output=old.source_path, catalogue=PRODUCTION)
    args = dict(source=old.source_path, output=path, catalogue=PRODUCTION, expression_threads=6,
                expression_memory_mb=192000, expression_runtime_minutes=720)
    prepare_replacement(**args)
    new = load_config(path=path)
    stage = new.stage("07_expression")
    assert (stage.threads, stage.memory_mb, stage.runtime_minutes) == (6, 192000, 720)
    with pytest.raises(ValueError, match="different input"):
        prepare_replacement(**{**args, "expression_threads": 8})
    new.resources.e3_domain_catalogue.write_bytes(FORMER.read_bytes())
    with pytest.raises(ValueError, match="different input"):
        prepare_replacement(**args)
    with pytest.raises(ValueError, match="does not select"):
        verify_catalogue(config=new)


def test_live_job_errors_and_deadline(campaign, tmp_path):
    """Handle a terminal job, bad job identities, scheduler rejection and a draining timeout."""
    old, _ = campaign
    module = "e3workflow.dundee_replacement"
    with pytest.raises(ValueError, match="numeric"):
        stop_previous(config=old, workflow=tmp_path, job_id="bad")
    stop_args = dict(config=old, workflow=tmp_path, job_id=JOB)
    rows = f"42|foreign|COMPLETED|{tmp_path}\n"
    terminal = subprocess.CompletedProcess([], 0, rows, "")
    with patch(module + ".subprocess.run", return_value=terminal), patch(module + ".time.sleep"):
        assert stop_previous(**stop_args) is None
    for worker_id, message in (("bad", "Unrecognised"), ("52", "cancellation failed")):
        active = subprocess.CompletedProcess([], 0, f"{worker_id}|{UUID}|RUNNING|{tmp_path}\n", "")
        failure = subprocess.CompletedProcess([], 1, "", "Job rejected by Slurm")
        with patch(module + ".subprocess.run", side_effect=[active, failure]):
            with pytest.raises(ValueError, match=message):
                stop_previous(**stop_args)
    with patch(module + ".time.monotonic", side_effect=[0.0, 601.0]):
        with pytest.raises(TimeoutError, match="draining"):
            stop_previous(**stop_args)


@pytest.mark.parametrize("operation", ["stop", "prepare"])
def test_cli_requires_action_specific_arguments(campaign, operation):
    """Report missing action arguments before accessing the scheduler or writing a run."""
    old, _ = campaign
    with pytest.raises(SystemExit) as error:
        main(argv=["--action", operation, "--config", str(old.source_path)])
    assert error.value.code == 2
