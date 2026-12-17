"""Resolve unmapped plant proteins without inferring expression from homology."""

from __future__ import annotations

from collections import defaultdict
import csv
import gzip
import hashlib
import json
import logging
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import duckdb

from snapshot_expression_evidence import sha256_file

LOG = logging.getLogger(__name__)
ACCESSION = re.compile(
    r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})"
)
ENDPOINT = "https://rest.uniprot.org/uniprotkb/search?"
Key = tuple[str, str]
Link = tuple[str, str, str]
SYNONYMS = {
    "Physcomitrium_patens": "Physcomitrella_patens",
    "Lycopersicon_esculentum": "Solanum_lycopersicum",
}


class MissingBatch(ValueError):
    """The local UniProtKB batch is absent or fails its integrity check."""


def unresolved(*, database: Path, hog: str | None) -> set[Key]:
    """Find gaps including members omitted entirely by older target-species filters.

    Args:
        database: Read-only release containing membership and expression summary.
        hog: Restrict to this HOG or use all candidate-linked root HOGs.

    Returns:
        Unique species and accession pairs. Mapped and explicitly ambiguous
        members are protected from automatic reassignment.
    """
    query = """
        WITH scope AS (
            SELECT DISTINCT primary_group_id FROM candidate_expression_summary
            WHERE starts_with(primary_group_id, 'N0.HOG')
        )
        SELECT DISTINCT h.species, upper(trim(h.parsed_accession))
        FROM hierarchical_membership h
        WHERE h.group_id IN (SELECT primary_group_id FROM scope)
          AND h.parsed_accession IS NOT NULL AND trim(h.parsed_accession) <> ''
          AND h.species IS NOT NULL AND trim(h.species) <> ''
          AND NOT EXISTS (
              SELECT 1 FROM candidate_expression_summary s
              WHERE upper(trim(s.member_accession)) = upper(trim(h.parsed_accession))
              AND s.species_column = h.species
              AND s.mapping_status IN ('MAPPED_UNIQUE', 'AMBIGUOUS')
          )
    """
    args = []
    if hog:
        query = query.replace("IN (SELECT primary_group_id FROM scope)", "= ?")
        args.append(hog)
    with duckdb.connect(str(database), read_only=True) as db:
        return set(db.execute(query, args).fetchall())


def lookup_batch(*, accessions: list[str], cache: Path, offline: bool) -> tuple[dict, str]:
    """Fetch one bounded UniProtKB batch with resumable, digest-checked caching.

    Args:
        accessions: Canonical accessions, never arbitrary search terms.
        cache: Directory for raw responses and SHA-256 files.
        offline: Forbid network access.

    Returns:
        Exact primary accession index and SHA-256 of the original JSON.
    """
    if not 1 <= len(accessions) <= 50 or not all(ACCESSION.fullmatch(a) for a in accessions):
        raise ValueError("Expected 1 to 50 canonical UniProt accessions.")
    url = ENDPOINT + urlencode(
        {
            "query": "(" + " OR ".join("accession:" + a for a in sorted(accessions)) + ")",
            "format": "json",
            "size": "100",
            "fields": "accession,organism_name,xref_ensemblplants,xref_gramene,xref_tair,sequence",
        }
    )
    if not offline:
        cache.mkdir(parents=True, exist_ok=True)
    path = cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    digest = path.with_suffix(".sha256")
    if (
        path.is_file()
        and digest.is_file()
        and sha256_file(path).encode("ascii") == digest.read_bytes().strip()
    ):
        data = path.read_bytes()
    else:
        if offline:
            raise MissingBatch(
                f"The UniProtKB response for this batch of {len(accessions)} accession(s) "
                f"is missing or damaged. File uniprot/{path.name}"
            )
        LOG.info("Resolving %d public accessions through UniProtKB", len(accessions))
        for attempt in range(4):
            try:
                with urlopen(url, timeout=90) as handle:
                    if 'rel="next"' in handle.headers.get("Link", ""):
                        raise ValueError("Unexpected paginated response. Reduce the batch size.")
                    data = handle.read()
                break
            except OSError as exc:
                if (
                    attempt == 3
                    or isinstance(exc, HTTPError)
                    and exc.code
                    not in {
                        408,
                        429,
                        500,
                        502,
                        503,
                        504,
                    }
                ):
                    raise
                LOG.warning("UniProtKB request failed. Retrying: %s", exc)
                time.sleep(2 ** (attempt + 1))
    entries = {}
    for entry in json.loads(data)["results"]:
        acc = entry["primaryAccession"]
        if acc in entries:
            raise ValueError(f"Conflicting UniProt records for {acc}")
        if acc in accessions:
            entries[acc] = entry
    sha = hashlib.sha256(data).hexdigest()
    if not offline:
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            part = Path(folder) / "response.json"
            part.write_bytes(data)
            part.replace(path)
            part.write_text(sha, encoding="ascii")
            part.replace(digest)
    return entries, sha


def reference_matches(*, path: Path, targets: set[str]) -> dict[str, set[str]]:
    """Scan a complete Ensembl peptide FASTA once, retaining every matching locus."""
    result = defaultdict(set)
    opener = gzip.open if path.suffix == ".gz" else open
    gene = ""
    peptide = []
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.startswith(">"):
                peptide.append(line.strip().upper())
                continue
            if gene:
                seq = "".join(peptide).removesuffix("*")
                if seq in targets:
                    result[seq].add(gene)
            match = re.search(r"\sgene:(\S+)", line)
            if not match:
                raise ValueError(f"Missing gene: tag in {path}")
            gene, peptide = match[1], []
    if not gene:
        raise ValueError(f"No peptide records in {path}")
    seq = "".join(peptide).removesuffix("*")
    if seq in targets:
        result[seq].add(gene)
    return result


def load_references(*, manifest: Path | None) -> dict[str, tuple[Path, str]]:
    """Validate one trusted species-matched peptide release per supplied species."""
    refs = {}
    if manifest:
        with manifest.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                species = row["species"]
                path = (manifest.parent / row["path"]).resolve()
                if not species or species in refs or sha256_file(path) != row["sha256"]:
                    raise ValueError(f"Duplicate species or invalid reference checksum: {species}")
                refs[species] = (path, row["sha256"])
    return refs


def identify(
    *,
    keys: set[Key],
    cache: Path,
    offline: bool,
    references: Path | None = None,
    reviewed: dict[tuple[str, str, str, str], tuple[str, str]] | None = None,
) -> dict[Key, Link]:
    """Resolve unique genes using release-specific peptides or direct gene cross-references.

    Args:
        keys: Unique species and accession pairs.
        cache: Directory for verified raw downloads.
        offline: Read only existing download batches.
        references: Optional species, path and sha256 TSV of full peptide releases.
            When supplied for a species, that release defines its gene namespace.
        reviewed: Optional same-locus links pinned to species, accession, sequence
            checksum and reference digest for a previous gene-model revision.

    Returns:
        Every input key with its gene (blank for unresolved), method and evidence.
    """
    answer = {}
    refs = load_references(manifest=references)
    pending = defaultdict(dict)
    ids = sorted({a for _, a in keys if ACCESSION.fullmatch(a)})
    entries = {}
    for start in range(0, len(ids), 50):
        batch, digest = lookup_batch(
            accessions=ids[start:start+50], cache=cache, offline=offline
        )
        entries.update({a: (record, digest) for a, record in batch.items()})
    for species, acc in sorted(keys):
        key = species, acc
        if acc not in entries:
            reason = "no_exact_record" if ACCESSION.fullmatch(acc) else "unsupported_identifier"
            answer[key] = ("", reason, acc)
            continue
        entry, sha = entries[acc]
        name = "_".join(entry["organism"]["scientificName"].split()[:2])
        if SYNONYMS.get(name, name) != SYNONYMS.get(species, species):
            answer[key] = ("", "taxon_mismatch", sha)
            continue
        if species in refs:
            sequence = entry["sequence"]["value"]
            if not re.fullmatch("[A-Z]+", sequence):
                raise ValueError(f"Invalid UniProt sequence for {acc}")
            pending[species][acc] = (sequence, sha)
            continue
        direct = defaultdict(set)
        for ref in entry.get("uniProtKBCrossReferences", []):
            namespace = ref["database"]
            if namespace in {"EnsemblPlants", "Gramene"}:
                for prop in ref.get("properties", []):
                    if prop["key"] == "GeneId" and prop.get("value") not in (None, "", "-"):
                        direct[prop["value"]].add(namespace)
            elif namespace == "TAIR" and species == "Arabidopsis_thaliana":
                locus = ref.get("id", "").upper()
                if re.fullmatch("AT[1-5CM]G[0-9]{5}", locus):
                    direct[locus].add(namespace)
        # Gramene can list several cultivars and releases for one wheat protein.
        # Use its gene identifiers only when native locus references are absent.
        native = {gene for gene, names in direct.items() if names & {"EnsemblPlants", "TAIR"}}
        genes = native or set(direct)
        if len(genes) == 1:
            gene = genes.pop()
            answer[key] = (gene, "UniProtKB " + "/".join(sorted(direct[gene])), sha)
        else:
            answer[key] = ("", "ambiguous_gene" if genes else "no_gene_id", sha)
    for species, queries in pending.items():
        path, sha = refs[species]
        matches = reference_matches(path=path, targets={seq for seq, _ in queries.values()})
        for acc, (seq, digest) in queries.items():
            genes = matches.get(seq, set())
            evidence = f"{path.name} {sha} {digest}"
            pin = (species, acc, hashlib.sha256(seq.encode("ascii")).hexdigest(), sha)
            if not genes and reviewed and pin in reviewed:
                gene, reason = reviewed[pin]
                answer[species, acc] = (gene, "Reviewed locus", f"{reason} | {evidence}")
            elif len(genes) == 1:
                gene = next(iter(genes))
                if species == "Medicago_truncatula":
                    gene = re.sub("^MTR_", "Medtr", gene)
                answer[species, acc] = (gene, "Exact full peptide", evidence)
            else:
                reason = "ambiguous_peptide" if genes else "no_exact_peptide"
                answer[species, acc] = ("", reason, evidence)
    return answer
