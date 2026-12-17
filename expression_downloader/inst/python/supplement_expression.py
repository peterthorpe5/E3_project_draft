"""Prepare a new Stage 07 manifest and immutable, species-specific evidence."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import logging
import math
from pathlib import Path
import re
import tempfile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from protein_gene_links import Key, Link, identify, unresolved
from snapshot_expression_evidence import sha256_file, write_tsv


LOG = logging.getLogger(__name__)
RESOURCE = (
    "resource_id",
    "resource_type",
    "species_column",
    "dataset",
    "path",
    "sha256",
    "include",
)
AUDIT = ("species_column", "accession", "gene_id", "method", "evidence", "status")
TPM = "atlas_expression_long"
WIDE = "atlas_sample_metadata_wide"
LINK = "protein_gene_xref"
Partition = tuple[str, str]
Groups = dict[Partition, list[dict]]


def read_rows(*, path: Path, allow_empty: bool = False) -> list[dict[str, str]]:
    """Read a small TSV strictly, rejecting excess or missing fields."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t", strict=True))
    if (not rows and not allow_empty) or any(None in row or None in row.values() for row in rows):
        raise ValueError(f"Empty or malformed input {path}")
    return rows


def base_resources(*, manifest: Path | None) -> tuple[list[dict], set[Key]]:
    """Rebase paths and verify active resources before considering any additions."""
    rows, existing = [], set()
    if manifest is None:
        return rows, existing
    seen = set()
    with duckdb.connect() as db:
        for row in read_rows(path=manifest):
            if tuple(row) != RESOURCE or not row["resource_id"] or row["resource_id"] in seen:
                raise ValueError("Invalid manifest columns or duplicate resource ID")
            seen.add(row["resource_id"])
            path = (manifest.parent / Path(row["path"]).expanduser()).resolve()
            row["path"] = str(path)
            rows.append(row)
            if row["include"].lower() in {"0", "false", "no", "n"}:
                continue
            kind = row["resource_type"]
            if kind not in {TPM, WIDE, "atlas_sample_metadata_long", LINK} or (
                row["include"].lower() not in {"1", "true", "yes", "y"}
                or sha256_file(path) != row["sha256"].lower()
            ):
                raise ValueError(f"Invalid resource or checksum for {path}")
            if kind in {TPM, WIDE}:
                studies = db.execute(
                    "SELECT DISTINCT experiment_accession FROM read_parquet(?)", [str(path)]
                ).fetchall()
                existing.update((row["species_column"], study) for (study,) in studies)
    return rows, existing


def import_evidence(*, directory: Path, existing: set[Key]) -> tuple[dict[Key, Link], Groups]:
    """Import verified public TPM results from an E3 gap-recovery run.

    Args:
        directory: Directory containing run.json and the tabular evidence.
        existing: Studies already present, including FPKM or metadata-only studies.

    Returns:
        Same-species identifier links and new study partitions. No raw count
        measurements or existing workbook expression rows are imported.
    """
    run = json.loads((directory / "run.json").read_bytes())
    if run["status"] != "complete":
        raise ValueError("Incomplete recovery run")
    for name in ("members.tsv", "contexts.tsv", "sources_used.tsv"):
        if sha256_file(directory / name) != run["files"][name]:
            raise ValueError(f"Changed recovery file {name}")
    empty_ok = run.get("mode") == "public_tpm"
    sources = {}
    for row in read_rows(path=directory / "sources_used.tsv", allow_empty=empty_ok):
        if row["kind"] in {"atlas", "seed", "moss", "leaf", "root"}:
            key = (row["species"], row["study"])
            if key in sources or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
                raise ValueError(f"Duplicate or unchecked source {key}")
            sources[key] = (row["url"], row["sha256"])
    links = {}
    for row in read_rows(path=directory / "members.tsv", allow_empty=empty_ok):
        if row["origin"] == "Public lookup" and row["gene"]:
            key = (row["species"], row["accession"])
            value = (row["gene"], row["match"], row["reference"])
            if links.setdefault(key, value) != value:
                raise ValueError(f"Conflicting gene evidence for {key}")
    allowed = {(species, value[0]) for (species, _), value in links.items()}
    groups = defaultdict(list)
    seen = set()
    metadata = {}
    for row in read_rows(path=directory / "contexts.tsv", allow_empty=empty_ok):
        if row["origin"] != "Public lookup":
            continue
        species, study, gene = row["species"], row["study"], row["gene"]
        if (species, study) in existing:
            LOG.debug("Keeping existing study %s for %s", study, species)
            continue
        if (species, study) not in sources or (species, gene) not in allowed:
            raise ValueError(f"Unverified study or gene {study} {gene}")
        value = float(row["median_tpm"])
        context = (species, study, row["group"])
        if (gene, context) in seen or not all(context) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Duplicate or invalid context {context} for {gene}")
        seen.add((gene, context))
        url, sha = sources[species, study]
        common = dict(
            species_column=species,
            experiment_accession=study,
            sample_or_condition=row["group"],
            source_file=url,
            source_file_sha256=sha,
        )
        groups[TPM, species].append(
            dict(
                **common,
                gene_id=gene,
                gene_name="",
                expression_value=value,
                expression_unit="TPM",
                expression_summary_type="single_value",
                expression_value_statistic="median",
                expression_minimum=None,
                expression_median=None,
                expression_maximum=None,
                expression_upper_quartile=None,
                expression_lower_quartile=None,
            )
        )
        meta = dict(
            **common,
            atlas_group_label=row["context"],
            assay_ids=row["assays"],
            assay_count=int(row["n_assays"]),
            organism_part="",
            developmental_stage="",
            genotype="",
            cultivar="",
            treatment="",
            condition=row["context"],
            configuration_file="",
            configuration_file_sha256="",
            expression_file_sha256=sha,
        )
        if metadata.setdefault(context, meta) != meta:
            raise ValueError(f"Inconsistent assay metadata for {context}")
    for (species, _, _), meta in metadata.items():
        groups[WIDE, species].append(meta)
    return links, groups


def publish(*, output: Path, resources: list[dict], links: dict[Key, Link], groups: Groups) -> None:
    """Stage a relocatable supplement and audit before publishing a new directory."""
    if output.exists():
        raise FileExistsError(f"Choose a fresh --output-dir: {output}")
    audit = []
    partitions = {key: list(values) for key, values in groups.items()}
    for (species, acc), (gene, method, evidence) in sorted(links.items()):
        status = "LINKED" if gene else "UNRESOLVED"
        row = dict(zip(AUDIT, (species, acc, gene, method, evidence, status)))
        audit.append(row)
        if gene:
            if not all((acc, method, evidence)) or ";" in gene:
                raise ValueError(f"Missing evidence or invalid gene for {acc}")
            partitions.setdefault((LINK, species), []).append(row)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = list(resources)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "supplement"
        stage.mkdir()
        for (kind, species), rows in sorted(partitions.items()):
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]+", species) or kind not in {
                TPM,
                WIDE,
                LINK,
            }:
                raise ValueError(f"Invalid partition {kind} {species}")
            relative = Path(kind) / f"species_column={species}" / "supplement.parquet"
            path = stage / relative
            path.parent.mkdir(parents=True)
            table = pa.Table.from_pylist(rows)
            for i, field in enumerate(table.schema):
                if pa.types.is_null(field.type):
                    table = table.set_column(i, field.name, pa.nulls(len(rows), type=pa.float64()))
            pq.write_table(table, path, compression="zstd")
            digest = sha256_file(path)
            rid = f"supplement:{kind}:{species}:{digest}"
            if any(r["resource_id"] == rid for r in manifest):
                raise ValueError("This supplement is already in the manifest")
            manifest.append(
                dict(
                    zip(RESOURCE, (rid, kind, species, "supplement", str(relative), digest, "true"))
                )
            )
        write_tsv(path=stage / "expression_manifest.tsv", rows=manifest, fields=RESOURCE)
        write_tsv(path=stage / "mapping_audit.tsv", rows=audit, fields=AUDIT)
        stage.rename(output)
    LOG.info(
        "Published %d links and %d unresolved records to %s",
        sum(bool(v[0]) for v in links.values()),
        sum(not v[0] for v in links.values()),
        output,
    )


def main(*, argv: list[str] | None = None) -> None:
    """Create a separate manifest for a new workflow run, leaving all sources intact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-manifest", type=Path, help="Existing Stage 07 manifest")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, help="Gap recovery results with run.json")
    parser.add_argument("--database", type=Path, help="Query only missing accessions in DuckDB")
    parser.add_argument("--hog", help="Limit online lookups to this exact group")
    parser.add_argument("--cache-dir", type=Path, help="Cache for resumable UniProtKB requests")
    parser.add_argument("--references", type=Path, help="Species, path and sha256 peptide TSV")
    parser.add_argument(
        "--fetch-uniprot", action="store_true", help="Allow public accession queries"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not args.database and not args.evidence_dir:
        parser.error("Provide --database or --evidence-dir")
    if args.database and (not args.cache_dir or not (args.input_manifest or args.evidence_dir)):
        parser.error("--database needs --cache-dir and --input-manifest or --evidence-dir")
    if not args.database and (args.hog or args.fetch_uniprot or args.references):
        parser.error("Database lookup options require --database")
    try:
        if args.output_dir.exists():
            raise FileExistsError("Choose a new output directory")
        resources, studies = base_resources(manifest=args.input_manifest)
        links, groups = {}, {}
        if args.evidence_dir:
            links, groups = import_evidence(directory=args.evidence_dir, existing=studies)
        if args.database:
            missing = unresolved(database=args.database, hog=args.hog)
            links.update(
                identify(
                    keys=missing.difference(links),
                    cache=args.cache_dir,
                    offline=not args.fetch_uniprot,
                    references=args.references,
                )
            )
        publish(output=args.output_dir, resources=resources, links=links, groups=groups)
    except (OSError, KeyError, ValueError, csv.Error, duckdb.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
