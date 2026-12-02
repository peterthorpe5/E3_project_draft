"""Test the Dundee expression allocation and recovery of a partially completed workflow."""

import csv
import fcntl
import json
import os
import shutil
import subprocess

import duckdb
import pytest

from e3workflow.config import load_config
from e3workflow.control import initialise_stage_tokens
from e3workflow.errors import StageError
from e3workflow.production import (
    EXPRESSION_ALIAS_FIELDS,
    _configure_expression_duckdb,
    _create_alias_table,
)
from e3workflow.runner import _with_stage_allocation


def test_allocation_applies_only_to_expression_and_its_duckdb(synthetic_config, tmp_path):
    """Execution resources reach DuckDB without changing the YAML or a sibling stage."""
    original = load_config(path=synthetic_config)
    args = dict(config=original, stage_name="07_expression", threads=2, runtime_minutes=1440)
    effective = _with_stage_allocation(**args, memory_mb=256000)
    assert effective.digest == original.digest == load_config(path=synthetic_config).digest
    assert effective.stage("06_domains") is original.stage("06_domains")
    assert original.stage("07_expression").memory_mb == 8000
    assert effective.stage("07_expression").runtime_minutes == 1440
    with duckdb.connect() as connection:
        for memory_mb in (256000, 192):
            budget = _with_stage_allocation(**args, memory_mb=memory_mb)
            limit, _ = _configure_expression_duckdb(
                connection=connection, config=budget, stage_root=tmp_path,
            )
            assert limit == memory_mb * 3 // 4
            assert connection.execute("SELECT current_setting('threads')").fetchone() == (2,)
    assert _with_stage_allocation(
        config=original, stage_name="07_expression", threads=None,
        memory_mb=None, runtime_minutes=None,
    ) is original
    partial = _with_stage_allocation(
        config=original, stage_name="07_expression", threads=None,
        memory_mb=32000, runtime_minutes=None,
    )
    assert partial.stage("07_expression").threads == original.stage("07_expression").threads
    for invalid in (0, True, "16000", -1, 1.5):
        with pytest.raises(StageError, match="positive integer"):
            _with_stage_allocation(**args, memory_mb=invalid)


def test_alias_spool_preserves_public_and_matching_values(tmp_path):
    """Only the mapping tier is numeric and missing accessions retain their join semantics."""
    row = dict(zip(EXPRESSION_ALIAS_FIELDS, (
        "0001", "HOG", "00002", "", "001", "Species A",
        "raw", "0000123", "2", "source",
    ), strict=True))
    rows = [row, {**row, "identifier_value": 'quote "A"\tB'}, {**row, "identifier_value": "NA"}]
    tables = tmp_path / "study's tables"
    with duckdb.connect() as connection:
        _create_alias_table(connection=connection, tables=tables, aliases=iter(rows))
        with (tables / "candidate_identifier_aliases.tsv").open(newline="") as source:
            assert list(csv.DictReader(source, delimiter="\t")) == rows
        assert set(connection.execute(
            "SELECT cluster_id, primary_group_id, member_accession, identifier_value, "
            "mapping_tier FROM candidate_aliases"
        ).fetchall()) == {("0001", "00002", "", item["identifier_value"], 2) for item in rows}
        assert connection.execute(
            "SELECT DISTINCT member_accession FROM read_parquet(?)",
            [str(tables / "candidate_identifier_aliases.parquet")],
        ).fetchall() == [(None,)]
    with duckdb.connect() as connection, pytest.raises(StageError, match="Parquet|publish"):
        _create_alias_table(
            connection=connection, tables=tmp_path / "invalid",
            aliases=[{**row, "mapping_tier": "bad"}],
        )
    assert not (tmp_path / "invalid/candidate_identifier_aliases.parquet").exists()


@pytest.fixture
def dundee_checkout(tmp_path, package_root, synthetic_config, monkeypatch):
    """Isolate the controller directory and substitute only conda activation and Slurm status."""
    checkout = tmp_path / "checkout with spaces"
    workflow = checkout / "e3_end_to_end_workflow"
    workflow.mkdir(parents=True)
    for item in ("workflow", "src", "pyproject.toml", "run_e3_end_to_end.sh"):
        (workflow / item).symlink_to(package_root / item)
    shutil.copytree(package_root / "profiles", workflow / "profiles")
    bins = tmp_path / "testbin"
    bins.mkdir()
    conda = bins / "conda"
    conda.write_text('#!/bin/bash\nset -eu\nshift 4\nexec "$@"\n')
    conda.chmod(0o755)
    squeue = bins / "squeue"
    squeue.write_text('#!/bin/bash\nprintf "%s\\n" "$QUEUE_ROWS"\nexit "$QUEUE_STATUS"\n')
    squeue.chmod(0o755)
    for key in ("E3_MAX_JOBS", "E3_EXPRESSION_THREADS", "E3_EXPRESSION_MEMORY_MB",
                "E3_EXPRESSION_RUNTIME_MINUTES", "SLURM_JOB_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PATH", f"{bins}:{os.environ['PATH']}")
    monkeypatch.setenv("E3_REPO", str(checkout))
    monkeypatch.setenv("E3_NEW_CONFIG", str(synthetic_config))
    monkeypatch.setenv("QUEUE_ROWS", "")
    monkeypatch.setenv("QUEUE_STATUS", "0")
    return checkout


def test_expression_slurm_plan_renders_worker_allocation(
    dundee_checkout, synthetic_config, package_root,
):
    """The actual Dundee plan passes the Slurm profile's worker allocation into the command."""
    pytest.importorskip("snakemake_executor_plugin_slurm")
    if not shutil.which("snakemake"):
        pytest.skip("Snakemake is required for the Slurm dry run")
    result = subprocess.run(
        ["bash", str(package_root / "scripts/rebuild_full_release_dundee.sh"), "plan"],
        cwd=dundee_checkout, capture_output=True, text=True, timeout=90,
    )
    dry_run = result.stdout + result.stderr
    assert result.returncode == 0, dry_run
    assert "Maximum concurrent Slurm jobs: 150" in dry_run
    assert "rule run_expression:" in dry_run and "mem_mb=256000" in dry_run
    assert "--allocated-threads 8 --allocated-memory-mb 256000" in dry_run
    assert "--allocated-runtime-minutes 1440" in dry_run
    assert not (load_config(path=synthetic_config).run_root / "07_expression").exists()


@pytest.mark.skipif(not shutil.which("flock"), reason="Dundee recovery uses Linux flock")
def test_unlock_and_resume_real_dag(dundee_checkout, synthetic_config, tmp_path, package_root):
    """Recover a locked run and check that the finished stages, tokens and YAML retain identity."""
    snakemake = shutil.which("snakemake")
    if not snakemake:
        pytest.skip("Snakemake is required for the scheduler recovery test")
    checkout = dundee_checkout
    workflow = checkout / "e3_end_to_end_workflow"
    env = os.environ.copy()
    config = load_config(path=synthetic_config)
    initialise_stage_tokens(config=config)
    rule_args = [
        "--snakefile", str(workflow / "workflow/Snakefile"), "--configfile", str(synthetic_config),
        "--cores", "2", "--rerun-incomplete",
    ]
    domains = config.run_root / "06_domains/stage_manifest.json"
    expression = config.run_root / "07_expression/stage_manifest.json"
    subprocess.run([snakemake, str(domains), *rule_args], cwd=workflow, env=env, check=True)
    completed = (
        [synthetic_config] + list(config.run_root.glob("*/stage_manifest.json"))
        + list((config.run_root / "workflow_control/stage_tokens").glob("*.token"))
    )
    snapshot = {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in completed}
    assert domains in snapshot and config.run_root / "05_orthology/stage_manifest.json" in snapshot
    locks = workflow / ".snakemake/locks"
    locks.mkdir(parents=True, exist_ok=True)
    lock = locks / "0.output.lock"
    lock.write_text(str(expression) + "\n")
    unlock = ["bash", str(package_root / "scripts/rebuild_full_release_dundee.sh"), "unlock"]
    for response in (
        {"QUEUE_ROWS": f"1234|{workflow}"}, {"QUEUE_STATUS": "1"},
    ):
        result = subprocess.run(unlock, env={**env, **response}, cwd=checkout, capture_output=True)
        assert result.returncode != 0 and lock.exists()
    controller = config.run_root / "workflow_control/controller.lock"
    with controller.open("a") as active_controller:
        fcntl.flock(active_controller, fcntl.LOCK_EX)
        assert subprocess.run(unlock, env=env, cwd=checkout).returncode != 0 and lock.exists()
    lock.write_text(str(tmp_path / "different run/stage_manifest.json"))
    assert subprocess.run(unlock, env=env, cwd=checkout).returncode != 0 and lock.exists()
    lock.write_text(str(expression) + "\n")
    env["QUEUE_ROWS"] = f"5678|{tmp_path}"
    subprocess.run(unlock, env=env, cwd=checkout, check=True)
    assert not lock.exists()
    allocation = [
        "--set-threads", "run_expression=2", "--set-resources",
        "run_expression:mem_mb=3200", "run_expression:runtime=75",
    ]
    resume = [snakemake, str(expression), *rule_args, *allocation]
    subprocess.run(resume, env=env, cwd=workflow, check=True)
    report = json.loads(expression.read_text())
    assert report["resources"] == {"threads": 2, "memory_mb": 3200, "runtime_minutes": 75}
    assert report["configured_resources"]["memory_mb"] == config.stage("07_expression").memory_mb
    assert report["benchmark"]["requested_memory_mb"] == 3200
    assert report["configuration_digest"] == config.digest
    assert all((p.stat().st_mtime_ns, p.read_bytes()) == old for p, old in snapshot.items())
    again = subprocess.run(
        [*resume, "--dry-run"], env=env, cwd=workflow, capture_output=True, text=True, check=True,
    )
    assert "Nothing to be done" in again.stdout + again.stderr
