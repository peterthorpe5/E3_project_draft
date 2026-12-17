"""Make verified recovered TPM available to read-only expression views for one session."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import logging
from zipfile import ZipFile

import duckdb
import numpy as np
import pandas as pd

from e3app.data import list_relations, relation_columns
from e3app.evidence_inspector import CONTEXT, MAPPING, SUMMARY

LOG = logging.getLogger(__name__)
KEYS = ("primary_group_id", "species_column", "member_accession")
STATE = "e3_tpm_session"
FOCUS = "e3_tpm_focus"
STAMP = "e3_tpm_stamp"


@dataclass(frozen=True, kw_only=True)
class Recovery:
    """Hold one HOG's verified context rows and source fingerprint."""

    hog: str
    digest: str
    rows: pd.DataFrame


def tissue_label(*, kind: str, study: str, label: str) -> str:
    """Extract a tissue only from a known study design, retaining the full label elsewhere.

    Args:
        kind: Catalogue parser for this source.
        study: Experiment accession.
        label: Complete context supplied by the download.

    Returns:
        Tissue or sample description where the design identifies one, otherwise blank.
    """
    parts = [part.strip() for part in label.split(";")]
    if study == "E-MTAB-4484" and len(parts) == 2:
        return parts[1]
    if study == "E-MTAB-8628" and len(parts) == 3:
        return parts[1]
    if study in {"E-MTAB-552", "E-MTAB-4812", "E-GEOD-81077", "E-MTAB-2037"}:
        return label
    return {"leaf": "leaf", "root": "hairy root", "seed": "seed", "moss": "seedling"}.get(
        kind, ""
    )


def recovery_rows(*, hog: str, archive: bytes) -> Recovery:
    """Validate an internal recovery archive and project its measured genes onto accessions.

    Args:
        hog: Identifier submitted to the downloader.
        archive: ZIP returned by the app's own downloader for the active release.

    Returns:
        One context per measured accession and study group. Two accessions can share a gene.

    Raises:
        ValueError: A checksum, link, measurement or reported denominator is inconsistent.
    """
    with ZipFile(BytesIO(archive)) as bundle:
        run = json.loads(bundle.read("run.json"))
        if run["hog"] != hog or run["status"] != "complete" or run["mode"] != "public_tpm":
            raise ValueError("The recovery does not belong to this HOG.")
        tables = {}
        for name in ("recovery.tsv", "contexts.tsv", "sources_used.tsv", "members.tsv"):
            payload = bundle.read(name)
            if sha256(payload).hexdigest() != run["files"][name]:
                raise ValueError(f"Invalid recovery checksum for {name}.")
            tables[name] = pd.read_csv(
                BytesIO(payload), sep="\t", dtype=str, keep_default_na=False
            )
    report = tables["recovery.tsv"]
    measured = report.loc[report["status"].eq("MEASURED")].copy()
    contexts = tables["contexts.tsv"]
    ids = ["species", "accession"]
    if (
        len(measured) != run["measured"]
        or measured.empty
        or report.duplicated(ids).any()
        or measured[ids + ["gene"]].eq("").any().any()
        or len(contexts) != run["new_locus_contexts"]
        or contexts.duplicated(["species", "gene", "study", "group"]).any()
    ):
        raise ValueError("Incomplete or duplicated measured TPM evidence.")
    sources = tables["sources_used.tsv"]
    sources = sources.loc[sources["kind"].isin(["atlas", "seed", "leaf", "root", "moss"])]
    contexts = contexts.merge(
        sources[["species", "study", "kind"]], on=["species", "study"], validate="many_to_one"
    )
    data = measured.merge(contexts, on=["species", "gene"])
    expected = measured.set_index(ids)["measured_contexts"].astype(int).sort_index()
    counts = data.groupby(ids).size()
    if not expected.equals(counts) or len(contexts) != run["new_locus_contexts"]:
        raise ValueError("Missing recovery study or inconsistent member counts.")
    values = pd.to_numeric(data["median_tpm"], errors="raise").astype(float)
    if not np.isfinite(values).all() or values.lt(0).any():
        raise ValueError("TPM values must be finite and non-negative.")
    tissues = [
        tissue_label(kind=r.kind, study=r.study, label=r.context)
        for r in data.itertuples(index=False)
    ]
    rows = pd.DataFrame(
        {
            "primary_group_id": hog,
            "primary_group_type": "HIERARCHICAL_ORTHOGROUP",
            "species_column": data["species"],
            "member_accession": data["accession"],
            "member_identifier": data["accession"],
            "gene_id": data["gene"],
            "experiment_accession": data["study"],
            "sample_or_condition": data["group"],
            "expression_unit": "TPM",
            "expression_value_statistic": "median",
            "expression_value": values,
            "expression_median": values,
            "expression_positive": values.ge(float(run["cutoff_tpm"])),
            "expression_context": data["context"],
            "condition": data["context"],
            "atlas_group_label": data["context"].where(data["kind"].eq("atlas"), ""),
            "assay_ids": data["assays"],
            "assay_count": data["n_assays"].astype(int),
            "organism_part": tissues,
            "metadata_status": [
                "MAPPED_WITH_TISSUE" if t else "MAPPED_WITHOUT_TISSUE" for t in tissues
            ],
            "tpm_origin": "Recovered",
            "tpm_source": np.where(data["kind"].eq("atlas"), "Expression Atlas", "GEO"),
            "recovery_method": data["match"],
        }
    )
    return Recovery(hog=hog, rows=rows, digest=sha256(archive).hexdigest())


_CONTEXT = 'SELECT * FROM "e3.tpm.rows"'
_SUMMARY = """
SELECT primary_group_id, primary_group_type, species_column, member_accession,
       member_identifier, gene_id, tpm_origin, 'MAPPED_UNIQUE' AS mapping_status,
       string_agg(DISTINCT tpm_source, ' + ' ORDER BY tpm_source) AS tpm_source,
       count(DISTINCT experiment_accession) AS experiment_count,
       'TPM' AS selected_expression_units, 1 AS expression_unit_count,
       count(*) AS context_count, count(*) AS tpm_context_count,
       count(*) FILTER (WHERE expression_positive) AS positive_context_count,
       avg(expression_positive::INT) AS positive_context_fraction,
       min(expression_value) AS minimum_context_expression_value,
       median(expression_value) AS median_expression_value,
       max(expression_value) AS maximum_expression_value,
       avg(expression_positive::INT) >= 0.5 AS broad_expression_supported,
       CASE WHEN avg(expression_positive::INT) >= 0.5 THEN 'BROAD_EXPRESSION_SUPPORTED'
            ELSE 'LIMITED_OR_ZERO_EXPRESSION' END AS evidence_status
FROM "e3.tpm.rows" GROUP BY ALL
"""
_MAPPING = """
SELECT DISTINCT primary_group_id, primary_group_type, member_accession, member_identifier,
       species_column, 'MAPPED_UNIQUE' AS mapping_status, 1 AS matched_gene_count,
       gene_id AS matched_gene_ids, recovery_method AS reason, tpm_origin
FROM "e3.tpm.rows"
"""


def attach_recoveries(*, connection: duckdb.DuckDBPyConnection, items: list[Recovery]) -> None:
    """Overlay expression relations for one fresh, read-only DuckDB connection.

    Args:
        connection: Per-render connection, closed at the end of this Streamlit run.
        items: Latest successful recovery per HOG for this exact release.

    Raises:
        ValueError: Conflicting accessions, duplicate groups or incompatible schemas.
        duckdb.Error: An unexpected release schema prevents creating the temporary views.
    """
    if not items:
        return
    if len({r.hog for r in items}) != len(items):
        raise ValueError("Expected a single recovery per HOG.")
    original = set(list_relations(connection))
    # Fully qualify base tables so a temporary view cannot resolve itself recursively.
    catalog = connection.execute("SELECT current_database()").fetchone()[0].replace('"', '""')
    base = f'"{catalog}".main.'
    additions = pd.concat([r.rows for r in items], ignore_index=True)
    connection.register("e3.tpm.incoming", additions)
    conditions = []
    statements = []
    for table, query in ((CONTEXT, _CONTEXT), (SUMMARY, _SUMMARY), (MAPPING, _MAPPING)):
        if table in original:
            columns = set(relation_columns(connection, table))
            if "tpm_origin" in columns:
                raise ValueError("This release already has a TPM overlay.")
            keys = [k for k in KEYS if k in columns]
            if not {"member_accession", "species_column"}.issubset(keys):
                raise ValueError(f"Cannot identify members of {table}.")
            match = " AND ".join(f"r.{k} = n.{k}" for k in keys)
            original_sql = f'SELECT r.*, \'Release\' AS tpm_origin FROM {base}"{table}" r'
            if table == CONTEXT and "expression_value" in columns:
                tpm = "AND upper(r.expression_unit) = 'TPM'" if "expression_unit" in columns else ""
                conditions.append(
                    f'NOT EXISTS (SELECT 1 FROM {base}"{table}" r WHERE {match} '
                    f"AND isfinite(try_cast(r.expression_value AS DOUBLE)) {tpm})"
                )
            elif "mapping_status" in columns:
                conditions.append(
                    f'NOT EXISTS (SELECT 1 FROM {base}"{table}" r WHERE {match} '
                    "AND r.mapping_status = 'AMBIGUOUS')"
                )
                # Retain any measured non-TPM summary as a separate, labelled record.
                keep = (
                    "coalesce(r.context_count, 0) > 0 OR "
                    if table == SUMMARY and "context_count" in columns else ""
                )
                original_sql += (
                    f' WHERE {keep}NOT EXISTS (SELECT 1 FROM "e3.tpm.rows" n WHERE {match})'
                )
            query = f"{query} UNION ALL BY NAME {original_sql}"
        statements.append(f'CREATE TEMP VIEW "{table}" AS {query}')
    where = " AND ".join(conditions) or "true"
    connection.execute("BEGIN")
    try:
        connection.execute(
            'CREATE TEMP TABLE "e3.tpm.rows" AS SELECT n.* FROM "e3.tpm.incoming" n '
            f"WHERE {where}"
        )
        retained = connection.execute('SELECT count(*) FROM "e3.tpm.rows"').fetchone()[0]
        if retained != len(additions):
            raise ValueError("Release TPM or ambiguous mappings conflict with this recovery.")
        for statement in statements:
            connection.execute(statement)
        connection.execute("COMMIT")
    except (duckdb.Error, ValueError):
        connection.execute("ROLLBACK")
        raise
    finally:
        connection.unregister("e3.tpm.incoming")
    LOG.info("Showing %d recovered member-context values in %d HOGs", retained, len(items))
