"""Calculate a whole-group medoid from canonical residues in one MAFFT alignment."""

from __future__ import annotations

import csv
from dataclasses import asdict
from io import BytesIO, StringIO
import logging
import math
import shutil
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from Bio import SeqIO
import numpy as np
import pandas as pd

from e3app.hog_medoid import MemberDistance, Result
from e3app.research.comparisons import CANONICAL

IDENTITY = "MAFFT --auto, 1 minus identity at paired canonical amino acids"
Member = tuple[str, str, str, str]
LOG = logging.getLogger(__name__)


def run_mafft(*, sequences: dict[str, str]) -> tuple[dict[str, str], str]:
    """Align generated labels only, then validate every returned amino acid.

    Args:
        sequences: Ordered temporary IDs and normalised ungapped proteins.

    Returns:
        The alignment in original input order and the executable version.

    Raises:
        ValueError: If the program is absent, times out or changes an input.
    """
    if len(sequences) == 1:
        return sequences.copy(), "Singleton, no alignment required"
    program = shutil.which("mafft")
    if not program:
        raise ValueError("MAFFT was not found. Install mafft in the app environment and restart.")
    payload = "".join(f">{key}\n{sequence}\n" for key, sequence in sequences.items())
    try:
        info = subprocess.run(
            [program, "--version"],
            text=True,
            capture_output=True,
            timeout=20,
            check=True,
        )
        command = [program, "--amino", "--auto", "--thread", "1", "--inputorder", "-"]
        process = subprocess.run(
            command,
            input=payload,
            text=True,
            capture_output=True,
            timeout=1800,
            check=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        LOG.warning("MAFFT failed for %d proteins: %s", len(sequences), exc)
        raise ValueError(f"MAFFT calculation failed: {exc}") from exc
    records = SeqIO.to_dict(SeqIO.parse(StringIO(process.stdout), "fasta"))
    if sequences.keys() != records.keys() or len({len(r) for r in records.values()}) != 1:
        raise ValueError("MAFFT returned unexpected identifiers or inconsistent alignment lengths")
    alignment = {key: str(records[key].seq).upper() for key in sequences}
    if any(alignment[k].replace("-", "") != s for k, s in sequences.items()):
        raise ValueError("MAFFT changed a protein sequence")
    return alignment, (info.stdout + info.stderr).strip()


def identity_archive(
    *,
    alignment: dict[str, str],
    version: str,
    pairs: str,
    results: list[MemberDistance],
    labels: dict[tuple[str, str], str],
) -> bytes:
    """Create an auditable, portable bundle with the exact multiple alignment.

    Args:
        alignment: Temporary labels and aligned sequences.
        version: MAFFT version.
        pairs: Tab-separated pair counts including both denominators and matches.
        results: Ranked members.
        labels: Temporary labels indexed by species and original member ID.

    Returns:
        Compressed files, including the mapping back to original identifiers.
    """
    output = BytesIO()
    frame = pd.DataFrame(
        [
            {
                "label": labels[r.species, r.raw_identifier],
                **asdict(r),
                "mean_identity_percent": 100 * (1 - r.mean_distance) if len(results) > 1 else None,
            }
            for r in results
        ]
    )
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("members.tsv", frame.to_csv(sep="\t", index=False))
        bundle.writestr("pairs.tsv", pairs)
        bundle.writestr("alignment.fasta", "".join(f">{k}\n{s}\n" for k, s in alignment.items()))
        bundle.writestr(
            "method.txt",
            f"{IDENTITY}\n{version}\nmafft --amino --auto --thread 1 --inputorder -\n"
            "Members are sorted by species and original identifier before alignment.\n"
            "The score is the sum of 1 - identical/comparable over all other members.\n"
            "Each pair has equal weight. Gaps and non-canonical residues are excluded.\n"
            "Singletons have zero distance and undefined mean identity. All ties are shown.\n",
        )
    return output.getvalue()


def aligned_medoid(*, hog: str, members: list[Member], audit: bool) -> Result:
    """Compare every pair of aligned proteins, excluding gaps and unknown residues.

    Args:
        hog: Group identifier.
        members: Sorted species, raw ID, accession and sequence tuples.
        audit: Include the downloadable pair and alignment archive.

    Returns:
        All distances and ties. Undefined comparisons withhold the entire result.
    """
    n = len(members)
    original = {f"m{i}": row[3] for i, row in enumerate(members)}
    aligned, version = run_mafft(sequences=original)
    LOG.info("%s: %d proteins, %s", hog, n, version)
    rows = np.array([np.frombuffer(s.encode("ascii"), dtype=np.uint8) for s in aligned.values()])
    valid = np.isin(rows, [ord(aa) for aa in CANONICAL])
    sums = [0.0] * n
    output = StringIO()
    writer = csv.writer(output, delimiter="\t", lineterminator="\n")
    writer.writerow(
        [
            "label_a",
            "label_b",
            "accession_a",
            "accession_b",
            "identical",
            "comparable",
            "identity_percent",
            "distance",
        ]
    )
    for i in range(n):
        for j in range(i + 1, n):
            comparable = valid[i] & valid[j]
            count = int(comparable.sum())
            if not count:
                message = f"No comparable amino acids for {members[i][1]} and {members[j][1]}"
                return Result(hog, n, n, "INCOMPLETE", issues=(message,), metric=IDENTITY)
            matches = int(((rows[i] == rows[j]) & comparable).sum())
            distance = 1 - matches / count
            sums[i] += distance
            sums[j] += distance
            if audit:
                writer.writerow(
                    [
                        f"m{i}",
                        f"m{j}",
                        members[i][2],
                        members[j][2],
                        matches,
                        count,
                        100 * matches / count,
                        distance,
                    ]
                )
    minimum = min(sums)
    results = [
        MemberDistance(
            hog,
            species,
            raw_acc,
            raw,
            len(sequence),
            sums[i],
            sums[i] / max(1, n - 1),
            math.isclose(sums[i], minimum, rel_tol=1e-13, abs_tol=1e-13),
        )
        for i, (species, raw, raw_acc, sequence) in enumerate(members)
    ]
    results.sort(key=lambda row: (row.distance_sum, row.species, row.raw_identifier))
    archive = b""
    if audit:
        archive = identity_archive(
            alignment=aligned,
            version=version,
            pairs=output.getvalue(),
            results=results,
            labels={(row[0], row[1]): f"m{i}" for i, row in enumerate(members)},
        )
    return Result(hog, n, n, "COMPLETE", tuple(results), metric=IDENTITY, audit=archive)
