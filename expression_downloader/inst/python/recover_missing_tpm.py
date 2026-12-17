"""Retrieve missing plant RNA-seq TPM, then optionally prepare a new Stage 07 manifest."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from dataclasses import asdict
import json
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import duckdb

from protein_gene_links import ACCESSION, Key, Link, MissingBatch, identify
from public_tpm import KINDS, MissingStudyFile, Source, atlas, fetch, geo, unique
from snapshot_expression_evidence import sha256_file, write_tsv
from supplement_expression import base_resources, import_evidence, publish, read_rows

LOG = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parents[1] / "extdata"
MEMBERS = ("species", "accession", "workbook_status", "gene", "origin", "match", "reference")
CONTEXT = (
    "species",
    "gene",
    "origin",
    "study",
    "group",
    "context",
    "median_tpm",
    "assays",
    "n_assays",
    "replicate_tpms",
)
REPORT = (
    "species",
    "accession",
    "status",
    "gene",
    "match",
    "measured_contexts",
    "positive_contexts",
    "peak_median_tpm",
    "broadly_expressed",
    "studies",
)


def gap_inventory(*, database: Path, hog: str | None) -> dict[Key, str]:
    """Find distinct gaps across cluster repeats without overwriting quantified mappings.

    Args:
        database: E3 release. Opened read-only.
        hog: Exact root HOG or all ranked groups and groups with expression summaries.

    Returns:
        Species and accession keys with any existing unique but unquantified gene.
        Ambiguous or conflicting assignments are protected from automatic resolution.
    """
    if hog is not None and not re.fullmatch(r"N0\.HOG[0-9]+", hog):
        raise ValueError("Expected a complete N0.HOG identifier")
    with duckdb.connect(str(database), read_only=True) as db:
        tables = {row[0] for row in db.execute("SHOW TABLES").fetchall()}
        scope = []
        for relation in (
            "candidate_expression_summary",
            "final_evolutionary_candidate_prioritisation",
            "evolutionary_candidate_group_ranking",
        ):
            if relation in tables:
                scope.append(f"SELECT primary_group_id FROM {relation}")
        if hog:
            scope = ["SELECT ?"]
        if not scope:
            raise ValueError("No ranked HOG inventory. Use --hog for one exact group.")
        keys = db.execute(
            "SELECT DISTINCT species, upper(trim(parsed_accession)) FROM hierarchical_membership "
            f"WHERE group_id IN ({' UNION '.join(scope)}) AND starts_with(group_id,'N0.HOG') "
            "AND nullif(trim(species),'') IS NOT NULL AND nullif(trim(parsed_accession),'') "
            "IS NOT NULL ORDER BY 1,2",
            [hog] if hog else [],
        ).fetchall()
        if not keys:
            raise ValueError("No accession-bearing members found in this scope")
        result = dict.fromkeys(keys, "")
        if "candidate_expression_summary" not in tables:
            return result
        columns = {r[0] for r in db.execute("DESCRIBE candidate_expression_summary").fetchall()}
        gene = "trim(gene_id)" if "gene_id" in columns else "''"
        measured = []
        if "tpm_context_count" in columns:
            measured.append("coalesce(tpm_context_count,0)>0")
        else:
            if "context_count" in columns:
                measured.append("coalesce(context_count,0)>0")
            if "selected_expression_units" in columns:
                measured.append(
                    "list_contains(string_split(upper(coalesce("
                    "selected_expression_units,'')), ';'), 'TPM')"
                )
        quantified = " AND ".join(measured) or "true"
        records = db.execute(
            f"""SELECT species_column, upper(trim(member_accession)), bool_or(
                mapping_status = 'AMBIGUOUS' OR
                (mapping_status = 'MAPPED_UNIQUE' AND ({quantified}))),
                list(DISTINCT {gene}) FILTER (WHERE mapping_status = 'MAPPED_UNIQUE')
                FROM candidate_expression_summary
                WHERE mapping_status IN ('MAPPED_UNIQUE', 'AMBIGUOUS') GROUP BY 1,2"""
        ).fetchall()
        for species, accession, protect, genes in records:
            key = species, accession
            if protect or not genes or len(genes) != 1 or not genes[0] or ";" in genes[0]:
                result.pop(key, None)
            elif key in result:
                result[key] = genes[0]
    return result


def catalogue(*, path: Path, species: set[str]) -> list[Source]:
    """Validate the selected study catalogue and require paired Atlas metadata."""
    selected = []
    files = set()
    studies = set()
    for row in read_rows(path=path):
        source = Source(**row)
        if source.species not in species:
            continue
        key = (source.species, source.study, source.kind)
        if (
            source.kind not in KINDS
            or key in studies
            or source.file in files
            or not re.fullmatch("[a-f0-9]{64}", source.sha256)
        ):
            raise ValueError(f"Duplicate, unsupported or unchecked resource {source.file}")
        selected.append(source)
        studies.add(key)
        files.add(source.file)
    for plant, study, kind in studies:
        if kind in {"groups", "atlas"}:
            if not all((plant, study, item) in studies for item in ("groups", "atlas")):
                raise ValueError(f"Incomplete Atlas study: {study}")
    return selected


def resolve_links(
    *,
    inventory: dict[Key, str],
    paths: dict[Source, Path],
    cache: Path,
    offline: bool,
    work: Path,
    reviewed: Path,
) -> dict[Key, Link]:
    """Preserve existing gene calls and resolve the remaining accession gaps.

    Args:
        inventory: Unique species and accession pairs.
        paths: Checksummed peptide and study files.
        cache: Directory for digest-bound UniProtKB batches.
        offline: Require cached results.
        work: Private staging directory.
        reviewed: Reviewed gene revisions with exact protein and proteome hashes.

    Returns:
        Every attempted mapping, including unresolved and unsupported accessions.
    """
    links = {}
    refs = [
        dict(species=s.species, path=str(p), sha256=s.sha256)
        for s, p in paths.items()
        if s.kind == "protein_reference"
    ]
    manifest = work / "peptides.tsv"
    write_tsv(path=manifest, rows=refs, fields=("species", "path", "sha256"))
    pins = {}
    for row in read_rows(path=reviewed):
        key = tuple(row[k] for k in ("species", "accession", "sequence_sha256", "reference_sha256"))
        if key in pins or not row["gene"] or not row["evidence"] or ";" in row["gene"]:
            raise ValueError("Invalid or conflicting reviewed gene link")
        pins[key] = row["gene"], row["evidence"]
    for key, gene in inventory.items():
        if gene:
            links[key] = (gene, "Existing unique gene", "candidate_expression_summary")
    links.update(
        identify(
            keys=set(inventory) - set(links),
            cache=cache / "uniprot",
            offline=offline,
            references=manifest,
            reviewed=pins,
        )
    )
    return links


def scan(*, links: dict[Key, Link], paths: dict[Source, Path]) -> list[dict]:
    """Read each source once and retain only verified same-species genes."""
    genes = defaultdict(set)
    for (species, _), (gene, _, _) in links.items():
        if gene:
            genes[species].add(gene)
    designs = {(s.species, s.study): p for s, p in paths.items() if s.kind == "groups"}
    rows = []
    for src, path in paths.items():
        if src.kind in {"groups", "protein_reference"} or not genes[src.species]:
            continue
        options = dict(source=src, matrix=path, genes=genes[src.species])
        if src.kind == "atlas":
            records = atlas(xml=designs[src.species, src.study], **options)
        else:
            records = geo(**options)
        batch = list(records)
        if src.kind == "leaf" and len(batch) != 6 * len({r["gene"] for r in batch}):
            raise ValueError("Expected all six leaf contexts for each measured gene")
        rows.extend(batch)
        LOG.info("%s retained %d gene-context measurements", src.study, len(batch))
    return unique(rows=rows)


def summarise(*, links: dict[Key, Link], rows: list[dict], plants: set[str]) -> list[dict]:
    """Count measured zeros in the denominator and leave missing TPM unknown."""
    by_gene = defaultdict(list)
    for row in rows:
        by_gene[row["species"], row["gene"]].append(row)
    results = []
    for (species, acc), (gene, method, _) in sorted(links.items()):
        contexts = by_gene[species, gene]
        status = "UNRESOLVED" if not gene else "GENE_ABSENT"
        if species not in plants:
            status = "NO_STUDY"
        if not ACCESSION.fullmatch(acc) and not gene:
            status = "UNSUPPORTED_ID"
        values = [r["median_tpm"] for r in contexts]
        positive = sum(v >= 0.5 for v in values)
        results.append(
            dict(
                species=species,
                accession=acc,
                status="MEASURED" if values else status,
                gene=gene,
                match=method,
                measured_contexts=len(values),
                positive_contexts=positive if values else "",
                peak_median_tpm=max(values, default=""),
                broadly_expressed=2 * positive >= len(values) if values else "",
                studies="|".join(sorted({r["study"] for r in contexts})),
            )
        )
    return results


def recover(*, args: argparse.Namespace) -> None:
    """Stage all evidence, checksums and optional workflow files before publication."""
    target = args.output_dir.resolve()
    cache = args.cache_dir.resolve()
    if target.exists() or cache.is_relative_to(target):
        raise ValueError("Choose a fresh --output-dir separate from the cache")
    inventory = gap_inventory(database=args.database, hog=args.hog)
    if args.max_accessions is not None and not 0 <= len(inventory) <= args.max_accessions:
        raise ValueError("Lookup exceeds the interactive limit. Run the batch downloader.")
    LOG.info("%d distinct accession gaps in %s", len(inventory), args.hog or "ranked root HOGs")
    species = {sp for (sp, acc), gene in inventory.items() if gene or ACCESSION.fullmatch(acc)}
    selected = catalogue(path=args.catalogue, species=species)
    resources, existing = base_resources(manifest=args.input_manifest)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        work = Path(directory)
        stage = work / "results"
        stage.mkdir()
        options = dict(cache=cache, offline=not args.fetch_public)
        paths = {s: fetch(source=s, **options) for s in selected if s.kind == "protein_reference"}
        links = resolve_links(
            inventory=inventory, paths=paths, work=work, reviewed=args.reviewed_links, **options
        )
        resolved = {s for (s, _), v in links.items() if v[0]}
        paths.update(
            {
                s: fetch(source=s, **options)
                for s in selected
                if s not in paths and s.species in resolved
            }
        )
        rows = scan(links=links, paths=paths)
        plants = {s.species for s in selected if s.kind != "protein_reference"}
        report = summarise(links=links, rows=rows, plants=plants)
        members = [
            dict(zip(MEMBERS, (s, a, "MISSING_TPM", g, "Public lookup", m, e)))
            for (s, a), (g, m, e) in sorted(links.items())
        ]
        files = {}
        for name, records, fields in [
            ("members.tsv", members, MEMBERS),
            ("contexts.tsv", rows, CONTEXT),
            ("sources_used.tsv", [asdict(src) for src in paths], tuple(Source.__annotations__)),
            ("recovery.tsv", report, REPORT),
        ]:
            write_tsv(path=stage / name, rows=records, fields=fields)
            files[name] = sha256_file(stage / name)
        run = dict(
            mode="public_tpm",
            status="complete",
            hog=args.hog or "all",
            files=files,
            database_name=args.database.name,
            catalogue_sha256=sha256_file(args.catalogue),
            reviewed_links_sha256=sha256_file(args.reviewed_links),
            cutoff_tpm=0.5,
            gaps=len(inventory),
            measured=sum(r["status"] == "MEASURED" for r in report),
            new_locus_contexts=len(rows),
            broad_positive_fraction=0.5,
        )
        (stage / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
        if args.input_manifest:
            _, groups = import_evidence(directory=stage, existing=existing)
            publish(output=stage / "supplement", resources=resources, links=links, groups=groups)
        stage.rename(target)
    LOG.info("Measured %d of %d. Results saved to %s", run["measured"], len(links), target)


def main(*, argv: list[str] | None = None) -> None:
    """Accept named arguments only. Network requests require explicit consent."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--database", type=Path, required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--hog", help="One exact N0.HOG identifier")
    scope.add_argument("--all", action="store_true", help="All candidate-linked root HOGs")
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--input-manifest", type=Path, help="Original Stage 07 resource manifest")
    parser.add_argument("--catalogue", type=Path, default=DATA / "baseline_tpm.tsv")
    parser.add_argument("--reviewed-links", type=Path, default=DATA / "reviewed_loci.tsv")
    parser.add_argument("--fetch-public", action="store_true", help="Allow UniProt, EBI and GEO")
    parser.add_argument(
        "--max-accessions", type=int, help="Maximum distinct species-accession gaps"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        recover(args=args)
    except (MissingStudyFile, MissingBatch) as exc:
        parser.exit(
            3,
            f"Check --cache-dir ({args.cache_dir}) or rerun with --fetch-public.\n{exc}\n",
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ImportError,
        csv.Error,
        ParseError,
        duckdb.Error,
        BadZipFile,
        StopIteration,
    ) as exc:
        parser.exit(1, f"TPM lookup failed. {exc}\n")


if __name__ == "__main__":
    main()
