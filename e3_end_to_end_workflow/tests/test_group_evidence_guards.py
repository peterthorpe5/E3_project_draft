"""Protect group membership, reference provenance and residue diagnostics across releases."""

from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from e3workflow import distributed as jobs, human_plant_extension as extension
from e3workflow import ligandability as ligand
from e3workflow.config import load_config
from e3workflow.errors import StageError, WorkflowError
from e3workflow.io_utils import write_tsv
from test_scientific_adapters import write_parquet

GROUP = dict(
    cluster_id="c",
    primary_group_id="N0.HOG1",
    primary_group_type="HIERARCHICAL_ORTHOGROUP",
    entity_id="HIERARCHICAL_ORTHOGROUP:N0.HOG1",
)
SCHEMA = (
    "cluster_id VARCHAR, primary_group_id VARCHAR, primary_group_type VARCHAR, "
    "candidate_accession VARCHAR"
)


def test_single_record_manifests(tmp_path):
    """Every lookup requires the right field and one exact group or index."""
    path = tmp_path / "task_complete.tsv"
    with pytest.raises(StageError):
        extension._resolve_first(root=tmp_path, candidates=["no-file"], label="members")
    for fn, field in [
        (extension._task_record, "task_index"),
        (extension._group_record, "group_task_index"),
    ]:
        for body in ["wrong\n1\n", field + "\n1\n1\n"]:
            path.write_text(body)
            with pytest.raises(StageError):
                fn(path=path, task_index=1)
    path.write_text("group_task_index\ninvalid\n")
    with pytest.raises(StageError):
        extension._group_record(path=path, task_index=1)
    for raw in (b"unknown\n1\n", b"\xff"):
        path.write_bytes(raw)
        with pytest.raises(WorkflowError):
            extension._reusable_extension_task(
                root=tmp_path,
                task_kind="structural",
                task_index=0,
                entity_id="Q",
                configuration_digest="digest",
            )
    for rows in ([], [{}], [{"sequence_length": 2, "protein_sequence": "A"}]):
        with pytest.raises(StageError):
            extension._validate_sequence_rows(rows=rows)
    args = dict(parent_config_path=path, output_root=tmp_path, review_limit=501)
    with pytest.raises(StageError):
        extension.prepare_human_plant_extension(**args, human_species="Homo_sapiens")
    for fn in (extension.build_plant_baseline_review, extension.build_human_plant_review):
        with pytest.raises(StageError):
            fn(**args, conda_environment="test")


def test_missing_parquet_evidence(tmp_path, synthetic_config):
    """A broken table must not become an empty structural release."""
    missing = tmp_path / "missing.parquet"
    dest = tmp_path / "output.parquet"
    config = load_config(synthetic_config)
    for fn, args in [
        (extension._require_columns, dict(path=missing, required={"gene"})),
        (extension._write_parquet_as_tsv, dict(path=missing)),
        (extension._union_distinct_assets, dict(sources=[missing], destination=dest)),
        (extension._filter_group_parquet, dict(source=missing, destination=dest, group=GROUP)),
        (jobs._structural_group_rows, dict(config=config)),
        (jobs._copy_parquet_union, dict(sources=[missing], destination=dest)),
        (
            jobs._filter_parquet,
            dict(source=missing, destination=dest, accessions=["Q"], accession_column="accession"),
        ),
        (
            jobs._prepare_structural_task_inputs,
            dict(config=config, group=GROUP, destination=tmp_path),
        ),
    ]:
        with pytest.raises(StageError):
            fn(**args)
    write_parquet(missing, "path VARCHAR", [("only-confidence.json",)])
    with pytest.raises(StageError, match="missing columns"):
        extension._require_columns(path=missing, required={"accession"})
    with pytest.raises(StageError, match="no structure models"):
        extension._union_distinct_assets(sources=[missing], destination=dest)
    selected = config.run_root / "09_ligandability" / "tables" / "selected_pockets.parquet"
    write_parquet(selected, SCHEMA, [])
    with pytest.raises(StageError, match="no selected"):
        jobs._prepare_structural_task_inputs(config=config, group=GROUP, destination=tmp_path)
    with pytest.raises(StageError, match="no rows|No rows|empty"):
        extension._filter_group_parquet(source=selected, destination=dest, group=GROUP)


def test_group_inputs_and_deletion(tmp_path):
    """Require two members, explicit sequence evidence and a safe output directory."""
    args = dict(combined_root=tmp_path, group=GROUP, destination=tmp_path / "out")
    with pytest.raises(StageError, match="missing"):
        extension._prepare_human_plant_structural_inputs(**args)
    names = (
        "selected_pockets",
        "ranked_member_pockets",
        "pocket_sequence_coordinates",
        "ranked_pocket_sequence_coordinates",
    )
    for accessions, reason in [(["X"], "fewer than two"), (["X", "Y"], "missing")]:
        for name in names:
            write_parquet(
                tmp_path / "tables" / (name + ".parquet"),
                SCHEMA,
                [("c", "N0.HOG1", "HIERARCHICAL_ORTHOGROUP", acc) for acc in accessions],
            )
        with pytest.raises(StageError, match=reason):
            extension._prepare_human_plant_structural_inputs(**args)
    target = tmp_path / "empty"
    extension._remove_empty_orchestrator_output_tree(path=target)
    target.mkdir()
    for method in ["iterdir", "rmdir"]:
        with (
            patch.object(Path, method, side_effect=OSError("unavailable")),
            pytest.raises(StageError),
        ):
            extension._remove_empty_orchestrator_output_tree(path=target)
    assert target.is_dir()


def test_mismatched_group_marker(tmp_path):
    """A recorded reference belongs to one group and one finished computation."""
    path = tmp_path / "group.tsv"
    args = dict(group_manifest=path, output_root=tmp_path)
    path.write_text("bad\n1\n")
    with pytest.raises(StageError, match="missing columns"):
        extension.aggregate_human_plant_structural(**args)
    write_tsv(path, [], extension.GROUP_FIELDS)
    with pytest.raises(StageError, match="No human"):
        extension.aggregate_human_plant_structural(**args)
    group = {name: str(GROUP.get(name, "1")) for name in extension.GROUP_FIELDS}
    write_tsv(path, [group], extension.GROUP_FIELDS)
    marker = tmp_path / "work_cache" / "human_plant_structural" / "task_0001" / "task_complete.tsv"
    marker.parent.mkdir(parents=True)
    marker.write_text("wrong\n1\n")
    with pytest.raises(StageError, match="Malformed"):
        extension.aggregate_human_plant_structural(**args)
    for entity, reason in [("other", "does not match"), (GROUP["entity_id"], "No extension task")]:
        record = dict.fromkeys(extension.TASK_MARKER_FIELDS, "")
        record.update(status="COMPLETE", entity_id=entity)
        write_tsv(marker, [record], extension.TASK_MARKER_FIELDS)
        with pytest.raises(StageError, match=reason):
            extension.aggregate_human_plant_structural(**args)


def test_distributed_release_checks(tmp_path, synthetic_config):
    """Verify staging, checksums and model-count consistency before publication."""
    config = load_config(synthetic_config)
    file = tmp_path / "manifest.json"
    args = dict(manifest_path=file, temporary_root=tmp_path / "old", stable_root=tmp_path / "new")
    with pytest.raises(StageError):
        jobs._rebase_component_manifest(**args)
    file.write_text(json.dumps(dict(paths=[str(tmp_path / "old" / "item"), 1])))
    jobs._rebase_component_manifest(**args)
    assert json.loads(file.read_text())["paths"] == [str(tmp_path / "new" / "item"), 1]
    for row in [
        {},
        {"selected_accession_count": 2, "model_available_accession_count": "x"},
        {"selected_accession_count": 1, "model_available_accession_count": 2},
    ]:
        with pytest.raises(StageError):
            jobs._validate_structural_summary_evidence(summaries=[row])
    for stage in ("ligandability", "structural_alignment"):
        aggregate = getattr(jobs, "aggregate_" + stage + "_shards")
        for marker, reason in [
            (None, "marker"),
            ({"configuration_digest": "other"}, "digest"),
            ({"configuration_digest": config.digest, "status": "FAILED"}, "No .*shard"),
        ]:
            with (
                patch.object(jobs, stage + "_task_count", return_value=1),
                patch.object(jobs, "_read_marker", return_value=marker),
                pytest.raises(StageError, match=reason),
            ):
                aggregate(config=config, stage_root=tmp_path)
    assets = tmp_path / "component_output" / "tables" / "parquet" / "asset_manifest.parquet"
    assets.parent.mkdir(parents=True)
    assets.touch()
    with pytest.raises(StageError, match="marker"):
        jobs._publish_rebased_asset_manifest(
            roots=[tmp_path / "missing", tmp_path], destination=tmp_path / "assets.parquet"
        )


def test_member_coordinate_checks(synthetic_config, tmp_path):
    """Withhold residue assertions unless the mapped member and position agree."""
    config = load_config(synthetic_config)
    chosen = dict(GROUP, candidate_accession="Q", pocket_number=3, species_column="species")
    record = dict(accession="Q", pocket_number=3, mapping_status="MAPPED", model_label_seq_id="x")
    for selected, mapping in [
        (dict(chosen, pocket_number=None), record),
        (chosen, dict(record, pocket_number=None)),
    ]:
        with pytest.raises(StageError):
            ligand.map_pocket_residues_to_fasta(
                selected_records=[selected], mapping_records=[mapping], sequences={}
            )
    for item, sequence, expected in [
        (record, {}, "FASTA_SEQUENCE_UNAVAILABLE"),
        (record, {"Q": "AAA"}, "INVALID_LABEL_SEQUENCE_ID"),
        (dict(record, mapping_status="NOT_MAPPED"), {}, "NOT_MAPPED_TO_MODEL"),
    ]:
        observed = ligand.map_pocket_residues_to_fasta(
            selected_records=[chosen],
            mapping_records=[item, item, dict(item, accession="Z")],
            sequences=sequence,
        )
        assert len(observed) == 1 and observed[0]["sequence_coordinate_status"] == expected
    for invalid in (
        dict(pocket_number="X"),
        dict(pocket_number=1),
        dict(fasta_position=True),
        dict(fasta_position="wrong"),
        dict(fasta_position=100),
    ):
        coordinates = dict(chosen, sequence_coordinate_status="MAPPED_EXACT")
        coordinates.update(invalid)
        with (
            patch.object(ligand, "map_pocket_residues_to_fasta", return_value=[coordinates]),
            pytest.raises(StageError),
        ):
            ligand.measure_pocket_conservation(
                config=config,
                selected_records=[chosen],
                mapping_records=[record],
                sequences={"Q": "MSA"},
                stage_root=tmp_path,
            )
    assert (
        ligand._chemical_conservation(
            component={"Q", "R"}, aligned={"Q": "X", "R": "S"}, regions={"Q": {1}, "R": {1}}
        )
        == 0
    )


def test_missing_pocket_authorities(synthetic_config, tmp_path):
    """Generated and reused evidence both require complete Parquet authorities."""
    config = load_config(synthetic_config)
    path = tmp_path / "bad.parquet"
    write_parquet(path, "other VARCHAR", [])
    for rank in (0, 1):
        with pytest.raises(StageError):
            ligand.build_selected_pockets(
                config=config,
                structural_accessions=path,
                joined_pockets=path,
                pocket_quality=path,
                output_path=tmp_path / "result",
                maximum_rank=rank,
            )
    with pytest.raises(StageError):
        ligand._copy_strict_selected_pockets(ranked_path=path, output_path=tmp_path / "strict")
    with pytest.raises(StageError):
        ligand.run_ligandability_stage(config=config, stage_root=tmp_path)
    generated = replace(
        config,
        analysis=replace(
            config.analysis, ligandability=replace(config.analysis.ligandability, mode="generate")
        ),
    )
    with (
        patch.object(jobs, "aggregate_ligandability_shards", return_value=path),
        patch.object(ligand, "read_resource_manifest", return_value=[]),
        pytest.raises(StageError, match="lacks datasets"),
    ):
        ligand.run_ligandability_stage(config=generated, stage_root=tmp_path)
