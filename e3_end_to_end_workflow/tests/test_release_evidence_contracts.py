"""Exercise release contracts spanning orthology, RNA evidence and the final app."""

from dataclasses import replace
from pathlib import Path
import sqlite3
import tarfile
from unittest.mock import patch

import duckdb
import pytest

from e3workflow import config as cfg
from e3workflow import fresh, integration as tables
from e3workflow import prioritisation as ranking, production as stage
from e3workflow.errors import ConfigurationError, StageError
from test_fresh import _fresh_config
from test_scientific_adapters import write_parquet


@pytest.fixture
def release(synthetic_config):
    """Provide a production-shaped run with isolated fixture resources."""
    c = cfg.load_config(path=synthetic_config)
    path = synthetic_config
    resources = replace(
        c.resources,
        candidate_evidence=path,
        candidate_evidence_manifest=path,
        inherited_sqlite=path,
        orthology_species_manifest=path,
        orthofinder_archive=path,
        e3_domain_catalogue=path,
        domain_annotation_manifest=path,
        expression_manifest=path,
        ligandability_manifest=path,
        domain_cache_root=path.parent,
    )
    analysis = replace(
        c.analysis,
        domains=replace(c.analysis.domains, mode="downloaded_manifest"),
        computational_chemistry=replace(
            c.analysis.computational_chemistry, component_config=path, candidate_manifest=path
        ),
    )
    return replace(
        c,
        mode="production",
        resources=resources,
        analysis=analysis,
        stages=tuple(replace(s, enabled=True, command=()) for s in c.stages),
    )


def test_controlled_sources(release) -> None:
    """Bind the imported Atlas and SQLite authorities in both generation modes."""
    mapped = dict(cfg.controlled_input_paths(release))
    assert {
        "inherited_sqlite",
        "expression_manifest",
        "domain_annotation_manifest",
        "shortlist",
        "ligandability_manifest",
        "orthofinder_archive",
    } <= set(mapped)
    analysis = replace(
        release.analysis,
        ligandability=replace(
            release.analysis.ligandability, component_config=release.source_path, mode="generate"
        ),
    )
    other = replace(
        release,
        analysis=analysis,
        stages=tuple(replace(s, command=("tool",)) for s in release.stages),
    )
    assert {"seeds", "ligandability_component_config"} <= set(
        dict(cfg.controlled_input_paths(other))
    )
    with pytest.raises(ConfigurationError):
        cfg.controlled_input_paths(
            replace(release, resources=replace(release.resources, inherited_sqlite=None))
        )
    with pytest.raises(ConfigurationError):
        cfg._positive_integer(True, "max")
    assert cfg._render_scalar(False) == "false" and cfg._tool_scalar(True, "allowed") is True


@pytest.mark.parametrize(
    "area,key,value",
    [
        ("domains", "mode", "invalid"),
        ("domains", "max_retries", -1),
        ("domains", "allow_network", "no"),
        ("prioritisation", "mandatory_species", ["Unknown"]),
        ("prioritisation", "domain_weight", 0.7),
        ("prioritisation", "structural_final_weight", 0.1),
        ("prioritisation", "ligandability_weight", 0.2),
    ],
)
def test_inputs_reject_invalid_scoring(area, key, value, tmp_path) -> None:
    """Do not publish over-weighted or incompletely specified scoring configurations."""
    with pytest.raises(ConfigurationError):
        cfg._analysis_config({"analysis": {area: {key: value}}}, tmp_path)


def test_fresh_generation_contracts(package_root, tmp_path) -> None:
    """A clean run rejects a missing expression command, disabled step or placeholder."""
    path = _fresh_config(package_root, tmp_path)
    config = cfg.load_config(path=path)
    for overrides in [dict(enabled=False), dict(command=()), dict(command=("CHANGE_ME",))]:
        changed = replace(
            config,
            stages=tuple(
                replace(s, **overrides) if s.name == "07_expression" else s for s in config.stages
            ),
        )
        with (
            patch.object(fresh, "load_config", return_value=changed),
            pytest.raises(ConfigurationError),
        ):
            fresh.validate_fresh_config(config_path=path)
    with (
        patch.object(cfg.WorkflowConfig, "tool_records", return_value=["CHANGE_ME"]),
        pytest.raises(ConfigurationError),
    ):
        fresh.validate_fresh_config(config_path=path)


def test_missing_inputs(release, tmp_path) -> None:
    """Unconfigured stages and invalid resource files fail with a stage-specific error."""
    c = replace(
        release,
        resources=replace(
            release.resources,
            expression_manifest=None,
            candidate_evidence=None,
            orthofinder_archive=None,
            e3_domain_catalogue=None,
        ),
    )
    for runner in (
        stage.run_expression_stage,
        stage.run_candidate_evidence_stage,
        stage.run_reused_discovery_stage,
        stage.run_domain_stage,
        stage.run_reused_orthofinder_stage,
    ):
        with pytest.raises(StageError):
            runner(config=c, stage_root=tmp_path)
    with pytest.raises(StageError, match="readable JSON"):
        stage.run_reused_discovery_stage(config=release, stage_root=tmp_path)
    with pytest.raises(StageError, match="extract"):
        stage.run_reused_orthofinder_stage(config=release, stage_root=tmp_path)
    with pytest.raises(StageError):
        stage.find_orthology_table(root=tmp_path, name="../untrusted")
    with pytest.raises(StageError):
        stage._parquet_list_literal([])
    with pytest.raises(StageError):
        stage._find_orthofinder_result_root(tmp_path)
    with tarfile.open(tmp_path / "links.tar", "w") as archive:
        for target in ("inside", "../outside"):
            link = tarfile.TarInfo("link")
            link.type = tarfile.SYMTYPE
            link.linkname = target
            archive.addfile(link)
        with pytest.raises(StageError, match="Unsafe link"):
            stage._validate_tar_members(archive, tmp_path)
    assert stage.parse_fasta_identifier("protein description") == ("protein",)
    path = tmp_path / "sequence.fa"
    path.write_text("\n")
    assert list(stage.iter_fasta(path)) == []


def test_unreadable_parquet(release, tmp_path) -> None:
    """Translate DuckDB failures to the public workflow exception."""
    bad = tmp_path / "invalid.parquet"
    for fn in (
        ranking._candidate_rows,
        ranking._domain_rows_by_cluster,
        ranking._expression_rows_by_cluster,
        stage.candidate_accessions,
    ):
        with pytest.raises(StageError):
            fn(path=bad)
    with pytest.raises(StageError):
        ranking._full_group_species(
            selected={"c": {"record_type": "ORTHOGROUP", "group_id": "g"}},
            orthogroup_membership=bad,
            hierarchical_membership=bad,
        )
    members = (
        release.run_root / "05_orthology" / "tables" / "candidate_group_member_sequences.parquet"
    )
    for schema in (
        "wrong VARCHAR",
        "cluster_id VARCHAR, record_type VARCHAR, group_id VARCHAR, "
        "species VARCHAR, parsed_accession VARCHAR, sequence_length INTEGER",
    ):
        write_parquet(members, schema, [])
        with pytest.raises(StageError):
            ranking.derive_structural_representatives(config=release, stage_root=tmp_path)
    with duckdb.connect() as con:
        for fn in (tables._copy_query_parquet, tables._copy_query_tsv):
            with pytest.raises(StageError):
                fn(connection=con, query="SELECT * FROM absent", path=bad)
            assert not bad.exists()
    assert "No prioritisation rows" in tables._bar_chart([])


def test_candidate_authorities(release, tmp_path) -> None:
    """Seed evidence must be non-empty, parseable and copied intact."""
    bad = tmp_path / "candidates.parquet"
    c = replace(release, resources=replace(release.resources, candidate_evidence=bad))
    fields = sorted(stage.CANDIDATE_REQUIRED_COLUMNS)
    for value, error in [(None, "no rows"), ("", "no parsed"), ("A1", "differs")]:
        rows = [] if value is None else [[value] * len(fields)]
        write_parquet(bad, ", ".join(f"{k} VARCHAR" for k in fields), rows)
        with (
            patch.object(stage, "sha256_file", side_effect=["A", "B"]),
            pytest.raises(StageError, match=error),
        ):
            stage.run_candidate_evidence_stage(config=c, stage_root=tmp_path)


def test_cached_identifiers(release, tmp_path) -> None:
    """Check species filtering and fatal local database errors without network access."""
    db = tmp_path / "authority.sqlite"
    with pytest.raises(StageError):
        stage.build_candidate_aliases(sqlite_path=db, accessions=[])
    db.write_bytes(b"corrupt")
    with pytest.raises(StageError):
        stage.build_candidate_aliases(sqlite_path=db, accessions=[])
    db.unlink()
    with sqlite3.connect(db) as con:
        con.execute('CREATE TABLE "unsafe name" (a TEXT)')
        with pytest.raises(StageError):
            stage._find_e3_sqlite_table(connection=con)
        con.execute("CREATE TABLE e3 (entry TEXT, gene_names TEXT, organism TEXT)")
        con.execute("INSERT INTO e3 VALUES ('extra','other','Zea mays')")
    assert not stage.build_candidate_aliases(sqlite_path=db, accessions=["primary"])
    members = [
        dict(
            member_accession="",
            member_identifier="unparsed",
            species_column="s",
            cluster_id="c",
            primary_group_type="t",
            primary_group_id="g",
        )
    ]
    assert stage.build_group_member_aliases(members=members, sqlite_aliases=[]) == []
    with pytest.raises(StageError):
        stage.cache_domain_annotations(config=release)
    config = replace(
        release,
        analysis=replace(
            release.analysis, domains=replace(release.analysis.domains, mode="interpro_api_cache")
        ),
    )
    with pytest.raises(StageError):
        stage.cache_domain_annotations(
            config=replace(config, resources=replace(config.resources, domain_cache_root=None))
        )
    with (
        patch.object(stage, "_domain_group_members", return_value=[dict(member_accession="Q1")]),
        patch.object(
            stage,
            "retrieve_annotations",
            return_value=({"Q1": {"retrieval_status": "NOT_FOUND"}}, [{}]),
        ),
    ):
        assert stage.cache_domain_annotations(config=config)["retrieval_status_counts"] == {
            "NOT_FOUND": 1
        }
        for c in (config, release):
            empty = replace(
                c,
                resources=replace(
                    c.resources, domain_cache_root=None, domain_annotation_manifest=None
                ),
            )
            with pytest.raises(StageError):
                stage.run_domain_stage(config=empty, stage_root=tmp_path)
        with pytest.raises(StageError, match="catalogue"):
            stage.run_domain_stage(config=config, stage_root=tmp_path)


def test_bad_domain_manifest(tmp_path) -> None:
    """Reject broken or unsupported annotation releases before ranking."""
    path = tmp_path / "invalid.json"
    with patch.object(stage, "read_resource_manifest", return_value=[{"path": str(path)}]):
        for content in ("not JSON", "{}", '{"requested_accession":"A"}'):
            path.write_text(content)
            with pytest.raises(StageError):
                stage._load_annotation_manifest(path)
    fields = [
        "pfam_accession",
        "domain_name",
        "e3_family",
        "evidence_role",
        "interpretation",
        "source_url",
    ]
    for rows in ([], [dict.fromkeys(fields, "pf")] * 2):
        stage.write_tsv(path, rows, fields)
        with pytest.raises(StageError):
            stage.load_domain_catalogue(path)


def test_integration_table_contract(release, tmp_path) -> None:
    """Require unique structural and ranked records, allowing missing legacy context files."""
    with (
        patch.object(tables, "find_one", side_effect=StageError("absent")),
        pytest.raises(StageError),
    ):
        tables._resource_tables(release)

    def resolve(*, root: Path, name: str) -> Path:
        """Model a legacy inventory without expression previews."""
        if name == "candidate_expression_context_summary.parquet":
            raise StageError("legacy")
        return root / name

    with (
        patch.object(tables, "find_one", side_effect=resolve),
        patch.object(tables, "find_orthology_table", side_effect=resolve),
    ):
        for directory, name in [
            ("09c_computational_chemistry", "ranked_member_pocket_evidence"),
            ("09b_structural_alignment", "structural_pocket_sensitivity_group_summary"),
        ]:
            root = release.run_root / directory
            root.mkdir(parents=True)
            (root / (name + ".parquet")).touch()
            found = dict(tables._resource_tables(release))
            assert name in found and "candidate_expression_context_summary" not in found
            duplicate = root / "duplicate" / (name + ".parquet")
            duplicate.parent.mkdir()
            duplicate.touch()
            with pytest.raises(StageError, match="at most one"):
                tables._resource_tables(release)
            duplicate.unlink()
