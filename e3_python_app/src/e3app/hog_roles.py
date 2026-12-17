"""Explain independent E3 selection rules beside the recorded HOG evidence."""

from __future__ import annotations

from dataclasses import asdict
import logging

import duckdb
import pandas as pd
import streamlit as st

from e3app.data import list_relations, quote_identifier, relation_columns
from e3app.errors import AppError
from e3app.hog_medoid import METRIC, Result, calculate, member_groups
from e3app.human_hogs import select_hog_ranking_relation

LOG = logging.getLogger(__name__)
PAIR_LIMIT = 100_000


def recorded_roles(*, connection: object, hog: str, first: str) -> pd.DataFrame:
    """Collect actual choices without manufacturing missing structural assignments.

    Args:
        connection: The currently selected DuckDB release.
        hog: Exact HOG identifier, bound as data.
        first: First protein in the review table, if assessed.

    Returns:
        Role, assigned identifier, species or cluster and source for audit.
    """
    available = set(list_relations(connection))
    ranking = select_hog_ranking_relation(connection=connection)
    rows = [("Review order • first assessed", first, "", "Within-HOG ranking")]
    for role, relation, identifier, context in (
        ("Lead cluster", ranking, "lead_cluster_id", ""),
        ("Seed(s) in lead cluster", ranking, "lead_candidate_accessions", "lead_cluster_id"),
        (
            "Species representative",
            "structural_representative_selection_audit",
            "candidate_accession",
            "species_column",
        ),
        ("Fixed 3D model", "structural_alignment_summary", "reference_accession", "cluster_id"),
        ("Fixed 3D model", "structural_alignments", "reference_accession", "cluster_id"),
        ("Fixed 3D model", "structural_pocket_comparisons", "reference_accession", "cluster_id"),
    ):
        if not relation or relation not in available:
            continue
        cols = set(relation_columns(connection, relation))
        if not {"primary_group_id", identifier} <= cols:
            continue
        extra = quote_identifier(context) if context in cols else "''"
        predicate = ""
        if role == "Species representative":
            if "representative_selected" not in cols:
                continue
            predicate = " AND try_cast(representative_selected AS BOOLEAN)"
        sql = (
            f"SELECT DISTINCT {quote_identifier(identifier)}, {extra} "
            f"FROM {quote_identifier(relation)} WHERE primary_group_id = ?{predicate} ORDER BY 1,2"
        )
        for accession, label in connection.execute(sql, [hog]).fetchall():
            if accession and str(accession).strip():
                rows.append((role, str(accession), str(label or ""), relation))
    if "candidate_evidence" in available and {
        "representative_id",
        "representative_original_id",
    } <= (set(relation_columns(connection, "candidate_evidence"))):
        for cluster in sorted({row[1] for row in rows if row[0] == "Lead cluster"}):
            for (representative,) in connection.execute(
                "SELECT DISTINCT representative_original_id FROM candidate_evidence "
                "WHERE representative_id = ? AND representative_original_id IS NOT NULL "
                "ORDER BY 1",
                [cluster],
            ).fetchall():
                rows.append(
                    ("DeepClust representative", str(representative), cluster, "candidate_evidence")
                )
    return pd.DataFrame(rows, columns=["Role", "Identifier", "Species or cluster", "Evidence"])


def structural_order(*, connection: object, hog: str) -> pd.DataFrame:
    """Show the evidence ordering for selected pockets, without inferring model eligibility.

    Args:
        connection: Read-only release connection.
        hog: Exact group identifier.

    Returns:
        Selected primary pockets ordered by the structural workflow tie-breaks.
    """
    columns = {
        "candidate_accession",
        "species_column",
        "primary_group_id",
        "cluster_id",
        "structural_evidence_status",
        "predictor_agreement",
        "mapping_fraction",
        "conservative_fraction_plddt_ge_70",
        "druggability_score",
    }
    if "selected_pockets" not in list_relations(connection) or not columns.issubset(
        relation_columns(connection, "selected_pockets")
    ):
        return pd.DataFrame()
    return connection.execute(
        """SELECT DISTINCT cluster_id, candidate_accession, species_column,
        starts_with(structural_evidence_status, 'SELECTED_HIGH_CONFIDENCE') AS high_confidence,
        try_cast(predictor_agreement AS BOOLEAN) AS agree,
        try_cast(mapping_fraction AS DOUBLE) AS mapping,
        try_cast(conservative_fraction_plddt_ge_70 AS DOUBLE) AS pocket_plddt_fraction,
        try_cast(druggability_score AS DOUBLE) AS druggability
        FROM selected_pockets WHERE primary_group_id = ?
        ORDER BY cluster_id, high_confidence DESC NULLS LAST, agree DESC NULLS LAST,
        mapping DESC NULLS LAST, pocket_plddt_fraction DESC NULLS LAST,
        druggability DESC NULLS LAST, candidate_accession""",
        [hog],
    ).fetchdf()


def display_medoid(*, result: Result) -> None:
    """Render exact ties or an actionable explanation for incomplete membership."""
    if result.status == "INCOMPLETE":
        st.warning(
            f"{result.usable} of {result.members} members have unambiguous sequences. "
            "A whole-HOG medoid cannot be assigned."
        )
        st.text("\n".join(result.issues[:20]))
        return
    if result.status == "USE_BATCH":
        st.info(
            "This HOG exceeds the interactive pair limit. Use e3-hog-medoids "
            "--database FILE --hog "
            + result.hog
            + " --metric "
            + ("edit" if result.metric == METRIC else "identity")
            + " --output medoids.tsv"
        )
        return
    frame = pd.DataFrame([asdict(row) for row in result.distances])
    st.caption(result.metric)
    if result.audit:
        if result.members > 1:
            frame["mean_identity_percent"] = 100 * (1 - frame["mean_distance"])
        st.download_button(
            "Download MAFFT alignment, member scores and all pair counts (ZIP)",
            data=result.audit,
            file_name=f"{result.hog}_MAFFT_identity.zip",
            mime="application/zip",
        )
    winners = frame.loc[frame["medoid"]]
    st.success(f"{len(winners)} medoid member(s) among {result.members} proteins")
    st.dataframe(winners, hide_index=True)
    st.download_button(
        "Download distances to the other members (TSV)",
        data=frame.to_csv(sep="\t", index=False).encode(),
        file_name=f"{result.hog}_sequence_distances.tsv",
        mime="text/tab-separated-values",
    )


def show_roles(*, connection: object, hog: str, first: str, identity: str) -> None:
    """Display the provenance panel and an explicitly requested exact calculation."""
    with st.expander("Which proteins were chosen and why?  •  Sequence medoid"):
        st.markdown(
            "**Discovery.** DeepClust selects a sequence for membership comparisons. "
            "The lead cluster also contains E3 seeds. Its representative can be a 1KP "
            "scaffold while its seed has a UniProt accession.\n\n"
            "**Sequence alignment.** The workbench uses the chosen ID for residue numbering "
            "and comparisons. A blank request uses the first ID in sorted order. "
            "The all-pairs medoid uses every member.\n\n"
            "**Species representative.** One protein per target plant enters the structural "
            "comparison. Selection favours plausible length (75–135% of the median of species "
            "maxima), review status, seed membership, mapping and then length and identifier.\n\n"
            "**Fixed 3D model.** Eligible models are ordered by high-confidence evidence, "
            "predictor agreement, mapping, pocket pLDDT, druggability and accession. A supplied "
            "or inherited model may fix the frame. External pairs use your first choice.\n\n"
            "**Review order.** The table below puts assessed members first, then druggability, "
            "mapping, pocket pLDDT and agreement. Species and protein ID break remaining ties."
        )
        try:
            roles = recorded_roles(connection=connection, hog=hog, first=first)
            st.dataframe(roles, hide_index=True)
            st.download_button(
                "Download recorded reference choices (TSV)",
                data=roles.to_csv(sep="\t", index=False).encode(),
                file_name=f"{hog}_reference_roles.tsv",
                mime="text/tab-separated-values",
            )
            order = structural_order(connection=connection, hog=hog)
            if not order.empty:
                st.caption(
                    "Primary pockets in automatic reference order within each cluster. "
                    "Read from left to right to break ties. The pLDDT fraction measures the "
                    "share of mapped pocket residues at or above 70. Model eligibility or a "
                    "specified reference can change the choice. The recorded assignment is above."
                )
                st.dataframe(order, hide_index=True)
            if "Fixed 3D model" not in set(roles["Role"]):
                st.caption("No fixed alignment reference was recorded in the available tables.")
            st.markdown(
                "**Sequence medoid.** The member with the smallest total distance to "
                "all other members. The calculation uses the entire HOG independently "
                "of the filters below. It leaves the published ranking unchanged."
            )
            method = st.radio(
                "Medoid distance",
                ("Full-length edit distance", "MAFFT aligned identity"),
                key=f"medoid_metric_{hog}",
                help="Both methods weight each member equally, including paralogues.",
            )
            metric = "identity" if method == "MAFFT aligned identity" else "edit"
            st.caption(
                "MAFFT --auto aligns all sequences. Distance is one minus the fraction "
                "of identical residues where both amino acids are canonical. Gaps and "
                "unknowns are excluded. Short overlaps can inflate identity."
                if metric == "identity"
                else METRIC + ". Each insertion, deletion or substitution costs one. "
                "This distance includes terminal changes and is not percentage identity."
            )
            key = "e3_whole_hog_medoid"
            if st.button("Calculate whole-HOG medoid", key=f"calculate_medoid_{hog}"):
                st.session_state.pop(key, None)
                with st.spinner("Comparing full-length sequences…"):
                    rows = next(member_groups(connection=connection, hog=hog), [])
                    result = calculate(
                        records=rows,
                        max_pairs=PAIR_LIMIT,
                        metric=metric,
                        audit=metric == "identity",
                    )
                    st.session_state[key] = (identity, hog, metric, result)
            cached = st.session_state.get(key)
            if cached and cached[:3] == (identity, hog, metric):
                display_medoid(result=cached[3])
        except (AppError, duckdb.Error, ValueError) as exc:
            LOG.warning("Reference audit for %s unavailable: %s", hog, exc)
            st.warning(f"Could not verify this HOG: {exc}")
