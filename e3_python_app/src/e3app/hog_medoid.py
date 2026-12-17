"""Exact whole-HOG protein medoids from a read-only E3 release."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations, groupby
import logging
import math
from pathlib import Path
import re
import tempfile

import duckdb

from e3app.data import list_relations, quote_identifier, relation_columns
from e3app.human_hogs import HIERARCHICAL_RELATION, HOG_MEMBERSHIP_REQUIRED_COLUMNS
from e3app.terminal_sequences import REQUIRED_SEQUENCE_COLUMNS, SEQUENCE_RELATION_PREFERENCE

LOG = logging.getLogger(__name__)
METRIC = "Global amino-acid edit distance / longer sequence length"
Row = tuple[str, str, str, str, str, str]


@dataclass(frozen=True)
class MemberDistance:
    """One member and its distance to all other distinct member records."""

    hog: str
    species: str
    accession: str
    raw_identifier: str
    length: int
    distance_sum: float
    mean_distance: float
    medoid: bool


@dataclass(frozen=True)
class Result:
    """One complete HOG calculation or an explicit reason for withholding it."""

    hog: str
    members: int
    usable: int
    status: str
    distances: tuple[MemberDistance, ...] = ()
    issues: tuple[str, ...] = ()
    metric: str = METRIC
    audit: bytes = b""


def member_groups(*, connection: duckdb.DuckDBPyConnection, hog: str | None) -> Iterator[list[Row]]:
    """Read one HOG at a time, retaining the independent membership inventory.

    Args:
        connection: DuckDB connection to an E3 release.
        hog: Exact root HOG, or None for every root HOG.

    Yields:
        Ordered groups, including membership rows without sequence evidence.
    """
    relations = set(list_relations(connection))
    if HIERARCHICAL_RELATION not in relations or not HOG_MEMBERSHIP_REQUIRED_COLUMNS.issubset(
        relation_columns(connection, HIERARCHICAL_RELATION)
    ):
        raise ValueError("A complete hierarchical_membership inventory is required.")
    queries = []
    params = []
    for name in (HIERARCHICAL_RELATION, *SEQUENCE_RELATION_PREFERENCE):
        if name not in relations:
            continue
        cols = set(relation_columns(connection, name))
        inventory = name == HIERARCHICAL_RELATION
        if not inventory and not REQUIRED_SEQUENCE_COLUMNS <= cols:
            continue
        acc = "parsed_accession" if "parsed_accession" in cols else "''"
        seq = "''" if inventory else "protein_sequence"
        scope = "starts_with(group_id, 'N0.HOG')" if hog is None else "group_id = ?"
        if hog is not None:
            params.append(hog)
        if not inventory:
            scope += " AND upper(trim(record_type)) = 'HIERARCHICAL_ORTHOGROUP'"
        queries.append(
            f"SELECT DISTINCT group_id, species, raw_identifier, {acc}, {seq}, "
            f"'{name}' FROM {quote_identifier(name)} WHERE {scope}"
        )
    cursor = connection.execute(" UNION ALL ".join(queries) + " ORDER BY 1, 2, 3", params)
    rows = (tuple(str(cell or "").strip() for cell in row) for row in iter(cursor.fetchone, None))
    for _, records in groupby(rows, key=lambda row: row[0]):
        group = list(records)
        if any(row[5] == HIERARCHICAL_RELATION for row in group):
            yield group


def calculate(
    *,
    records: list[Row],
    max_pairs: int | None = None,
    metric: str = "edit",
    audit: bool = False,
) -> Result:
    """Find every whole-group medoid with one explicit distance definition.

    Args:
        records: Rows from member_groups for exactly one group.
        max_pairs: Interactive work limit. None allows an exact batch run.
        metric: Normalised edit distance or MAFFT-based identity distance.
        audit: Include alignment, pair denominators and per-member records for identity.

    Returns:
        Distances for all members, or a diagnostic if membership is incomplete.
    """
    if metric not in {"edit", "identity"} or (audit and metric != "identity"):
        raise ValueError("Expected edit or identity. Only identity supports an alignment archive.")
    if len({row[0] for row in records}) != 1:
        raise ValueError("Expected exactly one HOG.")
    hog = records[0][0]
    expected = set()
    accessions = defaultdict(set)
    sequences = defaultdict(set)
    for _, species, raw, accession, sequence, source in records:
        key = (species, raw)
        if source == HIERARCHICAL_RELATION:
            expected.add(key)
        if accession:
            accessions[key].add(accession)
        if sequence:
            sequences[key].add("".join(sequence.upper().split()).removesuffix("*"))
    if not expected:
        raise ValueError("No membership records.")
    by_sequence = defaultdict(list)
    issues = []
    for key in sorted(expected):
        seqs = sequences[key]
        if not all(key) or len(accessions[key]) > 1 or len(seqs) > 1:
            issues.append("Conflicting or incomplete identity/sequence: " + " / ".join(key))
        elif not seqs or not re.fullmatch("[A-Z]+", next(iter(seqs))):
            issues.append("Missing or invalid sequence: " + " / ".join(key))
        else:
            by_sequence[next(iter(seqs))].append(key)
    n = len(expected)
    from e3app.hog_identity import IDENTITY, aligned_medoid

    name = IDENTITY if metric == "identity" else METRIC
    if issues:
        return Result(hog, n, n - len(issues), "INCOMPLETE", issues=tuple(issues), metric=name)
    size = n if metric == "identity" else len(by_sequence)
    if max_pairs is not None and math.comb(size, 2) > max_pairs:
        return Result(hog, n, n, "USE_BATCH", metric=name)
    if metric == "identity":
        members = sorted(
            (s, raw, next(iter(accessions[s, raw]), ""), seq)
            for seq, keys in by_sequence.items()
            for s, raw in keys
        )
        return aligned_medoid(hog=hog, members=members, audit=audit)
    try:
        from rapidfuzz.distance.Levenshtein import distance as edit_distance
    except (ImportError, OSError):
        from Bio.Align import PairwiseAligner

        LOG.warning("RapidFuzz unavailable. Using equivalent Biopython global alignment scores.")
        aligner = PairwiseAligner(
            mode="global",
            match_score=0,
            mismatch_score=-1,
            open_gap_score=-1,
            extend_gap_score=-1,
        )
        edit_distance = aligner.score
    totals = dict.fromkeys(by_sequence, 0.0)
    for a, b in combinations(sorted(by_sequence), 2):
        distance = abs(edit_distance(a, b)) / max(len(a), len(b))
        totals[a] += distance * len(by_sequence[b])
        totals[b] += distance * len(by_sequence[a])
    minimum = min(totals.values())
    distances = []
    for seq, members in by_sequence.items():
        total = totals[seq]
        tied = math.isclose(total, minimum, rel_tol=1e-13, abs_tol=1e-13)
        for species, raw in members:
            acc = next(iter(accessions[species, raw]), "")
            distances.append(
                MemberDistance(hog, species, acc, raw, len(seq), total, total / max(n - 1, 1), tied)
            )
    distances.sort(key=lambda r: (r.distance_sum, r.species, r.raw_identifier))
    return Result(hog, n, n, "COMPLETE", tuple(distances))


def export(*, database: Path, output: Path, hog: str | None, metric: str = "edit") -> int:
    """Publish a TSV with one row per co-medoid or incomplete group, atomically."""
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    count = 0
    archive = output.suffix.casefold() == ".zip"
    if archive and (not hog or metric != "identity"):
        raise ValueError("An alignment ZIP requires --hog and --metric identity")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        path = Path(directory) / "medoids.tsv"
        with (
            duckdb.connect(str(database), read_only=True) as con,
            path.open("w", encoding="utf-8", newline="") as handle,
        ):
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(
                [
                    "hog",
                    "status",
                    "members",
                    "usable",
                    "ties",
                    "species",
                    "accession",
                    "raw_identifier",
                    "distance_sum",
                    "mean_distance",
                    "metric",
                    "issues",
                ]
            )
            for rows in member_groups(connection=con, hog=hog):
                result = calculate(records=rows, metric=metric, audit=archive)
                winners = [r for r in result.distances if r.medoid]
                count += 1
                LOG.info("%s: %s (%d/%d)", result.hog, result.status, result.usable, result.members)
                for row in winners or [None]:
                    cells = (
                        [
                            row.species,
                            row.accession,
                            row.raw_identifier,
                            row.distance_sum,
                            row.mean_distance,
                        ]
                        if row
                        else [""] * 5
                    )
                    writer.writerow(
                        [
                            result.hog,
                            result.status,
                            result.members,
                            result.usable,
                            len(winners),
                            *cells,
                            result.metric,
                            " | ".join(result.issues),
                        ]
                    )
            if not count:
                raise ValueError("No matching root HOGs.")
        if archive:
            if not result.audit:
                raise ValueError("Incomplete identity report: " + " | ".join(result.issues[:3]))
            path = Path(directory) / "alignment.zip"
            path.write_bytes(result.audit)
        output.hardlink_to(path)
    return count


def main(*, argv: Sequence[str] | None = None) -> None:
    """Run exact batch export with explicit scope and no database changes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New TSV, or ZIP for a single HOG with --metric identity",
    )
    parser.add_argument(
        "--metric",
        choices=["edit", "identity"],
        default="edit",
        help="edit uses full-length edit distance. identity runs MAFFT.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--hog")
    group.add_argument("--all", action="store_true", help="All root N0 HOGs, including incomplete.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    try:
        export(database=args.database, output=args.output, hog=args.hog, metric=args.metric)
    except (duckdb.Error, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
