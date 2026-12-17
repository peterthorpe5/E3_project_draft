"""Exact group ranking and RNA-seq evidence from the connected release."""

from __future__ import annotations

import logging
from typing import Mapping, Sequence

import duckdb
import pandas as pd

from e3app.data import quote_identifier
from e3app.result_queries import ResourceQuery

LOGGER = logging.getLogger(__name__)
Schema = Mapping[str, Sequence[str]]
CONTEXT = "candidate_expression_context_summary"
SUMMARY = "candidate_expression_summary"
MAPPING = "candidate_expression_mapping"
MEMBERSHIP = (
    "hierarchical_membership",
    "orthogroup_membership",
    "candidate_group_member_sequences",
)
RANK_FIELDS = (
    "primary_group_id",
    "lead_cluster_id",
    "cluster_id",
    "contributing_deepclust_cluster_count",
    "prestructure_evolutionary_group_rank",
    "evolutionary_group_rank",
    "final_evolutionary_rank",
    "computational_rank",
    "final_rank",
    "discovery_score",
    "orthology_score",
    "domain_score",
    "expression_score",
    "prestructure_score",
    "structural_score",
    "final_score",
    "target_species_count",
    "target_species_total",
    "mandatory_species_count",
    "mandatory_species_total",
    "mandatory_species_missing",
    "domain_supported_species_count",
    "domain_assessed_species_count",
    "domain_unavailable_species_count",
    "expression_supported_species_count",
    "expression_assessed_species_count",
    "expression_unavailable_species_count",
    "structural_species_fraction",
    "minimum_druggability_score",
    "mean_pocket_overlap_fraction",
    "target_species_missing",
    "domain_supported_species",
    "domain_annotated_negative_species",
    "domain_unavailable_species",
    "expression_supported_species",
    "expression_unavailable_species",
    "contributing_deepclust_cluster_ids",
    "position_rescued_accession_count",
    "sensitivity_group_position_support_fraction",
    "conservation_status",
    "three_dimensional_alignment_status",
    "member_pocket_top_k",
    "sensitivity_group_support_fraction",
    "inclusion_reasons",
    "exclusion_reasons",
    "structural_exclusion_reasons",
    "missing_evidence",
    "recommendation_status",
    "grant_aligned_final_pass",
)


def ranking_evidence(
    *, connection: duckdb.DuckDBPyConnection, schema: Schema, group_id: str
) -> dict[str, pd.DataFrame]:
    """Collect stored components and decisions from group and contributor rows.

    Args:
        connection: Open read-only release.
        schema: Catalogue of the open database.
        group_id: Exact published group ID.

    Returns:
        Non-empty tables keyed by their source, without changing any rank.
    """
    result = {}
    for source in (
        "final_evolutionary_candidate_prioritisation",
        "evolutionary_candidate_group_ranking",
        "prestructure_ranking",
        "final_candidate_prioritisation",
    ):
        columns = schema.get(source, ())
        if "primary_group_id" not in columns:
            continue
        fields = [
            f
            for f in columns
            if f in RANK_FIELDS or (f.startswith("lead_") and f[5:] in RANK_FIELDS)
        ]
        projection = ", ".join(map(quote_identifier, fields))
        where = "upper(trim(primary_group_id)) = upper(?)"
        order = " ORDER BY cluster_id" if "cluster_id" in fields else ""
        frame = connection.execute(
            f"SELECT {projection} FROM {quote_identifier(source)} WHERE {where}{order}",
            [group_id],
        ).fetchdf()
        if not frame.empty:
            result[source] = frame
    LOGGER.info("Read ranking evidence for %s from %d sources", group_id, len(result))
    return result


def scoped_expression(*, schema: Schema, scope: str, term: str) -> dict[str, ResourceQuery]:
    """Build parameterised, exact protein, Atlas gene or group queries.

    Args:
        schema: Current release catalogue.
        scope: Protein, HOG / OG or Atlas gene.
        term: One complete identifier.

    Returns:
        Queries for the available membership, summary, mapping and tissue evidence.
        Cluster repetition is removed from measurements while source audits remain available.
    """
    term = term.strip()
    if not term or len(term) > 500 or scope not in {"Protein", "HOG / OG", "Atlas gene"}:
        return {}
    queries = {}
    group = scope == "HOG / OG"
    members = (
        MEMBERSHIP
        if not term.upper().startswith("OG")
        else (MEMBERSHIP[1], MEMBERSHIP[0], MEMBERSHIP[2])
    )
    member_queries = []
    for relation in members:
        cols = schema.get(relation, ())
        species = next((c for c in ("species", "species_column") if c in cols), None)
        if not species or "group_id" not in cols or scope == "Atlas gene":
            continue
        fields = [f"nullif(trim({quote_identifier(c)}), '')"
                  for c in ("parsed_accession", "member_accession") if c in cols]
        if "raw_identifier" in cols:
            fields.append("CASE WHEN regexp_matches(raw_identifier, '^(sp|tr)\\|', 'i') "
                          "THEN split_part(raw_identifier, '|', 2) ELSE raw_identifier END")
        if not fields:
            continue
        acc = "coalesce(" + ", ".join(fields) + ")"
        match = "group_id" if group else acc
        member_queries.append(
            f"SELECT DISTINCT {quote_identifier(species)} AS species_column, "
            f"{acc} AS member_accession FROM {quote_identifier(relation)} "
            f"WHERE upper(trim({match})) = upper(?)"
        )
    if member_queries:
        queries["members"] = ResourceQuery(
            name="members",
            sql=" UNION ".join(member_queries),
            parameters=(term,) * len(member_queries),
        )
    for source in (SUMMARY, MAPPING, CONTEXT):
        cols = schema.get(source, ())
        if not {"member_accession", "species_column"}.issubset(cols):
            continue
        fields = (
            ("primary_group_id", "group_id", "hog_id")
            if group
            else ("gene_id",)
            if scope == "Atlas gene"
            else ("member_accession",)
        )
        predicates = [
            f"upper(trim({quote_identifier(c)})) = upper(?)" for c in fields if c in cols
        ]
        parameters = [term] * len(predicates)
        if scope == "Atlas gene" and source == MAPPING and "matched_gene_ids" in cols:
            predicates.append(
                "list_contains(list_transform(string_split("
                "upper(matched_gene_ids), ';'), x -> trim(x)), upper(?))"
            )
            parameters.append(term)
        if group and "members" in queries:
            membership = queries["members"]
            predicates.append("(species_column, member_accession) IN (" + membership.sql + ")")
            parameters.extend(membership.parameters)
        if not predicates:
            continue
        columns = [
            c
            for c in cols
            if source != CONTEXT
            or c
            not in {"cluster_id", "primary_group_id", "primary_group_type", "member_identifier"}
        ]
        if "tpm_origin" in columns:
            leading = [k for k in ("tpm_origin", "tpm_source") if k in columns]
            columns = leading + [k for k in columns if k not in leading]
        projection = ", ".join(map(quote_identifier, columns))
        queries[source] = ResourceQuery(
            name=source,
            parameters=tuple(parameters),
            sql=f"SELECT DISTINCT {projection} FROM {quote_identifier(source)} "
            f"WHERE ({' OR '.join(predicates)})"
            + (" ORDER BY tpm_origin, species_column, member_accession" if "tpm_origin" in cols
               else ""),
        )
    return queries


def expression_distribution(
    *, connection: duckdb.DuckDBPyConnection, queries: Mapping[str, ResourceQuery], schema: Schema
) -> pd.DataFrame:
    """Count distinct member proteins with each evidence type per species.

    Args:
        connection: Open resource.
        queries: Exact-scope queries from scoped_expression.
        schema: Current release catalogue.

    Returns:
        Coverage counts independently of the preview limit or contributing cluster count.
    """
    pieces, parameters = [], []
    for source, query in queries.items():
        columns = schema.get(source, ())
        mapped = (
            "mapping_status = 'MAPPED_UNIQUE'"
            if "mapping_status" in columns
            else "TRUE"
            if source == CONTEXT
            else "FALSE"
        )
        measured = "FALSE"
        if source == CONTEXT and "expression_value" in columns:
            measured = "isfinite(expression_value)"
        elif source == SUMMARY and "context_count" in columns:
            measured = "context_count > 0 AND " + mapped
        elif source == SUMMARY and "broad_expression_supported" in columns:
            measured = "broad_expression_supported IS TRUE AND " + mapped
        broad = (
            "broad_expression_supported IS TRUE AND " + measured
            if "broad_expression_supported" in columns
            else "FALSE"
        )
        pieces.append(
            "SELECT species_column, upper(trim(member_accession)) AS accession, "
            f"({mapped}) AS mapped, ({measured}) AS measured, ({broad}) AS broad "
            f"FROM ({query.sql}) AS scoped"
        )
        parameters.extend(query.parameters)
    if not pieces:
        return pd.DataFrame()
    return connection.execute(
        "WITH evidence AS (" + " UNION ALL ".join(pieces) + ") SELECT species_column AS species, "
        "count(DISTINCT accession) AS recorded_proteins, "
        "count(DISTINCT accession) FILTER (WHERE mapped) AS uniquely_mapped, "
        "count(DISTINCT accession) FILTER (WHERE measured) AS measured_proteins, "
        "count(DISTINCT accession) - count(DISTINCT accession) FILTER (WHERE measured) "
        "AS without_measurements, count(DISTINCT accession) FILTER (WHERE broad) AS broad_support "
        "FROM evidence WHERE nullif(accession, '') IS NOT NULL GROUP BY 1 ORDER BY 1",
        parameters,
    ).fetchdf()


def atlas_context_query(
    *, connection: duckdb.DuckDBPyConnection, mappings: pd.DataFrame
) -> ResourceQuery:
    """Link uniquely mapped member genes to a configured raw Atlas sidecar.

    Args:
        connection: Separate read-only Atlas connection with its Parquet paths available.
        mappings: Species, protein and gene rows from the integrated unique mappings.

    Returns:
        Complete RNA-seq measurements on the registered mapping, with units and provenance.
    """
    connection.register("e3_scoped_genes", mappings.drop_duplicates())
    return ResourceQuery(
        name="raw_atlas_tissue_measurements",
        sql="SELECT m.member_accession, e.* FROM atlas_expression_with_sample_metadata e "
        "JOIN e3_scoped_genes m ON upper(trim(e.species_column))=upper(trim(m.species_column)) "
        "AND upper(trim(e.gene_id))=upper(trim(m.gene_id))",
        parameters=(),
    )


def member_rank_evidence(
    *, connection: duckdb.DuckDBPyConnection, schema: Schema, group_id: str, accession: str
) -> dict[str, pd.DataFrame]:
    """Trace an exact member within its group through domains, expression and pocket selection.

    Args:
        connection: Current release.
        schema: Relation catalogue for this resource.
        group_id: Selected group.
        accession: Complete member accession.

    Returns:
        Matching release records retaining original cluster and partner identifiers.
    """
    result = {}
    sources = {
        "domain_hits": ("member_accession",),
        "domain_summary": ("member_accession",),
        SUMMARY: ("member_accession",),
        "structural_representative_selection_audit": ("candidate_accession",),
        "ranked_member_pockets": ("candidate_accession",),
        "structural_pocket_sensitivity_member_summary": (
            "mobile_accession",
            "reference_accession",
        ),
    }
    for source, identifiers in sources.items():
        columns = schema.get(source, ())
        fields = [c for c in identifiers if c in columns]
        if "primary_group_id" not in columns or not fields:
            continue
        where = " OR ".join(f"upper(trim({quote_identifier(c)}))=upper(?)" for c in fields)
        frame = connection.execute(
            f"SELECT DISTINCT * FROM {quote_identifier(source)} WHERE "
            f"upper(trim(primary_group_id))=upper(?) AND ({where})",
            [group_id] + [accession.strip()] * len(fields),
        ).fetchdf()
        if not frame.empty:
            result[source] = frame
    return result


def tissue_profile(
    *,
    connection: duckdb.DuckDBPyConnection,
    query: ResourceQuery,
    study: tuple[str, str, str, str] | None = None,
) -> pd.DataFrame:
    """Summarise tissues within one species, experiment, unit and reported statistic.

    Args:
        connection: Open integrated release.
        query: Exact context query with repeated discovery-cluster rows removed.
        study: Selected species, study, unit and statistic, or None to list choices.

    Returns:
        Available study choices or the tissue-level counts and median across observations.
    """
    fields = (
        "species_column",
        "experiment_accession",
        "expression_unit",
        "expression_value_statistic",
    )
    columns = ", ".join(fields)
    base = f" FROM ({query.sql}) scoped WHERE isfinite(expression_value)"
    if study is None:
        return connection.execute(
            f"SELECT DISTINCT {columns}" + base + " ORDER BY 1, 2, 3, 4",
            query.parameters,
        ).fetchdf()
    where = " AND ".join(f"{field} IS NOT DISTINCT FROM ?" for field in fields)
    return connection.execute(
        "SELECT coalesce(nullif(trim(organism_part), ''), 'Tissue unassigned') AS tissue, "
        "count(DISTINCT member_accession) AS proteins, count(*) AS observations, "
        "median(expression_value) AS median_of_recorded_values"
        + base
        + f" AND {where} GROUP BY 1 ORDER BY 1",
        (*query.parameters, *study),
    ).fetchdf()
