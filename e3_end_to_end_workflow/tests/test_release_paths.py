"""Test evidence routing, failed downloads, portable outputs and run diagnostics."""

from dataclasses import replace
import json
import logging
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest

from e3workflow import benchmarking as bench
from e3workflow import cli, config, domain_annotations as domains, excel_reporting, runner, sweeps
from e3workflow.errors import ConfigurationError, StageError, WorkflowError
from test_domain_annotations import FakeResponse, settings


@pytest.mark.parametrize(
    "name,handler",
    [
        ("02_discovery", "run_reused_discovery_stage"),
        ("03_candidate_evidence", "run_candidate_evidence_stage"),
        ("04_orthofinder", "run_reused_orthofinder_stage"),
        ("06_domains", "run_domain_stage"),
        ("07_expression", "run_expression_stage"),
        ("08_shortlist_gate", "run_prestructure_stage"),
        ("09_ligandability", "run_ligandability_stage"),
        ("09b_structural_alignment", "aggregate_structural_alignment_shards"),
        ("10_integrated_resource", "run_integrated_stage"),
        ("11_app_ready", "run_app_ready_stage"),
    ],
)
def test_production_dispatch(synthetic_config, tmp_path, name, handler):
    """Keep native stages distinct from the parent reuse path."""
    c = replace(config.load_config(synthetic_config), mode="production")
    with patch.object(runner, handler) as execute:
        runner.run_internal_stage(config=c, stage_name=name, stage_root=tmp_path)
        execute.assert_called_once_with(config=c, stage_root=tmp_path)
    reused = replace(c, stages=tuple(replace(s, evidence_mode="parent_reuse") for s in c.stages))
    with patch.object(runner, "import_parent_stage") as copy:
        runner.run_internal_stage(config=reused, stage_name=name, stage_root=tmp_path)
        copy.assert_called_once_with(config=reused, stage_name=name, stage_root=tmp_path)


@pytest.mark.parametrize(
    "command,function,extra",
    [
        (
            "run-ligandability-shard",
            "run_ligandability_shard",
            ["--config", "c", "--task-index", "3"],
        ),
        (
            "run-structural-alignment-shard",
            "run_structural_alignment_shard",
            ["--config", "c", "--task-index", "3"],
        ),
        (
            "prepare-human-plant-extension",
            "prepare_human_plant_extension",
            ["--parent-config", "c"],
        ),
        (
            "run-human-ligandability-extension-task",
            "run_human_ligandability_task",
            [
                "--parent-config",
                "c",
                "--task-manifest",
                "t",
                "--task-index",
                "3",
                "--component-config",
                "s",
                "--conda-environment",
                "env",
            ],
        ),
        (
            "aggregate-human-ligandability-extension",
            "aggregate_human_ligandability",
            [
                "--parent-config",
                "c",
                "--task-manifest",
                "t",
                "--group-manifest",
                "g",
                "--group-member-manifest",
                "m",
            ],
        ),
        (
            "aggregate-human-plant-structural-extension",
            "aggregate_human_plant_structural",
            ["--group-manifest", "g"],
        ),
        (
            "build-human-plant-review",
            "build_human_plant_review",
            ["--parent-config", "c", "--conda-environment", "env"],
        ),
        (
            "build-plant-baseline-review",
            "build_plant_baseline_review",
            ["--parent-config", "c", "--conda-environment", "env"],
        ),
        ("diagnose-slurm-executor", "diagnose_slurm_executor", []),
        ("diagnose-slurm-executor", "require_compatible_slurm_executor", ["--require-compatible"]),
    ],
)
def test_cli_contract(command, function, extra, capsys):
    """Verify the CLI converts explicit options and emits machine-readable output."""
    args = [command, *extra]
    if "shard" not in command and "diagnose" not in command:
        args += ["--output-root", "release path"]
    with (
        patch.object(cli, "load_config"),
        patch.object(cli, function, return_value={"ok": True}) as invoke,
    ):
        assert cli.main(argv=args) == 0
        invoke.assert_called_once()
        if "--task-index" in args:
            assert invoke.call_args.kwargs["task_index"] == 3
        if "--output-root" in args:
            assert invoke.call_args.kwargs["output_root"] == Path("release path")
    output = json.loads(capsys.readouterr().out)
    assert output.get("ok") or output["status"] == "complete"


def test_fasta_and_logging(tmp_path):
    """Reject unreadable IDs before group selection and retain external output."""
    source = tmp_path / "test.fa"
    for bad in (b">\nMKL\n", b"\xff"):
        source.write_bytes(bad)
        with pytest.raises(StageError):
            runner._summarise_protein_fasta(path=source)
    source.write_bytes(b"\n>Q1\tdesc\nMKL\n")
    assert runner._summarise_protein_fasta(path=source) == (1, 3)
    log = tmp_path / "test.log"
    status = runner.run_external_command(
        argv=["printf", "mapped\\n"],
        working_directory=tmp_path,
        environment=dict(os.environ),
        command_log=log,
        logger=logging.getLogger("test"),
    )
    assert status == 0 and "mapped" in log.read_text()


def test_portable_group_members(tmp_path):
    """Fall back to checked copies if the shared filesystem cannot hard-link files."""
    path = tmp_path / "orthology" / "stages" / "05_publish_portable_outputs" / "members"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"ABC")
    args = dict(
        stage_root=tmp_path,
        expected_outputs=("orthology/members",),
        logger=logging.getLogger("test"),
    )
    target = tmp_path / "orthology" / "members"
    with patch.object(runner.os, "link", side_effect=OSError("different filesystems")):
        runner.materialise_orthology_component_outputs(**args)
        assert target.read_bytes() == path.read_bytes()
        runner.materialise_orthology_component_outputs(**args)
        for content in (b"X", b"DEF"):
            target.unlink()
            with (
                patch.object(
                    runner.shutil, "copyfile", side_effect=lambda src, dst: dst.write_bytes(content)
                ),
                pytest.raises(StageError),
            ):
                runner.materialise_orthology_component_outputs(**args)


def test_retry_domain_authorities(tmp_path):
    """Distinguish absent annotations from transient and terminal network errors."""
    options = replace(settings(tmp_path), max_retries=1, retry_delay_seconds=0.5)
    url = options.api_base_url
    wait = MagicMock()
    opener = MagicMock()
    client = domains.InterProClient(settings=options, opener=opener, sleeper=wait)
    opener.side_effect = HTTPError(url, 404, "missing", {}, None)
    assert client._protein_metadata("P12345")[0] is None
    opener.side_effect = [HTTPError(url, 429, "slow", {}, None), FakeResponse({"a": "b"})]
    assert client._request_json(url)[1] == {"a": "b"}
    wait.assert_called_once_with(0.5)
    for payload in ({"results": [1]}, {"results": [], "next": 1}):
        opener.side_effect = [FakeResponse(payload)]
        with pytest.raises(StageError):
            client._entry_results("P12345")
    for exc in (HTTPError(url, 400, "bad", {}, None), HTTPError(url, 500, "server", {}, None)):
        opener.side_effect = exc
        with pytest.raises(StageError):
            client._request_json(url)
    opener.side_effect = [FakeResponse([]), FakeResponse([])]
    with pytest.raises(StageError, match="top-level JSON"):
        client._request_json(url)
    item = {
        "metadata": {"source_database": "Pfam", "accession": "PF1"},
        "proteins": [
            None,
            {"entry_protein_locations": ""},
            {"entry_protein_locations": [None, {}, {"fragments": [None]}]},
        ],
    }
    assert len(domains.flatten_interpro_results({"results": [item]})) == 2


def test_metadata_sweeps(tmp_path):
    """Refuse missing configuration paths, stale checksums and invalid sweep metrics."""
    assert sweeps._scalar(True, "flag") is True
    for fn, val in [
        (sweeps._mapping, "x"),
        (sweeps._non_empty_string, "  "),
        (sweeps._as_int, "0"),
        (sweeps._as_int, "abc"),
        (sweeps._as_float, "nan"),
        (sweeps._as_float, "not numeric"),
    ]:
        with pytest.raises(ConfigurationError):
            fn(val, "test")
    for key in ("missing.path", "missing"):
        with pytest.raises(ConfigurationError):
            sweeps._write_nested({}, key, 1)
    path = tmp_path / "manifest.tsv"
    with pytest.raises(ConfigurationError):
        sweeps._read_tsv(path)
    for raw in (
        b"",
        b"\xff",
        b"h\n",
        b"h\n1\n",
        b"run_name\tconfig_path\tconfig_sha256\tparameter_set_sha256\tparameters_json\t"
        b"run_root\nr\tabsent\tx\ty\t{}\tz\n",
    ):
        path.write_bytes(raw)
        with pytest.raises(ConfigurationError):
            sweeps.compare_sweep(manifest=path, output_dir=tmp_path)
    assert excel_reporting._normalise_cell(float("inf")) is None
    assert excel_reporting._normalise_cell(("Q1", "Q2")) == "Q1;Q2"
    assert excel_reporting._normalise_cell(path) == str(path)


def test_portable_resource_monitor(tmp_path):
    """Keep resource monitoring safe across macOS and missing process counters."""
    options = dict(
        stage_name="07_expression",
        requested_threads=1,
        requested_memory_mb=128,
        requested_runtime_minutes=1,
        sample_interval_seconds=0.2,
    )
    with pytest.raises(ValueError):
        bench.ProcessTreeResourceMonitor(**options, root_pid=0)
    with (
        patch.object(bench.psutil, "Process", side_effect=bench.psutil.NoSuchProcess(1)),
        patch.object(bench, "_resource", None),
    ):
        monitor = bench.ProcessTreeResourceMonitor(**options)
        monitor._sample_once()
        monitor.start()
        usage, _ = monitor.stop()
        assert usage.peak_rss_mb == 0
        assert bench.capture_cpu_usage_snapshot() is None
    with (
        patch.object(bench, "_resource") as resource,
        patch.object(bench.platform, "system") as system,
    ):
        resource.getrusage.return_value.ru_maxrss = 100
        for os_name, expected in [("Darwin", 200), ("Linux", 204800)]:
            system.return_value = os_name
            assert bench.rusage_peak_rss_bytes() == expected
    monitor = bench.ProcessTreeResourceMonitor(**options)
    fake = MagicMock()
    fake.io_counters.side_effect = NotImplementedError()
    fake.num_ctx_switches.side_effect = OSError()
    snapshot = monitor._read_process(fake)
    assert snapshot[1].read_count == 0
    fake.children.side_effect = bench.psutil.AccessDenied(1)
    fake.create_time.side_effect = bench.psutil.NoSuchProcess(1)
    monitor._root_process = fake
    monitor.start()
    monitor.stop()
    path = tmp_path / "resource.tsv"
    for fields in (["unknown"], list(bench.StageResourceUsage.__dataclass_fields__)):
        path.write_text("\t".join(fields) + "\n")
        with pytest.raises(WorkflowError):
            bench.read_stage_resource_usage(path)
    with pytest.raises(WorkflowError):
        bench._float_value({}, "rss")
