"""User-facing evidence explanations and exact RNA-seq lookups."""

from __future__ import annotations

from hashlib import sha256

import duckdb
import streamlit as st

from e3app.config import AppConfig
from e3app.evidence_inspector import (
    CONTEXT,
    MAPPING,
    SUMMARY,
    Schema,
    expression_distribution,
    member_rank_evidence,
    ranking_evidence,
    scoped_expression,
    tissue_profile,
)
from e3app.result_queries import ResourceQuery, preview_query, resource_schema


def show_rank_explanation(
    *,
    connection: duckdb.DuckDBPyConnection,
    schema: Schema,
    group_id: str,
    cache: dict,
    protein: str = "",
) -> None:
    """Show the recorded HOG decision and the individual contributing cluster scores.

    Args:
        connection: Open release database.
        schema: Release catalogue.
        group_id: Selected exact group ID.
        cache: Group-specific session cache.
        protein: Submitted protein identifier to prefill when available.
    """
    with st.expander("Why did this HOG receive this rank?"):
        st.caption(
            "The HOG ranking uses its lead discovery cluster. The final group table "
            "orders groups by the lead cluster’s final rank, then the earlier group rank "
            "and group key. Each contributing cluster also has its own rank."
        )
        member = st.text_input(
            "Protein accession within this HOG (optional)",
            value=protein,
            key=f"rank_member_{group_id}_{protein}",
        )
        if st.button("Show score breakdown and recorded reasons", key=f"rank_reasons_{group_id}"):
            cache["rank_reasons"] = ranking_evidence(
                connection=connection,
                schema=schema,
                group_id=group_id,
            )
            cache["member_rank_explanation"] = (
                member.strip(),
                member_rank_evidence(
                    connection=connection,
                    schema=schema,
                    group_id=group_id,
                    accession=member,
                )
                if member.strip()
                else {},
            )
        if "rank_reasons" not in cache:
            return
        selected, evidence = cache.get("member_rank_explanation", ("", {}))
        if selected:
            st.markdown(f"**Member evidence · {selected}**")
            if not evidence:
                st.info("No linked records for this accession in the selected group.")
            for source, rows in evidence.items():
                st.caption(source)
                st.dataframe(rows, hide_index=True)
        frames = cache["rank_reasons"]
        if not frames:
            st.info("This release has no recorded scoring components for this group.")
        for source, frame in frames.items():
            group_level = source.startswith(("final_evolutionary_", "evolutionary_candidate_"))
            st.markdown("**Group decision**" if group_level else "**Contributing clusters**")
            st.caption(source)
            if group_level:
                for field in ("exclusion_reasons", "structural_exclusion_reasons"):
                    if field in frame:
                        for value in frame[field].dropna().astype(str).unique():
                            if value.strip():
                                st.write(
                                    field.replace("_", " ").capitalize()
                                    + " — "
                                    + ", ".join(v.replace("_", " ") for v in value.split(";"))
                                )
            show = (
                frame.T.rename(columns={0: "Recorded value"}).astype("string")
                if (group_level and len(frame) == 1)
                else frame
            )
            st.dataframe(show, width="stretch")
            st.download_button(
                "Download these scores and reasons (TSV)",
                data=frame.to_csv(sep="\t", index=False),
                file_name=f"{group_id}_{source}.tsv",
                key=f"rank_download_{group_id}_{source}",
                on_click="ignore",
            )


def show_expression_lookup(*, connection: duckdb.DuckDBPyConnection, config: AppConfig) -> None:
    """Display exact expression evidence and its species distribution.

    Args:
        connection: Current integrated database.
        config: Source identity and screen preview limit.
    """
    from e3app.resource_browser import render_complete_export, source_identity

    st.subheader("RNA-seq evidence for a protein, HOG or gene")
    schema = resource_schema(connection=connection)
    availability = []
    for name in (MAPPING, SUMMARY, CONTEXT):
        state = "absent"
        if name in schema:
            state = (
                "available"
                if connection.execute(
                    f'SELECT EXISTS (SELECT 1 FROM "{name}" LIMIT 1)'
                ).fetchone()[0]
                else "empty"
            )
        availability.append(f"{name}: {state}")
    st.caption(" · ".join(availability))
    with st.expander("❓ Expression coverage and interpretation"):
        st.write(
            "A mapped gene may lack quantified contexts. A measured zero requires an "
            "observed value. Species counts use distinct proteins across all contributing "
            "clusters. Tissue rows retain the experiment and unit. Compare TPM and FPKM "
            "separately. Broad support uses the decision recorded by the workflow."
        )
    with st.form("expression_lookup_form"):
        scope = st.radio("Look up by", ("Protein", "HOG / OG", "Atlas gene"), horizontal=True)
        term = st.text_input("Exact accession, group ID or Atlas gene ID")
        submitted = st.form_submit_button("Find RNA-seq evidence")
    identity = source_identity(config=config)
    if submitted:
        st.session_state["expression_exact"] = (identity, scope, term.strip())
    active = st.session_state.get("expression_exact")
    if not active or active[0] != identity or not active[2]:
        return
    _, scope, term = active
    st.markdown(f"**{scope} · {term}**")
    queries = scoped_expression(schema=schema, scope=scope, term=term)
    distribution = expression_distribution(connection=connection, queries=queries, schema=schema)
    if distribution.empty:
        st.info("No matching expression or membership rows in this release.")
        return
    st.markdown("**Species distribution**")
    st.dataframe(distribution, hide_index=True)
    st.bar_chart(
        distribution,
        x="species",
        y=["recorded_proteins", "measured_proteins"],
        stack=False,
        horizontal=True,
    )
    tissue_fields = {
        "species_column",
        "experiment_accession",
        "expression_unit",
        "expression_value_statistic",
        "expression_value",
        "organism_part",
    }
    if CONTEXT in queries and tissue_fields.issubset(schema.get(CONTEXT, ())):
        studies = tissue_profile(connection=connection, query=queries[CONTEXT])
        options = list(studies.itertuples(index=False, name=None))
        if options:
            choice = st.selectbox(
                "Tissue profile by species, experiment, unit and statistic",
                options=options,
                format_func=lambda row: " · ".join(map(str, row)),
                key=f"expression_profile_{scope}_{term}",
            )
            profile = tissue_profile(connection=connection, query=queries[CONTEXT], study=choice)
            st.caption(
                "Each bar shows the median of the recorded member–context values in one "
                "tissue. The table gives the number of proteins and observations."
            )
            st.bar_chart(
                profile,
                x="tissue",
                y="median_of_recorded_values",
                y_label=str(choice[2]),
                horizontal=True,
            )
            st.dataframe(profile, hide_index=True)
    for name in (SUMMARY, CONTEXT, MAPPING):
        if name not in queries:
            continue
        frame = preview_query(
            connection=connection, query=queries[name], maximum_rows=min(config.max_rows, 1000)
        )
        with st.expander(name, expanded=name == SUMMARY):
            if frame.empty:
                st.caption("No matching records in this table.")
            else:
                st.dataframe(frame, hide_index=True)
    show_atlas_sidecar(
        connection=connection,
        config=config,
        mapping_query=queries.get(MAPPING)
        if "matched_gene_ids" in schema.get(MAPPING, ())
        else queries.get(SUMMARY),
        schema=schema,
        identity=identity,
        term=term,
    )
    render_complete_export(
        connection=connection,
        queries=tuple(queries.values()),
        source=identity,
        description=f"Exact RNA-seq lookup for {scope} {term}",
        key="expression_exact_export",
        file_stem="expression_lookup",
    )


def show_atlas_sidecar(
    *,
    connection: duckdb.DuckDBPyConnection,
    config: AppConfig,
    mapping_query: ResourceQuery | None,
    schema: Schema,
    identity: str,
    term: str,
) -> None:
    """Query complete raw tissue measurements for uniquely resolved member genes.

    Args:
        connection: Integrated release connection.
        config: Optional raw Atlas database and preview settings.
        mapping_query: Exact scope's recorded expression summary.
        schema: Integrated resource schema.
        identity: Release fingerprint.
        term: Current selection for export provenance.
    """
    from e3app.evidence_inspector import atlas_context_query
    from e3app.resource_browser import render_complete_export

    if not config.expression_duckdb or mapping_query is None:
        return
    gene = "matched_gene_ids" if mapping_query.name == MAPPING else "gene_id"
    if not {"species_column", "member_accession", gene, "mapping_status"}.issubset(
        schema.get(mapping_query.name, ())
    ):
        return
    with st.expander("Tissue measurements from the configured raw Expression Atlas"):
        st.caption(
            "Reads the Atlas baseline expression matrix through the unique species and "
            "gene mapping. The original Parquet paths must be readable by the app host."
        )
        if not st.checkbox("Read matching Atlas measurements", key="expression_raw_query"):
            return
        genes = connection.execute(
            f"SELECT DISTINCT species_column, member_accession, {gene} AS gene_id FROM ("
            + mapping_query.sql
            + ") selected WHERE mapping_status = 'MAPPED_UNIQUE' "
            f"AND nullif(trim({gene}), '') IS NOT NULL ORDER BY 1, 2, 3",
            mapping_query.parameters,
        ).fetchdf()
        if genes.empty:
            st.info("No uniquely mapped Atlas gene is available for this selection.")
            return
        try:
            with duckdb.connect(str(config.expression_duckdb), read_only=True) as atlas:
                query = atlas_context_query(connection=atlas, mappings=genes)
                frame = atlas.execute(
                    f"SELECT * FROM ({query.sql}) scoped LIMIT ?", [min(config.max_rows, 1000)]
                ).fetchdf()
                st.dataframe(frame, hide_index=True)
                mapping_digest = sha256(genes.to_json().encode()).hexdigest()
                stamp = config.expression_duckdb.stat().st_mtime_ns
                render_complete_export(
                    connection=atlas,
                    queries=(query,),
                    source=f"{identity}/{config.expression_duckdb}/{stamp}/{term}/{mapping_digest}",
                    description=f"Raw Atlas measurements for {term}",
                    key="expression_raw_export",
                    file_stem="raw_atlas_tissue_measurements",
                )
        except (duckdb.Error, OSError) as exc:
            st.warning(f"Could not read the configured Atlas and its source Parquets: {exc}")
