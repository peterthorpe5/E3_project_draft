"""Prepare and verify a separate Dundee full-resource build with RNA-seq and CULT evidence."""

from __future__ import annotations

import argparse
from dataclasses import replace
import logging
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Sequence

import duckdb
import yaml

from e3workflow.config import (
    DEFAULT_MINIMUM_EXPRESSION_VALUE, ExpressionAnalysisConfig, load_config,
)
from e3workflow.errors import StageError, WorkflowError
from e3workflow.io_utils import write_tsv
from e3workflow.resources import EXPRESSION_RESOURCE_TYPES, read_resource_manifest
from e3workflow.production import load_domain_catalogue
from e3workflow.tabular import quote_identifier

LOGGER = logging.getLogger(__name__)
DUNDEE_EXPRESSION_THREADS = 8
DUNDEE_EXPRESSION_MEMORY_MB = 256000
DUNDEE_EXPRESSION_RUNTIME_MINUTES = 1440
AUDIT = "qc/full_release_relations.tsv"
CONTEXT = "candidate_expression_context_summary"
EXPECTED = (
    "hierarchical_membership",
    "orthogroup_membership",
    "candidate_group_member_sequences",
    "candidate_identifier_aliases",
    "candidate_expression_mapping",
    "candidate_expression_summary",
    CONTEXT,
    "domain_hits",
    "domain_summary",
    "prestructure_ranking",
    "evolutionary_candidate_group_ranking",
    "final_evolutionary_candidate_prioritisation",
    "final_evolutionary_group_cluster_contributors",
    "ranked_member_pockets",
    "ranked_pocket_sequence_coordinates",
    "structural_alignments",
    "structural_pocket_sensitivity_group_summary",
    "structural_pocket_sensitivity_member_summary",
    "structural_pocket_sensitivity_comparisons",
    "structural_pocket_sensitivity_residue_matches",
    "resource_relation_catalog",
)


def prepare_full_release(
    *,
    source: Path,
    output: Path,
    run_name: str,
    catalogue: Path,
    expression_manifest: Path | None = None,
    with_human_review: bool = False,
    minimum_expression_value: float | None = None,
    expression_threads: int = DUNDEE_EXPRESSION_THREADS,
    expression_memory_mb: int = DUNDEE_EXPRESSION_MEMORY_MB,
    expression_runtime_minutes: int = DUNDEE_EXPRESSION_RUNTIME_MINUTES,
) -> Path:
    """Prepare a fresh sibling run with re-derived domains, RNA-seq and ranks.

    Args:
        source: Production All-1972 configuration from the Dundee runs directory.
        output: Unused YAML path beside the source, retaining relative input paths.
        run_name: Unique new workflow run name.
        catalogue: Updated E3 domain catalogue including the CULT entry.
        expression_manifest: Optional Atlas manifest with expression and tissue metadata.
        with_human_review: Build both review bundles with this run as their parent.
        minimum_expression_value: Positive expression cutoff. By default preserve a positive
            source cutoff or restore the production default for a legacy zero-cutoff source.
        expression_threads: Worker CPU threads for deriving the complete Atlas evidence.
        expression_memory_mb: Worker memory request for Stage 07 in MB.
        expression_runtime_minutes: Stage 07 wall-time limit in minutes.

    Returns:
        Validated new immutable YAML path.

    Raises:
        ValueError: If inputs cannot define a full resource with tissue-level evidence.
        OSError: If an input is unreadable or the destination already exists.
    """
    source, output = source.resolve(strict=True), output.resolve()
    old = load_config(path=source)
    cutoff = minimum_expression_value
    if cutoff is None:
        cutoff = (old.analysis.expression.minimum_expression_value
                  or DEFAULT_MINIMUM_EXPRESSION_VALUE)
    policy = replace(old.analysis.expression, minimum_expression_value=cutoff)
    policy.validate_for_scoring()
    if old.mode != "production" or source.parent != output.parent or source == output:
        raise ValueError("Use a new YAML beside the existing production configuration.")
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}", run_name)
        or run_name == old.run_name
        or (old.output_root / run_name).exists()
    ):
        raise ValueError("Choose a new, unused run directory name.")
    if "IPR034750" not in load_domain_catalogue(path=catalogue):
        raise ValueError("The selected E3 domain catalogue lacks the CULT entry IPR034750.")
    manifest = expression_manifest or old.resources.expression_manifest
    if not manifest or not manifest.is_file():
        raise ValueError("Provide the Dundee Expression Atlas resource manifest.")
    rows = read_resource_manifest(
        path=manifest, allowed_resource_types=EXPRESSION_RESOURCE_TYPES, verify_checksums=False
    )
    types = {str(r.get("resource_type", "")) for r in rows}
    if not {"atlas_expression_long", "atlas_sample_metadata_wide"}.issubset(types):
        raise ValueError("The Atlas manifest needs expression matrices and wide sample metadata.")
    data = yaml.safe_load(source.read_text(encoding="utf-8"))
    data["analysis"].setdefault("expression", {})["minimum_expression_value"] = cutoff
    budget = {
        "threads": expression_threads, "memory_mb": expression_memory_mb,
        "runtime_minutes": expression_runtime_minutes,
    }
    for key, value in budget.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"Expression {key} must be a positive integer.")
    data["stages"]["07_expression"].update(budget)
    data["run"]["name"] = run_name
    data["inputs"].update(
        e3_domain_catalogue=str(catalogue.resolve(strict=True)),
        expression_manifest=str(manifest.resolve(strict=True)),
    )
    data["analysis"]["prioritisation"]["structure_group_limit"] = max(
        1972, old.analysis.prioritisation.structure_group_limit
    )
    extension = data.get("human_plant_extension", {})
    if with_human_review or extension.get("enabled"):
        component = old.analysis.ligandability.component_config
        if not component and not extension.get("ligandability_component_config"):
            raise ValueError(
                "A ligandability component configuration is required for both reviews."
            )
        extension.setdefault("ligandability_component_config", str(component))
        extension.setdefault("review_limit", 200)
        extension.update(
            enabled=True,
            parent_workflow_config=str(output),
            output_root=str(old.output_root / run_name / "human_plant_structural_extension"),
        )
        data["human_plant_extension"] = extension
    for name, mode in (
        ("06_domains", "download"),
        ("07_expression", "derive"),
        ("08_shortlist_gate", "derive"),
        ("09_ligandability", "generate"),
        ("09b_structural_alignment", "generate"),
        ("10_integrated_resource", "derive"),
        ("11_app_ready", "derive"),
    ):
        stage = data["stages"][name]
        if not stage.get("enabled"):
            raise ValueError(f"The source full-run configuration must enable {name}.")
        stage["evidence_mode"] = "generate" if stage.get("command") else mode
    for stage, extra in (
        ("07_expression", "tables/candidate_expression_context_summary.parquet"),
        ("10_integrated_resource", AUDIT),
    ):
        outputs = data["stages"][stage]["expected_outputs"]
        if extra not in outputs:
            outputs.append(extra)
    with NamedTemporaryFile(
        dir=output.parent, suffix=".yaml", mode="w", encoding="utf-8", delete=False
    ) as handle:
        temporary = Path(handle.name)
    try:
        temporary.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        load_config(path=temporary)
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    LOGGER.info("Prepared %s. Derive Stage 07 using expression >= %s and breadth >= %s.",
                output, cutoff, policy.broad_positive_fraction)
    return output


def relation_inventory(*, connection: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Read the exact row count of every main-schema table and view.

    Args:
        connection: Open integrated release.

    Returns:
        Published names and exact counts including empty relations.
    """
    names = connection.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='main' "
        "ORDER BY table_name"
    ).fetchall()
    return {
        name: connection.execute(f"SELECT count(*) FROM {quote_identifier(name)}").fetchone()[0]
        for (name,) in names
    }


def audit_full_release(
    *, connection: duckdb.DuckDBPyConnection, report: Path, baseline: Path | None = None,
    expression_policy: ExpressionAnalysisConfig | None = None,
) -> None:
    """Audit release completeness, RNA-seq and catalogue application before hand-off.

    Args:
        connection: New resource, read-only for this audit.
        report: Destination for relation inventory and validation failures.
        baseline: Optional previous database. Previously populated tables must be retained.
        expression_policy: If supplied, check each exported context against this scoring rule.

    Raises:
        StageError: If required evidence or data from the previous release are missing.
    """
    current = relation_inventory(connection=connection)
    previous = {}
    group_table = "final_evolutionary_candidate_prioritisation"
    pre_table = "evolutionary_candidate_group_ranking"
    previous_groups = set()
    previous_columns = {}
    if baseline is not None:
        with duckdb.connect(str(baseline.resolve(strict=True)), read_only=True) as old:
            previous = relation_inventory(connection=old)
            if group_table in previous:
                previous_groups = set(
                    old.execute(
                        f"SELECT DISTINCT evolutionary_group_key FROM {group_table}"
                    ).fetchall()
                )
            for name, column in old.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema='main'"
            ).fetchall():
                previous_columns.setdefault(name, set()).add(column)
    declared = set()
    if "resource_relation_catalog" in current:
        declared.update(
            row[0]
            for row in connection.execute(
                "SELECT relation_name FROM resource_relation_catalog"
            ).fetchall()
        )
    checks = []
    for name in sorted(set(current) | set(previous) | set(EXPECTED) | declared):
        count = current.get(name)
        status = "present"
        if count is None:
            status = "missing"
        elif count == 0:
            status = "lost records" if previous.get(name, 0) else "empty"
        elif previous.get(name, 0) > count:
            status = "fewer rows"
        checks.append(
            {
                "relation": name,
                "rows": count,
                "previous_rows": previous.get(name),
                "status": status,
            }
        )
    failed = [row["relation"] for row in checks if row["status"] in {"missing", "lost records"}]
    for name in (
        "hierarchical_membership",
        "orthogroup_membership",
        "candidate_group_member_sequences",
        "candidate_evidence",
    ):
        if name in previous and current.get(name, 0) < previous[name]:
            failed.append(f"{name} lost members or discovery records")
    columns = {}
    for name, column in connection.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='main'"
    ).fetchall():
        columns.setdefault(name, set()).add(column)
    for name, old_fields in previous_columns.items():
        missing = sorted(old_fields - columns.get(name, set()))
        if name in current and missing:
            failed.append(f"{name} missing columns {', '.join(missing)}")
            checks.append(
                dict(
                    relation=f"{name} columns",
                    rows=None,
                    previous_rows=None,
                    status="missing " + ", ".join(missing),
                )
            )
    if group_table in current and pre_table in current:
        groups = set(
            connection.execute(
                f"SELECT DISTINCT evolutionary_group_key FROM {group_table}"
            ).fetchall()
        )
        expected = set(
            connection.execute(
                f"SELECT DISTINCT evolutionary_group_key FROM {pre_table}"
            ).fetchall()
        )
        missing = (expected | previous_groups) - groups
        extra = groups - expected
        checks.append(
            dict(
                relation="group_identity_coverage",
                rows=len(groups),
                previous_rows=len(previous_groups) if baseline else None,
                status=f"{len(missing)} missing, {len(extra)} unlinked",
            )
        )
        if missing or extra or not expected:
            failed.append("full group identity coverage")
    if CONTEXT in current:
        if expression_policy is not None:
            expression_policy.validate_for_scoring()
            if "expression_positive" not in columns[CONTEXT]:
                failed.append("missing expression_positive flag")
            else:
                mismatches = connection.execute(
                    f"SELECT count(*) FROM {CONTEXT} WHERE expression_positive IS DISTINCT FROM "
                    "(expression_value >= ?)", [expression_policy.minimum_expression_value],
                ).fetchone()[0]
                checks.append(dict(relation="expression_context_flag_disagreements",
                                   rows=mismatches, previous_rows=None,
                                   status="mismatch" if mismatches else "verified"))
                if mismatches:
                    failed.append("expression context flags disagree with the configured cutoff")
        tissues = connection.execute(
            f"SELECT count(*) FROM {CONTEXT} WHERE expression_value IS NOT NULL "
            "AND nullif(trim(organism_part), '') IS NOT NULL AND "
            "metadata_status='MAPPED_WITH_TISSUE'"
        ).fetchone()[0]
        checks.append(
            dict(
                relation="measured_tissue_rows",
                rows=tissues,
                previous_rows=None,
                status="present" if tissues else "missing",
            )
        )
        if not tissues:
            failed.append("measured tissue rows")
    if "domain_hits" in current:
        hits, accepted = connection.execute(
            "SELECT count(*), count(*) FILTER (WHERE catalogue_match AND "
            "evidence_role='substrate_receptor_support') FROM domain_hits WHERE "
            "entry_accession='IPR034750' OR integrated_interpro_accession='IPR034750'"
        ).fetchone()
        checks.append(
            dict(
                relation="CULT_hits_receiving_domain_credit",
                rows=accepted,
                previous_rows=None,
                status=f"{accepted} of {hits}",
            )
        )
        if not hits or accepted != hits:
            failed.append("CULT domain classification")
    if {"domain_hits", "domain_summary", group_table} <= current.keys():
        supported = connection.execute(
            "SELECT count(*) FROM domain_hits h JOIN domain_summary s "
            "USING (cluster_id, primary_group_id, member_accession, species_column) "
            "WHERE h.primary_group_id=? AND h.member_accession=? "
            "AND (h.entry_accession='IPR034750' OR h.integrated_interpro_accession='IPR034750') "
            "AND h.catalogue_match AND h.evidence_role='substrate_receptor_support' "
            "AND s.domain_support_status='SUPPORTED'",
            ["N0.HOG0003902", "Q5E916"],
        ).fetchone()[0]
        credited = connection.execute(
            f"SELECT count(*) FROM {group_table} WHERE primary_group_id=? "
            "AND domain_supported_species_count > 0",
            ["N0.HOG0003902"],
        ).fetchone()[0]
        status = "present" if supported and credited else "missing"
        checks.append(
            dict(
                relation="Q5E916_CULT_credit_in_member_and_HOG",
                rows=supported,
                previous_rows=None,
                status=status,
            )
        )
        if status == "missing":
            failed.append("Q5E916 CULT credit in member and HOG")
    for name in (
        "final_evolutionary_candidate_prioritisation",
        "hierarchical_membership",
        "candidate_expression_mapping",
        "candidate_expression_summary",
        "domain_summary",
        "ranked_member_pockets",
        "structural_alignments",
    ):
        if current.get(name) == 0:
            failed.append(name)
    write_tsv(report, checks, ("relation", "rows", "previous_rows", "status"))
    if failed:
        raise StageError("Incomplete full release: " + ", ".join(failed))
    LOGGER.info("Audited %d relations in the full resource", len(current))


def write_rank_changes(
    *, connection: duckdb.DuckDBPyConnection, baseline: Path, output: Path
) -> None:
    """Write paired ranks and experimental components for every evolutionary group.

    Args:
        connection: Open corrected release after acceptance checks.
        baseline: Previous read-only integrated DuckDB.
        output: Destination TSV. A positive rank gain means the group moved upwards.
    """
    table = "final_evolutionary_candidate_prioritisation"
    fields = (
        "final_evolutionary_rank",
        "prestructure_evolutionary_group_rank",
        "domain_supported_species_count",
        "domain_assessed_species_count",
        "expression_supported_species_count",
        "expression_assessed_species_count",
        "prestructure_score",
        "structural_score",
        "final_score",
    )
    header = (
        "evolutionary_group_key",
        "primary_group_id",
        "final_rank_gain",
        *(f"{field}_{release}" for field in fields for release in ("previous", "corrected")),
    )
    release_rows = []
    with duckdb.connect(str(baseline.resolve(strict=True)), read_only=True) as old:
        for resource in (old, connection):
            cols = {info[0] for info in resource.execute(f"DESCRIBE {table}").fetchall()}
            required = {"evolutionary_group_key", "primary_group_id", "final_evolutionary_rank"}
            if not required <= cols:
                raise StageError("The group rank comparison requires group identity and rank.")
            projections = [field if field in cols else f"NULL AS {field}" for field in fields]
            rows = resource.execute(
                f"SELECT evolutionary_group_key, primary_group_id, "
                f"{', '.join(projections)} FROM {table}"
            ).fetchall()
            release_rows.append({key: (group, *scores) for key, group, *scores in rows})
            if len(release_rows[-1]) != len(rows):
                raise StageError("Duplicate evolutionary group key in the group comparison.")
    prior, corrected = release_rows
    changes = []
    missing = (None,) * (len(fields) + 1)
    for key in sorted(prior.keys() | corrected.keys()):
        before, after = prior.get(key, missing), corrected.get(key, missing)
        gain = before[1] - after[1] if before[1] is not None and after[1] is not None else None
        pairs = (value for pair in zip(before[1:], after[1:], strict=True) for value in pair)
        changes.append(dict(zip(header, (key, after[0] or before[0], gain, *pairs), strict=True)))
    write_tsv(path=output, rows=changes, columns=header)
    LOGGER.info("Compared %d evolutionary groups in %s", len(changes), output)


def main(*, argv: Sequence[str] | None = None) -> int:
    """Prepare or audit a full build using named arguments.

    Args:
        argv: Optional argument list for programmatic invocation.

    Returns:
        Zero for success or two for an invalid or incomplete release.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("prepare")
    for field in ("source", "output", "catalogue"):
        prepare.add_argument(f"--{field}", required=True, type=Path)
    prepare.add_argument("--run-name", required=True)
    prepare.add_argument("--expression-manifest", type=Path)
    prepare.add_argument("--minimum-expression-value", type=float)
    prepare.add_argument("--with-human-review", action="store_true")
    prepare.add_argument("--expression-threads", type=int, default=DUNDEE_EXPRESSION_THREADS)
    prepare.add_argument("--expression-memory-mb", type=int, default=DUNDEE_EXPRESSION_MEMORY_MB)
    prepare.add_argument(
        "--expression-runtime-minutes", type=int, default=DUNDEE_EXPRESSION_RUNTIME_MINUTES,
    )
    audit = actions.add_parser("audit")
    audit.add_argument("--database", required=True, type=Path)
    audit.add_argument("--baseline-database", type=Path)
    audit.add_argument("--report", required=True, type=Path)
    audit.add_argument("--rank-changes", type=Path)
    audit.add_argument("--expression-config", type=Path)
    args = parser.parse_args(args=argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.action == "prepare":
            prepare_full_release(
                source=args.source,
                output=args.output,
                run_name=args.run_name,
                catalogue=args.catalogue,
                expression_manifest=args.expression_manifest,
                minimum_expression_value=args.minimum_expression_value,
                with_human_review=args.with_human_review,
                expression_threads=args.expression_threads,
                expression_memory_mb=args.expression_memory_mb,
                expression_runtime_minutes=args.expression_runtime_minutes,
            )
        else:
            data_paths = {
                path.resolve() for path in (args.database, args.baseline_database) if path
            }
            outputs = [path.resolve() for path in (args.report, args.rank_changes) if path]
            if data_paths.intersection(outputs) or len(set(outputs)) != len(outputs):
                raise ValueError("Choose separate report paths outside the database files.")
            with duckdb.connect(str(args.database.resolve(strict=True)), read_only=True) as conn:
                if args.rank_changes and not args.baseline_database:
                    raise ValueError("A baseline database is required for the rank comparison.")
                audit_full_release(
                    connection=conn, report=args.report, baseline=args.baseline_database,
                    expression_policy=(load_config(path=args.expression_config).analysis.expression
                                       if args.expression_config else None),
                )
                if args.rank_changes:
                    write_rank_changes(
                        connection=conn, baseline=args.baseline_database, output=args.rank_changes
                    )
    except (WorkflowError, ValueError, KeyError, OSError, duckdb.Error, yaml.YAMLError) as exc:
        LOGGER.error("%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
