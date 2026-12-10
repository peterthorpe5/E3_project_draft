"""Prepare a 37-accession replacement release and stop its predecessor on Dundee."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
import logging
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Sequence
from uuid import uuid4

import duckdb
import yaml

from e3workflow.config import ExpressionAnalysisConfig, WorkflowConfig, load_config
from e3workflow.errors import WorkflowError
from e3workflow.full_release import (
    CONTEXT, DUNDEE_EXPRESSION_MEMORY_MB, DUNDEE_EXPRESSION_RUNTIME_MINUTES,
    DUNDEE_EXPRESSION_THREADS, prepare_full_release,
)
from e3workflow.io_utils import read_json, sha256_file, write_tsv
from e3workflow.parent_reuse import (
    EXPRESSION_QC, _link_or_copy, _output_inventory, _validate_parent_file, check_expression_qc,
)
from e3workflow.production import load_domain_catalogue

LOGGER = logging.getLogger(__name__)
CATALOGUE_DIGEST = "8b07aeab006e4846c5d4c12f63802fe1de2f14be1e761f15984dbd7dca11454f"
WORKER_NAME = re.compile(r"SLURM run ID: ((?:[\w-]{1,50}_)?[0-9a-fA-F-]{36})$")
TERMINAL = {"BOOT_FAIL", "CANCELLED", "COMPLETED", "DEADLINE", "FAILED", "NODE_FAIL",
            "OUT_OF_MEMORY", "PREEMPTED", "REVOKED", "SPECIAL_EXIT", "TIMEOUT"}


def snapshot_expression(*, old: WorkflowConfig, data: dict, staged: Path, final: Path) -> bool:
    """Freeze validated expression outputs for the replacement configuration.

    Args:
        old: Source December run with the identical expression and grouping settings.
        data: New configuration with scientific settings inherited from the source.
        staged: Private directory for preparing the input snapshot.
        final: Permanent location of this snapshot after publication.

    Returns:
        True when all required RNA-seq tables can be reused. Otherwise Stage 07 derives them.
    """
    stage = "07_expression"
    root = old.run_root / stage
    dest = staged / "parent"
    try:
        manifest = read_json(path=root / "stage_manifest.json")
        identity = (manifest.get("configuration_digest"), manifest.get("stage"),
                    manifest.get("status"))
        if identity != (old.digest, stage, "complete"):
            raise ValueError("Stage 07 lacks a completed manifest for the source configuration.")
        inventory = _output_inventory(manifest)
        expected = list(data["stages"][stage]["expected_outputs"])
        for name in inventory:
            path = Path(name)
            if (path.parts[:1] in {("tables",), ("qc",)} and ".." not in path.parts
                    and path.suffix in {".parquet", ".tsv", ".gz"} and name not in expected):
                expected.append(name)
        for name in expected:
            source = root / name
            _validate_parent_file(source=source, relative_path=name, inventory=inventory)
            _link_or_copy(source=source, destination=dest / stage / name)
        policy = data.get("analysis", {}).get("expression", {})
        expected_policy = ExpressionAnalysisConfig(
            minimum_expression_value=policy.get(
                "minimum_expression_value", old.analysis.expression.minimum_expression_value
            ),
            broad_positive_fraction=policy.get(
                "broad_positive_fraction", old.analysis.expression.broad_positive_fraction
            ),
        )
        check_expression_qc(report=dest / stage / EXPRESSION_QC, expected=expected_policy)
        measured = dest / stage / "tables" / (CONTEXT + ".parquet")
        with duckdb.connect() as db:
            found = db.execute(
                "SELECT 1 FROM read_parquet(?) WHERE expression_value IS NOT NULL AND "
                "nullif(trim(organism_part), '') IS NOT NULL AND metadata_status="
                "'MAPPED_WITH_TISSUE' LIMIT 1", [str(measured)]
            ).fetchone()
        if not found:
            raise ValueError("The saved expression stage contains no measured, mapped tissue rows.")
        shutil.copy2(root / "stage_manifest.json", dest / stage / "stage_manifest.json")
        for name, spec in data["stages"].items():
            if (name != stage and spec.get("evidence_mode") == "parent_reuse"
                    and spec.get("enabled")):
                if old.parent_run_root is None:
                    raise ValueError("Earlier parent-reuse stages lack their original source.")
                parent_stage = (old.parent_run_root / name).resolve(strict=True)
                if parent_stage.is_relative_to(old.run_root.resolve()):
                    raise ValueError("An earlier upstream parent is inside the run being retired.")
                (dest / name).symlink_to(parent_stage, target_is_directory=True)
    except (OSError, ValueError, WorkflowError, duckdb.Error) as exc:
        if dest.exists():
            shutil.rmtree(dest)
        LOGGER.warning("Stage 07 will derive RNA-seq from the source Atlas manifest. %s", exc)
        return False
    data["run"]["parent_run_root"] = str(final / "parent")
    data["stages"][stage].update(
        evidence_mode="parent_reuse", command=[], expected_outputs=expected,
    )
    LOGGER.info("Reusing %d verified RNA-seq outputs including tissue measurements.", len(expected))
    return True


def prepare_replacement(
    *, source: Path, output: Path, catalogue: Path,
    expression_threads: int = DUNDEE_EXPRESSION_THREADS,
    expression_memory_mb: int = DUNDEE_EXPRESSION_MEMORY_MB,
    expression_runtime_minutes: int = DUNDEE_EXPRESSION_RUNTIME_MINUTES,
) -> Path:
    """Prepare or reopen the immutable replacement YAML beside its source.

    Args:
        source: Active December run configuration.
        output: New, distinct YAML beside the source, with the run name as its stem.
        catalogue: Published 37-entry TSV.
        expression_threads: CPU threads available to the expression worker.
        expression_memory_mb: Memory budget for the expression worker in MB.
        expression_runtime_minutes: Slurm time limit for the expression worker in minutes.

    Returns:
        Absolute YAML path ready for the normal workflow launcher.

    Raises:
        ValueError: If the catalogue, configuration or a previous preparation differs.
        OSError: If an input cannot be read or the destination cannot be published.
        WorkflowError: If the workflow configuration fails validation.
    """
    source = source.resolve(strict=True)
    output = output.resolve()
    catalogue = catalogue.resolve(strict=True)
    old = load_config(path=source)
    if (source.parent != output.parent or output.suffix != ".yaml" or source == output
            or old.run_name == output.stem or old.mode != "production"):
        raise ValueError("Choose a new production run YAML beside the source.")
    if sha256_file(path=catalogue) != CATALOGUE_DIGEST:
        raise ValueError("The catalogue differs from the accepted 37-entry release.")
    saved = output.with_suffix(".inputs")
    budget = dict(expression_threads=expression_threads, expression_memory_mb=expression_memory_mb,
                  expression_runtime_minutes=expression_runtime_minutes)
    identity = {"source": str(source), "source_sha256": sha256_file(path=source),
                "catalogue_sha256": CATALOGUE_DIGEST, "run": output.stem, "resources": budget}
    if not saved.exists():
        if output.exists():
            raise FileExistsError(f"A YAML from another preparation exists at {output}")
        with TemporaryDirectory(dir=output.parent) as tmp:
            staged = Path(tmp) / "inputs"
            staged.mkdir()
            provisional = output.parent / f".e3_prepare_{uuid4().hex}.yaml"
            try:
                prepare_full_release(source=source, output=provisional, run_name=output.stem,
                                     catalogue=catalogue, with_human_review=True, **budget)
                data = yaml.safe_load(provisional.read_text(encoding="utf-8"))
                shutil.copy2(catalogue, staged / "catalogue.tsv")
                data["inputs"]["e3_domain_catalogue"] = str(saved / "catalogue.tsv")
                data["human_plant_extension"]["parent_workflow_config"] = str(output)
                if data["stages"]["06_domains"].get("command"):
                    raise ValueError("The December domain stage must use the internal classifier.")
                reused = snapshot_expression(old=old, data=data, staged=staged, final=saved)
                provisional.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
                load_config(path=provisional)
                shutil.copy2(provisional, staged / "workflow.yaml")
                receipt = {**identity, "yaml_sha256": sha256_file(path=provisional),
                           "expression": "parent_reuse" if reused else "derive"}
                (staged / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
                staged.rename(saved)
            finally:
                provisional.unlink(missing_ok=True)
    receipt = read_json(path=saved / "receipt.json")
    if (any(receipt.get(k) != v for k, v in identity.items())
            or sha256_file(path=saved / "catalogue.tsv") != CATALOGUE_DIGEST
            or sha256_file(path=saved / "workflow.yaml") != receipt.get("yaml_sha256")):
        raise ValueError(f"Existing preparation has a different input or configuration at {saved}")
    if not output.exists():
        os.link(saved / "workflow.yaml", output)
    if sha256_file(path=output) != receipt["yaml_sha256"]:
        raise ValueError(f"Configuration changed after preparation at {output}")
    LOGGER.info("Prepared %s with 37 catalogue entries. Stage 07 mode %s.", output,
                receipt["expression"])
    return output


def stop_previous(*, config: WorkflowConfig, workflow: Path, job_id: str) -> None:
    """Cancel the named old controller and its Slurm executor jobs and wait for drainage.

    Args:
        config: Immutable configuration for the run being stopped.
        workflow: Original workflow working directory used by Slurm.
        job_id: Controller ID authorised for retirement.

    Raises:
        ValueError: If run identity or live job ownership is ambiguous.
        TimeoutError: If Slurm has not finished draining the jobs within ten minutes.
        OSError: If metadata or a scheduler command is unavailable.
        subprocess.SubprocessError: If Slurm cannot report a reliable state.
    """
    if not re.fullmatch(r"[1-9]\d*", job_id):
        raise ValueError("Supply the numeric Slurm controller ID.")
    control = config.run_root / "workflow_control/controller.slurm.tsv"
    with control.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    log = config.run_root / "workflow_logs" / f"controller_slurm_{job_id}.log"
    if (len(rows) != 1 or rows[0].get("job_id") != job_id
            or rows[0].get("run_name") != config.run_name
            or Path(rows[0].get("configuration", "")).resolve() != config.source_path.resolve()
            or Path(rows[0].get("controller_log", "")).resolve() != log.resolve()):
        raise ValueError(f"Controller {job_id} does not match the recorded run in {control}")
    name = "e3ctl_" + re.sub(r"[^A-Za-z0-9_-]", "_", config.run_name)[:80]
    workdir = workflow.resolve(strict=True)
    user = pwd.getpwuid(os.getuid()).pw_name
    names = {name}
    sent = set()
    quiet = 0
    deadline = time.monotonic() + 600
    offset = 0
    while time.monotonic() < deadline:
        if log.is_file():
            with log.open(encoding="utf-8", errors="replace") as handle:
                handle.seek(offset)
                while (line := handle.readline()).endswith("\n"):
                    offset = handle.tell()
                    match = WORKER_NAME.fullmatch(line.strip())
                    if match:
                        names.add(match[1])
        raw = subprocess.run(
            args=["squeue", "--noheader", "--array", "--user", user, "--states=all",
                  "--format=%i|%j|%T|%Z"], check=True, capture_output=True, text=True, timeout=30
        ).stdout
        active = defaultdict(list)
        unknown = []
        for line in raw.splitlines():
            ident, job_name, state, directory = line.strip().split("|", maxsplit=3)
            if state in TERMINAL:
                continue
            same_dir = Path(directory).resolve() == workdir
            if ident == job_id and (job_name != name or not same_dir):
                raise ValueError(f"Slurm job {job_id} belongs to a different name or directory.")
            if same_dir and job_name in names and (job_name != name or ident == job_id):
                if not re.fullmatch(r"[1-9]\d*(_\d+)?", ident):
                    raise ValueError(f"Unrecognised Slurm job ID {ident}")
                active[job_name].append(ident)
            elif same_dir or (job_name in names and job_name != name):
                unknown.append(ident)
        if not active:
            if unknown:
                raise ValueError(f"Other jobs share the workflow directory. Check {unknown}.")
            quiet += 1
            if quiet == 2:
                LOGGER.info("Controller %s and its workers have left the queue.", job_id)
                return
        else:
            quiet = 0
            for job_name in sorted(active, key=lambda item: item != name):
                ids = sorted(set(active[job_name]).difference(sent))
                if ids:
                    LOGGER.info("Cancelling %s for this run: %s", job_name, " ".join(ids))
                    result = subprocess.run(
                        args=["scancel", "--user", user, "--name", job_name, *ids],
                        capture_output=True, text=True, timeout=45,
                    )
                    if result.returncode and "invalid job id" not in result.stderr.lower():
                        raise ValueError(f"Slurm cancellation failed: {result.stderr.strip()}")
                    if result.returncode == 0:
                        sent.update(ids)
        time.sleep(5)
    raise TimeoutError(f"Slurm is still draining run {job_id}. Retry replace.")


def verify_catalogue(*, config: WorkflowConfig) -> Path:
    """Verify the frozen catalogue against every Stage 06 hit and report observed counts.

    Args:
        config: Replacement workflow configuration.

    Returns:
        Published TSV giving hit and distinct protein counts per accepted entry.

    Raises:
        ValueError: If a recorded match, family or role disagrees with the catalogue.
        OSError: If the frozen catalogue or stage outputs cannot be read.
        duckdb.Error: If the hit table lacks the expected columns.
    """
    path = config.resources.e3_domain_catalogue
    if path is None or sha256_file(path=path) != CATALOGUE_DIGEST:
        raise ValueError("The run configuration does not select the approved 37-entry catalogue.")
    entries = load_domain_catalogue(path=path)
    hits = config.run_root / "06_domains/tables/domain_hits.parquet"
    with duckdb.connect() as db:
        db.execute("CREATE TABLE accepted (id VARCHAR PRIMARY KEY, family VARCHAR, role VARCHAR)")
        db.executemany("INSERT INTO accepted VALUES (?, ?, ?)",
                       [(k, v["e3_family"], v["evidence_role"]) for k, v in entries.items()])
        db.read_parquet(str(hits.resolve(strict=True))).create_view("hits")
        db.execute("""
            CREATE TEMP TABLE checked AS
            SELECT h.member_accession, coalesce(d.id, i.id) AS expected,
                   CAST(h.catalogue_match AS BOOLEAN) IS DISTINCT FROM
                       (coalesce(d.id, i.id) IS NOT NULL)
                   OR coalesce(h.e3_family, '') != coalesce(d.family, i.family, '')
                   OR coalesce(h.evidence_role, '') != coalesce(d.role, i.role, '') AS mismatch
            FROM hits h
            LEFT JOIN accepted d ON d.id = split_part(h.entry_accession, '.', 1)
            LEFT JOIN accepted i ON i.id = split_part(h.integrated_interpro_accession, '.', 1)
        """)
        bad, matched = db.execute(
            "SELECT count(*) FILTER (WHERE mismatch), count(expected) FROM checked"
        ).fetchone()
        if bad or not matched:
            raise ValueError(f"Stage 06 verification found {bad} mismatches and {matched} matches.")
        rows = db.execute("""
            SELECT a.id, a.family, a.role, count(c.expected), count(DISTINCT c.member_accession)
            FROM accepted a LEFT JOIN checked c ON c.expected=a.id
            GROUP BY a.id, a.family, a.role ORDER BY a.id
        """).fetchall()
        ibr = db.execute("""
            WITH positions AS (
                SELECT DISTINCT cluster_id, primary_group_id, species_column, member_accession,
                       split_part(entry_accession, '.', 1) AS entry_accession,
                       split_part(integrated_interpro_accession, '.', 1) AS integrated_accession,
                       location_start, location_end FROM hits
            ), triad AS (
                SELECT DISTINCT member_accession, species_column FROM positions
                WHERE entry_accession='IPR044066' OR integrated_accession='IPR044066'
            )
            SELECT p.*, CASE WHEN t.member_accession IS NULL THEN 'INSPECT_RBR_ARCHITECTURE'
                             ELSE 'TRIAD_ANNOTATED' END AS architecture
            FROM positions p LEFT JOIN triad t USING (member_accession, species_column)
            WHERE p.entry_accession IN ('PF01485','PF22191','IPR002867')
               OR p.integrated_accession='IPR002867'
            ORDER BY p.cluster_id, p.primary_group_id, p.species_column, p.member_accession,
                     p.location_start, p.location_end, p.entry_accession, p.integrated_accession
        """).fetchall()
    report = config.run_root / "qc" / "expanded_domain_catalogue.tsv"
    fields = ("entry_accession", "e3_family", "evidence_role", "hit_rows", "distinct_accessions")
    write_tsv(path=report, columns=fields, rows=[dict(zip(fields, row)) for row in rows])
    ibr_fields = ("cluster_id", "primary_group_id", "species", "member_accession", "entry",
                  "integrated_entry", "start", "end", "architecture")
    write_tsv(path=report.with_name("rbr_architecture_review.tsv"), columns=ibr_fields,
              rows=[dict(zip(ibr_fields, row)) for row in ibr])
    LOGGER.info("Verified %d accepted domain hit rows. Report %s", matched, report)
    return report


def main(*, argv: Sequence[str] | None = None) -> int:
    """Run one named deployment operation.

    Args:
        argv: Named command-line options, or process arguments when omitted.

    Returns:
        Zero on success and one if the operation stopped before completion.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=["prepare", "stop", "verify"], required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--catalogue", type=Path)
    parser.add_argument("--workflow", type=Path)
    parser.add_argument("--controller-id")
    parser.add_argument("--expression-threads", type=int, default=DUNDEE_EXPRESSION_THREADS)
    parser.add_argument("--expression-memory-mb", type=int, default=DUNDEE_EXPRESSION_MEMORY_MB)
    parser.add_argument("--expression-runtime-minutes", type=int,
                        default=DUNDEE_EXPRESSION_RUNTIME_MINUTES)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.action == "prepare":
            if args.output is None or args.catalogue is None:
                parser.error("prepare requires --output and --catalogue")
            prepare_replacement(source=args.config, output=args.output, catalogue=args.catalogue,
                                expression_threads=args.expression_threads,
                                expression_memory_mb=args.expression_memory_mb,
                                expression_runtime_minutes=args.expression_runtime_minutes)
        elif args.action == "verify":
            verify_catalogue(config=load_config(path=args.config))
        else:
            if args.workflow is None or args.controller_id is None:
                parser.error("stop requires --workflow and --controller-id")
            stop_previous(config=load_config(path=args.config), workflow=args.workflow,
                          job_id=args.controller_id)
    except (OSError, ValueError, KeyError, WorkflowError, duckdb.Error,
            subprocess.SubprocessError) as exc:
        LOGGER.error("Replacement stopped. %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
