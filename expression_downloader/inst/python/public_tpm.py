"""Retrieve reviewed public baseline TPM matrices, preserving measured zeros and assay labels."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
import csv
from dataclasses import dataclass
import gzip
import logging
import math
from pathlib import Path
import re
import shutil
from statistics import median
import tempfile
import time
from typing import Iterable, Iterator
from urllib.error import HTTPError
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from snapshot_expression_evidence import sha256_file

LOG = logging.getLogger(__name__)
NEW = "Public lookup"
HOSTS = {"ftp.ebi.ac.uk", "ftp.ensemblgenomes.ebi.ac.uk", "ftp.ncbi.nlm.nih.gov"}
KINDS = {"atlas", "groups", "protein_reference", "leaf", "root", "seed", "moss"}


class MissingStudyFile(FileNotFoundError):
    """A required study or reference file cannot be verified offline."""


@dataclass(frozen=True, kw_only=True)
class Source:
    """Describe a source file, its species and its expected checksum."""

    species: str
    study: str
    kind: str
    file: str
    url: str
    sha256: str


def fetch(*, source: Source, cache: Path, offline: bool) -> Path:
    """Retrieve one public file with retries, hash checks and atomic publication.

    Args:
        source: A reviewed public file with a pinned digest.
        cache: Private local download directory.
        offline: Require an existing verified copy.

    Returns:
        Validated local path. Changed pinned data raise an error.
    """
    target = (cache / source.file).resolve()
    url = urllib.parse.urlsplit(source.url)
    if (
        url.scheme != "https"
        or url.hostname not in HOSTS
        or not target.is_relative_to(cache.resolve())
        or target == cache.resolve()
    ):
        raise ValueError(f"Unexpected source or cache path for {source.file}")
    if not re.fullmatch("[a-f0-9]{64}", source.sha256):
        raise ValueError(f"Missing checksum for {source.file}")
    if target.is_file() and sha256_file(path=target) == source.sha256:
        LOG.info("Verified cache %s", source.file)
        return target
    if offline:
        label = {
            "protein_reference": "Ensembl Plants peptide reference",
            "groups": "Expression Atlas study design",
            "atlas": "Expression Atlas TPM matrix",
        }.get(source.kind, "GEO TPM file")
        problem = "failed its SHA-256 check" if target.is_file() else "is missing"
        plant = source.species.replace("_", " ")
        raise MissingStudyFile(
            f"{label} for {plant} ({source.study}) {problem}. File {source.file}"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(4):
        LOG.info("Downloading %s (attempt %d)", source.file, attempt + 1)
        try:
            with tempfile.TemporaryDirectory(dir=target.parent) as directory:
                part = Path(directory) / "download"
                with (
                    urllib.request.urlopen(source.url, timeout=120) as resp,
                    part.open("wb") as out,
                ):
                    shutil.copyfileobj(resp, out)
                    expected_size = resp.headers.get("Content-Length")
                if not part.stat().st_size or (
                    expected_size and part.stat().st_size != int(expected_size)
                ):
                    raise OSError(f"Incomplete response for {source.file}")
                if sha256_file(path=part) != source.sha256:
                    raise ValueError(
                        f"SHA-256 changed for {source.file}. Review the new release "
                        "or use the supplied offline results."
                    )
                part.replace(target)
            return target
        except OSError as exc:
            if attempt == 3 or (isinstance(exc, HTTPError) and exc.code in (400, 401, 403, 404)):
                raise
            LOG.warning("%s. Retrying %s", exc, source.file)
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError("Unexpected end of download attempts")


def value(*, raw: object) -> float:
    """Validate one measurement. Missing, negative and non-finite values are errors."""
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Invalid numeric measurement {raw!r}")
    number = float(str(raw))
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"Invalid numeric measurement {raw!r}")
    return number


def atlas(*, source: Source, matrix: Path, xml: Path, genes: set[str]) -> Iterator[dict]:
    """Read the middle of each Atlas five-number summary by labelled assay group."""
    groups = {}
    root = ET.parse(xml).getroot()
    if root.attrib["experimentType"].lower() != "rnaseq_mrna_baseline":
        raise ValueError("Only baseline RNA-seq is supported")
    for node in root.findall(".//assay_group"):
        key = node.attrib["id"]
        assays = [e.text.strip() for e in node.findall("assay")]
        if key in groups or not assays or len(assays) != len(set(assays)):
            raise ValueError(f"Invalid group {key}")
        groups[key] = node.attrib["label"], assays
    with matrix.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader)
        if (
            header[0] != "GeneID"
            or not groups
            or set(header[2:]) != set(groups)
            or len(header) != len(groups) + 2
        ):
            raise ValueError(f"Atlas design differs from TPM table {source.study}")
        for row in reader:
            if not row or row[0] not in genes:
                continue
            for key, cell in zip(header[2:], row[2:], strict=True):
                stats = [value(raw=item) for item in cell.split(",")]
                if len(stats) != 5 or sorted(stats) != stats:
                    raise ValueError(f"Invalid Atlas statistics for {row[0]} in {source.study}")
                label, assays = groups[key]
                yield dict(
                    species=source.species,
                    gene=row[0],
                    origin=NEW,
                    study=source.study,
                    group=key,
                    context=label,
                    median_tpm=stats[2],
                    assays=";".join(assays),
                    n_assays=len(assays),
                    replicate_tpms="",
                )


def selected_rows(*, path: Path, kind: str, genes: set[str]) -> Iterator[dict]:
    """Read only matching GEO records, using the submitter's actual file dialect."""
    if kind == "root":
        from openpyxl import load_workbook

        with closing(load_workbook(path, read_only=True, data_only=True)) as book:
            rows = book["Expression Browser"].values
            header = next(rows)
            if header[0] != "Name" or len(set(header)) != len(header):
                raise ValueError("Invalid root matrix headings")
            for values in rows:
                if values[0] in genes:
                    yield dict(zip(header, values, strict=True))
        return
    delimiter = {"leaf": ","}.get(kind, "\t")
    field = {"seed": "geneID", "moss": "Allgenes", "leaf": "gene"}[kind]
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as handle:
        data = csv.DictReader(handle, delimiter=delimiter)
        if not data.fieldnames or len(set(data.fieldnames)) != len(data.fieldnames):
            raise ValueError(f"Invalid or duplicate headings in {path}")
        for row in data:
            if row[field] in genes:
                yield row


def geo_groups(*, kind: str, row: dict) -> Iterator[tuple]:
    """Yield a gene, context ID, short label and labelled replicates per wide row."""
    if kind == "seed":
        for key in ["Dry"] + [f"DoG{i}" for i in range(6)]:
            label = "Dry seed" if key == "Dry" else f"Malting seed, germination day {key[-1]}"
            names = [f"{key}_{i}" for i in "ABC"]
            yield row["geneID"], key, label, [(s, row[s]) for s in names]
    elif kind == "moss":
        names = [f"TPM_Pp_{i}" for i in range(1, 5)]
        yield row["Allgenes"], "Pp", "Wild-type seedlings", [(s, row[s]) for s in names]
    elif kind == "root":
        for key, text in [("EV", "empty vector"), ("DEX-128", "RiNLE1 induced")]:
            names = [f"{key}-{i}_1 (paired) (GE) - TPM" for i in range(1, 4)]
            samples = [(s.split("_")[0], row[s]) for s in names]
            yield row["Name"], key, f"DEX-treated hairy root, {text}", samples
    else:
        raise ValueError(f"Unsupported format {kind}")


def geo(*, source: Source, matrix: Path, genes: set[str]) -> Iterator[dict]:
    """Extract GEO replicates and their median, keeping counts out of the TPM table."""
    records = selected_rows(path=matrix, kind=source.kind, genes=genes)
    if source.kind == "leaf":
        series = defaultdict(dict)
        for row in records:
            condition, time, rep = row["condition"], row["time"], row["replicate"]
            key = row["gene"], condition, time
            if (
                condition not in {"LD", "SD"}
                or time not in {"0", "2", "4"}
                or rep in series[key]
                or rep not in {"1", "2", "3"}
            ):
                raise ValueError(f"Unexpected leaf record {key} replicate {rep}")
            series[key][rep] = row["TPM"]
        groups = []
        for (gene, condition, time), measurements in series.items():
            if len(measurements) != 3:
                raise ValueError(f"Incomplete leaf triplicate for {gene}")
            name = f"{condition}_ZT{time}"
            reps = [(f"{name}_{r}", measurements[r]) for r in sorted(measurements)]
            groups.append((gene, name, f"Leaf, {condition} ZT{time}", reps))
    else:
        groups = (group for row in records for group in geo_groups(kind=source.kind, row=row))
    for gene, group, label, replicates in groups:
        nums = [value(raw=v) for _, v in replicates]
        data = dict(
            species=source.species,
            gene=gene,
            origin=NEW,
            study=source.study,
            group=group,
            context=label,
            assays=";".join(x for x, _ in replicates),
            n_assays=len(nums),
        )
        data.update(median_tpm=median(nums), replicate_tpms=";".join(map(str, nums)))
        yield data


def unique(*, rows: Iterable[dict]) -> list[dict]:
    """Keep one row per species, gene, study and group, rejecting collisions."""
    seen = {}
    for row in rows:
        key = tuple(row[k] for k in ("species", "gene", "study", "group"))
        if key in seen:
            raise ValueError(f"Repeated or conflicting measurements for {key}")
        seen[key] = row
    return [seen[k] for k in sorted(seen)]
