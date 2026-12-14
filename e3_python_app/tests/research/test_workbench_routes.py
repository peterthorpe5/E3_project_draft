"""Verify saved workbench selections, transport errors and species labels offline."""

from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from e3app.research import runner, subcluster_remote, taxonomy
from e3app.research.common import ResearchError
from e3app.research.hog_context import hog_input_parameters
from test_subclustering_workflow import FASTA, subcluster_tools


@pytest.fixture
def route(research_config, tmp_path, monkeypatch):
    """Run workbench actions with an isolated output directory and a local mock transport."""
    config = replace(research_config, remote_host="fixture", remote_config="vm.toml",
                     remote_executable="e3")
    source = tmp_path / "selected.fasta"
    source.write_text(FASTA, encoding="utf-8")
    output = tmp_path / "result"
    output.mkdir()
    monkeypatch.setattr(runner, "job_directory", Mock(return_value=output))
    monkeypatch.setattr(runner, "prepare_input", Mock(return_value=source))
    transport = Mock(TimeoutExpired=subcluster_remote.subprocess.TimeoutExpired)
    monkeypatch.setattr(subcluster_remote, "subprocess", transport)
    return config, source, output, transport.run


def test_saved_hog_members_keep_their_species_across_workbench_routes(route, subcluster_tools):
    """Pass the saved member choice across a local loopback and read the returned export."""
    config, _, output, send = route
    config = replace(config, diamond=str(subcluster_tools[0]))

    def loopback(*, stdin, stdout, **kwargs):
        """Exchange real archives in memory without opening an SSH connection."""
        assert kwargs["args"][-2] == "fixture"
        subcluster_remote.write_vm_subclusters(config=config, source=stdin, destination=stdout)
        return SimpleNamespace(returncode=0)

    send.side_effect = loopback
    parameters = hog_input_parameters(
        hog_id="N0.HOG0000390", members=pd.DataFrame({
            "fasta_identifier": ["a", "b", "c", "d"],
            "member_species": ["Hordeum_vulgare", "Hordeum_vulgare", "Rice", "Glycine_max"],
        }),
    )
    parameters.update(identity=90, mutual_coverage=80, evalue=1e-10, subcluster_transport="ssh")
    files = runner.execute_job(config=config, job={
        "job_id": "sample", "operation": "subcluster", "parameters": parameters,
    })
    assert subcluster_remote.RESULTS <= set(files)
    table = pd.read_table(files["member_taxonomy.tsv"]).set_index("sequence_id")
    assert table.at["c", "species"] == "Rice"
    assert len(table) == 4
    assert not list(output.glob("subcluster-transfer-*"))


def test_invalid_destinations_and_failed_jobs_publish_no_results(route, monkeypatch):
    """Give distinct messages for invalid selections, size limits and worker failures."""
    config, source, output, send = route
    job = {"operation": "subcluster", "job_id": "test", "parameters": {}}
    for transport, message in [("ssh", "configured VM changed"), ("other", "local or SSH")]:
        job["parameters"].update(subcluster_transport=transport, subcluster_remote_host="old")
        with pytest.raises(ResearchError, match=message):
            runner.execute_job(config=config, job=job)
    with pytest.raises(ResearchError, match="Unsupported"):
        runner.execute_job(config=config, job={**job, "operation": "unknown"})
    args = dict(parameters={}, source=source, output=output)
    with pytest.raises(ResearchError, match="app host"):
        subcluster_remote.subcluster_on_vm(config=replace(config, transfer_max_bytes=1), **args)
    with monkeypatch.context() as patch:
        patch.setattr(subcluster_remote, "MAX_REQUEST_BYTES", 2)
        with pytest.raises(ResearchError, match="request limit"):
            subcluster_remote.subcluster_on_vm(config=config, **args)
    send.assert_not_called()
    send.side_effect = [OSError("offline"), SimpleNamespace(returncode=17)]
    for message in ["SSH failed", "returned 17"]:
        with pytest.raises(ResearchError, match=message):
            subcluster_remote.subcluster_on_vm(config=config, **args)
    assert {path.name for path in output.iterdir()} == {"subcluster_ssh.log"}
    with pytest.raises(ResearchError, match="header"):
        subcluster_remote.write_vm_subclusters(
            config=config, source=BytesIO(b"incomplete"), destination=BytesIO(),
        )


def test_workbench_diagnostics_are_retained_on_failure(route, monkeypatch, caplog):
    """Report a failing worker and retain only the tail of long diagnostics."""
    config, source, output, send = route

    def fail_worker(*, output, **kwargs):
        """Simulate a component writing a log before reporting a failure."""
        (output / "worker.log").write_bytes(b"prefix" + b"." * 18000 + b"failure details")
        raise ResearchError("worker exited")

    def loopback(*, stdin, stdout, **kwargs):
        """Forward the locally encoded request to the isolated test worker."""
        subcluster_remote.write_vm_subclusters(config=config, source=stdin, destination=stdout)

    send.side_effect = loopback
    monkeypatch.setattr(subcluster_remote, "subcluster", fail_worker)
    with pytest.raises(ResearchError, match="worker exited"):
        subcluster_remote.subcluster_on_vm(
            config=config, source=source, output=output, parameters={},
        )
    assert "failure details" in caplog.text and "prefix" not in caplog.text


def test_saved_alignment_required_for_tree_with_reviewed_labels(route, monkeypatch):
    """Reject an incompatible job and pass the correct labels for a valid alignment."""
    config, source, output, _ = route
    job = {"operation": "tree", "job_id": "example", "parameters": {"source_job": "previous"}}
    lookup = Mock(side_effect=[{"operation": "predict"}, {"operation": "align"}])
    monkeypatch.setattr(runner, "get_job", lookup)
    with pytest.raises(ResearchError, match="alignment job"):
        runner.execute_job(config=config, job=job)
    monkeypatch.setattr(runner, "artifact_path", Mock(return_value=source))
    monkeypatch.setattr(runner, "hog_member_metadata", Mock(return_value={"a": {"species": "A"}}))
    monkeypatch.setattr(taxonomy, "reviewed_metadata", Mock(return_value={"b": {"species": "B"}}))
    infer = Mock(return_value={"tree.nwk": output / "tree.nwk"})
    monkeypatch.setattr(runner, "infer_protein_tree", infer)
    assert "tree.nwk" in runner.execute_job(config=config, job=job)
    assert infer.call_args.kwargs["alignment"] == source
    assert set(infer.call_args.kwargs["metadata"]) == {"a", "b"}
