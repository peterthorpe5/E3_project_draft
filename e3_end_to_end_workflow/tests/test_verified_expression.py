"""End-to-end and failure-mode checks for verified expression supplements."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sqlite3

import duckdb
import pytest

from e3workflow.config import load_config
from e3workflow.errors import StageError
from e3workflow.io_utils import read_tsv
from e3workflow.prioritisation import _representative_sort_key
from e3workflow.production import (
    _domain_group_members,
    build_group_member_aliases,
    run_expression_stage,
    verified_gene_aliases,
)
from e3workflow.resources import build_expression_manifest
from test_scientific_adapters import MEMBERSHIP_SCHEMA, membership_row, write_parquet

SPECIES = "Physcomitrella_patens"
KIND = "HIERARCHICAL_ORTHOGROUP"
GENE_SCHEMA = (
    "species_column VARCHAR, accession VARCHAR, gene_id VARCHAR, method VARCHAR, evidence VARCHAR"
)
GROUP = "N0.HOG0001"


@pytest.fixture
def source(synthetic_config: Path, tmp_path: Path):
    """Write independent membership, authority, TPM and mapping evidence fixtures."""
    config = load_config(path=synthetic_config)
    ortho = config.run_root / "05_orthology" / "tables"
    write_parquet(
        ortho / "candidate_membership_mapping.parquet",
        "cluster_id VARCHAR, candidate_accession VARCHAR, record_type VARCHAR, group_id VARCHAR,"
        "species VARCHAR, mapping_status VARCHAR, ambiguity_status VARCHAR",
        [("cluster", "P12345", KIND, GROUP, SPECIES, "MATCHED", "UNAMBIGUOUS")],
    )
    write_parquet(ortho / "orthogroup_membership.parquet", MEMBERSHIP_SCHEMA, [])
    write_parquet(
        ortho / "hierarchical_membership.parquet",
        MEMBERSHIP_SCHEMA,
        [
            membership_row(KIND, GROUP, SPECIES, "tr|" + acc + "|id", acc, "wrong")
            for acc in ("P12345", "Q12345", "P23456", "P34567")
        ]
        + [membership_row(KIND, GROUP, "Zea_mays", "raw", "P44444", "x")],
    )
    sqlite_path = tmp_path / "sqlite.db"
    with sqlite3.connect(sqlite_path) as db:
        db.execute("CREATE TABLE e3 (entry TEXT, gene_names TEXT, organism TEXT)")
        db.execute("INSERT INTO e3 VALUES ('P34567','gene1','Zea mays')")
    root = tmp_path / "atlas"
    folder = f"species_column={SPECIES}"
    write_parquet(
        root / "protein_gene_xref" / folder / "x.parquet",
        GENE_SCHEMA,
        [
            (SPECIES, "P12345", "gene1", "Ensembl", "study1"),
            (SPECIES, "Q12345", "gene2", "Ensembl", "study1"),
            (SPECIES, "P23456", "missing", "Ensembl", "study1"),
        ],
    )
    matrix = root / "atlas_expression_long" / folder / "matrix.parquet"
    matrix.parent.mkdir(parents=True)
    with duckdb.connect() as db:
        db.execute(
            f"""
          COPY (SELECT 'study1' experiment_accession, '{SPECIES}' species_column,
            'g1' sample_or_condition, 'TPM' expression_unit, 'median' expression_value_statistic,
            'single_value' expression_summary_type, 'matrix' source_file,
            repeat('a',64) source_file_sha256, NULL::DOUBLE expression_minimum,
            NULL::DOUBLE expression_lower_quartile, NULL::DOUBLE expression_median,
            NULL::DOUBLE expression_upper_quartile, NULL::DOUBLE expression_maximum,
            * FROM (VALUES ('gene1','wrong',0.0),('gene2','wrong',0.5),
                           ('gene3','missing',9.0), ('gene4','gene1',18.0))
                     m(gene_id,gene_name,expression_value)) TO ? (FORMAT PARQUET)
        """,
            [str(matrix)],
        )
    manifest = tmp_path / "expression.tsv"
    priority = replace(
        config.analysis.prioritisation,
        target_species=("Zea_mays",),
        mandatory_species=("Zea_mays",),
    )
    return (
        replace(
            config,
            resources=replace(
                config.resources, inherited_sqlite=sqlite_path, expression_manifest=manifest
            ),
            analysis=replace(
                config.analysis,
                prioritisation=priority,
                expression=replace(
                    config.analysis.expression,
                    minimum_expression_value=0.5,
                    broad_positive_fraction=0.5,
                ),
            ),
        ),
        root,
        matrix,
    )


def test_verified_gene_end_to_end(source, tmp_path: Path) -> None:
    """Prove partition expansion does not alter the domain scope or confuse zero and missing."""
    config, root, _ = source
    manifest = config.resources.expression_manifest
    build_expression_manifest(expression_root=root, output_path=manifest)
    stage = tmp_path / "stage"
    assert {m["species_column"] for m in _domain_group_members(config=config)} == {"Zea_mays"}
    run_expression_stage(config=config, stage_root=stage)
    _, summary = read_tsv(stage / "tables" / "candidate_expression_summary.tsv")
    rows = {r["member_accession"]: r for r in summary}
    assert len(rows) == 5
    assert rows["P12345"]["gene_id"] == "gene1" and rows["P12345"]["positive_context_count"] == "0"
    assert rows["Q12345"]["gene_id"] == "gene2" and rows["Q12345"]["positive_context_count"] == "1"
    assert not rows["P23456"]["positive_context_count"]
    assert rows["P34567"]["mapping_status"] == "AMBIGUOUS"
    _, mapping = read_tsv(stage / "tables" / "candidate_expression_mapping.tsv")
    reasons = {r["member_accession"]: r["reason"] for r in mapping}
    assert reasons["P23456"] == "verified_gene_absent_from_matrix"
    assert reasons["P44444"] == "no_expression_partition_for_species"
    assert reasons["P12345"] == "verified_gene_id"


def test_fpkm_is_visible_but_outside_tpm_decision(source, tmp_path: Path) -> None:
    """Only TPM contributes to the numerator, denominator and species-level calls."""
    config, root, matrix = source
    with duckdb.connect() as db:
        db.execute("CREATE TABLE data AS SELECT * FROM read_parquet(?)", [str(matrix)])
        db.execute(
            """COPY (
                SELECT * FROM data WHERE gene_id != 'gene2'
                UNION ALL SELECT * REPLACE ('FPKM' AS expression_unit,
                'other' AS experiment_accession, 100.0 AS expression_value)
                FROM data WHERE gene_id IN ('gene1','gene2')
            ) TO ? (FORMAT PARQUET)""",
            [str(matrix)],
        )
    build_expression_manifest(
        expression_root=root, output_path=config.resources.expression_manifest
    )
    stage = tmp_path / "mixed"
    run_expression_stage(config=config, stage_root=stage)
    _, summary = read_tsv(stage / "tables" / "candidate_expression_summary.tsv")
    rows = {r["member_accession"]: r for r in summary}
    mixed, fallback = rows["P12345"], rows["Q12345"]
    assert mixed["context_count"] == "2" and mixed["tpm_context_count"] == "1"
    assert mixed["positive_context_count"] == "0" and mixed["positive_context_fraction"] == "0.0"
    assert mixed["broad_expression_supported"].lower() == "false"
    assert fallback["mapping_status"] == "MAPPED_UNIQUE"
    assert fallback["tpm_context_count"] == "0" and not fallback["positive_context_count"]
    assert not fallback["broad_expression_supported"]
    assert fallback["evidence_status"] == "NO_TPM_CONTEXTS"
    with duckdb.connect() as db:
        records = db.execute(
            "SELECT count(*), count(expression_positive) FROM read_parquet(?) "
            "WHERE expression_unit = 'FPKM'",
            [str(stage / "tables" / "candidate_expression_context_summary.parquet")],
        ).fetchone()
    assert records == (2, 0)


@pytest.mark.parametrize(
    "change,message",
    [
        ("SELECT * EXCLUDE (expression_minimum) FROM data", "missing columns"),
        ("SELECT * REPLACE ('counts' AS expression_unit) FROM data", "unsupported units"),
        ("SELECT * REPLACE (NULL AS expression_unit) FROM data", "unsupported units"),
        ("SELECT * REPLACE ('bad' AS source_file_sha256) FROM data", "raw-source"),
        (
            "SELECT * REPLACE (repeat(gene_id[-1],64) AS source_file_sha256) FROM data",
            "conflicting",
        ),
        ("SELECT * REPLACE (NULL AS expression_value) FROM data", "summary-statistic"),
        ("SELECT * REPLACE (-1 AS expression_value) FROM data", "summary-statistic"),
        ("SELECT * REPLACE ('' AS gene_id) FROM data", "summary-statistic"),
        ("SELECT * FROM data UNION ALL SELECT * FROM data", "duplicate gene contexts"),
    ],
)
def test_corrupt_stage_input(source, tmp_path: Path, change: str, message: str) -> None:
    """Withhold invalid matrices before gene mapping."""
    config, root, matrix = source
    with duckdb.connect() as db:
        db.execute("CREATE TABLE data AS SELECT * FROM read_parquet(?)", [str(matrix)])
        db.execute(f"COPY ({change}) TO ? (FORMAT PARQUET)", [str(matrix)])
    build_expression_manifest(
        expression_root=root, output_path=config.resources.expression_manifest
    )
    with pytest.raises(StageError, match=message):
        run_expression_stage(config=config, stage_root=tmp_path / "stage")


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [("wrong", "P", "G", "m", "e")],
        [(SPECIES, "P", "gene;gene", "m", "e")],
        [(SPECIES, "P", "G", "m", None)],
        [(SPECIES, "P", "G", "m", "e"), (SPECIES, "p", "other", "m", "e")],
    ],
)
def test_ambiguous_authority(tmp_path: Path, rows: list) -> None:
    """Conflicting genes remain invalid even when only one has a measurement."""
    path = tmp_path / "x.parquet"
    record = {"path": str(path), "resource_type": "protein_gene_xref", "species_column": SPECIES}
    write_parquet(path, GENE_SCHEMA, rows)
    with pytest.raises(StageError):
        verified_gene_aliases(manifest_records=[record], accessions=["P"])
    path.write_bytes(b"invalid")
    with pytest.raises(StageError, match="Invalid protein_gene"):
        verified_gene_aliases(manifest_records=[record], accessions=[])


def test_alias_order_and_taxonomy(tmp_path: Path) -> None:
    """The lowest tier survives regardless of source order or case."""
    member = dict(
        cluster_id="c",
        primary_group_type=KIND,
        primary_group_id=GROUP,
        member_accession="P",
        member_identifier="P",
        species_column=SPECIES,
        parsed_entry="gene",
        raw_identifier="gene",
    )
    alias = dict(
        candidate_accession="P",
        species_column="Other",
        identifier_type="id",
        identifier_value="unused",
        mapping_tier="1",
        source_table="t",
    )
    records = build_group_member_aliases(
        members=[member],
        sqlite_aliases=[
            alias,
            dict(alias, species_column=SPECIES, identifier_value=""),
            dict(alias, species_column=SPECIES, identifier_value="GENE", mapping_tier="3"),
        ],
    )
    assert {r["identifier_value"]: r["mapping_tier"] for r in records} == {"P": "2", "gene": "1"}
    path = tmp_path / "links.parquet"
    write_parquet(path, GENE_SCHEMA, [(SPECIES, "x", "gene", "method", "evidence")])
    assert (
        verified_gene_aliases(
            manifest_records=[
                {"path": str(path), "species_column": SPECIES, "resource_type": "protein_gene_xref"}
            ],
            accessions=["P"],
        )
        == []
    )


def test_review_and_mapping_flags_are_exact() -> None:
    """Negative labels must never receive positive review or mapping precedence."""
    base = dict(
        length_ratio=1.0,
        likely_full_length=True,
        sequence_length=400,
        candidate_accession="X",
        raw_identifier="x",
    )
    reviewed = dict(base, review_status="REVIEWED", mapping_status="MAPPED")
    negative = dict(base, review_status="unreviewed", mapping_status="UNMAPPED")
    assert _representative_sort_key(reviewed) < _representative_sort_key(negative)
    assert _representative_sort_key(negative)[1:4] == (True, True, True)
    assert _representative_sort_key(dict(negative, mapping_status="NOT_MAPPED"))[3]
    assert not _representative_sort_key(dict(negative, mapping_status="MATCHED"))[3]
