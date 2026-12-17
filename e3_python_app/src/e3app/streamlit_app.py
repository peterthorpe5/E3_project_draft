"""Grant-focused Streamlit presentation over DuckDB and portable review data."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import asdict
from typing import Sequence

import pandas as pd
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components

from e3app import __version__
from e3app.alphafold_confidence import (
    AlphaFoldConfidence,
    retrieve_alphafold_confidence,
)
from e3app.alphafold_hog_bundle import (
    AF3_INSPECTOR_URL,
    AlphaFoldHogBundle,
    MAX_BUNDLE_MODELS,
    build_alphafold_hog_bundle,
    hog_model_candidates,
)
from e3app.config import AppConfig, config_from_environment, validate_config
from e3app.deepclust import (
    collect_deepclust_metrics,
    collect_deepclust_summary,
    collect_onekp_coverage_distribution,
    select_deepclust_relation,
)
from e3app.data import (
    SECTION_SPECS,
    candidate_evidence_relations,
    collect_candidate_evidence,
    collect_candidate_landscape,
    collect_differential_expression,
    collect_expression_heatmap,
    collect_expression_profile_rows,
    collect_expression_tissue_summary,
    default_columns,
    differential_expression_relations,
    distinct_text_values,
    filter_expression_context,
    grant_overview,
    list_relations,
    open_resource,
    preview_selected_columns,
    relation_count,
    relation_column_types,
    relation_columns,
    relations_for_section,
    resource_overview,
    select_candidate_landscape_relation,
)
from e3app.errors import AppError
from e3app.external_actions import (
    build_alphafold_entry_url,
    build_molstar_alphafold_url,
    external_pair_actions,
    normalise_uniprot_accession,
    selected_pair_fasta_bytes,
)
from e3app.external_resources import EXTERNAL_RESOURCES, PROTEIN_IMAGER_URL
from e3app.group_lookup import quick_group_profile
from e3app.external_hog import (
    collect_external_hog_members,
    collect_external_hogs,
    collect_hog_membership,
    external_hog_pair_fasta,
    prepared_hog_model,
)
from e3app.protein_imager import (
    ProteinImagerPreparation,
    prepare_protein_imager_data,
    protein_imager_member_rows,
)
from e3app.protein_imager_pockets import PocketSource, load_pocket_source
from e3app.enriched_hogs import (
    ENRICHED_HOG_LABELS,
    ENRICHED_HOG_MEMBERS,
    ENRICHED_HOG_OVERVIEW,
    collect_enriched_hog_results,
    enriched_hog_capability,
    enriched_hog_columns,
)
from e3app.exports import (
    dataframe_to_fasta_bytes,
    dataframe_display_formats,
    dataframe_display_widths,
    render_plotly_pdf_download,
    render_table_downloads,
    safe_file_stem,
)
from e3app.glossary import (
    SLIDER_HELP,
    database_column_dictionary_rows,
    glossary_rows,
    glossary_sections,
)
from e3app.human_hogs import (
    collect_human_hog_members,
    collect_human_hog_summary,
    human_hog_capability,
)
from e3app.method_annotations import method_annotation_markdown
from e3app.navigation import (
    navigation_page,
    navigation_stage,
    navigation_stage_labels,
    validate_navigation,
)
from e3app.page_guide import TASKS, render_finder, render_shortcuts
from e3app.pocket_review import (
    PocketReviewBundle,
    add_terminal_trimming_controls,
    discover_pocket_review_dir,
    group_choice_labels,
    merge_pair_viewer_plddt,
    prepare_human_plant_review,
    prepare_pocket_review,
    read_group_html,
    read_review_html,
    selected_group_alignment_fasta_bytes,
    selected_group_members,
    selected_group_row,
    selected_group_supplementary_fasta_bytes,
    selected_group_supplementary_sequences,
    selected_structural_viewers,
    structural_viewer_choice_labels,
    structural_viewers_available,
)
from e3app.prestructure_hogs import (
    collect_prestructure_ranked_hogs,
    prestructure_hog_capability,
)
from e3app.research.review_highlights import add_review_highlights
from e3app.species_composition import member_species_counts, render_species_counts
from e3app.whatres import WhatResTarget, recorded_whatres_targets
from e3app.evidence_inspector_ui import show_expression_lookup
from e3app.full_models import (
    full_model_atoms, review_inventory, review_model_quality, reviewed_document, show_full_model,
)
from e3app.whatres_ui import render_whatres, render_whatres_bundle
from e3app.orthology import (
    collect_orthology_group_summary,
    collect_orthology_metrics,
    collect_orthology_size_distribution,
    collect_orthology_species,
    collect_seed_group_members,
    collect_seed_identifiers,
    select_orthology_relation,
    summarise_seed_groups,
)
from e3app.ranking import (
    DEFAULT_RANKING_WEIGHTS,
    RANKING_METHODOLOGY_MARKDOWN,
    RANKING_WEIGHT_LABELS,
    recompute_exploratory_ranking,
    select_ranking_relation,
)
from e3app.seed_catalogue import (
    collect_seed_catalogue,
    filter_seed_catalogue,
    seed_catalogue_capability,
)
from e3app.structural_help import (
    annotate_pair_evidence_html,
    human_extension_rank_help_markdown,
    pair_evidence_help_markdown,
    pocket_choice_help_markdown,
    reference_selection_help_markdown,
    structural_column_help,
)
from e3app.taxonomy import (
    compile_taxonomy_filters,
    load_taxonomy_authority,
    taxonomy_choice_labels,
    taxonomy_filters,
)
from e3app.thresholds import (
    LOGICAL_THRESHOLD_FIELDS,
    NUMERIC_THRESHOLD_FIELDS,
    RECORDED_MINIMUM_DRUGGABILITY_SCORE,
    ThresholdSettings,
    collect_member_druggability_scores,
    compare_final_druggability_passes,
    evaluate_thresholds,
    final_druggability_settings,
    final_druggability_source_missing_columns,
    paired_threshold_settings,
    select_threshold_relation,
)
from e3app.tab_help import tab_help_text
from e3app.terminal_review import (
    MEMBER_FILTER_LABELS,
    ROLE_FILTER_LABELS,
    STATUS_LABELS,
    annotate_terminal_members,
    enrich_terminal_group_summary,
    filter_terminal_members,
    terminal_member_display,
    terminal_screen_provenance,
    terminal_species_labels,
    terminal_species_summary,
    terminal_summary_display,
)
from e3app.terminal_sequences import (
    ARABIDOPSIS_SPECIES,
    DEFAULT_MINIMUM_MATCH_FRACTION,
    DEFAULT_TERMINAL_SEQUENCE,
    collect_terminal_group_members,
    collect_terminal_group_summary,
    collect_terminal_species,
    normalise_terminal_sequence,
    terminal_member_fasta_frame,
    terminal_sequence_capability,
)
from e3app.hog_roles import show_roles
from e3app.tpm_overlay import FOCUS
from e3app.tpm_recovery import show_session
from e3app.resource_browser import render_all_results, render_resource_search, source_identity
from e3app.visualisations import (
    ALL_FINAL_GATE_GROUPS,
    CANDIDATE_METRIC_LABELS,
    EXPRESSION_CONTEXT_LABELS,
    build_candidate_landscape_figure,
    build_expression_heatmap_figure,
    build_final_gate_druggability_boxplot,
    build_species_tissue_profile_figure,
    build_structural_alignment_figure,
    build_volcano_figure,
    candidate_colour_columns,
    candidate_display_labels,
    candidate_identifier_column,
    candidate_identifiers_from_row,
    candidate_landscape_columns,
    candidate_metric_columns,
    candidate_rank_column,
    default_final_gate_druggability_group,
    filter_final_gate_druggability_distribution,
    final_gate_druggability_group_choices,
    prepare_candidate_landscape,
    prepare_final_gate_druggability_distribution,
    prepare_species_tissue_summary,
    selected_candidate_from_event,
    structural_alignment_plot_columns,
    summarise_final_gate_druggability_selection,
)
from e3app.within_hog_ranking import (
    WITHIN_HOG_DEFAULT_COLUMNS,
    WITHIN_HOG_ORDERING,
    summarise_within_hog_members,
    within_hog_choice_labels,
)
from e3app.workflow import workflow_schematic_html

LOGGER = logging.getLogger(__name__)
ORTHOLOGY_GROUP_LABELS = {
    "hierarchical_orthogroup": (
        "Root-level phylogenetic HOGs (N0.HOG…; recommended)"
    ),
    "orthogroup": "Original MCL orthogroups (OG…; broader legacy view)",
}
_WRAPPED_TAB_CSS = """
<style>
div[data-testid="stTabs"] {
    overflow: visible !important;
}
div[data-testid="stTabs"] div[role="tablist"],
div[data-testid="stTabs"] div[data-baseweb="tab-list"] {
    align-items: flex-start !important;
    display: flex !important;
    flex-wrap: wrap !important;
    height: auto !important;
    max-height: none !important;
    overflow-x: visible !important;
    overflow-y: visible !important;
    row-gap: 0.25rem;
    white-space: normal !important;
    width: 100% !important;
}
div[data-testid="stTabs"] button[role="tab"],
div[data-testid="stTabs"] button[data-baseweb="tab"],
div[data-testid="stTabs"] button[data-testid="stTab"] {
    border-bottom: 2px solid transparent;
    flex: 0 0 auto !important;
    font-size: 1.02rem !important;
    font-weight: 600 !important;
    min-height: 2.5rem;
    white-space: nowrap;
}
div[data-testid="stTabs"] div[data-testid="stTabs"] button[role="tab"],
div[data-testid="stTabs"] div[data-testid="stTabs"] button[data-baseweb="tab"],
div[data-testid="stTabs"] div[data-testid="stTabs"] button[data-testid="stTab"] {
    font-size: 0.96rem !important;
    font-weight: 575 !important;
}
div[data-testid="stTabs"] div[role="tabpanel"] h3 {
    font-size: 1.48rem !important;
}
div[data-testid="stTabs"] div[role="tabpanel"] h4 {
    font-size: 1.22rem !important;
}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"],
div[data-testid="stTabs"] button[data-baseweb="tab"][aria-selected="true"],
div[data-testid="stTabs"] button[data-testid="stTab"][aria-selected="true"] {
    border-bottom-color: #168879;
}
div[data-testid="stTabs"] div[data-baseweb="tab-highlight"],
div[data-testid="stTabs"] button[aria-label*="scroll" i],
div[data-testid="stTabs"] [data-testid="stTabsScrollLeft"],
div[data-testid="stTabs"] [data-testid="stTabsScrollRight"] {
    display: none;
}
[data-testid="stMainBlockContainer"] {
    padding-top: 3.75rem;
    padding-inline: clamp(1.1rem, 4vw, 5rem);
}
.st-key-e3_header h1 {
    text-wrap: balance;
    border-left: .28rem solid #168879;
    padding-left: .9rem;
    font-size: clamp(1.4rem, 2.1vw, 2.05rem);
    line-height: 1.18;
    max-width: 36ch;
    padding-block: 0.28rem 0.36rem;
    letter-spacing: -0.025em;
}
.st-key-e3_header, .st-key-e3_pages {
    padding-bottom: .85rem;
    border-bottom: 1px solid rgba(114, 139, 147, .26);
}
.st-key-e3_sections [role="radiogroup"], .st-key-e3_pages [role="radiogroup"] {
    gap: .38rem;
}
.st-key-e3_sections [role="radiogroup"] label, .st-key-e3_pages [role="radiogroup"] label {
    margin: 0;
    padding: .42rem .78rem;
    border: 1px solid rgba(114, 139, 147, .4);
    border-radius: .55rem;
    align-items: center;
    background: rgba(128, 154, 155, .065);
    min-height: 2.38rem;
    max-width: 100%;
    cursor: pointer;
}
.st-key-e3_sections [role="radiogroup"] {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    width: 100%;
}
.st-key-e3_sections [role="radiogroup"] label {
    width: 100% !important;
    padding: .55rem .6rem;
    border-color: transparent;
    background: transparent;
}
.st-key-e3_sections [role="radiogroup"] label p, .st-key-e3_pages [role="radiogroup"] label p {
    font-size: .92rem;
    line-height: 1.3;
}
@supports selector(label:has(input:checked)) {
    :is(.st-key-e3_sections, .st-key-e3_pages) label > span:has(input) + div > div:first-child,
    :is(.st-key-e3_sections, .st-key-e3_pages) label > div:first-child:has(input),
    :is(.st-key-e3_sections, .st-key-e3_pages) label:has(> input) > div:first-child {
        position: absolute;
        opacity: 0;
        pointer-events: none;
    }
    :is(.st-key-e3_sections, .st-key-e3_pages) [role="radiogroup"] label:has(input:checked) {
        border-color: #12665f;
        background: #12665f;
        color: white;
    }
    :is(.st-key-e3_sections, .st-key-e3_pages) label:has(input:checked) p {
        font-weight: 650;
        color: white;
    }
}
:is(.st-key-e3_sections, .st-key-e3_pages) [role="radiogroup"] label:hover {
    border-color: #168879;
}
:is(.st-key-e3_sections, .st-key-e3_pages) [role="radiogroup"] label:focus-within {
    outline: 2px solid #278bbb;
    outline-offset: 2px;
}
.st-key-e3_start {
    background: rgba(41, 158, 137, .055);
}
.st-key-e3_start button {
    min-height: 3.15rem;
    justify-content: flex-start;
    border-color: color-mix(in srgb, #168879 38%, transparent);
}
.st-key-e3_start button [data-testid="stIconMaterial"] {color: #168879;}
.st-key-e3_start button:hover {
    color: inherit;
    background: rgba(41, 158, 137, .13);
    border-color: #168879;
}
[data-testid="stForm"] button[kind="primaryFormSubmit"] {
    color: white;
    background-color: #12665f;
    border-color: #12665f;
}
[data-testid="stMain"] [data-testid="stDownloadButton"] button {
    border-color: color-mix(in srgb, #168879 45%, transparent);
}
[data-testid="stMain"] [data-testid="stWidgetLabel"] p {
    font-weight: 600;
}
[data-testid="stMain"] [data-testid="stForm"] [role="radiogroup"] label {
    padding: .32rem .6rem;
    min-height: 2.4rem;
    border: 1px solid rgba(114, 139, 147, .38);
    border-radius: .55rem;
}
[data-testid="stMain"] [data-testid="stForm"] label:has(input[type="radio"]:checked) {
    background: rgba(41, 158, 137, .085);
    border-color: #168879;
}
@media (max-width: 700px) {
    .st-key-e3_pages [role="radiogroup"] label {padding: .4rem .56rem;}
    .st-key-e3_sections [role="radiogroup"] label {min-height: 2.75rem;}
}
@media (forced-colors: active) {
    :is(.st-key-e3_sections, .st-key-e3_pages) label:has(input:checked) {
        outline: 3px solid Highlight;
        text-decoration: underline;
    }
}
</style>
"""


def _display_dataframe(
    *,
    frame: pd.DataFrame | Sequence[dict[str, object]],
    height: int | None = None,
) -> None:
    """Display a table with concise numeric formatting and exact source values.

    Args:
        frame: Data frame or serialisable row dictionaries to display.
        height: Optional Streamlit table height in pixels.
    """
    table = frame if isinstance(frame, pd.DataFrame) else pd.DataFrame(frame)
    number_formats = dataframe_display_formats(frame=table)
    column_widths = dataframe_display_widths(frame=table)
    column_config: dict[str, object] = {}
    for column in table.columns:
        column_name = str(column)
        help_text = structural_column_help(column_name=column_name)
        if column_name in number_formats:
            column_config[column_name] = st.column_config.NumberColumn(
                format=number_formats[column_name],
                width=column_widths[column_name],
                help=help_text,
            )
        else:
            column_config[column_name] = st.column_config.Column(
                width=column_widths[column_name],
                help=help_text,
            )
    arguments: dict[str, object] = {
        "data": table,
        "width": "stretch",
        "hide_index": True,
        "column_config": column_config,
    }
    arguments["height"] = 620 if height is None else height
    arguments["row_height"] = 36
    st.dataframe(**arguments)


def _render_tab_help(*, tab_name: str) -> None:
    """Render collapsed contextual guidance for one top-level tab."""
    with st.expander(label="❓ How to use this tab", expanded=False):
        st.markdown(tab_help_text(tab_name=tab_name))


def _render_method_annotation(*, tab_name: str) -> None:
    """Render collapsed recorded-method and threshold guidance."""
    with st.expander(label="ⓘ Methods and thresholds", expanded=False):
        st.markdown(method_annotation_markdown(tab_name=tab_name))


def _protein_imager_source_choice(
    *, connection: object | None, config: AppConfig | None, key_prefix: str,
) -> tuple[str, pd.DataFrame, str]:
    """Choose one explicit protein or a complete published HOG for upload preparation."""
    identity = source_identity(config=config) if config is not None else "manual_protein"
    has_hogs = connection is not None and enriched_hog_capability(
        connection=connection,
    )["membership_available"]
    mode = st.radio(
        "Prepare Protein Imager data for",
        options=("One protein", "HOG members") if has_hogs else ("One protein",),
        horizontal=True, key=f"{key_prefix}_input_mode",
        help="Prepare a single model or choose several proteins from a recorded group.",
    )
    if mode == "One protein":
        entered = st.text_input(
            "UniProt accession for Protein Imager", key=f"{key_prefix}_accession",
            placeholder="For example Q9SA03; use the accession from the result table",
            help="Enter the UniProt accession used by AlphaFold Database for the protein.",
        )
        accession = normalise_uniprot_accession(value=entered)
        if entered and accession is None:
            st.info("Enter one exact canonical UniProt accession for an AlphaFold model download.")
        members = pd.DataFrame({
            "member_parsed_accession": [accession] if accession else [],
            "member_species": [""] if accession else [],
        })
        return accession or "one_protein", members, identity
    cache_key = f"{key_prefix}_hog_context"
    cache = st.session_state.get(cache_key, {})
    if cache.get("source") != identity:
        cache = {"source": identity}
        st.session_state[cache_key] = cache
    if "hogs" not in cache:
        with st.spinner("Loading HOG choices…", show_time=True):
            cache["hogs"] = collect_external_hogs(connection=connection)
    choices = within_hog_choice_labels(hogs=cache["hogs"])
    if not choices:
        st.info(
            "No HOG with member records is available. Choose One protein to enter an accession."
        )
        return "no_hog", pd.DataFrame(), identity
    group_id = st.selectbox(
        "HOG for Protein Imager", options=list(choices), format_func=choices.__getitem__,
        key=f"{key_prefix}_hog",
        help="Choose a HOG to list the models available for preparation.",
    )
    if cache.get("hog_id") != group_id:
        cache["members"] = collect_external_hog_members(connection=connection, hog_id=str(group_id))
        cache["hog_id"] = group_id
    return str(group_id), cache["members"], identity


def _protein_imager_pocket_source(
    *, config: AppConfig | None, bundle: PocketReviewBundle | None, group_page: str,
    group_id: str, selected: list[str], key_prefix: str,
) -> PocketSource | None:
    """Select an exact matching recorded group, keeping plant/human review sources explicit."""
    if bundle is not None:
        return load_pocket_source(bundle=bundle, group_page=group_page)
    choices = {}
    if config is not None and selected:
        seen = set()
        for label, review in (
            ("Plant review", prepare_pocket_review(config)),
            ("Human & plant review", prepare_human_plant_review(config)),
        ):
            if not review.available:
                continue
            for row in review.index.to_dict(orient="records"):
                page = str(row["group_review_html"])
                identity = (str(review.path), page)
                if identity in seen:
                    continue
                if normalise_uniprot_accession(value=group_id) is not None:
                    members = selected_group_members(review, int(row["review_rank"]), "structure")
                    matches = members["candidate_accession"].astype(str).isin(selected).any()
                else:
                    matches = str(row["primary_group_id"]) == group_id
                if matches:
                    title = f"{label} · {row['primary_group_id']} · rank {row['review_rank']}"
                    choices[title] = (review, page)
                    seen.add(identity)
    if not choices:
        return None
    choice = st.selectbox(
        "Recorded pocket evidence", options=list(choices), key=f"{key_prefix}_pocket_source",
        help="Uses this exact review group and its recorded model/pocket coordinates.",
    )
    review, page = choices[choice]
    return load_pocket_source(bundle=review, group_page=page)


def _render_protein_imager_link(
    *, key_prefix: str, members: pd.DataFrame | None = None, group_id: str = "",
    context_identity: str = "", connection: object | None = None, config: AppConfig | None = None,
    pocket_bundle: PocketReviewBundle | None = None, pocket_group_page: str = "",
) -> None:
    """Prepare selected full coordinate files, download them and open Protein Imager."""
    st.markdown("#### Protein Imager — prepare upload data")
    if members is None:
        try:
            group_id, members, context_identity = _protein_imager_source_choice(
                connection=connection, config=config, key_prefix=key_prefix,
            )
        except AppError as exc:
            st.warning(str(exc))
            members = pd.DataFrame()
    else:
        st.caption(f"Prepare proteins from the current selection: {group_id}")
    try:
        candidates = hog_model_candidates(members=protein_imager_member_rows(rows=members))
    except AppError as exc:
        st.warning(str(exc))
        candidates = ()
    labels = {candidate.accession: candidate.label for candidate in candidates}
    species = {candidate.accession: candidate.species for candidate in candidates}
    selected = st.multiselect(
        "Proteins to prepare for Protein Imager", options=list(labels), default=list(labels),
        format_func=labels.__getitem__, key=f"{key_prefix}_members_{group_id}",
        help="Select the group members to include when preparing files for Protein Imager.",
    )
    if not labels:
        st.caption("Select a canonical UniProt accession; local identifiers are not guessed.")
    pocket_source = None
    pocket_error = ""
    try:
        pocket_source = _protein_imager_pocket_source(
            config=config, bundle=pocket_bundle, group_page=pocket_group_page,
            group_id=group_id, selected=selected, key_prefix=key_prefix,
        )
    except AppError as exc:
        pocket_error = str(exc)
        st.warning(pocket_error)
    original_models = ()
    if pocket_source is not None:
        st.caption(
            "Recorded pocket residues, scores and native coordinates will be included. "
            "Full atoms require the exact original prediction model. Otherwise files are "
            "labelled CA_only and show pocket locations only."
        )
        with st.expander("Original pocket prediction models for atom-level inspection"):
            uploads = st.file_uploader(
                "Original prediction mmCIF files (optional)", type=["cif", "mmcif"],
                accept_multiple_files=True, key=f"{key_prefix}_original_models",
                help="Optional: exact original files from the E3 run. Their SHA-256 must match "
                     "the review. Current downloads are also checked for an exact match.",
            )
            original_models = tuple(upload.getvalue() for upload in uploads)
            st.caption(
                "These files are checked locally against the report's original model checksum. "
                "Upload the prepared files to Protein Imager manually after downloading."
            )
    else:
        st.info(
            "No matching recorded pocket review is available here. This preparation contains "
            "protein structures only. Configure the matching plant or human/plant pocket "
            "review to include pocket residues, scores and geometry."
        )
    fingerprint = (
        context_identity, group_id, tuple(selected), pocket_error,
        pocket_source.document_sha256 if pocket_source is not None else "",
        tuple(hashlib.sha256(model).hexdigest() for model in original_models),
    )
    state_key = f"{key_prefix}_prepared_data"
    stored = st.session_state.get(state_key)
    if isinstance(stored, dict) and stored.get("fingerprint") != fingerprint:
        st.session_state.pop(state_key, None)
    if len(selected) > MAX_BUNDLE_MODELS:
        st.warning(f"Select at most {MAX_BUNDLE_MODELS:,} models for one preparation.")
    st.caption(
        "1. Select proteins. 2. Prepare data, including recorded pockets when available. "
        "3. Download a .cif or ZIP below, then open Protein Imager and upload the .cif files."
    )
    if st.button(
        "Prepare Protein Imager data", key=f"{key_prefix}_prepare", type="primary",
        disabled=not selected or len(selected) > MAX_BUNDLE_MODELS or bool(pocket_error),
        help="Downloads full coordinate models from AlphaFold Database; PAE is not required.",
    ):
        st.session_state.pop(state_key, None)
        try:
            with st.spinner(
                "Downloading structures and preparing Protein Imager files…", show_time=True,
            ):
                prepared = prepare_protein_imager_data(
                    group_id=group_id, accessions=selected, species_by_accession=species,
                    pocket_source=pocket_source, original_models=original_models,
                )
            st.session_state[state_key] = {"fingerprint": fingerprint, "prepared": prepared}
        except AppError as exc:
            st.error(f"Protein Imager preparation failed: {exc}")
    stored = st.session_state.get(state_key, {})
    prepared = stored.get("prepared") if stored.get("fingerprint") == fingerprint else None
    if isinstance(prepared, ProteinImagerPreparation):
        audit = pd.DataFrame(asdict(record) for record in prepared.records)
        _display_dataframe(frame=audit, height=220)
        if prepared.files or prepared.pocket_files:
            st.success(
                f"Ready: {len(prepared.files):,} current models and "
                f"{len(prepared.pocket_files):,} recorded pocket inspection files."
            )
            st.download_button(
                "Download Protein Imager upload files (ZIP)", data=prepared.payload,
                file_name=f"{safe_file_stem(value=group_id)}_protein_imager_files.zip",
                mime="application/zip", key=f"{key_prefix}_zip_download",
            )
        if prepared.files:
            files = {file.accession: file for file in prepared.files}
            chosen = st.selectbox(
                "Structure file to download", options=list(files),
                key=f"{key_prefix}_download_model",
                help="Choose the prepared coordinate file to save for use in another viewer.",
            )
            model = files[chosen]
            st.download_button(
                "Download selected structure for Protein Imager (mmCIF)", data=model.data,
                file_name=model.filename, mime="chemical/x-mmcif", key=f"{key_prefix}_cif_download",
            )
            st.caption(
                "Extract the ZIP and load its models/*.cif files, or upload the direct mmCIF."
            )
        elif not prepared.pocket_files:
            st.warning(
                "No requested model was available. The retrieval audit records each outcome."
            )
            st.download_button(
                "Download Protein Imager retrieval audit (ZIP)", data=prepared.payload,
                file_name=f"{safe_file_stem(value=group_id)}_protein_imager_audit.zip",
                mime="application/zip", key=f"{key_prefix}_audit_download",
            )
        skipped = [record.accession for record in prepared.records if record.status != "included"]
        if skipped and prepared.files:
            st.warning("Unavailable models: " + ", ".join(skipped) + ". See the audit above.")
        if prepared.pocket_audit:
            _display_dataframe(frame=pd.DataFrame(prepared.pocket_audit), height=220)
            if any(row["representation"] == "CA_trace_only" for row in prepared.pocket_audit):
                st.warning(
                    "CA_only files contain recorded C-alpha positions only. They show pocket "
                    "locations; side chains, atomic surfaces and cavity volumes require the "
                    "exact original prediction model. Do not overlay unchecked current models."
                )
            if any(row["representation"] in {"not_recorded", "no_recorded_coordinates"}
                   for row in prepared.pocket_audit):
                st.info("Some selected proteins lack recorded pocket coordinates; see the audit.")
            if any(row["exported_pockets"] < row["recorded_pockets"]
                   for row in prepared.pocket_audit):
                st.warning(
                    "Some recorded pockets have no mapped coordinates. Their scores remain "
                    "in pocket_scores.tsv; the audit records how many pockets were exported."
                )
        if prepared.pocket_files:
            pocket_files = {file.filename: file for file in prepared.pocket_files}
            chosen_pocket = st.selectbox(
                "Pocket inspection file to download", options=list(pocket_files),
                key=f"{key_prefix}_download_pocket",
                help="Choose a prepared file for closer inspection of a predicted binding site.",
            )
            file = pocket_files[chosen_pocket]
            st.download_button(
                "Download selected pocket inspection file (mmCIF)", data=file.data,
                file_name=file.filename, mime="chemical/x-mmcif", key=f"{key_prefix}_pocket_cif",
            )
            st.caption(
                "Extract the ZIP. Load a pockets/*_protein.cif and its matching pocket files "
                "together without separate alignment. Select each pocket structure in Protein "
                "Imager to colour it or show sticks. Pocket scores and residue IDs are in the "
                "supplementary TSV files; the website does not import those scores."
            )
    st.link_button("Open Protein Imager", PROTEIN_IMAGER_URL)
    st.caption(
        "The link opens Protein Imager for manual file upload. Current AlphaFold models are "
        "under models/; recorded pocket inspection files are under pockets/ when available. "
        "Pocket exports keep their recorded native coordinates; no E3 superposition is applied."
    )


def _render_external_protein_links(*, identifier: str, role: str) -> None:
    """Open an explicitly selected canonical accession without guessing a local alias."""
    molstar = build_molstar_alphafold_url(accession=identifier)
    alphafold = build_alphafold_entry_url(accession=identifier)
    if molstar is None:
        st.caption(f"The {role} protein has no canonical UniProt link; use its exact input files.")
        return
    columns = st.columns(2)
    columns[0].link_button(f"Open {role} protein in Mol*", molstar)
    columns[1].link_button(f"Open {role} protein in AlphaFold DB", alphafold)


def _render_external_hog_pair(*, members: pd.DataFrame, selected_hog: str) -> None:
    """Render selected HOG-member links and an exact, species-bound pair FASTA."""
    labels = dict(zip(members["member_key"], members["label"], strict=True))
    first = st.selectbox(
        "First protein for external tools", options=list(labels),
        format_func=labels.__getitem__, key="external_links_first_member",
        help="Choose the query protein whose identifiers populate the external links.",
    )
    by_key = members.set_index("member_key", drop=False)
    first_row = by_key.loc[first]
    st.code(f"{first_row['identifier']} | {first_row['member_species']}")
    _render_external_protein_links(identifier=str(first_row["identifier"]), role="first")
    if len(labels) < 2:
        st.info("This HOG has one member. Model preparation is available below.")
        return
    second = st.selectbox(
        "Second protein for pairwise tools", options=[key for key in labels if key != first],
        format_func=labels.__getitem__, key="external_links_second_member",
        help="Choose the comparison partner for tools that accept two proteins.",
    )
    second_row = by_key.loc[second]
    st.code(f"{second_row['identifier']} | {second_row['member_species']}")
    st.caption(
        "This is your exploratory external pair. It does not change the recorded "
        "structural reference, alignments or rankings."
    )
    actions = external_pair_actions(
        reference_accession=first_row["identifier"],
        comparison_accession=second_row["identifier"],
    )
    _render_external_protein_links(identifier=str(second_row["identifier"]), role="second")
    if actions.emerald_url is not None and (
        actions.reference_accession != actions.comparison_accession
    ):
        st.link_button("Open selected pair in EMERALD", actions.emerald_url)
    else:
        st.caption(
            "For local, isoform or shared accessions, load the exact pair FASTA "
            "into EMERALD manually."
        )
    try:
        fasta = external_hog_pair_fasta(
            members=members, first_member_key=str(first), second_member_key=str(second),
        )
    except AppError as exc:
        st.caption(f"Exact pair FASTA is unavailable: {exc}")
    else:
        st.download_button(
            "Download selected HOG pair FASTA", data=fasta,
            file_name=f"{safe_file_stem(value=selected_hog)}_external_pair.fasta",
            mime="text/x-fasta", key="external_links_pair_fasta",
        )


def _render_external_hog_context(
    *, connection: object, config: AppConfig,
) -> tuple[str, pd.DataFrame, str] | None:
    """Select a complete HOG context and prepare the chosen external-tool inputs."""
    if not enriched_hog_capability(connection=connection)["membership_available"]:
        st.info(
            "HOG selection needs root-level membership. Tool start pages remain available below."
        )
        return
    identity = source_identity(config=config)
    cache = st.session_state.get("external_links_context", {})
    if cache.get("source") != identity:
        cache = {"source": identity}
        st.session_state["external_links_context"] = cache
        for key in (
            "external_links_selected_hog", "external_links_first_member",
            "external_links_second_member", "external_links_alphafold_bundle",
        ):
            st.session_state.pop(key, None)
    try:
        if "hogs" not in cache:
            with st.spinner("Loading HOG choices…", show_time=True):
                cache["hogs"] = collect_external_hogs(connection=connection)
        choices = within_hog_choice_labels(hogs=cache["hogs"])
        if not choices:
            st.info("No root HOG with member records is available in this resource.")
            return
        selected_hog = st.selectbox(
            "HOG for external tools", options=list(choices),
            format_func=choices.__getitem__, key="external_links_selected_hog",
            help="Search by exact HOG identifier or recorded pre/post-structure rank.",
        )
        if cache.get("hog_id") != selected_hog:
            members = collect_external_hog_members(connection=connection, hog_id=str(selected_hog))
            cache.update(hog_id=selected_hog, members=members)
            st.session_state.pop("external_links_alphafold_bundle", None)
            st.session_state.pop("external_links_first_member", None)
            st.session_state.pop("external_links_second_member", None)
        members = cache["members"]
    except AppError as exc:
        st.warning(str(exc))
        return
    st.caption(
        f"Selected {selected_hog}: {len(members):,} published member rows. "
        "Choices include members without structural evidence and do not use the preview-row cap."
    )
    with st.expander("Selected HOG members and exact-sequence availability"):
        _display_dataframe(frame=members[[
            "identifier", "member_species", "member_raw_identifier", "sequence_status",
        ]])
    render_species_counts(
        counts=member_species_counts(rows=members, species_column="member_species"),
        key=f"external_{selected_hog}", description=f"All published members of {selected_hog}.",
    )
    _render_external_hog_pair(members=members, selected_hog=str(selected_hog))
    _render_hog_model_bundle(
        selected_hog=str(selected_hog), members=members, key_prefix="external_links",
        context_identity=identity, include_protein_imager=True,
    )
    return str(selected_hog), members, identity


def _render_external_links(*, connection: object, config: AppConfig) -> None:
    """Render HOG-specific hand-offs with a separate directory of service start pages."""
    st.subheader("External links")
    st.markdown(
        "Choose a HOG and proteins here to open populated links or prepare exact input files. "
        "Existing links and preparation controls also remain on their original E3 pages."
    )
    context = _render_external_hog_context(connection=connection, config=config)
    if context is None:
        _render_protein_imager_link(
            key_prefix="external_pi", connection=connection, config=config,
        )
    else:
        group_id, members, identity = context
        _render_protein_imager_link(
            key_prefix="external_pi", members=members, group_id=group_id,
            context_identity=identity, config=config,
        )
    with st.expander("Tool start pages and preparation notes", expanded=False):
        st.caption("These generic links open each service without a selected protein or HOG.")
        for resource in EXTERNAL_RESOURCES:
            if resource.url == PROTEIN_IMAGER_URL:
                continue
            with st.container(border=True):
                st.markdown(f"#### {resource.name}")
                st.write(resource.purpose)
                st.markdown("**Prepare in the E3 app:** " + ", ".join(resource.source_pages))
                st.caption(resource.preparation)
                st.link_button(f"Open {resource.name} (start page)", resource.url)
    st.caption(
        "External results do not change the recorded E3 predictions or rankings. "
        "Remote prediction/annotation jobs still use the explicit submission controls "
        "in the Protein research workbench."
    )


def _render_section(
    *,
    connection: object,
    config: AppConfig,
    section: str,
    show_heading: bool = True,
) -> None:
    """Render one scientific section with independent table controls."""
    specification = SECTION_SPECS[section]
    if show_heading:
        st.subheader(str(specification["title"]))
        st.caption(str(specification["description"]))
    if section == "ligandability":
        _render_protein_imager_link(
            key_prefix="ligandability_pi", connection=connection, config=config,
        )
    relations = relations_for_section(connection, section)
    if not relations:
        st.info(
            "This release does not contain a recognised relation for this section. "
            "Unavailable evidence is not interpreted as a biological negative."
        )
        return
    relation = st.selectbox(
        "Result table",
        relations,
        key=f"{section}_relation",
        help=(
            "Each table records a different level of evidence. Check the row description before "
            "filtering."
        ),
    )
    columns = relation_columns(connection, relation)
    selected = st.multiselect(
        "Columns to display",
        columns,
        default=default_columns(section, columns),
        key=f"{section}_columns",
        help="Every available source column remains selectable for audit and export.",
    )
    requested = st.number_input(
        "Rows to display",
        min_value=1,
        max_value=config.max_rows,
        value=min(100, config.max_rows),
        key=f"{section}_rows",
        help="Limit the preview and its table downloads. Complete exports have their own controls.",
    )
    if not selected:
        st.warning("Select at least one column.")
        return
    result = preview_selected_columns(
        connection,
        relation,
        selected,
        int(requested),
    )
    _display_dataframe(frame=result)
    render_table_downloads(
        frame=result,
        file_stem=f"{section}_{relation}",
        tsv_label="Download displayed rows as TSV",
        excel_label="Download displayed rows as Excel",
        key=f"{section}_download",
    )


def _orthology_group_type_control(*, key: str) -> str:
    """Render the shared OrthoFinder group-level selector."""
    selected_group_type = st.radio(
        "OrthoFinder grouping level",
        options=("hierarchical_orthogroup", "orthogroup"),
        format_func=lambda value: ORTHOLOGY_GROUP_LABELS[value],
        horizontal=True,
        key=key,
        help=(
            "HOG means hierarchical orthogroup. The N0 groups reconcile rooted "
            "gene trees with the species tree and are used by final prioritisation. "
            "The OG groups come from the original MCL-based Orthogroups.tsv output "
            "and are retained as a broader legacy view."
        ),
    )
    st.caption(
        "N0.HOG… = root-level phylogenetic hierarchical orthogroup; "
        "OG… = original MCL-based OrthoFinder orthogroup."
    )
    return selected_group_type


def _render_orthofinder_explorer(
    *, connection: object, config: AppConfig
) -> None:
    """Render release-wide OrthoFinder metrics, filters, plots and group table."""
    st.subheader("Expanded cross-species orthology")
    st.caption(
        "This page summarises OrthoFinder membership independently of DeepClust. "
        "The recommended N0 hierarchical orthogroups are phylogenetic evolutionary "
        "groups; the original OG groups are retained as a legacy MCL view. A "
        "DeepClust cluster remains a non-phylogenetic sequence-neighbourhood input "
        "to candidate discovery."
    )
    group_type = _orthology_group_type_control(key="orthology_group_type")
    relation = select_orthology_relation(
        relation_names=list_relations(connection),
        group_type=group_type,
    )
    if relation is None:
        st.info(
            "This release does not contain the selected OrthoFinder membership "
            "relation. Unavailable membership is not interpreted as absence."
        )
        _render_section(connection=connection, config=config, section="orthology")
        return
    try:
        metrics = collect_orthology_metrics(
            connection=connection,
            relation=relation,
        )
        species_values = collect_orthology_species(
            connection=connection,
            relation=relation,
        )
        distribution = collect_orthology_size_distribution(
            connection=connection,
            relation=relation,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    metric_columns = st.columns(6)
    metric_columns[0].metric("Input sequence memberships", f"{metrics['input_sequences']:,}")
    metric_columns[1].metric("Input species", f"{metrics['input_species']:,}")
    metric_columns[2].metric("OrthoFinder groups", f"{metrics['group_count']:,}")
    metric_columns[3].metric(
        "Groups with E3 seed evidence", f"{metrics['seeded_group_count']:,}"
    )
    metric_columns[4].metric(
        "Groups containing every species",
        f"{metrics['all_species_group_count']:,}",
    )
    metric_columns[5].metric(
        "Largest group",
        f"{metrics['largest_group_size']:,}",
        help=str(metrics["largest_group_id"]),
    )
    st.caption(
        f"Source: `{relation}`. Membership rows are counted as input sequence "
        "memberships; a sequence appearing in separate grouping levels is counted "
        "only within the currently selected level."
    )

    log_x, log_y = st.columns(2)
    with log_x:
        use_log_group_size = st.checkbox(
            "Log-transform group-size axis",
            value=False,
            key="orthology_log_group_size_axis",
            help="Use a log scale to separate small groups when a few groups have many members.",
        )
    with log_y:
        use_log_group_count = st.checkbox(
            "Log-transform group-count axis",
            value=False,
            key="orthology_log_group_count_axis",
            help="Use a log scale to make rare and frequent group sizes visible together.",
        )
    figure = px.bar(
        distribution,
        x="member_count",
        y="group_count",
        color="species_breadth",
        labels={
            "member_count": "Members in OrthoFinder group",
            "group_count": "Number of groups",
            "species_breadth": "Species breadth",
        },
        title="OrthoFinder group-size distribution",
        color_discrete_map={
            "One species only": "#8c6bb1",
            "Multiple species (not all)": "#3182bd",
            "All input species": "#31a354",
        },
    )
    figure.update_layout(barmode="stack", legend_title_text="Species breadth")
    figure.update_xaxes(type="log" if use_log_group_size else "linear")
    figure.update_yaxes(type="log" if use_log_group_count else "linear")
    st.plotly_chart(
        figure,
        width="stretch",
        key="orthology_size_distribution_plot",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem=f"{group_type}_size_distribution",
        label="Download group-size graph as PDF",
        key="orthology_size_distribution_pdf",
    )
    st.caption(
        "The purple category explicitly retains groups whose members all come "
        "from one species; it does not discard them as uninformative."
    )

    st.markdown("#### Filter OrthoFinder groups")
    filter_one, filter_two = st.columns(2)
    with filter_one:
        required_species = st.multiselect(
            "Must contain every selected species",
            species_values,
            key="orthology_required_species",
            help="Retain groups with at least one member from each of the selected species.",
        )
        breadth = st.selectbox(
            "Species breadth",
            options=("all", "one_species", "multiple_species", "all_species"),
            format_func=lambda value: {
                "all": "All breadth classes",
                "one_species": "One species only",
                "multiple_species": "Multiple species, but not all",
                "all_species": "Every input species",
            }[value],
            key="orthology_breadth",
            help="Filter by the count of distinct species represented in a group.",
        )
    try:
        taxonomy_authority = load_taxonomy_authority(
            taxonomy_map=config.taxonomy_map
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    taxonomy = taxonomy_authority.species_taxonomy
    mapped_species = set(taxonomy["source_species_name"].dropna().astype(str))
    represented_taxonomy = taxonomy[
        taxonomy["source_species_name"].astype(str).isin(species_values)
    ].copy()
    with filter_two:
        taxonomy_roles = st.multiselect(
            "Must contain a member from any selected curated taxonomy role",
            options=sorted(represented_taxonomy["role"].dropna().astype(str).unique()),
            format_func=lambda value: value.replace("_", " ").title(),
            key="orthology_taxonomy_roles",
            help=(
                "This uses only reviewed mappings from the active taxonomy authority. "
                "Species without an exact source-label match remain unclassified."
            ),
        )
        taxon_labels = {
            str(row.source_species_name): (
                f"{row.canonical_species_name} (NCBI taxon {int(row.taxon_id)})"
            )
            for row in represented_taxonomy.itertuples(index=False)
        }
        selected_taxa = st.multiselect(
            "Curated taxa (any selected taxon)",
            options=list(taxon_labels),
            format_func=taxon_labels.__getitem__,
            key="orthology_taxa",
            help="Keep groups matching any chosen taxon. Leave empty to include all taxa.",
        )
        seeded_only = st.checkbox(
            "Only groups linked to inherited E3 seed evidence",
            value=False,
            key="orthology_seeded_only",
            help=(
                "Keep groups with a recorded link to E3 seeds. Membership alone does not "
                "establish activity."
            ),
        )
        maximum_rows = st.number_input(
            "Maximum groups to display",
            min_value=1,
            max_value=min(100_000, max(config.max_rows, 1)),
            value=min(1000, config.max_rows),
            key="orthology_maximum_rows",
            help="Bound the number of matching groups shown in this view.",
        )
    role_species = represented_taxonomy[
        represented_taxonomy["role"].astype(str).isin(taxonomy_roles)
    ]["source_species_name"].dropna().astype(str).tolist()
    if taxonomy_roles and selected_taxa:
        taxonomy_species = sorted(set(role_species).intersection(selected_taxa))
    elif taxonomy_roles:
        taxonomy_species = role_species
    else:
        taxonomy_species = selected_taxa
    unmapped_count = len(set(species_values).difference(mapped_species))
    st.caption(
        f"Taxonomy authority: `{taxonomy_authority.source_label}`. It covers "
        f"{len(set(species_values).intersection(mapped_species))} of "
        f"{len(species_values)} exact source labels; {unmapped_count} remain "
        "unclassified and are not silently assigned. "
        f"Reviewed mappings: {taxonomy_authority.reviewed_row_count:,}; "
        f"non-reviewed rows excluded: {taxonomy_authority.excluded_row_count:,}."
    )
    lineage_ids = {
        int(token)
        for value in represented_taxonomy["lineage_taxon_ids"].fillna("")
        for token in str(value).split(";")
        if token.strip()
    }
    taxonomy_nodes = taxonomy_authority.taxonomy_nodes
    represented_nodes = taxonomy_nodes[
        taxonomy_nodes["taxon_id"].astype(int).isin(lineage_ids)
    ].copy()
    taxon_choice_labels = taxonomy_choice_labels(represented_nodes)
    exact_taxon_ids = set(
        represented_taxonomy["taxon_id"].dropna().astype(int).tolist()
    )
    exact_options = [
        taxon_id for taxon_id in taxon_choice_labels if taxon_id in exact_taxon_ids
    ]
    clade_options = list(taxon_choice_labels)
    with st.expander("Taxon-ID inclusion and exclusion", expanded=False):
        st.caption(
            "All active selectors are combined with AND. ‘Include clade’ allows "
            "members outside the clade and reports them. ‘Only in clade’ rejects "
            "groups with outside or unmapped members."
        )
        taxonomy_one, taxonomy_two, taxonomy_three = st.columns(3)
        with taxonomy_one:
            required_exact_taxon_ids = st.multiselect(
                "Must contain exact taxon IDs",
                exact_options,
                format_func=taxon_choice_labels.__getitem__,
                key="orthology_required_exact_taxon_ids",
                help=(
                    "Require the exact selected taxon IDs. Use clades to include their "
                    "descendants."
                ),
            )
            include_clade_taxon_ids = st.multiselect(
                "Include clades (outside members allowed)",
                clade_options,
                format_func=taxon_choice_labels.__getitem__,
                key="orthology_include_clade_taxon_ids",
                help=(
                    "Require the selected clade coverage while allowing members outside those "
                    "clades."
                ),
            )
        with taxonomy_two:
            only_clade_taxon_ids = st.multiselect(
                "Only in clades (no outside members)",
                clade_options,
                format_func=taxon_choice_labels.__getitem__,
                key="orthology_only_clade_taxon_ids",
                help="Restrict membership to the chosen clades and their descendants.",
            )
            excluded_exact_taxon_ids = st.multiselect(
                "Exclude exact taxon IDs",
                exact_options,
                format_func=taxon_choice_labels.__getitem__,
                key="orthology_excluded_exact_taxon_ids",
                help=(
                    "Remove groups containing the selected taxon IDs. Descendants have separate "
                    "IDs."
                ),
            )
        with taxonomy_three:
            excluded_clade_taxon_ids = st.multiselect(
                "Exclude clades and descendants",
                clade_options,
                format_func=taxon_choice_labels.__getitem__,
                key="orthology_excluded_clade_taxon_ids",
                help="Remove groups containing a selected clade or any of its descendants.",
            )
            st.info(
                "Example: include Poaceae (4479), exclude exact potato (4113)."
            )
    try:
        compiled_taxonomy = compile_taxonomy_filters(
            filters=taxonomy_filters(
                required_exact_taxon_ids=required_exact_taxon_ids,
                include_clade_taxon_ids=include_clade_taxon_ids,
                only_clade_taxon_ids=only_clade_taxon_ids,
                excluded_exact_taxon_ids=excluded_exact_taxon_ids,
                excluded_clade_taxon_ids=excluded_clade_taxon_ids,
            ),
            species_taxonomy=taxonomy,
            available_species=species_values,
            taxonomy_nodes=taxonomy_nodes,
        )
        groups = collect_orthology_group_summary(
            connection=connection,
            relation=relation,
            required_species=required_species,
            taxonomy_species=taxonomy_species,
            compiled_taxonomy=compiled_taxonomy,
            breadth=breadth,
            seeded_only=seeded_only,
            maximum_rows=int(maximum_rows),
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    if groups.empty:
        st.info("No OrthoFinder group matches the selected filters.")
    else:
        _display_dataframe(frame=groups, height=620)
        render_table_downloads(
            frame=groups,
            file_stem=f"filtered_{group_type}_summary",
            tsv_label="Download filtered groups as TSV",
            excel_label="Download filtered groups as Excel",
            key="orthology_group_summary_download",
        )
        composition_group = st.selectbox(
            "Group for species composition", options=groups["group_id"].tolist(), index=None,
            key="orthology_composition_group",
            help="Inspect how this group’s recorded members are distributed across species.",
        )
        if composition_group:
            profile = quick_group_profile(
                connection=connection, group_id=str(composition_group), maximum_rows=1,
            )
            render_species_counts(
                counts=profile["species_composition"], key=f"orthology_{composition_group}",
                description=f"All recorded members of {composition_group}.", expanded=True,
            )
    with st.expander("Browse the underlying orthology relations"):
        _render_section(
            connection=connection,
            config=config,
            section="orthology",
            show_heading=False,
        )


def _render_deepclust_onekp_explorer(
    *, connection: object, config: AppConfig
) -> None:
    """Render candidate-relevant DeepClust coverage including parsed 1KP data."""
    st.markdown("### DeepClust and 1KP sequence neighbourhoods")
    st.caption(
        "This is the complementary discovery view. It includes 1KP sequences "
        "that were clustered by DeepClust, but it does not call them "
        "OrthoFinder orthologues. Rows are E3-seeded sequence neighbourhoods; "
        "membership alone is not evidence that every protein is an E3 ligase."
    )
    relation = select_deepclust_relation(
        relation_names=list_relations(connection)
    )
    if relation is None:
        st.info(
            "This release has no compact candidate-evidence relation, so "
            "DeepClust/1KP coverage is unavailable rather than zero."
        )
        return
    try:
        metrics = collect_deepclust_metrics(
            connection=connection,
            relation=relation,
        )
        distribution = collect_onekp_coverage_distribution(
            connection=connection,
            relation=relation,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    columns = st.columns(6)
    columns[0].metric("E3-seeded neighbourhoods", f"{metrics['cluster_count']:,}")
    columns[1].metric(
        "Raw cluster-member links",
        f"{metrics['raw_cluster_member_links']:,}",
    )
    columns[2].metric(
        "Strict cluster-member links",
        f"{metrics['strict_cluster_member_links']:,}",
    )
    columns[3].metric(
        "Neighbourhoods with raw 1KP",
        f"{metrics['clusters_with_raw_onekp']:,}",
    )
    columns[4].metric(
        "Neighbourhoods with strict 1KP",
        f"{metrics['clusters_with_strict_onekp']:,}",
    )
    columns[5].metric(
        "Strict 1KP cluster-species links",
        f"{metrics['strict_onekp_cluster_species_links']:,}",
        help=(
            "Sum of distinct parsed 1KP species within each cluster. The same "
            "species in two clusters contributes two links."
        ),
    )
    st.caption(
        "Source: `candidate_evidence`, derived from the full 1KP+ discovery "
        "resource. Counts are cluster-member, cluster-sample or cluster-species "
        "links and are labelled that way to avoid implying a global unique count."
    )
    log_x, log_y = st.columns(2)
    with log_x:
        use_log_onekp_species = st.checkbox(
            "Log-transform 1KP-species axis",
            value=False,
            key="deepclust_log_onekp_species_axis",
            help="The zero-coverage bar is omitted by a logarithmic x-axis.",
        )
    with log_y:
        use_log_neighbourhood_count = st.checkbox(
            "Log-transform neighbourhood-count axis",
            value=False,
            key="deepclust_log_neighbourhood_count_axis",
            help="Use a log scale when neighbourhood counts differ by orders of magnitude.",
        )
    plotted_distribution = distribution
    if use_log_onekp_species:
        plotted_distribution = distribution[
            distribution["strict_onekp_species_count"] > 0
        ].copy()
        st.caption(
            "The log-scaled 1KP-species axis excludes the zero-coverage bin; "
            "turn log x off to restore it."
        )
    figure = px.bar(
        plotted_distribution,
        x="strict_onekp_species_count",
        y="cluster_count",
        labels={
            "strict_onekp_species_count": "Strict parsed 1KP species in neighbourhood",
            "cluster_count": "E3-seeded DeepClust neighbourhoods",
        },
        title="Strict 1KP species coverage across E3-seeded sequence neighbourhoods",
    )
    figure.update_traces(marker_color="#0b7a75")
    figure.update_xaxes(type="log" if use_log_onekp_species else "linear")
    figure.update_yaxes(
        type="log" if use_log_neighbourhood_count else "linear"
    )
    st.plotly_chart(
        figure,
        width="stretch",
        key="deepclust_onekp_coverage_plot",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem="deepclust_onekp_species_coverage",
        label="Download 1KP coverage graph as PDF",
        key="deepclust_onekp_coverage_pdf",
    )

    st.markdown("#### Filter sequence neighbourhoods")
    first, second = st.columns(2)
    with first:
        seed_query = st.text_area(
            "Inherited E3 seed identifier(s)",
            value="",
            key="deepclust_seed_query",
            help=(
                "Paste one or several identifiers separated by spaces, new "
                "lines, commas or semicolons. Blank retains every seed."
            ),
        )
        seed_match_mode = st.radio(
            "When several seeds are entered",
            options=("any", "all"),
            format_func=lambda value: (
                "Match any entered seed" if value == "any" else "Match every entered seed"
            ),
            horizontal=True,
            key="deepclust_seed_match_mode",
            help=(
                "Choose whether a matching neighbourhood must contain any or all of the entered "
                "seeds."
            ),
        )
        cluster_query = st.text_input(
            "DeepClust representative contains",
            value="",
            key="deepclust_cluster_query",
            help="Find a neighbourhood using part of its representative protein identifier.",
        )
    with second:
        onekp_mode = st.selectbox(
            "1KP coverage",
            options=("all", "raw", "strict"),
            format_func=lambda value: {
                "all": "All neighbourhoods, including no 1KP coverage",
                "raw": "At least one raw 1KP member",
                "strict": "At least one strict 1KP member",
            }[value],
            key="deepclust_onekp_mode",
            help="Filter by recorded One Thousand Plant Transcriptomes (1KP) coverage.",
        )
        minimum_species = st.number_input(
            "Minimum strict parsed 1KP species",
            min_value=0,
            max_value=1_000_000,
            value=0,
            step=1,
            key="deepclust_minimum_onekp_species",
            help=(
                "Require this many distinct 1KP species recognised by the strict identifier "
                "parser."
            ),
        )
        maximum_rows = st.number_input(
            "Maximum neighbourhoods to display",
            min_value=1,
            max_value=min(100_000, max(config.max_rows, 1)),
            value=min(1000, max(config.max_rows, 1)),
            step=100,
            key="deepclust_maximum_rows",
            help="Limit the number of matching neighbourhoods shown in this view.",
        )
    try:
        summary = collect_deepclust_summary(
            connection=connection,
            relation=relation,
            seed_queries=(seed_query,),
            match_mode=seed_match_mode,
            onekp_mode=onekp_mode,
            minimum_strict_onekp_species=int(minimum_species),
            cluster_query=cluster_query,
            maximum_rows=int(maximum_rows),
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    if summary.empty:
        st.info("No DeepClust sequence neighbourhood matches the selected filters.")
        return
    _display_dataframe(frame=summary, height=650)
    render_table_downloads(
        frame=summary,
        file_stem="deepclust_onekp_sequence_neighbourhoods",
        tsv_label="Download filtered neighbourhoods as TSV",
        excel_label="Download filtered neighbourhoods as Excel",
        key="deepclust_onekp_summary_download",
    )
    st.caption(
        "The current integrated release publishes cluster-level 1KP counts, "
        "not its full 25-million-sequence member relation. Exact 1KP member "
        "rows therefore remain unavailable in this panel rather than being inferred."
    )


def _render_orthology_explorer(
    *, connection: object, config: AppConfig
) -> None:
    """Render separate OrthoFinder and DeepClust/1KP evidence views."""
    _render_orthofinder_explorer(connection=connection, config=config)
    st.divider()
    _render_deepclust_onekp_explorer(connection=connection, config=config)


def _render_terminal_conservation(
    *, connection: object, config: AppConfig,
) -> None:
    """Render a bounded conservation screen with readable, auditable evidence.

    Args:
        connection: Open read-only DuckDB connection.
        config: Validated application configuration and reviewed taxonomy path.
    """
    st.subheader("C-terminal sequence conservation")
    st.info(
        "Find related plant proteins sharing an exact protein ending. The default is "
        "terminal asparagine (N) in at least 80% of assessed plant proteins. "
        "Human members are an independent comparison."
    )
    capability = terminal_sequence_capability(connection=connection)
    if not capability.available:
        st.warning(capability.reason)
        return
    if capability.candidate_bounded:
        st.warning(
            "Candidate-focused pilot screen: this release publishes sequences for E3 "
            "candidate-linked groups. It cannot establish a complete proteome-wide list "
            "of proteins with this ending."
        )
    try:
        taxonomy = load_taxonomy_authority(taxonomy_map=config.taxonomy_map)
        species_taxonomy = taxonomy.species_taxonomy
        species_labels = terminal_species_labels(species_taxonomy=species_taxonomy)
    except AppError as exc:
        st.warning(str(exc))
        return
    human_species = tuple(
        species_taxonomy.loc[species_taxonomy["taxon_id"] == 9606, "source_species_name"]
    )
    arabidopsis_species = tuple(
        species_taxonomy.loc[species_taxonomy["taxon_id"] == 3702, "source_species_name"]
    )
    plant_species = tuple(sorted(
        set(species_taxonomy.loc[
            species_taxonomy["role"].fillna("").eq(other="target_plant"), "source_species_name"
        ]).difference(human_species)
    ))
    if not plant_species:
        st.warning("The active reviewed taxonomy contains no target-plant source labels.")
        return
    group_type = _orthology_group_type_control(key="terminal_group_type")
    try:
        available_species = collect_terminal_species(connection=connection, group_type=group_type)
    except AppError as exc:
        st.warning(str(exc))
        return
    represented = species_taxonomy.loc[
        species_taxonomy["source_species_name"].isin(values=available_species)
    ]
    represented_ids = {
        int(token)
        for value in represented["lineage_taxon_ids"]
        for token in str(value).split(";") if token.strip()
    } | set(represented["taxon_id"].astype(int))
    nodes = taxonomy.taxonomy_nodes.loc[
        taxonomy.taxonomy_nodes["taxon_id"].isin(values=represented_ids)
    ]
    taxon_labels = taxonomy_choice_labels(nodes=nodes)
    exact_options = [value for value in taxon_labels if value in set(represented["taxon_id"])]
    unmapped_species = sorted(set(available_species).difference(species_labels))
    st.caption(
        f"Sequence scope: {capability.scope_label}. Reviewed taxonomy: {taxonomy.source_label}. "
        f"{len(available_species) - len(unmapped_species):,}/{len(available_species):,} "
        "source species mapped. Accepted names and original source labels are retained."
    )
    if unmapped_species:
        with st.expander("Unresolved taxonomy in the sequence authority"):
            st.write("; ".join(unmapped_species))
            st.caption(
                "These labels stay unresolved. They never enter the reviewed plant "
                "denominator, and groups containing them fail an active only-in-clade filter."
            )
    maximum_rows = min(max(config.max_rows, 1), 100_000)
    with st.form("terminal_conservation_controls"):
        selected_plant_species = st.multiselect(
            "Plant species included in the conservation calculation",
            options=plant_species, default=plant_species,
            format_func=species_labels.__getitem__,
            key="terminal_plant_species",
            help=(
                "This selection defines the plant denominator; group taxonomy filters are separate."
            ),
        )
        controls = st.columns(spec=(1.1, 1.4, 1, 1, 1.4))
        with controls[0]:
            requested_terminal = st.text_input(
                "Exact C-terminal sequence", value=DEFAULT_TERMINAL_SEQUENCE, max_chars=50,
                key="terminal_sequence_input",
                help="One-letter amino-acid codes, exact and anchored to the final residue.",
            )
        with controls[1]:
            minimum_percent = st.slider(
                "Minimum matching plant members (%)", min_value=0, max_value=100,
                value=int(DEFAULT_MINIMUM_MATCH_FRACTION * 100), step=1,
                key="terminal_minimum_member_percent",
                help="Matching / assessed selected plant proteins. Human proteins are excluded.",
            )
        with controls[2]:
            minimum_members = int(st.number_input(
                "Minimum plant members", min_value=1, max_value=1_000_000,
                value=2, step=1, key="terminal_minimum_members",
                help="Count individual plant proteins. Several may belong to the same species.",
            ))
        with controls[3]:
            minimum_species = int(st.number_input(
                "Minimum plant species", min_value=1, max_value=max(len(plant_species), 1),
                value=min(2, len(plant_species)), step=1, key="terminal_minimum_species",
                help="Count distinct plant species represented by the group.",
            ))
        with controls[4]:
            arabidopsis_selected = bool(
                set(arabidopsis_species).intersection(selected_plant_species)
            )
            require_arabidopsis = st.checkbox(
                "Require an Arabidopsis match", value=arabidopsis_selected,
                disabled=not arabidopsis_selected, key="terminal_require_arabidopsis",
                help="Requires at least one matching reviewed Arabidopsis thaliana member.",
            )
        with st.expander("Species conservation and sequence coverage"):
            optional_controls = st.columns(spec=2)
            with optional_controls[0]:
                minimum_species_percent = st.slider(
                    "Minimum matching plant species (%)", min_value=0, max_value=100,
                    value=0, step=1, key="terminal_minimum_species_percent",
                    help=(
                        "Matching / assessed species. A species matches when at least one "
                        "assessed protein matches. Zero leaves this optional gate inactive."
                    ),
                )
            with optional_controls[1]:
                minimum_coverage_percent = st.slider(
                    "Minimum plant sequence coverage (%)", min_value=0, max_value=100,
                    value=0, step=1, key="terminal_minimum_coverage_percent",
                    help=(
                        "Assessed / published selected plant proteins within each group. "
                        "This does not measure coverage of complete source proteomes."
                    ),
                )
        selected_taxa: dict[str, list[int]] = {}
        with st.expander("Taxon-ID inclusion and exclusion"):
            st.caption(
                "These predicates test membership in the published group, irrespective of "
                "terminal matching. All active predicates use AND. Include accepts outside "
                "members; only-in rejects outside and unresolved members. Exclusion rejects "
                "the entire group. These controls do not change the plant denominator."
            )
            taxon_columns = st.columns(spec=2)
            for index, (field, label, options) in enumerate((
                ("required_exact_taxon_ids", "Must contain exact taxon IDs", exact_options),
                ("include_clade_taxon_ids", "Include clades (outside members allowed)",
                 list(taxon_labels)),
                ("only_clade_taxon_ids", "Only in clades (no outside members)", list(taxon_labels)),
                ("excluded_exact_taxon_ids", "Exclude exact taxon IDs", exact_options),
                ("excluded_clade_taxon_ids", "Exclude clades and descendants", list(taxon_labels)),
            )):
                with taxon_columns[index % 2]:
                    selected_taxa[field] = st.multiselect(
                        label, options=options, format_func=taxon_labels.__getitem__,
                        key=f"terminal_{field}",
                        help=(
                            "Exact IDs refer to individual taxa. Clade filters also consider "
                            "descendants."
                        ),
                    )
        row_limit = int(st.number_input(
            "Maximum qualifying groups to return", min_value=1, max_value=maximum_rows,
            value=min(1_000, maximum_rows), step=min(100, maximum_rows),
            key="terminal_result_limit",
            help="Limit the returned group list after applying the conservation filters.",
        ))
        st.form_submit_button("Apply C-terminal conservation screen")
    require_arabidopsis = bool(require_arabidopsis and arabidopsis_selected)
    try:
        terminal_sequence = normalise_terminal_sequence(value=requested_terminal)
        compiled = compile_taxonomy_filters(
            filters=taxonomy_filters(**selected_taxa), species_taxonomy=species_taxonomy,
            available_species=available_species, taxonomy_nodes=taxonomy.taxonomy_nodes,
        )
        summary = collect_terminal_group_summary(
            connection=connection, group_type=group_type, terminal_sequence=terminal_sequence,
            minimum_match_fraction=minimum_percent / 100.0,
            minimum_species_match_fraction=minimum_species_percent / 100.0,
            minimum_sequence_coverage_fraction=minimum_coverage_percent / 100.0,
            minimum_plant_members=minimum_members, minimum_plant_species=minimum_species,
            require_arabidopsis_match=require_arabidopsis, plant_species=selected_plant_species,
            compiled_taxonomy=compiled, human_species=human_species,
            arabidopsis_species=arabidopsis_species, maximum_rows=row_limit,
        )
        settings = terminal_screen_provenance(summary=summary, settings={
            "terminal_sequence": terminal_sequence, "group_type": group_type,
            "sequence_authority": capability.relation, "sequence_scope": capability.scope_label,
            "candidate_bounded": capability.candidate_bounded,
            "taxonomy_source": taxonomy.source_label,
            "selected_plant_species": selected_plant_species,
            "human_comparison_species": human_species, "arabidopsis_species": arabidopsis_species,
            "minimum_plant_member_match_fraction": minimum_percent / 100.0,
            "minimum_plant_species_match_fraction": minimum_species_percent / 100.0,
            "minimum_plant_sequence_coverage_fraction": minimum_coverage_percent / 100.0,
            "minimum_assessed_plant_members": minimum_members,
            "minimum_assessed_plant_species": minimum_species,
            "require_arabidopsis_match": require_arabidopsis, **selected_taxa,
        })
    except AppError as exc:
        st.warning(str(exc))
        return
    audit = summary.attrs["screen_audit"]
    metrics = st.columns(spec=4)
    metrics[0].metric("Qualifying groups", f"{audit['qualifying_group_count']:,}")
    metrics[1].metric("Exact protein ending", terminal_sequence)
    metrics[2].metric("Minimum plant-member match", f"{minimum_percent}%")
    metrics[3].metric(
        "Groups with an Arabidopsis match",
        f"{int(summary['arabidopsis_matching_member_count'].gt(other=0).sum()):,}",
    )
    st.caption(
        f"{audit['source_group_count']:,} groups in the sequence authority; "
        f"{audit['plant_group_count']:,} contain selected plants; "
        f"{audit['assessable_group_count']:,} have assessable selected plant sequences; "
        f"{audit['taxonomy_group_count']:,} selected-plant groups pass taxonomy; "
        f"{audit['qualifying_group_count']:,} pass the complete screen; "
        f"{len(summary):,} are displayed. Arabidopsis match counts above refer to displayed groups."
    )
    with st.expander("Screen settings, counts and downloads"):
        _display_dataframe(frame=settings)
        render_table_downloads(
            frame=settings, file_stem=f"terminal_{terminal_sequence}_{group_type}_screen_settings",
            tsv_label="Download screen settings and counts as TSV",
            excel_label="Download screen settings and counts as Excel",
            key="terminal_screen_settings",
        )
    if summary.empty:
        st.info(
            "No published group meets the active sequence, coverage, taxonomy and breadth criteria."
        )
        return
    if len(summary) < audit["qualifying_group_count"]:
        st.warning(
            f"Displaying the first {len(summary):,} of {audit['qualifying_group_count']:,} "
            "qualifying groups. Group downloads contain the displayed subset."
        )
    try:
        summary = enrich_terminal_group_summary(
            connection=connection, summary=summary, group_type=group_type,
        )
    except AppError as exc:
        st.warning(f"Optional group annotations are unavailable: {exc}")
    with st.expander("❓ How to read the conservation tables"):
        st.markdown(
            "- **Plant proteins:** matching / assessed selected plant proteins.\n"
            "- **Plant species:** species with at least one match / assessed species. "
            "A large paralogue family can affect protein and species fractions differently.\n"
            "- **Sequence coverage:** assessed / published selected plant proteins. "
            "Unavailable sequences are excluded from matching percentages.\n"
            "- **Group rank:** the existing pipeline rank, separate from terminal conservation "
            "order. Missing ranks and annotations stay unavailable.\n"
            "- **Linked E3 families and seed descriptions:** evidence attached to source "
            "E3 clusters, not proof that every member is an E3 or a Cereblon substrate.\n"
            "- **Only-in/exclusion:** evaluated against this sequence authority's published "
            "membership; unpublished members cannot be tested."
        )
    compact = terminal_summary_display(summary=summary)
    table_fingerprint = hashlib.sha256(
        (group_type + terminal_sequence + ";".join(summary["group_id"].astype(str))).encode("utf-8")
    ).hexdigest()[:16]
    selection = st.dataframe(
        data=compact, hide_index=True, width="stretch",
        height=min(420, 90 + 35 * len(compact)),
        on_select="rerun", selection_mode="single-row",
        key=f"terminal_group_table_{table_fingerprint}",
        column_config={
            "Group": st.column_config.Column(label="HOG / OG", width="medium"),
            "Plant proteins matching / assessed": st.column_config.Column(
                label="Plant proteins", width="small",
                help="Unavailable sequences and human members are excluded."
            ),
            "Plant species matching / assessed": st.column_config.Column(
                label="Plant species", width="small",
                help="At least one assessed member must match in a matching species."
            ),
            "Plant sequences available / published": st.column_config.Column(
                label="Sequence coverage", width="small",
                help="Assessed / published plant proteins; missing sequences stay unavailable."
            ),
            "Arabidopsis matching IDs": st.column_config.Column(
                label="Arabidopsis matches", width="medium",
            ),
            "Human IDs": st.column_config.Column(width="medium"),
            "Human comparison": st.column_config.Column(label="Human ending", width="medium"),
            "Group rank after structure": st.column_config.Column(
                label="Group rank", width="small",
                help="Published group rank, independent of terminal-conservation ordering."
            ),
            "Linked E3 families": st.column_config.Column(
                width="medium",
                help="Annotation of linked source clusters; inspect member-specific evidence below."
            ),
        },
    )
    with st.expander("Complete group evidence and source annotations"):
        _display_dataframe(frame=summary, height=min(620, 70 + 35 * len(summary)))
    render_table_downloads(
        frame=summary, file_stem=f"terminal_{terminal_sequence}_{group_type}_summary",
        tsv_label="Download qualifying groups as TSV",
        excel_label="Download qualifying groups as Excel",
        key="terminal_group_summary_download",
    )
    group_ids = summary["group_id"].astype(str).tolist()
    previous_row = st.session_state.get("terminal_table_selection")
    rows = selection.selection.rows
    row_group = group_ids[rows[0]] if rows and rows[0] < len(group_ids) else None
    current_row = (table_fingerprint, row_group)
    if row_group is not None and current_row != previous_row:
        st.session_state["terminal_selected_group"] = row_group
    st.session_state["terminal_table_selection"] = current_row
    if st.session_state.get("terminal_selected_group") not in group_ids:
        st.session_state["terminal_selected_group"] = group_ids[0]
    selected_group = st.selectbox(
        "Orthology group to inspect", options=group_ids, key="terminal_selected_group",
        help=(
            "Click a summary row or choose a group here; both open the same member evidence."
        ),
    )
    selected_summary = summary.loc[summary["group_id"].eq(other=selected_group)].iloc[0]
    context_columns = (
        "linked_seed_protein_descriptions", "linked_seed_categories", "linked_seed_identifiers",
        "linked_cluster_domain_support_status", "linked_cluster_e3_families", "ranking_source",
    )
    with st.expander("Selected-group E3 annotations and ranking context"):
        context = pd.DataFrame(data=[
            {"Evidence": field.replace("_", " ").capitalize(),
             "Published value": selected_summary.get(field)}
            for field in context_columns
        ])
        _display_dataframe(frame=context)
        st.caption(
            "These are published links to E3 seed/cluster evidence. Member-specific domain "
            "annotations are reported in the member view; unavailable descriptions are not guessed."
        )
    _render_terminal_member_review(
        connection=connection, group_type=group_type, selected_group=selected_group,
        terminal_sequence=terminal_sequence, selected_plant_species=selected_plant_species,
        species_taxonomy=species_taxonomy, human_species=human_species,
        arabidopsis_species=arabidopsis_species,
        expected_members=int(selected_summary["total_member_count"]),
    )


def _render_terminal_member_review(
    *, connection: object, group_type: str, selected_group: str, terminal_sequence: str,
    selected_plant_species: Sequence[str], species_taxonomy: pd.DataFrame,
    human_species: Sequence[str], arabidopsis_species: Sequence[str], expected_members: int,
) -> None:
    """Render species audits and independently filterable selected-group members.

    Args:
        connection: Open read-only DuckDB connection.
        group_type: Active HOG or OG grouping selector.
        selected_group: Exact group selected in the summary.
        terminal_sequence: Normalised exact ending used for the screen.
        selected_plant_species: Exact plant labels defining the denominator.
        species_taxonomy: Active reviewed source-label authority.
        human_species: Reviewed source labels for human comparison.
        arabidopsis_species: Reviewed source labels for Arabidopsis comparison.
        expected_members: Unlimited published member count from the group summary.
    """
    try:
        members = collect_terminal_group_members(
            connection=connection, group_type=group_type, group_id=selected_group,
            terminal_sequence=terminal_sequence, plant_species=selected_plant_species,
            human_species=human_species, arabidopsis_species=arabidopsis_species,
            maximum_rows=100_000,
        )
        members = annotate_terminal_members(
            connection=connection, members=members, species_taxonomy=species_taxonomy,
            group_type=group_type,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    if members.empty:
        st.warning("The selected group has no published member rows.")
        return
    truncated = len(members) < expected_members
    if truncated:
        st.warning(
            f"Member review is bounded: {len(members):,}/{expected_members:,} rows shown. "
            "The complete species audit is unavailable and member downloads contain this subset."
        )
    else:
        species_evidence = terminal_species_summary(
            members=members, plant_species=selected_plant_species,
            species_taxonomy=species_taxonomy,
        )
        st.markdown(f"#### Species evidence for {selected_group}")
        display_species = species_evidence[[
            "accepted_species_name", "species", "taxonomic_role", "published_member_count",
            "assessed_member_count", "matching_member_count",
            "unavailable_sequence_count", "match_status",
        ]].copy()
        display_species["match_status"] = display_species["match_status"].map(
            arg={**STATUS_LABELS, "NOT_REPRESENTED": "No published member"}
        )
        display_species = display_species.rename(columns={
            "accepted_species_name": "Accepted species", "species": "Source species",
            "taxonomic_role": "Comparison role", "published_member_count": "Published proteins",
            "assessed_member_count": "Assessed", "matching_member_count": "Matching",
            "unavailable_sequence_count": "Unavailable", "match_status": "Species result",
        })
        _display_dataframe(frame=display_species, height=min(570, 70 + 35 * len(display_species)))
        st.caption(
            "All selected plants are listed, including those without a published group member. "
            "That state is distinct from an unavailable sequence or an assessed non-match."
        )
        render_table_downloads(
            frame=species_evidence,
            file_stem=f"terminal_{terminal_sequence}_{selected_group}_species",
            tsv_label="Download species evidence as TSV",
            excel_label="Download species evidence as Excel",
            key="terminal_species_evidence",
        )
    st.markdown(f"#### Members of {selected_group}")
    preview_controls = st.columns(spec=3)
    with preview_controls[0]:
        match_filter = st.selectbox(
            "Member sequence state", options=list(MEMBER_FILTER_LABELS),
            format_func=MEMBER_FILTER_LABELS.__getitem__, key="terminal_member_match_filter",
            help="Compare sequence availability for individual members of the selected group.",
        )
    with preview_controls[1]:
        role_filter = st.selectbox(
            "Member comparison", options=list(ROLE_FILTER_LABELS),
            format_func=ROLE_FILTER_LABELS.__getitem__, key="terminal_member_role_filter",
            help="Filter the member table by its recorded terminal comparison result.",
        )
    with preview_controls[2]:
        labels = terminal_species_labels(species_taxonomy=species_taxonomy)
        selected_species = st.multiselect(
            "Member species", options=sorted(set(members["species"].astype(str))),
            format_func=lambda value: labels.get(value, f"Unresolved · source: {value}"),
            key=f"terminal_member_species_{selected_group}",
            help="Inspect members from the selected species within this group.",
        )
    filtered = filter_terminal_members(
        members=members, match_filter=match_filter, role_filter=role_filter,
        species=selected_species,
    )
    st.caption(
        f"Preview: {len(filtered):,}/{len(members):,} loaded members. These filters do not change "
        "the group screen, species audit or complete loaded-member downloads."
    )
    if filtered.empty:
        st.info("No members meet these preview filters.")
    else:
        _display_dataframe(
            frame=terminal_member_display(members=filtered),
            height=min(640, 70 + 35 * len(filtered)),
        )
    with st.expander("Complete loaded-member evidence"):
        _display_dataframe(frame=members.drop(columns=["protein_sequence"]), height=500)
    render_table_downloads(
        frame=members, file_stem=f"terminal_{terminal_sequence}_{selected_group}_members",
        tsv_label="Download member evidence as TSV",
        excel_label="Download member evidence as Excel",
        key="terminal_group_member_download",
    )
    if len(filtered) != len(members):
        render_table_downloads(
            frame=filtered,
            file_stem=f"terminal_{terminal_sequence}_{selected_group}_filtered_members",
            tsv_label="Download filtered member preview as TSV",
            excel_label="Download filtered member preview as Excel",
            key="terminal_filtered_members",
        )
    try:
        fasta_rows = terminal_member_fasta_frame(members=members)
        fasta_payload = dataframe_to_fasta_bytes(
            frame=fasta_rows, identifier_column="fasta_identifier",
            sequence_column="protein_sequence",
            description_columns=(
                "parsed_accession", "raw_identifier", "taxonomic_role", "terminal_match",
            ),
        )
    except (AppError, TypeError, ValueError) as exc:
        st.caption(f"Member FASTA is unavailable: {exc}")
    else:
        st.download_button(
            "Download available selected-group sequences as FASTA", data=fasta_payload,
            file_name=f"terminal_{terminal_sequence}_{selected_group}_members.fasta",
            mime="text/x-fasta", key="terminal_group_member_fasta",
        )
    st.warning(
        "A conserved ending prioritises a Cereblon-substrate hypothesis. It does not establish "
        "binding, ubiquitination, degradation or accumulation. Confirm the experimental "
        "protein isoform and its annotated C terminus before laboratory selection."
    )


def _seed_member_fasta(*, members: pd.DataFrame) -> bytes:
    """Build unique FASTA identifiers for selected seed-group member rows."""
    export = members.copy()
    export["fasta_identifier"] = (
        export["primary_group_id"].astype(str)
        + "|"
        + export["species"].astype(str)
        + "|"
        + export["internal_id"].astype(str)
    )
    return dataframe_to_fasta_bytes(
        frame=export,
        identifier_column="fasta_identifier",
        sequence_column="protein_sequence",
        description_columns=("raw_identifier", "parsed_accession"),
    )


def _render_seed_catalogue(*, connection: object, config: AppConfig) -> None:
    """Render exact inherited seed identifiers and available annotations."""
    st.subheader("E3 seed catalogue")
    st.info(
        "This is the inherited known-E3 seed set used by sequence discovery. "
        "The exact `known_e3_seeds` authority is preferred when it is published; "
        "otherwise matched seed identifiers are reconstructed from candidate "
        "summaries and their annotations are labelled as cluster-associated. "
        "A protein sequence is shown only when the same seed identifier can be "
        "reconciled to a sequence-bearing HOG member in the loaded resource."
    )
    capability = seed_catalogue_capability(connection=connection)
    if not capability["available"]:
        st.warning(
            "The loaded release has no seed-level evidence relation. No seed "
            "catalogue has been inferred from unrelated candidate identifiers."
        )
        return
    controls = st.columns(spec=(1, 3))
    with controls[0]:
        maximum_rows = int(
            st.number_input(
                "Maximum seed records (up to 100,000)",
                min_value=1,
                max_value=100_000,
                value=min(max(config.max_rows, 1), 10_000),
                step=100,
                key="seed_catalogue_maximum_rows",
                help=(
                    "This dedicated bounded catalogue can exceed the normal table "
                    "preview cap so the complete controlled seed set can be searched "
                    "and downloaded. Increase it when a release contains more seeds."
                ),
            )
        )
    with controls[1]:
        search_text = st.text_area(
            "Filter seed identifiers, names or annotations",
            value="",
            height=100,
            key="seed_catalogue_filter",
            placeholder="One or several terms separated by new lines, commas or tabs",
            help="Search the seed catalogue using a protein ID, name or annotation fragment.",
        )
    try:
        catalogue = collect_seed_catalogue(
            connection=connection,
            maximum_rows=maximum_rows,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    displayed = filter_seed_catalogue(frame=catalogue, query=search_text)
    metrics = st.columns(spec=3)
    metrics[0].metric("Seed records shown", f"{len(displayed):,}")
    sequence_count = int(
        displayed.get("sequence_available", pd.Series(dtype=bool))
        .fillna(False)
        .astype(bool)
        .sum()
    )
    metrics[1].metric("Seeds with an exact sequence", f"{sequence_count:,}")
    cluster_links = pd.to_numeric(
        displayed["source_cluster_count"],
        errors="coerce",
    ).fillna(0).sum()
    metrics[2].metric(
        "Seed-to-cluster links",
        f"{cluster_links:,.0f}",
    )
    st.caption(
        f"Catalogue source: `{capability['relation']}` ({capability['mode']}). "
        "Exact authority fields and cluster-associated fallback fields are kept "
        "separate rather than silently relabelled."
    )
    _display_dataframe(frame=displayed, height=680)
    render_table_downloads(
        frame=displayed,
        file_stem="e3_seed_catalogue",
        tsv_label="Download seed catalogue as TSV",
        excel_label="Download seed catalogue as Excel",
        key="seed_catalogue_download",
    )
    sequence_rows = displayed.loc[
        displayed["protein_sequence"].fillna("").astype(str).str.strip().ne("")
    ].copy()
    if sequence_rows.empty:
        st.caption("No exact seed protein sequences are available for this selection.")
        return
    try:
        fasta_payload = dataframe_to_fasta_bytes(
            frame=sequence_rows,
            identifier_column="seed_id",
            sequence_column="protein_sequence",
            description_columns=(
                "seed_protein_names",
                "associated_seed_protein_names",
                "sequence_species",
                "sequence_identifiers",
            ),
        )
    except (TypeError, ValueError) as exc:
        st.caption(f"Seed FASTA is unavailable: {exc}")
        return
    st.download_button(
        "Download available exact seed protein sequences as FASTA",
        data=fasta_payload,
        file_name="e3_seed_catalogue_sequences.fasta",
        mime="text/x-fasta",
        key="seed_catalogue_fasta_download",
    )


def _filter_hog_frame(*, frame: pd.DataFrame, query: str) -> pd.DataFrame:
    """Apply a literal case-insensitive HOG/member filter to a result frame."""
    cleaned = query.strip().casefold()
    if not cleaned or frame.empty:
        return frame
    preferred = (
        "hog_id",
        "primary_group_id",
        "human_hog_representatives",
        "arabidopsis_hog_representatives",
        "rice_hog_representatives",
        "barley_hog_representatives",
        "human_accessions",
        "human_entries",
        "human_raw_identifiers",
        "parsed_accession",
        "parsed_entry",
        "raw_identifier",
        "available_aliases",
        "candidate_accessions",
        "matched_seed_ids_calculated",
        "matched_e3_seeds",
        "seed_protein_names",
    )
    columns = [column for column in preferred if column in frame.columns]
    if not columns:
        return frame.iloc[0:0].copy()
    mask = pd.Series(False, index=frame.index)
    for column in columns:
        mask |= frame[column].fillna("").astype(str).str.casefold().str.contains(
            cleaned,
            regex=False,
        )
    return frame.loc[mask].copy()


def _render_prestructure_ranked_hogs(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render a pre-structure shortlist for independent structural review."""
    st.subheader("Independent structural-review shortlist")
    st.info(
        "This shortlist ranks root-level N0.HOG… groups using all recorded "
        "pre-structure evidence: discovery, orthology/species coverage, E3-domain "
        "support and expression. Existing AlphaFold models, pockets, "
        "druggability, mapping and 3D comparisons are neither used nor shown here. "
        "They remain available in the other tabs."
    )
    capability = prestructure_hog_capability(connection=connection)
    if not capability["available"]:
        st.warning(
            "The loaded source does not contain both `primary_group_id` and an "
            "authoritative pre-structure evolutionary-group rank."
        )
        return
    maximum_allowed = min(config.max_rows, 1000)
    controls = st.columns(spec=(1, 1, 2))
    with controls[0]:
        requested_hogs = int(
            st.number_input(
                label="Shortlist size",
                min_value=1,
                max_value=maximum_allowed,
                value=min(200, maximum_allowed),
                step=50,
                key="prestructure_hog_top_n",
                help=(
                    "Choose how many HOGs to review in pre-structure rank order. "
                    "The default is 200, subject to the preview limit. Check the group "
                    "dossier separately to see which structures were assessed."
                ),
            )
        )
    with controls[1]:
        passes_only = st.checkbox(
            label="Pre-structure passes only",
            value=False,
            key="prestructure_hog_passes_only",
            disabled=capability["pass_column"] is None,
            help=(
                "Optional. Restricts the evidence-ranked shortlist to HOGs which "
                "pass every recorded pre-structure biological gate. Leave this "
                "off when the computational team wants to choose among the full "
                "ranked set."
            ),
        )
    with controls[2]:
        filter_text = st.text_input(
            label="Filter within the selected shortlist",
            value="",
            key="prestructure_hog_filter",
            placeholder="HOG ID, accession, seed, protein name or representative",
            help=(
                "Filtering changes only the displayed/downloaded subset; it does "
                "not recalculate or renumber the recorded ranking."
            ),
        )
    try:
        ranked_hogs = collect_prestructure_ranked_hogs(
            connection=connection,
            maximum_hogs=requested_hogs,
            passes_only=passes_only,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    displayed = _filter_hog_frame(frame=ranked_hogs, query=filter_text)
    rank_column = str(capability["rank_column"])
    ranks = pd.to_numeric(displayed[rank_column], errors="coerce").dropna()
    metrics = st.columns(spec=3)
    metrics[0].metric("Shortlisted HOGs returned", f"{len(displayed):,}")
    metrics[1].metric(
        "Best recorded rank",
        "—" if ranks.empty else f"{int(ranks.min()):,}",
    )
    metrics[2].metric(
        "Lowest recorded rank shown",
        "—" if ranks.empty else f"{int(ranks.max()):,}",
    )
    st.caption(
        f"Authoritative source: `{capability['relation']}`; rank field: "
        f"`{rank_column}`. The production pre-structure rank is retained and is "
        "never recalculated from structural evidence. Human, Arabidopsis, rice and "
        "barley representatives are added from root-level hierarchical membership "
        "where available."
    )
    _display_dataframe(frame=displayed, height=720)
    render_table_downloads(
        frame=displayed,
        file_stem=f"top_{requested_hogs}_independent_structural_review_hogs",
        tsv_label="Download shortlist as TSV",
        excel_label="Download shortlist as Excel",
        key="prestructure_ranked_hogs_download",
    )


def _human_hog_member_fasta(*, members: pd.DataFrame) -> bytes:
    """Build FASTA for HOG-member rows with published protein sequences."""
    if "protein_sequence" not in members.columns:
        return b""
    export = members.loc[
        members["protein_sequence"].fillna("").astype(str).str.strip().ne("")
    ].copy()
    if export.empty:
        return b""
    export["fasta_identifier"] = (
        export["hog_id"].fillna("UNKNOWN_HOG").astype(str)
        + "|"
        + export["species"].fillna("UNKNOWN_SPECIES").astype(str)
        + "|"
        + export["parsed_accession"].fillna("").astype(str)
    )
    return dataframe_to_fasta_bytes(
        frame=export,
        identifier_column="fasta_identifier",
        sequence_column="protein_sequence",
        description_columns=("raw_identifier", "parsed_entry"),
    )


def _render_human_hog_explorer(
    *,
    connection: object,
    config: AppConfig,
    plant_required: bool,
) -> None:
    """Render complete human or plant-and-human root-level HOG evidence."""
    view = "plant_and_human" if plant_required else "human"
    title = "Plant and human HOGs" if plant_required else "Human-containing HOGs"
    stem = "plant_and_human_hogs" if plant_required else "human_hogs"
    st.subheader(title)
    if plant_required:
        st.caption(
            "Root-level phylogenetic hierarchical orthogroups containing at least "
            "one Homo sapiens sequence and at least one member from the 12 curated "
            "target plant species. This is evolutionary co-membership, not evidence "
            "that every member is an E3 ligase."
        )
    else:
        st.caption(
            "Every root-level N0.HOG… containing at least one Homo sapiens sequence. "
            "Candidate-ranking annotations are added where a HOG entered the E3 "
            "prioritisation; unranked HOGs remain visible and are not labelled as "
            "biological failures."
        )
    capability = human_hog_capability(connection=connection)
    if not capability["available"]:
        missing = ", ".join(capability["missing_columns"])
        st.info(
            "This source does not contain complete root-level hierarchical "
            f"membership. Missing fields: {missing}."
        )
        return
    ranking_relation = capability["ranking_relation"]
    st.caption(
        "Ranking source: "
        + (f"`{ranking_relation}`." if ranking_relation else "unavailable in this source.")
    )
    st.caption(
        "Every table repeats the HOG-level human, Arabidopsis, rice and barley "
        "representatives. "
        "Each value prefers the parsed protein accession, then the parsed entry, "
        "then the published raw identifier; multiple representatives are separated "
        "by semicolons and absent lineages are blank."
    )
    load_tables = st.checkbox(
        "Load this HOG view",
        value=False,
        key=f"{stem}_load",
        help=(
            "The complete OrthoFinder membership is queried only when selected, "
            "so the other large HOG tab does not load in the background."
        ),
    )
    if not load_tables:
        st.info("Select ‘Load this HOG view’ to query its summary and member tables.")
        return
    controls = st.columns(2)
    with controls[0]:
        maximum_rows = int(
            st.number_input(
                "Maximum rows per downloaded table",
                min_value=100,
                max_value=100_000,
                value=10_000,
                step=1_000,
                key=f"{stem}_maximum_rows",
                help=(
                    "Set the export limit for each table separately. Check the reported counts "
                    "for truncation."
                ),
            )
        )
    with controls[1]:
        filter_text = st.text_input(
            "Filter loaded HOGs or member identifiers",
            value="",
            key=f"{stem}_filter",
            placeholder="N0.HOG…, UniProt accession, entry, seed or name",
            help="Narrow the groups already loaded by HOG or protein identifier.",
        )
    try:
        summary = collect_human_hog_summary(
            connection=connection,
            view=view,
            maximum_rows=maximum_rows,
        )
        human_members = collect_human_hog_members(
            connection=connection,
            view=view,
            member_scope="human",
            maximum_rows=maximum_rows,
        )
        all_members = collect_human_hog_members(
            connection=connection,
            view=view,
            member_scope="all",
            maximum_rows=maximum_rows,
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    all_summary = summary
    all_human_members = human_members
    summary = _filter_hog_frame(frame=all_summary, query=filter_text)
    selected_hogs = set(summary["hog_id"].astype(str)) if not summary.empty else set()
    if filter_text.strip():
        matched_human = _filter_hog_frame(
            frame=all_human_members,
            query=filter_text,
        )
        selected_hogs.update(matched_human["hog_id"].astype(str))
        summary = all_summary[
            all_summary["hog_id"].astype(str).isin(selected_hogs)
        ]
        human_members = all_human_members[
            all_human_members["hog_id"].astype(str).isin(selected_hogs)
        ]
        all_members = all_members[all_members["hog_id"].astype(str).isin(selected_hogs)]
    metric_columns = st.columns(5)
    metric_columns[0].metric("HOGs", f"{len(summary):,}")
    metric_columns[1].metric("Human members", f"{len(human_members):,}")
    plant_members = (
        int((all_members["member_class"] == "TARGET_PLANT").sum())
        if "member_class" in all_members.columns
        else 0
    )
    metric_columns[2].metric("Target-plant members", f"{plant_members:,}")
    ranked = (
        int((summary["ranking_availability"] == "RANKED").sum())
        if "ranking_availability" in summary.columns
        else 0
    )
    metric_columns[3].metric("HOGs in candidate ranking", f"{ranked:,}")
    species_count = (
        all_members["species"].dropna().astype(str).nunique()
        if "species" in all_members.columns
        else 0
    )
    metric_columns[4].metric("Species represented", f"{species_count:,}")
    display_rows = min(config.max_rows, maximum_rows)
    st.markdown("#### HOG summary and candidate ranking")
    _display_dataframe(frame=summary.head(display_rows), height=520)
    render_table_downloads(
        frame=summary,
        file_stem=f"{stem}_summary",
        tsv_label="Download complete HOG summary as TSV",
        excel_label="Download complete HOG summary as Excel",
        key=f"{stem}_summary_download",
    )
    if not summary.empty:
        chosen_group = st.selectbox(
            "HOG for species composition", options=summary["hog_id"].tolist(),
            index=None, key=f"{stem}_species_group",
            placeholder="Choose a HOG to count its full membership",
            help="Choose one group to see how many recorded members each species contributes.",
        )
        if chosen_group:
            try:
                composition_members = collect_hog_membership(
                    connection=connection, hog_id=str(chosen_group),
                )
            except AppError as exc:
                st.caption(str(exc))
            else:
                render_species_counts(
                    counts=member_species_counts(
                        rows=composition_members, species_column="member_species",
                    ),
                    key=f"{stem}_{chosen_group}",
                    description=f"All published members of {chosen_group}.",
                    expanded=True,
                )
    st.markdown("#### Human sequence annotations")
    _display_dataframe(frame=human_members.head(display_rows), height=560)
    render_table_downloads(
        frame=human_members,
        file_stem=f"{stem}_human_members",
        tsv_label="Download human members as TSV",
        excel_label="Download human members as Excel",
        key=f"{stem}_human_download",
    )
    st.markdown("#### Every member of the qualifying HOGs")
    st.caption(
        "Includes human, target-plant and any other named OrthoFinder input "
        "members. Sequence fields are populated only where the integrated release "
        "published candidate-linked member sequences."
    )
    _display_dataframe(frame=all_members.head(display_rows), height=620)
    render_table_downloads(
        frame=all_members,
        file_stem=f"{stem}_all_members",
        tsv_label="Download every HOG member as TSV",
        excel_label="Download every HOG member as Excel",
        key=f"{stem}_all_members_download",
    )
    fasta = _human_hog_member_fasta(members=all_members)
    if fasta:
        st.download_button(
            "Download available HOG-member protein sequences as FASTA",
            data=fasta,
            file_name=f"{stem}_available_member_sequences.fasta",
            mime="text/x-fasta",
            key=f"{stem}_member_fasta_download",
        )
    else:
        st.caption(
            "No protein sequences for these complete HOG memberships were "
            "published in the loaded integrated resource."
        )


def _render_seed_group_explorer(
    *, connection: object, config: AppConfig
) -> None:
    """Search inherited E3 seeds and return all members of matching groups."""
    st.subheader("E3 seed and OrthoFinder-group explorer")
    st.caption(
        "Select one or more inherited E3 seed identifiers to find their root-level "
        "phylogenetic hierarchical orthogroups or original MCL orthogroups, then "
        "inspect every sequence-bearing group member. A seed records prior E3 "
        "evidence; an unseeded member is not labelled non-E3."
    )
    seeds = collect_seed_identifiers(connection=connection)
    if not seeds:
        st.info(
            "This release has no sequence-bearing seeded-group relation, so seed "
            "search and member FASTA export are unavailable."
        )
        return
    group_type = _orthology_group_type_control(key="seed_explorer_group_type")
    relation = select_orthology_relation(
        relation_names=list_relations(connection),
        group_type=group_type,
    )
    species_values = (
        collect_orthology_species(connection=connection, relation=relation)
        if relation is not None
        else []
    )
    control_one, control_two = st.columns(2)
    with control_one:
        selected_seeds = st.multiselect(
            "E3 seed identifiers",
            seeds,
            key="seed_explorer_selected_seeds",
            placeholder="Search and select one or more seeds",
            help="Select starting proteins to find the evolutionary groups linked to them.",
        )
    with control_two:
        match_mode = st.radio(
            "When several seeds are selected",
            options=("any", "all"),
            format_func=lambda value: (
                "Return groups containing any selected seed"
                if value == "any"
                else "Return only groups containing all selected seeds"
            ),
            key="seed_explorer_match_mode",
            help="Choose whether a group needs to contain any or all selected seeds.",
        )
    if not selected_seeds:
        st.info("Select at least one seed identifier to run the group search.")
        return
    try:
        all_members = collect_seed_group_members(
            connection=connection,
            seed_identifiers=selected_seeds,
            group_type=group_type,
            match_mode=match_mode,
            maximum_rows=min(100_000, max(config.max_rows, 10_000)),
        )
        group_summary = summarise_seed_groups(members=all_members)
    except AppError as exc:
        st.warning(str(exc))
        return
    if group_summary.empty:
        st.info("No OrthoFinder group contains the selected seed combination.")
        return
    st.markdown("#### Matching OrthoFinder groups")
    _display_dataframe(frame=group_summary, height=360)
    render_table_downloads(
        frame=group_summary,
        file_stem="seed_search_matching_groups",
        tsv_label="Download matching groups as TSV",
        excel_label="Download matching groups as Excel",
        key="seed_group_summary_download",
    )
    selected_groups = st.multiselect(
        "Groups to inspect",
        options=group_summary["primary_group_id"].astype(str).tolist(),
        default=group_summary["primary_group_id"].astype(str).tolist(),
        key="seed_explorer_selected_groups",
        help="Select the groups whose linked evidence you want to inspect together.",
    )
    selected_species = st.multiselect(
        "Filter the member table by species",
        options=species_values,
        key="seed_explorer_species",
        help="No selection retains every species in the selected groups.",
    )
    members = all_members[
        all_members["primary_group_id"].astype(str).isin(selected_groups)
    ].copy()
    render_species_counts(
        counts=member_species_counts(rows=members, species_column="species"),
        key="seed_search_groups",
        description="Recorded member rows in the selected groups before the species filter.",
    )
    if selected_species:
        members = members[members["species"].astype(str).isin(selected_species)]
    st.markdown("#### Species and members in the selected groups")
    if members.empty:
        st.info("No members match the selected group and species filters.")
        return
    _display_dataframe(frame=members, height=650)
    render_table_downloads(
        frame=members.drop(columns=["protein_sequence"]),
        file_stem="seed_search_group_members",
        tsv_label="Download filtered member table as TSV",
        excel_label="Download filtered member table as Excel",
        key="seed_group_members_download",
    )
    try:
        fasta_payload = _seed_member_fasta(members=members)
    except (TypeError, ValueError) as exc:
        st.caption(f"Member FASTA is unavailable: {exc}")
    else:
        st.download_button(
            "Download filtered member protein sequences as FASTA",
            data=fasta_payload,
            file_name="seed_search_group_members.fasta",
            mime="text/x-fasta",
            key="seed_group_members_fasta_download",
        )
    if len(selected_groups) == 1:
        identifiers = {"primary_group_id": selected_groups[0]}
        evidence_relations = candidate_evidence_relations(
            connection=connection,
            identifiers=identifiers,
        )
        with st.expander("Associated evidence for the selected group"):
            if not evidence_relations:
                st.info("No compatible associated-evidence relation is available.")
            else:
                evidence_relation = st.selectbox(
                    "Evidence relation",
                    evidence_relations,
                    key="seed_explorer_evidence_relation",
                    help="Choose the source table for this evidence preview.",
                )
                evidence = collect_candidate_evidence(
                    connection=connection,
                    relation=evidence_relation,
                    identifiers=identifiers,
                    maximum_rows=min(config.max_rows, 10_000),
                )
                _display_dataframe(frame=evidence, height=460)
                render_table_downloads(
                    frame=evidence,
                    file_stem=(
                        f"{selected_groups[0]}_{evidence_relation}_evidence"
                    ),
                    tsv_label="Download associated evidence as TSV",
                    excel_label="Download associated evidence as Excel",
                    key="seed_group_evidence_download",
                )


def _render_external_pair_actions(
    *,
    bundle: PocketReviewBundle,
    review_rank: int,
    reference_accession: object,
    comparison_accession: object,
    key_prefix: str,
) -> tuple[AlphaFoldConfidence, ...]:
    """Render reproducible EMERALD, AlphaFold, Mol* and RCSB actions.

    Args:
        bundle: Validated portable review bundle containing pair sequences.
        review_rank: Selected original review rank.
        reference_accession: Fixed structural-reference identifier.
        comparison_accession: Aligned/mobile protein identifier.
        key_prefix: Unique Streamlit widget-key prefix.

    Returns:
        Cached exact AlphaFold confidence records for the selected pair.
    """
    actions = external_pair_actions(
        reference_accession=reference_accession,
        comparison_accession=comparison_accession,
    )
    with st.expander("↗ EMERALD and Mol* follow-up", expanded=False):
        st.markdown(
            "Use these actions to explore the selected pair without changing "
            "the recorded E3 result. The reference and comparison identifiers "
            "are shown in copy-ready form."
        )
        identifiers = st.columns(2)
        identifiers[0].caption("Reference accession")
        identifiers[0].code(actions.reference_accession)
        identifiers[1].caption("Comparison accession")
        identifiers[1].code(actions.comparison_accession)

        if actions.emerald_url is None:
            st.info(
                "EMERALD URL pre-population requires two canonical UniProt "
                "accessions. Use the exact pair FASTA below for OneKP, scaffold, "
                "isoform or other local identifiers."
            )
        else:
            st.link_button(
                "Open pair in EMERALD",
                actions.emerald_url,
                help=(
                    "Opens a new tab with the selected UniProt accessions, "
                    "alpha 0.75 and delta 8."
                ),
            )
        st.caption(
            "EMERALD explores optimal and suboptimal sequence alignments and "
            "alignment-safe windows. These are alignment-confidence intervals, "
            "not direct biological-disorder calls. Its results remain external "
            "and are not written back into this read-only release."
        )

        structural_actions = st.columns(2)
        if actions.reference_molstar_url is not None:
            structural_actions[0].link_button(
                "Open reference in Mol*",
                actions.reference_molstar_url,
            )
        else:
            structural_actions[0].caption(
                "An exact Mol* link requires a canonical reference UniProt accession."
            )
        if actions.comparison_molstar_url is not None:
            structural_actions[1].link_button(
                "Open comparison in Mol*",
                actions.comparison_molstar_url,
            )
        else:
            structural_actions[1].caption(
                "An exact Mol* link requires a canonical comparison UniProt accession."
            )
        st.caption(
            "Each Mol* action loads the selected AlphaFold model directly and "
            "uses Mol*'s residue-level pLDDT colouring. Published E3 superpositions "
            "are available under Structural comparison."
        )

        alphafold_actions = st.columns(2)
        if actions.reference_alphafold_url is not None:
            alphafold_actions[0].link_button(
                "Open reference in AlphaFold DB",
                actions.reference_alphafold_url,
            )
        else:
            alphafold_actions[0].caption(
                "No canonical UniProt accession is available for the reference."
            )
        if actions.comparison_alphafold_url is not None:
            alphafold_actions[1].link_button(
                "Open comparison in AlphaFold DB",
                actions.comparison_alphafold_url,
            )
        else:
            alphafold_actions[1].caption(
                "No canonical UniProt accession is available for the comparison."
            )

        sequence_sources = (
            bundle.sequences[
                bundle.sequences["review_rank"].astype(int) == int(review_rank)
            ],
            bundle.supplementary_sequences[
                bundle.supplementary_sequences["review_rank"].astype(int)
                == int(review_rank)
            ]
            if not bundle.supplementary_sequences.empty
            else bundle.supplementary_sequences,
        )
        try:
            pair_fasta = selected_pair_fasta_bytes(
                sources=sequence_sources,
                reference_accession=actions.reference_accession,
                comparison_accession=actions.comparison_accession,
            )
        except AppError as exc:
            st.caption(f"Exact two-sequence FASTA is unavailable: {exc}")
        else:
            safe_pair = "__".join(
                "".join(
                    character
                    if character.isalnum() or character in "_.-"
                    else "_"
                    for character in accession
                )
                for accession in (
                    actions.reference_accession,
                    actions.comparison_accession,
                )
            )
            st.download_button(
                "Download exact pair FASTA",
                data=pair_fasta,
                file_name=f"{safe_pair}_emerald_pair.fasta",
                mime="text/x-fasta",
                key=f"{key_prefix}_external_pair_fasta",
            )
        st.warning(
            "Low AlphaFold pLDDT indicates low model confidence; it is not, by "
            "itself, proof that a region is biologically disordered."
        )
        cache_key = f"{key_prefix}_alphafold_confidence_cache"
        cache = st.session_state.setdefault(cache_key, {})
        pair_accessions = tuple(dict.fromkeys((actions.reference_accession,
                                              actions.comparison_accession)))
        if st.button(
            "Load AlphaFold confidence for graph and trimming",
            key=f"{key_prefix}_retrieve_alphafold_confidence",
        ):
            loaded: list[str] = []
            failures: list[str] = []
            for accession in pair_accessions:
                cached = cache.get(accession)
                if isinstance(cached, AlphaFoldConfidence) and cached.coordinate_bytes:
                    loaded.append(accession)
                    continue
                try:
                    model = retrieve_alphafold_confidence(accession=accession)
                    if len(cache) >= 8:
                        cache.pop(next(iter(cache)))
                    cache[accession] = model
                except AppError as exc:
                    failures.append(f"{accession}: {exc}")
                else:
                    loaded.append(accession)
            if loaded:
                st.success(
                    "Loaded residue-level AlphaFold confidence for: "
                    + ", ".join(loaded)
                    + "."
                )
            if failures:
                st.warning("; ".join(failures))
        confidence = tuple(
            cache[accession]
            for accession in pair_accessions
            if isinstance(cache.get(accession), AlphaFoldConfidence)
        )
        if confidence:
            st.caption("Downloaded models are available below. The overlay can use pLDDT "
                       "when the original checksum or the complete native Cα trace matches.")
        else:
            st.info(
                "Manual terminal display controls remain available. Load exact "
                "AlphaFold confidence to enable quality colouring, the graph "
                "and automatic recommendations."
            )
        return confidence


def _render_structural_superposition(
    *,
    bundle: PocketReviewBundle,
    key_prefix: str,
    heading: str,
    group_page: str | None = None,
    connection: object | None = None,
) -> None:
    """Render one validated, portable pairwise structural superposition."""
    st.markdown(f"#### {heading}")
    if not bundle.available:
        st.warning(bundle.reason)
        return
    if not structural_viewers_available(bundle):
        st.info(
            "This review bundle predates the portable pairwise superpositions. "
            "Regenerate it with the current `e3-pocket-review` command; the "
            "underlying structural analysis does not need to be rerun."
        )
        return
    if group_page is None:
        available_ranks = set(
            bundle.structural_viewers["review_rank"].astype(int).tolist()
        )
        indexed = bundle.index[
            bundle.index["review_rank"].astype(int).isin(available_ranks)
        ]
        group_options = indexed["group_review_html"].astype(str).tolist()
        group_labels = group_choice_labels(bundle)
        group_page = st.selectbox(
            "Evolutionary group for structural superposition",
            options=group_options,
            format_func=lambda value: group_labels[value],
            key=f"{key_prefix}_group",
            help=(
                "Type a HOG, rank, lead cluster or reference accession. Only "
                "groups with a published pairwise superposition are listed."
            ),
        )
    group_row = selected_group_row(bundle, group_page)
    viewers = selected_structural_viewers(
        bundle=bundle,
        review_rank=int(group_row["review_rank"]),
    )
    if viewers.empty:
        st.info("No pairwise structural superposition was published for this group.")
        return
    methods = sorted(viewers["alignment_tool"].astype(str).unique(), key=str.casefold)
    st.caption("Published 3D overlays for this group · " + " · ".join(methods))
    if not any("lolalign" in method.casefold().replace("-", "").replace(" ", "")
               for method in methods):
        st.caption("This review bundle has no published LoL-align overlay for the selected group.")
    if len(methods) > 1:
        method = st.selectbox(
            label="Alignment method", options=["All published methods", *methods],
            key=f"{key_prefix}_method",
            help="Filter the saved superpositions by the method used to generate them.",
        )
        if method != "All published methods":
            viewers = viewers.loc[viewers["alignment_tool"].astype(str).eq(method)]
    viewer_labels = structural_viewer_choice_labels(viewers)
    pair_key = f"{key_prefix}_pair"
    if st.session_state.get(pair_key) not in viewer_labels:
        st.session_state.pop(pair_key, None)
    viewer_path = st.selectbox(
        "Reference and aligned protein pair",
        options=list(viewer_labels),
        format_func=lambda value: viewer_labels[value],
        key=pair_key,
        help=(
            "The reference protein remains fixed. Choose the mobile protein "
            "whose coordinates were transformed onto that reference."
        ),
    )
    selected = viewers[
        viewers["interactive_view_html"].astype(str) == str(viewer_path)
    ]
    if len(selected) != 1:
        raise AppError(f"Unknown structural superposition page: {viewer_path}")
    comparison = selected.iloc[0]
    reference_species = str(comparison["reference_species"]).replace("_", " ")
    mobile_species = str(comparison["mobile_species"]).replace("_", " ")
    st.markdown(
        f"**Reference structure (fixed):** `{comparison['reference_accession']}` "
        f"— {reference_species}  \n"
        f"**Aligned structure (mobile):** `{comparison['mobile_accession']}` "
        f"— {mobile_species}  \n"
        f"**Recorded aligner:** {comparison['alignment_tool']}"
    )
    st.caption(
        "This fixed model defines the 3D coordinate frame. Discovery seeds, the first "
        "member for inspection and the whole-HOG sequence medoid serve separate purposes."
    )
    pair_members = {
        role: (str(comparison[f"{role}_accession"]), str(comparison[f"{role}_species"]))
        for role in ("reference", "mobile")
    }
    group_document = read_review_html(bundle, str(group_row["group_review_html"]))
    model_index = review_inventory(document=group_document, inventory=bundle.models,
                                   rank=int(group_row["review_rank"]),
                                   group_id=str(group_row["primary_group_id"]))
    render_whatres(
        models=recorded_whatres_targets(
            inventory=model_index, review_rank=int(group_row["review_rank"]),
            group_id=str(group_row["primary_group_id"]), pair_members=pair_members,
            allow_unverified_upload=True,
        ),
        key=key_prefix, recorded=True, review_dir=bundle.path,
    )
    with st.expander("❓ Why was this structural reference selected?"):
        st.markdown(
            reference_selection_help_markdown(
                reference_accession=comparison["reference_accession"],
                reference_species=comparison["reference_species"],
                preserved_from_parent=key_prefix.startswith("human_plant"),
            )
        )
    downloaded_confidence = _render_external_pair_actions(
        bundle=bundle,
        review_rank=int(group_row["review_rank"]),
        reference_accession=comparison["reference_accession"],
        comparison_accession=comparison["mobile_accession"],
        key_prefix=key_prefix,
    )
    group_document = reviewed_document(
        document=group_document,
        group_id=str(group_row["primary_group_id"]),
    )
    pair_document = read_review_html(bundle, viewer_path)
    # A current public PDB can differ from the coordinates used for the recorded alignment.
    # Bind downloaded pLDDT to its source before transferring it to transformed pair atoms.
    for record in downloaded_confidence:
        if not record.coordinate_bytes:
            continue
        if not show_full_model(content=record.coordinate_bytes, filename=f"{record.accession}.pdb",
                               predicted=True, key=f"{key_prefix}_pair_{record.accession}"):
            continue
        for accession, species in set(pair_members.values()):
            if accession == record.accession:
                group_document = review_model_quality(
                    document=group_document, accession=accession, species=species,
                    digest=hashlib.sha256(record.coordinate_bytes).hexdigest(),
                    atoms=full_model_atoms(content=record.coordinate_bytes, filename="model.pdb"),
                    allow_equivalent_trace=True,
                )
    pair_document = merge_pair_viewer_plddt(
        pair_document=pair_document, group_document=group_document,
    )
    viewer_document = add_terminal_trimming_controls(
        annotate_pair_evidence_html(
            document=pair_document
        )
    )
    viewer_document = add_review_highlights(
        document=viewer_document, group_document=group_document, connection=connection,
        group_id=str(group_row["primary_group_id"]), pair_members=pair_members,
    )
    st.caption(
        "Drag to rotate, use the mouse wheel to zoom, toggle either Cα trace or "
        "the mapped pocket residues, use a guided or manual terminal display, "
        "and select a residue for its chain and structure position. The mobile "
        "model is shown after applying the recorded alignment matrix. Terminal "
        "display choices are reversible and never alter the underlying evidence."
    )
    components.html(viewer_document, height=1480, scrolling=True)
    with st.expander("❓ Define the pair-evidence terms"):
        st.markdown(pair_evidence_help_markdown())
        st.caption(
            "The small question marks beside the same terms in the embedded viewer "
            "provide the concise definitions on hover or keyboard focus."
        )
    evidence = selected.drop(
        columns=["interactive_view_html", "viewer_source_sha256"],
        errors="ignore",
    )
    _display_dataframe(frame=evidence)
    safe_group = "".join(
        character if character.isalnum() or character in "_.-" else "_"
        for character in str(group_row["primary_group_id"])
    )
    render_table_downloads(
        frame=viewers.drop(columns=["viewer_source_sha256"], errors="ignore"),
        file_stem=f"{safe_group}_structural_superpositions",
        tsv_label="Download this group's superposition index as TSV",
        excel_label="Download this group's superposition index as Excel",
        key=f"{key_prefix}_viewer_index_download",
    )
    st.download_button(
        "Download this self-contained 3D superposition HTML",
        data=viewer_document,
        file_name=(
            f"{safe_group}_{selected.iloc[0]['mobile_accession']}_3d.html"
        ),
        mime="text/html",
        key=f"{key_prefix}_viewer_html_download",
    )


def _render_structural_alignment_section(
    *,
    connection: object,
    config: AppConfig,
    bundle: PocketReviewBundle,
) -> None:
    """Render an interactive 3D-alignment evidence map and complete tables."""
    specification = SECTION_SPECS["structural_alignment"]
    st.subheader(str(specification["title"]))
    st.caption(str(specification["description"]))
    _render_structural_superposition(
        bundle=bundle,
        key_prefix="plant_structural_alignment",
        heading="Interactive plant structural superposition",
        connection=connection,
    )
    st.markdown("#### Release-wide 3D alignment evidence map")
    st.info(
        "The interactive map combines minimum TM-score and 3D pocket overlap. "
        "Dashed lines show the recorded 0.50 thresholds; same-position support "
        "also requires a pocket-centroid distance of at most 8 Å. Hover, zoom "
        "and pan to inspect groups. The superposition above applies the exact "
        "recorded alignment matrix to the selected member structure."
    )
    relations = relations_for_section(connection, "structural_alignment")
    compatible: list[tuple[str, list[str]]] = []
    for relation in relations:
        columns = structural_alignment_plot_columns(
            available=relation_columns(connection, relation)
        )
        if columns:
            compatible.append((relation, columns))
    if compatible:
        relation_names = [relation for relation, _ in compatible]
        preferred = (
            "structural_alignment_summary"
            if "structural_alignment_summary" in relation_names
            else relation_names[0]
        )
        plot_relation = st.selectbox(
            "Alignment relation to visualise",
            relation_names,
            index=relation_names.index(preferred),
            key="structural_alignment_plot_relation",
            help="Choose the recorded alignment results that supply the plotted points.",
        )
        plot_columns = dict(compatible)[plot_relation]
        requested = st.number_input(
            "Maximum alignment points",
            min_value=1,
            max_value=config.max_rows,
            value=min(config.max_rows, 1972),
            key="structural_alignment_plot_rows",
            help="Cap the points drawn to keep large comparisons responsive.",
        )
        plot_rows = preview_selected_columns(
            connection,
            plot_relation,
            plot_columns,
            int(requested),
        )
        figure = build_structural_alignment_figure(frame=plot_rows)
        st.plotly_chart(
            figure,
            width="stretch",
            key="structural_alignment_evidence_map",
        )
        render_plotly_pdf_download(
            figure=figure,
            file_stem=f"structural_alignment_{plot_relation}",
            label="Download alignment graph as PDF",
            key="structural_alignment_plot_pdf",
        )
        with st.expander("Alignment rows behind the visualisation"):
            _display_dataframe(frame=plot_rows, height=520)
            render_table_downloads(
                frame=plot_rows,
                file_stem=f"structural_alignment_visualisation_{plot_relation}",
                tsv_label="Download plotted alignment rows as TSV",
                excel_label="Download plotted alignment rows as Excel",
                key="structural_alignment_plot_download",
            )
    else:
        st.info(
            "No structural-alignment relation contains both a TM-score and a "
            "3D pocket-overlap fraction, so the evidence map is unavailable."
        )
    st.markdown("#### Complete 3D alignment evidence tables")
    _render_section(
        connection=connection,
        config=config,
        section="structural_alignment",
        show_heading=False,
    )


def _ranking_source_columns(*, available: Sequence[str]) -> list[str]:
    """Return the bounded source columns needed by the weighting explorer."""
    preferred = (
        "final_evolutionary_rank",
        "final_rank",
        "computational_rank",
        "evolutionary_group_key",
        "primary_group_type",
        "primary_group_id",
        "lead_cluster_id",
        "cluster_id",
        "boss_review_status",
        "grant_aligned_prediction_status",
        "grant_aligned_base_pass",
        "grant_aligned_final_pass",
        "lead_discovery_score",
        "discovery_score",
        "lead_orthology_score",
        "orthology_score",
        "lead_domain_score",
        "domain_score",
        "lead_expression_score",
        "expression_score",
        "minimum_druggability_score",
        "mean_pocket_plddt_fraction",
        "all_assessed_members_pass_mapping",
        "predictor_agreement_fraction",
        "pocket_conservation_score",
        "three_dimensional_pocket_score",
        "three_dimensional_alignment_status",
        "evidence_completeness_fraction",
        "prestructure_score",
        "ligandability_score",
        "structural_score",
        "final_score",
    )
    return [column for column in preferred if column in available]


def _ranking_source_is_complete(*, columns: Sequence[str]) -> bool:
    """Return whether a relation contains all formula component families."""
    available = set(columns)
    alternatives = (
        ("lead_discovery_score", "discovery_score"),
        ("lead_orthology_score", "orthology_score"),
        ("lead_domain_score", "domain_score"),
        ("lead_expression_score", "expression_score"),
    )
    required = {
        "minimum_druggability_score",
        "mean_pocket_plddt_fraction",
        "all_assessed_members_pass_mapping",
        "predictor_agreement_fraction",
        "pocket_conservation_score",
        "three_dimensional_pocket_score",
    }
    return required.issubset(available) and all(
        any(candidate in available for candidate in family)
        for family in alternatives
    )


def _ranking_weight_sliders(*, group: str) -> dict[str, float]:
    """Render one group of raw sliders that will be normalised to sum to one."""
    defaults = DEFAULT_RANKING_WEIGHTS[group]
    labels = RANKING_WEIGHT_LABELS[group]
    columns = st.columns(2)
    values: dict[str, float] = {}
    for index, (component, default) in enumerate(defaults.items()):
        with columns[index % 2]:
            values[component] = st.slider(
                labels[component],
                min_value=0.0,
                max_value=1.0,
                value=default,
                step=0.05,
                key=f"ranking_weight_{group}_{component}",
                help=(
                    "Relative weights are normalised across components. Zero removes this "
                    "contribution."
                ),
            )
    total = sum(values.values())
    if total > 0:
        effective = ", ".join(
            f"{labels[name]} {value / total:.1%}"
            for name, value in values.items()
        )
        st.caption(f"Effective normalised weights: {effective}.")
    return values


def _reset_ranking_weights() -> None:
    """Restore every sensitivity control to the recorded production profile."""
    for group, weights in DEFAULT_RANKING_WEIGHTS.items():
        for component, value in weights.items():
            st.session_state[f"ranking_weight_{group}_{component}"] = value
    st.session_state["ranking_weight_three_dimensional"] = 0.0
    st.session_state["ranking_preserve_gate_tier"] = True


def _render_ranking_sensitivity(
    *, connection: object, config: AppConfig
) -> None:
    """Render a read-only, formula-driven weighting sensitivity explorer."""
    relation = select_ranking_relation(relation_names=list_relations(connection))
    if relation is None:
        st.info("No recognised ranking relation is available for weight sensitivity.")
        return
    available = relation_columns(connection, relation)
    if not _ranking_source_is_complete(columns=available):
        st.info(
            "This compatibility relation does not retain every component needed "
            "to recalculate the documented formulas. The explanation above still "
            "describes the recorded production ranking."
        )
        return
    selected = _ranking_source_columns(available=available)
    source_count = relation_count(connection, relation)
    row_limit = min(config.max_rows, 5000)
    frame = preview_selected_columns(
        connection,
        relation,
        selected,
        row_limit,
    )
    st.caption(
        f"Sensitivity source: `{relation}`; {len(frame):,} of "
        f"{source_count:,} rows loaded under the configured row cap."
    )
    if len(frame) < source_count:
        st.warning(
            "The exploratory rank covers only the bounded rows loaded above. "
            "Raise the application's maximum-row setting to compare the full relation."
        )
    if st.button(
        "Reset recorded ranking weights",
        key="ranking_reset_weights",
    ):
        _reset_ranking_weights()
        st.rerun()
    st.markdown("#### Pre-structure weights")
    prestructure = _ranking_weight_sliders(group="prestructure")
    st.markdown("#### Ligandability subcomponent weights")
    ligandability = _ranking_weight_sliders(group="ligandability")
    st.markdown("#### Structural-score weights")
    structural = _ranking_weight_sliders(group="structural")
    st.markdown("#### Final-score weights")
    final = _ranking_weight_sliders(group="final")
    three_dimensional = st.slider(
        "Optional 3D-refinement weight (recorded production default: 0.00)",
        min_value=0.0,
        max_value=1.0,
        value=0.0,
        step=0.05,
        key="ranking_weight_three_dimensional",
        help=(
            "Applied only to structurally assessed groups. The recorded profile "
            "used 3D agreement as a gate and did not reweight the score."
        ),
    )
    preserve_gate_tier = st.checkbox(
        "Keep the recorded hard-gate pass tier ahead of score",
        value=True,
        key="ranking_preserve_gate_tier",
        help=(
            "Recommended. Turning this off makes the sensitivity order score-only; "
            "it does not change any recorded gate field."
        ),
    )
    try:
        ranked = recompute_exploratory_ranking(
            frame=frame,
            prestructure_weights=prestructure,
            ligandability_weights=ligandability,
            structural_weights=structural,
            final_weights=final,
            three_dimensional_weight=three_dimensional,
            preserve_gate_tier=preserve_gate_tier,
        )
    except (TypeError, ValueError) as exc:
        st.warning(str(exc))
        return
    rows_to_show = st.number_input(
        "Exploratory ranked rows to display",
        min_value=1,
        max_value=max(1, min(len(ranked), 500)),
        value=max(1, min(len(ranked), 100)),
        key="ranking_rows_to_show",
        help="Limit the preview of the exploratory ranking. Saved release ranks stay unchanged.",
    )
    _display_dataframe(frame=ranked.head(int(rows_to_show)), height=620)
    render_table_downloads(
        frame=ranked,
        file_stem="exploratory_computational_reweighting",
        tsv_label="Download exploratory ranking as TSV",
        excel_label="Download exploratory ranking as Excel",
        key="ranking_sensitivity_download",
    )


def _render_final_druggability_sensitivity(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render a focused sensitivity analysis for the last strict gate.

    Args:
        connection: Open read-only DuckDB connection.
        config: Validated application configuration.
    """
    st.markdown("### Sensitivity analysis: final all-members druggability gate")
    st.warning(
        "This control does not alter the authoritative recorded result. It changes "
        "only the final minimum-member druggability threshold in memory; every "
        "other recorded pre-structure and structural gate remains fixed."
    )
    st.caption(
        "The rule is inclusive: a group passes this gate when its minimum selected-"
        "pocket druggability score is greater than or equal to the selected value. "
        "The recorded production threshold is 0.50."
    )
    reset_column, _ = st.columns([1, 3])
    with reset_column:
        if st.button(
            "Reset to recorded 0.50",
            key="recommendation_druggability_reset",
        ):
            st.session_state["recommendation_druggability_threshold"] = (
                RECORDED_MINIMUM_DRUGGABILITY_SCORE
            )
    selected_threshold = st.slider(
        "Minimum member druggability required for every assessed member",
        min_value=0.0,
        max_value=1.0,
        value=RECORDED_MINIMUM_DRUGGABILITY_SCORE,
        step=0.01,
        key="recommendation_druggability_threshold",
        help=(
            "Only this one gate changes. Lower values are more permissive; higher "
            "values are more stringent. Equality passes because the rule uses ≥."
        ),
    )

    relation = select_threshold_relation(list_relations(connection))
    if relation is None:
        st.info(
            "No evolutionary-group relation is available for this focused "
            "sensitivity analysis. The recorded recommendation tables above remain "
            "available."
        )
        return
    available = relation_columns(connection, relation)
    missing = final_druggability_source_missing_columns(available)
    if missing:
        st.info(
            f"`{relation}` does not retain every field required to recalculate the "
            "complete final gate intersection. Missing: " + ", ".join(missing) + "."
        )
        return

    row_limit = min(config.max_rows, 10_000)
    selected_settings = final_druggability_settings(
        minimum_druggability_score=float(selected_threshold),
    )
    recorded_settings = final_druggability_settings(
        minimum_druggability_score=RECORDED_MINIMUM_DRUGGABILITY_SCORE,
    )
    try:
        _, selected_rows, selected_summary = evaluate_thresholds(
            connection,
            selected_settings,
            row_limit,
        )
        if float(selected_threshold) == RECORDED_MINIMUM_DRUGGABILITY_SCORE:
            recorded_rows = selected_rows.copy()
            recorded_summary = dict(selected_summary)
        else:
            _, recorded_rows, recorded_summary = evaluate_thresholds(
                connection,
                recorded_settings,
                row_limit,
            )
        selected_rows, changed_rows = compare_final_druggability_passes(
            recorded=recorded_rows,
            selected=selected_rows,
        )
    except AppError as exc:
        st.warning(str(exc))
        return

    recorded_passes = recorded_summary["pass_count"]
    selected_passes = selected_summary["pass_count"]
    difference = selected_passes - recorded_passes
    metric_one, metric_two, metric_three = st.columns(3)
    metric_one.metric("Recorded passes at 0.50", recorded_passes)
    metric_two.metric(
        f"Sensitivity passes at {selected_threshold:.2f}",
        selected_passes,
        delta=f"{difference:+d} versus recorded",
        delta_color="off",
    )
    metric_three.metric(
        "Groups changing pass status",
        len(changed_rows),
    )
    st.caption(
        f"Sensitivity source: `{relation}`. The displayed list contains groups "
        f"passing every fixed recorded gate when minimum member druggability is "
        f"required to be ≥ {selected_threshold:.2f}."
    )
    st.markdown("#### Member druggability distributions by group")
    try:
        _, assessed_rows, _ = evaluate_thresholds(
            connection,
            final_druggability_settings(
                minimum_druggability_score=0.0,
                result_scope="all",
            ),
            row_limit,
        )
        _, eligible_rows, _ = evaluate_thresholds(
            connection,
            final_druggability_settings(minimum_druggability_score=0.0),
            row_limit,
        )
        cluster_column = next(
            (
                column
                for column in ("lead_cluster_id", "cluster_id")
                if column in eligible_rows.columns
            ),
            None,
        )
        if cluster_column is None:
            raise AppError("Eligible groups lack a lead cluster identifier")
        assessed_cluster_column = next(
            (
                column
                for column in ("lead_cluster_id", "cluster_id")
                if column in assessed_rows.columns
            ),
            None,
        )
        if assessed_cluster_column is None:
            raise AppError(
                "Structurally assessed groups lack a lead cluster identifier"
            )
        eligible_cluster_ids = set(
            eligible_rows[cluster_column].dropna().astype(str).str.strip()
        )
        score_groups = assessed_rows.copy()
        score_groups["reaches_final_gate"] = (
            score_groups[assessed_cluster_column]
            .astype("string")
            .str.strip()
            .isin(eligible_cluster_ids)
        )
        rank_column = next(
            (
                column
                for column in ("final_evolutionary_rank", "final_rank")
                if column in score_groups.columns
            ),
            None,
        )
        if rank_column is not None:
            score_groups["_boxplot_rank"] = pd.to_numeric(
                score_groups[rank_column],
                errors="coerce",
            )
            score_groups = score_groups.sort_values(
                ["_boxplot_rank", assessed_cluster_column],
                na_position="last",
                kind="stable",
            )
        score_groups = score_groups.drop_duplicates(assessed_cluster_column)
        score_relation, member_scores = collect_member_druggability_scores(
            connection=connection,
            cluster_ids=(
                score_groups[assessed_cluster_column].dropna().astype(str).tolist()
            ),
            max_rows=100_000,
        )
        prepared_rows, prepared_truncated = (
            prepare_final_gate_druggability_distribution(
                scores=member_scores,
                eligible_groups=score_groups,
                max_groups=2_000,
            )
        )
        group_choices = final_gate_druggability_group_choices(frame=prepared_rows)
        default_group = default_final_gate_druggability_group(frame=prepared_rows)
        group_values = list(group_choices)
        selector_key = "recommendation_druggability_group"
        if st.session_state.get(selector_key) not in group_choices:
            st.session_state[selector_key] = default_group
        selected_group = st.selectbox(
            "Evolutionary group to display",
            options=group_values,
            format_func=group_choices.__getitem__,
            key=selector_key,
            help=(
                "Search by rank, evolutionary-group identifier or lead cluster. "
                "Individual choices include every structurally assessed group with "
                "member-level selected-pocket scores."
            ),
        )
        plot_rows, overview_truncated = (
            filter_final_gate_druggability_distribution(
                frame=prepared_rows,
                selection=str(selected_group),
                max_all_groups=30,
            )
        )
        selection_summary = summarise_final_gate_druggability_selection(
            frame=plot_rows,
            threshold=float(selected_threshold),
        )
        figure = build_final_gate_druggability_boxplot(
            frame=plot_rows,
            threshold=float(selected_threshold),
        )
    except AppError as exc:
        st.info(f"The member-level box plot is unavailable: {exc}")
    else:
        if selected_group == ALL_FINAL_GATE_GROUPS:
            st.markdown("**Comparison view: all groups reaching the last gate**")
        else:
            st.markdown(
                "**Selected evolutionary group:** "
                f"{selection_summary['primary_group_id']}  |  "
                "**Lead cluster:** "
                f"{selection_summary['cluster_id']}"
            )
        summary_columns = st.columns(4)
        summary_columns[0].metric(
            "Groups displayed",
            f"{selection_summary['group_count']:,}",
        )
        summary_columns[1].metric(
            "Assessed members",
            f"{selection_summary['member_count']:,}",
        )
        summary_columns[2].metric(
            "Minimum member score",
            f"{selection_summary['minimum_score']:.3f}",
        )
        summary_columns[3].metric(
            f"Status at {selected_threshold:.2f}",
            str(selection_summary["status"]),
        )
        st.plotly_chart(
            figure,
            width="stretch",
            config={"displaylogo": False},
            key="recommendation_druggability_boxplot",
        )
        render_plotly_pdf_download(
            figure=figure,
            file_stem=(
                "final_gate_member_druggability_"
                f"threshold_{selected_threshold:.2f}".replace(".", "p")
            ),
            label="Download druggability box plot as PDF",
            key="recommendation_druggability_boxplot_pdf",
        )
        st.caption(
            "Each point is one assessed member's retained selected-pocket score. "
            "Individual choices show any scored structurally assessed group; the "
            "comparison option shows groups passing every other fixed final gate. "
            "The dashed line is the selected threshold. "
            f"Score source: `{score_relation}`."
        )
        if overview_truncated:
            st.info(
                "The all-groups comparison is limited to the first 30 groups "
                "reaching the last gate by final rank; every scored structurally "
                "assessed group remains available individually in the selector."
            )
        if prepared_truncated:
            st.info(
                "The selector reached its defensive limit of 2,000 structurally "
                "assessed groups."
            )
    if selected_rows.empty:
        st.info("No evolutionary group passes the complete selected gate intersection.")
    else:
        _display_dataframe(frame=selected_rows, height=620)
        render_table_downloads(
            frame=selected_rows,
            file_stem=(
                "final_druggability_sensitivity_"
                f"threshold_{selected_threshold:.2f}".replace(".", "p")
            ),
            tsv_label="Download sensitivity candidate list as TSV",
            excel_label="Download sensitivity candidate list as Excel",
            key="recommendation_druggability_download",
        )
    with st.expander("Groups entering or leaving relative to recorded 0.50"):
        if changed_rows.empty:
            st.info("No group changes pass status at the selected threshold.")
        else:
            _display_dataframe(frame=changed_rows, height=360)


def _render_computational_recommendations(
    *, connection: object, config: AppConfig
) -> None:
    """Render recommendations, detailed formulas and weight sensitivity."""
    specification = SECTION_SPECS["final_recommendations"]
    st.subheader(str(specification["title"]))
    st.caption(str(specification["description"]))
    results, sensitivity, weights, methods = st.tabs((
        "Recorded recommendations", "Test a druggability cut-off",
        "Try alternative weights", "How ranks are calculated",
    ))
    with results:
        _render_section(
            connection=connection,
            config=config,
            section="final_recommendations",
            show_heading=False,
        )
    with sensitivity:
        _render_final_druggability_sensitivity(connection=connection, config=config)
    with weights:
        st.subheader(
            "Alternative weighting sensitivity explorer",
            help=(
                "Change the relative contribution of each evidence type. Each set of "
                "weights is normalised to sum to one. Reset restores the release defaults."
            ),
        )
        st.info("These exploratory weights leave the recorded ranks and gate decisions unchanged.")
        _render_ranking_sensitivity(connection=connection, config=config)
    with methods:
        st.markdown(RANKING_METHODOLOGY_MARKDOWN)


def _render_expression_section(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Separate the exact lookup from independent release-wide analyses."""
    relation = "candidate_expression_context_summary"
    has_tissues = relation in relations_for_section(connection, "expression") and bool(
        connection.execute(
            "SELECT EXISTS (SELECT 1 FROM candidate_expression_context_summary LIMIT 1)"
        ).fetchone()[0]
    )
    if not has_tissues:
        st.warning(
            "This data release does not yet contain candidate-by-tissue expression rows. "
            "The summary may still contain measured context counts. An unmapped protein has "
            "unknown expression. Use the exact lookup to inspect a member and its species."
        )
    views = ["Protein, HOG or gene", "Browse the full release"]
    if has_tissues:
        views.append("Heatmap & volcano")
    panels = st.tabs(views)
    with panels[0]:
        show_expression_lookup(connection=connection, config=config)
    with panels[1]:
        st.subheader(
            "Browse the full expression release",
            help=(
                "These filters start from the whole release. Enter the group or protein "
                "again to narrow this table. The heatmap also has its own selection."
            ),
        )
        if FOCUS in st.session_state:
            st.caption(
                "The latest recovered HOG is preselected. Clear the search to see all groups. "
                "Recovered measurements appear first."
            )
        else:
            st.caption("These filters are independent of the exact lookup.")
        if not has_tissues:
            _render_section(connection=connection, config=config, section="expression")
            return
        _render_expression_table(connection=connection, config=config, relation=relation)
    with panels[2]:
        _render_expression_section_visualisations(
            connection=connection, expression_relation=relation,
        )


def _render_expression_table(*, connection: object, config: AppConfig, relation: str) -> None:
    """Filter the release-wide tissue table independently of the exact lookup.

    Args:
        connection: Open read-only release connection.
        config: Display limits for the selected release.
        relation: Available candidate tissue-context relation.
    """
    st.caption("Table downloads contain the displayed rows and columns.")
    st.markdown("#### Candidate expression by tissue and biological context")
    st.caption(
        "Each row links a member to its gene and experimental condition. Read the "
        "recorded statistic, expression unit and positivity flag together. The workflow "
        "prefers TPM where available and uses FPKM for experiments that only report FPKM."
    )
    species_values = distinct_text_values(
        connection=connection,
        relation=relation,
        column="species_column",
    )
    tissue_values = distinct_text_values(
        connection=connection,
        relation=relation,
        column="organism_part",
    )
    metadata_values = distinct_text_values(
        connection=connection,
        relation=relation,
        column="metadata_status",
    )
    filter_one, filter_two, filter_three = st.columns(3)
    with filter_one:
        species = st.selectbox(
            "Species",
            options=["All", *species_values],
            key="expression_context_species",
            help=(
                "Filter the release table by member species. The exact lookup is independent."
            ),
        )
    with filter_two:
        tissue = st.selectbox(
            "Tissue / organism part",
            options=["All", *tissue_values],
            key="expression_context_tissue",
            help="Restrict rows to one recorded tissue or organism part across matching studies.",
        )
    with filter_three:
        search_text = st.text_input(
            "Group, accession or gene(s)",
            value=st.session_state.get(FOCUS, ""),
            key="expression_context_search",
            help=(
                "Enter one identifier/name or paste up to 50 values separated "
                "by semicolons, commas, tabs or new lines. Any term may match."
            ),
        )
    status_one, status_two = st.columns(2)
    with status_one:
        metadata_status = st.selectbox(
            "Tissue-metadata status",
            options=["All", *metadata_values],
            key="expression_context_metadata_status",
            help="Check whether the Atlas context could be assigned a tissue label.",
        )
    with status_two:
        expression_positive = st.selectbox(
            "Median expression support",
            options=["All", "Positive", "Below threshold"],
            key="expression_context_positive",
            help=(
                "Use the positivity flag saved for each context. This filter does not recompute a "
                "cut-off."
            ),
        )
    available = relation_columns(connection, relation)
    selected = st.multiselect(
        "Columns to display",
        available,
        default=default_columns("expression", available),
        key="expression_context_columns",
        help="Select the fields to display and include in the preview downloads.",
    )
    maximum_rows = st.number_input(
        "Maximum rows",
        min_value=1,
        max_value=min(config.max_rows, 10_000),
        value=min(config.max_rows, 1000),
        key="expression_context_rows",
        help=(
            "Limit the table and both downloads below. Use the exact lookup for a full matching "
            "export."
        ),
    )
    if not selected:
        st.warning("Select at least one column.")
        return
    result = filter_expression_context(
        connection=connection,
        relation=relation,
        selected_columns=selected,
        species=species,
        organism_part=tissue,
        metadata_status=metadata_status,
        expression_positive=expression_positive,
        search_text=search_text,
        maximum_rows=int(maximum_rows),
    )
    _display_dataframe(frame=result, height=650)
    render_table_downloads(
        frame=result,
        file_stem="candidate_expression_by_tissue",
        tsv_label="Download selected-gene expression values as TSV",
        excel_label="Download selected-gene expression values as Excel",
        key="expression_context_download",
    )
    with st.expander("Mapping summary and audit relations"):
        _render_section(connection=connection, config=config, section="expression")


def _render_overview(*, connection: object, config: AppConfig) -> None:
    """Render corrected group-level outcomes and interpretation boundaries."""
    render_shortcuts()
    st.subheader("Grant-aligned evidence overview")
    metrics = grant_overview(connection)
    first, second, third, fourth = st.columns(4)
    first.metric(
        "Evolutionary groups assessed",
        f"{metrics['candidate_count']:,}",
        help="Groups in the ranking source. Several discovery clusters can map to one group.",
    )
    second.metric(
        "Milestone 1 pre-structure passes",
        f"{metrics['prestructure_pass_count']:,}",
        help="Groups recorded as passing the screen before structural evidence was added.",
    )
    third.metric(
        "All current stringent gates passed",
        f"{metrics['final_pass_count']:,}",
        help="Groups passing the recorded final criteria. This is a computational screen.",
    )
    fourth.metric(
        "Structurally assessed groups",
        f"{metrics['structural_assessed_count']:,}",
        help="Groups with a structural assessment, including those that did not pass.",
    )

    milestone_one, milestone_two, boundary = st.columns(3)
    with milestone_one:
        st.markdown("#### Milestone 1: conservation resource")
        st.write(
            "Candidate discovery, explicit OrthoFinder group IDs and members, "
            "target-species breadth, E3-domain support and Expression Atlas evidence."
        )
    with milestone_two:
        st.markdown("#### Milestone 2: conserved chemical starting space")
        st.write(
            "Reusable pocket evidence, pocket-bearing region conservation, FASTA "
            "coordinates and pocket equivalence from the recorded structural aligners."
        )
    with boundary:
        st.markdown("#### Interpretation boundary")
        st.write(
            "These are computational recommendations. E3 activity, compound binding "
            "and induced degradation still require biological and chemistry validation."
        )

    relations = list_relations(connection)
    overview = resource_overview(connection, relations)
    st.markdown("#### Loaded evidence relations")
    if overview.empty:
        st.info("No result relations are available.")
    else:
        _display_dataframe(frame=overview)
    st.caption(
        f"Source mode: {config.source_mode}; read-only source: {config.source_path}"
    )


def _render_workflow_schematic() -> None:
    """Render the complete method and evidence-dependency process map."""
    st.subheader("End-to-end method and evidence workflow")
    st.caption(
        "Follow the arrows from controlled inputs to the app-ready computational "
        "recommendations. Parallel boxes show evidence streams that were generated "
        "independently before reconciliation."
    )
    st.info(
        "The arrows represent computational dependencies and evidence integration, "
        "not proof of biological causality. Stage 09c is an optional chemistry "
        "hand-off and did not contribute to the recorded Milestone 1 ranking."
    )
    st.markdown(workflow_schematic_html(), unsafe_allow_html=True)


def _sync_threshold_control(field: str, source: str) -> None:
    """Synchronise one slider and typed numeric control in session state."""
    source_key = f"threshold_{field}_{source}"
    target = "number" if source == "slider" else "slider"
    st.session_state[f"threshold_{field}_{target}"] = st.session_state[source_key]


def _threshold_pair(field: str, label: str, default: float) -> float:
    """Render paired threshold slider and exact-value input."""
    slider_key = f"threshold_{field}_slider"
    number_key = f"threshold_{field}_number"
    st.session_state.setdefault(slider_key, default)
    st.session_state.setdefault(number_key, default)
    slider_column, number_column = st.columns((3, 1))
    with slider_column:
        st.slider(
            label,
            min_value=0.0,
            max_value=1.0,
            step=0.01,
            key=slider_key,
            on_change=_sync_threshold_control,
            args=(field, "slider"),
            help=(
                "Move the slider or type the same cut-off alongside it. Only this exploratory "
                "screen changes."
            ),
        )
    with number_column:
        st.number_input(
            "Type exact value",
            min_value=0.0,
            max_value=1.0,
            step=0.01,
            key=number_key,
            on_change=_sync_threshold_control,
            args=(field, "number"),
            label_visibility="visible",
            help="Enter the precise value to use for the adjacent slider.",
        )
    st.caption(SLIDER_HELP[field])
    return float(st.session_state[number_key])


def _render_glossary(*, connection: object) -> None:
    """Render plain-language terms and the exact recorded scientific rules."""
    st.subheader("Glossary and computational rules")
    st.info(
        "This expanded glossary combines project-wide technical terminology, the complete "
        "218-field final-candidate data dictionary, every column in the loaded DuckDB and the "
        "recorded top-200 computational rules. Every formatted Excel download also contains a "
        "Column definitions worksheet for its exact headers. Threshold-explorer changes create "
        "sensitivity lists and do not rewrite the recorded primary result."
    )
    database_section = "Downloaded Excel and DuckDB headers"
    sections = (*glossary_sections(), database_section)
    selected_section = st.selectbox(
        "Glossary section",
        options=("All sections", *sections),
        key="glossary_section",
        help="Narrow the glossary by subject or search across all sections.",
    )
    curated_rows = [
        {"Section": section, **row}
        for section in glossary_sections()
        for row in glossary_rows(section)
    ]
    relation_schemas = {
        relation: relation_column_types(
            connection=connection,
            relation=relation,
        )
        for relation in list_relations(connection)
    }
    database_rows = [
        {
            "Section": database_section,
            "Term": row["Column"],
            "Type / unit": row["Type / unit"],
            "Plain-language definition": row["Plain-language definition"],
            "Recorded top-200 rule": row["Recorded rule"],
            "Interpretation / caution": row["Interpretation / caution"],
            "Source": row["Definition source"],
            "Relations / exports": row["Relations / exports"],
        }
        for row in database_column_dictionary_rows(
            relation_schemas=relation_schemas
        )
    ]
    all_rows = [*curated_rows, *database_rows]
    rows = (
        all_rows
        if selected_section == "All sections"
        else [row for row in all_rows if row["Section"] == selected_section]
    )
    filter_text = st.text_input(
        "Filter glossary terms, definitions or source-table names",
        value="",
        key="glossary_filter",
        help="Try a term such as surprise, pLDDT or HOG to find its meaning and evidence source.",
    ).strip()
    if filter_text:
        needle = filter_text.casefold()
        rows = [
            row
            for row in rows
            if any(needle in str(value).casefold() for value in row.values())
        ]
    st.caption(f"{len(rows):,} glossary rows are available in this browser table.")
    _display_dataframe(frame=rows, height=760)
    export = pd.DataFrame(all_rows)
    render_table_downloads(
        frame=export,
        file_stem="aria_e3_scientific_glossary",
        tsv_label="Download complete glossary as TSV",
        excel_label="Download complete glossary as Excel",
        key="glossary_download",
    )


def _reset_threshold_controls() -> None:
    """Restore the completed analysis thresholds in session state."""
    defaults = asdict(ThresholdSettings())
    for field in NUMERIC_THRESHOLD_FIELDS:
        st.session_state[f"threshold_{field}_slider"] = defaults[field]
        st.session_state[f"threshold_{field}_number"] = defaults[field]
    for field in LOGICAL_THRESHOLD_FIELDS:
        st.session_state[f"threshold_{field}"] = defaults[field]
    st.session_state["threshold_result_scope"] = defaults["result_scope"]
    st.session_state.pop("threshold_mode", None)


def _active_threshold_settings() -> tuple[ThresholdSettings, ThresholdSettings]:
    """Render shared controls and return matched settings for both tables."""
    defaults = ThresholdSettings()
    if st.button("Reset current defaults", key="threshold_reset"):
        _reset_threshold_controls()
        st.rerun()
    st.markdown(
        "**Two matched result sets are shown below.** The pre-structure table "
        "uses the biological evidence gates. The structurally informed table "
        "uses the same gates plus every structural requirement."
    )
    st.selectbox(
        "Rows to show",
        options=("passing", "pass_near", "all"),
        format_func=lambda value: {
            "passing": "Passing candidates only",
            "pass_near": "Passes and one-gate near-misses",
            "all": "All evaluated groups",
        }[value],
        key="threshold_result_scope",
        help="Choose which assessment states to include in this exploratory comparison.",
    )
    st.markdown("##### Pre-structure thresholds")
    values: dict[str, object] = {
        "result_scope": st.session_state["threshold_result_scope"],
        "target_species_fraction": _threshold_pair(
            "target_species_fraction",
            "Minimum target-species fraction",
            defaults.target_species_fraction,
        ),
        "mandatory_species_fraction": _threshold_pair(
            "mandatory_species_fraction",
            "Minimum mandatory-species fraction",
            defaults.mandatory_species_fraction,
        ),
        "domain_species_fraction": _threshold_pair(
            "domain_species_fraction",
            "Minimum domain-supported assessed-species fraction",
            defaults.domain_species_fraction,
        ),
        "expression_species_fraction": _threshold_pair(
            "expression_species_fraction",
            "Minimum expression-supported assessed-species fraction",
            defaults.expression_species_fraction,
        ),
    }
    evidence_one, evidence_two = st.columns(2)
    with evidence_one:
        values["require_domain_evidence"] = st.checkbox(
            "Require assessable domain evidence",
            value=defaults.require_domain_evidence,
            key="threshold_require_domain_evidence",
            help=(
                "Require domain evidence that can be assessed. Missing data and a negative result "
                "differ."
            ),
        )
    with evidence_two:
        values["require_expression_evidence"] = st.checkbox(
            "Require assessable expression evidence",
            value=defaults.require_expression_evidence,
            key="threshold_require_expression_evidence",
            help="Require assessable RNA-seq evidence. An unmapped protein has unknown expression.",
        )

    st.markdown("##### Structural thresholds")
    st.caption(
        "These controls affect only the structurally informed table. The "
        "pre-structure table is unchanged when they move."
    )
    values["structural_species_fraction"] = _threshold_pair(
        "structural_species_fraction",
        "Minimum structurally supported species fraction",
        defaults.structural_species_fraction,
    )
    values["minimum_druggability_score"] = _threshold_pair(
        "minimum_druggability_score",
        "Minimum member druggability score",
        defaults.minimum_druggability_score,
    )
    structural_one, structural_two, structural_three = st.columns(3)
    with structural_one:
        values["require_conserved_region"] = st.checkbox(
            "Require conserved pocket-bearing sequence region",
            value=defaults.require_conserved_region,
            key="threshold_require_conserved_region",
            help=(
                "Restrict results to groups meeting the pocket-region sequence conservation "
                "criterion."
            ),
        )
    with structural_two:
        values["require_all_member_mapping"] = st.checkbox(
            "Require every assessed member to pass pocket mapping",
            value=defaults.require_all_member_mapping,
            key="threshold_require_all_member_mapping",
            help="Require a passing pocket map for every assessed member of the group.",
        )
    with structural_three:
        values["require_strict_3d"] = st.checkbox(
            "Require strictly conserved corresponding 3D pocket",
            value=defaults.require_strict_3d,
            key="threshold_require_strict_3d",
            help="Apply the strict correspondence test between pockets in aligned models.",
        )
    values["include_not_assessed"] = st.checkbox(
        "Also display groups not structurally assessed",
        value=defaults.include_not_assessed,
        key="threshold_include_not_assessed",
        help="These groups remain labelled NOT_STRUCTURALLY_ASSESSED.",
    )
    return paired_threshold_settings(values=values, defaults=defaults)


def _render_threshold_explorer(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render interactive pre-structure and structural sensitivity lists."""
    st.subheader("Explore alternative candidate thresholds")
    st.info(
        "The recorded primary analysis remains unchanged. This view filters values "
        "already stored in DuckDB; it does not rerun any scientific calculation."
    )
    control_column, explanation_column = st.columns((2, 1))
    with control_column:
        prestructure_settings, structural_settings = _active_threshold_settings()
        requested_rows = st.number_input(
            "Maximum displayed rows",
            min_value=1,
            max_value=min(config.max_rows, 10_000),
            value=min(config.max_rows, 1000),
            key="threshold_max_rows",
            help="Limit the displayed rows after the exploratory thresholds have been applied.",
        )
    with explanation_column:
        st.markdown("##### Interpretation")
        st.markdown(
            "**PASS** meets every active gate. **NEAR_MISS** fails exactly one. "
            "**NOT_STRUCTURALLY_ASSESSED** means the group was outside the 200 "
            "groups taken through 3D assessment; it is not a structural failure."
        )
        st.caption(
            "Pocket-region and strict 3D statuses use the recorded production "
            "calculations. Changing coordinate, overlap or TM-score rules requires "
            "rerunning the scientific workflow."
        )
    relation, prestructure_result, prestructure_summary = evaluate_thresholds(
        connection,
        prestructure_settings,
        int(requested_rows),
    )
    structural_relation, structural_result, structural_summary = evaluate_thresholds(
        connection,
        structural_settings,
        int(requested_rows),
    )
    if structural_relation != relation:
        raise AppError("Paired threshold evaluations selected different sources")
    metric_columns = st.columns(4)
    metric_columns[0].metric(
        "Evaluated evolutionary groups",
        f"{prestructure_summary['evaluated_count']:,}",
    )
    metric_columns[1].metric(
        "Pre-structure passes",
        f"{prestructure_summary['pass_count']:,}",
    )
    metric_columns[2].metric(
        "Structurally assessed",
        f"{structural_summary['structurally_assessed_count']:,}",
    )
    metric_columns[3].metric(
        "Structurally informed passes",
        f"{structural_summary['pass_count']:,}",
    )
    if relation == "final_evolutionary_candidate_prioritisation":
        st.caption(f"Using `{relation}`: one row per evolutionary group.")
    else:
        st.caption(
            f"Using `{relation}` as a compatibility source, with one deterministic "
            "lead row retained per evolutionary group."
        )
    st.markdown("### Pre-structure candidate list")
    st.caption(
        "Applies target-species, mandatory-species, E3-domain and expression "
        "gates. Structural controls do not affect this table. "
        f"One-gate near-misses: {prestructure_summary['near_miss_count']:,}."
    )
    _display_dataframe(frame=prestructure_result, height=700)
    render_table_downloads(
        frame=prestructure_result,
        file_stem="aria_e3_prestructure_custom_thresholds",
        tsv_label="Download pre-structure candidate list as TSV",
        excel_label="Download pre-structure candidate list as Excel",
        key="threshold_prestructure_download",
    )
    st.markdown("### Structurally informed candidate list")
    st.caption(
        "Applies every pre-structure gate plus pocket conservation, mapping, "
        "structural coverage, member druggability and strict 3D requirements. "
        "Only structurally assessed groups can pass. "
        f"One-gate near-misses: {structural_summary['near_miss_count']:,}."
    )
    _display_dataframe(frame=structural_result, height=700)
    render_table_downloads(
        frame=structural_result,
        file_stem="aria_e3_structural_custom_thresholds",
        tsv_label="Download structurally informed candidate list as TSV",
        excel_label="Download structurally informed candidate list as Excel",
        key="threshold_structural_download",
    )


def _render_pocket_review(
    *,
    bundle: PocketReviewBundle,
    focus: str,
    key_prefix: str = "pocket_review",
    connection: object | None = None,
) -> None:
    """Render a selected self-contained structure or alignment group page."""
    title = (
        "Selected-group 3D structures and pockets"
        if focus == "structure"
        else "Selected-group pocket-annotated alignment"
    )
    st.subheader(title)
    if not bundle.available:
        st.warning(bundle.reason)
        st.code("--pocket-review-dir /path/to/pocket_review")
        return
    labels = group_choice_labels(bundle)
    group_page = st.selectbox(
        "Evolutionary group",
        options=list(labels),
        format_func=lambda value: labels[value],
        key=f"{key_prefix}_{focus}_group",
        help="Type to search by rank, HOG/orthogroup, lead cluster or accession.",
    )
    _render_selected_pocket_review(
        bundle=bundle,
        focus=focus,
        group_page=group_page,
        key_prefix=key_prefix,
        include_evidence_matrix=True,
        connection=connection,
    )


def _render_selected_pocket_review(
    *,
    bundle: PocketReviewBundle,
    focus: str,
    group_page: str,
    key_prefix: str,
    include_evidence_matrix: bool,
    connection: object | None = None,
) -> None:
    """Render one already-selected structure or alignment group page.

    Args:
        bundle: Validated portable review bundle.
        focus: Structure/pocket controls or pocket-aligned sequences.
        group_page: Bundle-relative HTML page selected by the caller.
        key_prefix: Unique prefix for Streamlit widget state.
        include_evidence_matrix: Whether to offer the release-wide matrix.
        connection: Optional release for domain coordinates.
    """
    row = selected_group_row(bundle, group_page)
    document = read_group_html(bundle, group_page, focus)
    if focus == "structure":
        model_index = review_inventory(
            document=document, inventory=bundle.models, rank=int(row["review_rank"]),
            group_id=str(row["primary_group_id"]),
        )
        render_whatres(
            models=recorded_whatres_targets(
                inventory=model_index, review_rank=int(row["review_rank"]),
                group_id=str(row["primary_group_id"]), allow_unverified_upload=True,
            ),
            key=key_prefix, recorded=True, review_dir=bundle.path,
        )
        model_members = selected_group_members(bundle, int(row["review_rank"]), "structure")
        sequence_members = selected_group_members(bundle, int(row["review_rank"]), "alignment")
        supplementary = selected_group_supplementary_sequences(
            bundle=bundle, review_rank=int(row["review_rank"]),
        )
        parts = [protein_imager_member_rows(rows=part)
                 for part in (model_members, sequence_members, supplementary) if not part.empty]
        upload_members = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        context = (str(bundle.path), str(row["primary_group_id"]), int(row["review_rank"]))
        stamps = []
        if bundle.path is not None:
            for filename in (
                "review_report_index.tsv", "protein_model_inventory.tsv",
                "prioritised_group_sequences.tsv", "supplementary_group_sequences.tsv",
            ):
                path = bundle.path / "tables" / filename
                if path.is_file():
                    stamps.append((filename, path.stat().st_mtime_ns, path.stat().st_size))
        _render_protein_imager_link(
            key_prefix=f"{key_prefix}_pi", members=upload_members,
            group_id=str(row["primary_group_id"]), context_identity=repr((context, stamps)),
            pocket_bundle=bundle, pocket_group_page=group_page,
        )
    st.caption(
        f"Review rank {int(row['review_rank'])} | evolutionary group "
        f"{row['primary_group_id']} | lead DeepClust cluster "
        f"{row['lead_cluster_id']} | reference {row['reference_accession']} | "
        f"{row['alignment_sequence_count']} aligned sequences"
    )
    if focus == "structure":
        document = reviewed_document(document=document, group_id=str(row["primary_group_id"]))
    document = add_review_highlights(
        document=document, group_id=str(row["primary_group_id"]), connection=connection,
    )
    st.caption(
        "Use **Download current view PDF** or **Download alignment PDF** inside "
        "the embedded report. Legacy compatible reports receive these controls "
        "automatically."
    )
    components.html(document, height=1100, scrolling=True)
    members = selected_group_members(bundle, int(row["review_rank"]), focus)
    member_title = (
        "Displayed protein models"
        if focus == "structure"
        else "OrthoFinder-group member sequence identifiers"
    )
    st.markdown(f"#### {member_title}")
    _display_dataframe(frame=members)
    safe_group = "".join(
        character if character.isalnum() or character in "_.-" else "_"
        for character in str(row["primary_group_id"])
    )
    render_table_downloads(
        frame=members,
        file_stem=f"{safe_group}_{focus}_members",
        tsv_label="Download selected member table as TSV",
        excel_label="Download selected member table as Excel",
        key=f"{key_prefix}_{focus}_members_download",
    )
    if focus == "alignment":
        render_species_counts(
            counts=member_species_counts(rows=members, species_column="species_column"),
            key=f"{key_prefix}_{safe_group}",
            description="Protein sequences represented in this pocket-review alignment.",
        )
        try:
            alignment_fasta = selected_group_alignment_fasta_bytes(
                bundle=bundle,
                review_rank=int(row["review_rank"]),
            )
        except AppError as exc:
            st.caption(f"Alignment FASTA is unavailable: {exc}")
        else:
            st.download_button(
                label="Download selected MAFFT alignment as FASTA",
                data=alignment_fasta,
                file_name=f"{safe_group}_mafft_alignment.fasta",
                mime="text/x-fasta",
                key=f"{key_prefix}_alignment_fasta_download",
            )
        supplementary = selected_group_supplementary_sequences(
            bundle=bundle,
            review_rank=int(row["review_rank"]),
        )
        if not supplementary.empty:
            st.markdown("#### Exact supplementary HOG-member sequences")
            st.caption(
                "These exact sequences remain available even when a member has "
                "no assessable AlphaFold structure or qualifying pocket. They "
                "are therefore not added to the pocket-annotated alignment unless "
                "structural pocket coordinates exist."
            )
            _display_dataframe(frame=supplementary)
            render_table_downloads(
                frame=supplementary,
                file_stem=f"{safe_group}_supplementary_hog_sequences",
                tsv_label="Download exact sequence inventory as TSV",
                excel_label="Download exact sequence inventory as Excel",
                key=f"{key_prefix}_supplementary_sequences_download",
            )
            supplementary_fasta = selected_group_supplementary_fasta_bytes(
                bundle=bundle,
                review_rank=int(row["review_rank"]),
            )
            st.download_button(
                label="Download exact supplementary sequences as FASTA",
                data=supplementary_fasta,
                file_name=f"{safe_group}_supplementary_hog_sequences.fasta",
                mime="text/x-fasta",
                key=f"{key_prefix}_supplementary_fasta_download",
            )
    st.download_button(
        label="Download the self-contained group review HTML",
        data=document,
        file_name=f"{safe_group}_pocket_review.html",
        mime="text/html",
        key=f"{key_prefix}_{focus}_html_download",
    )
    st.caption(
        "The embedded report includes the linear pocket-position tracks, retained "
        "pocket evidence and exact alignment/FASTA/structure coordinate audit."
    )
    if focus == "structure" and include_evidence_matrix:
        matrix = read_review_html(bundle, "evidence_matrix.html")
        with st.expander("Cross-group structural evidence matrix"):
            st.caption(
                "Compare strict rank-one and exploratory top-five pocket evidence "
                "across the full structurally assessed review set."
            )
            components.html(matrix, height=900, scrolling=True)
            st.download_button(
                "Download cross-group evidence matrix HTML",
                data=matrix,
                file_name="e3_cross_group_pocket_evidence_matrix.html",
                mime="text/html",
                key=f"{key_prefix}_matrix_download",
            )


def _render_human_plant_structural_review(
    *, bundle: PocketReviewBundle, connection: object | None = None,
) -> None:
    """Render the separate human-and-plant structural extension."""
    if not bundle.available:
        st.warning(bundle.reason)
        st.code("--human-plant-review-dir /path/to/human_plant_pocket_review")
        return
    st.info(
        "This is a separate human-inclusive comparison layer. It reuses the "
        "recorded plant reference for each group and does not overwrite the "
        "plant-only ranking or its strict structural conclusions."
    )
    ranks = bundle.index["review_rank"].astype(int).tolist()
    labels = group_choice_labels(bundle)
    st.markdown("#### Select one human-and-plant evolutionary group")
    st.caption(
        f"This is a filtered set of {len(ranks)} qualifying groups. Original parent "
        "ranks are retained and are therefore intentionally non-contiguous."
    )
    with st.expander("❓ Why are only some parent ranks listed?"):
        st.markdown(
            human_extension_rank_help_markdown(
                qualifying_group_count=len(ranks),
            )
        )
    group_page = st.selectbox(
        "Human-and-plant evolutionary group",
        options=list(labels),
        format_func=lambda value: labels[value],
        key="human_plant_selected_group",
        help=(
            "This one selection controls the 3D comparison, pocket viewer and "
            "pocket-annotated FASTA alignment below."
        ),
    )
    selected_group = selected_group_row(bundle, group_page)
    selected_rank = int(selected_group["review_rank"])
    with st.expander("Check whether an original parent rank qualified"):
        queried_rank = int(
            st.number_input(
                "Original parent rank",
                min_value=1,
                max_value=500,
                value=7,
                step=1,
                key="human_plant_rank_check",
                help="Select a group by the original rank in its parent release.",
            )
        )
        if queried_rank in ranks:
            matched = bundle.index[
                bundle.index["review_rank"].astype(int) == queried_rank
            ].iloc[0]
            st.success(
                f"Rank {queried_rank} qualified as {matched['primary_group_id']} "
                "and is available in the group menu."
            )
        else:
            st.warning(
                f"Original rank {queried_rank} is not present in this review "
                "bundle. It did not satisfy at least one extension eligibility "
                "condition above; the portable bundle alone does not record which "
                "failed condition excluded it. Its absence is not caused by the "
                "drop-down control."
            )
    st.caption(
        f"The controls below are synchronised to original rank {selected_rank}: "
        f"{selected_group['primary_group_id']} (plant reference "
        f"{selected_group['reference_accession']})."
    )
    review_tabs = st.tabs(
        [
            "Pairwise 3D comparison",
            "Choose structures & pockets",
            "Pocket-aligned FASTA",
            "Evidence tables",
        ]
    )
    with review_tabs[0]:
        _render_structural_superposition(
            bundle=bundle,
            key_prefix="human_plant_structural_alignment",
            heading="Interactive human and plant structural superposition",
            group_page=group_page,
            connection=connection,
        )
    with review_tabs[1]:
        st.markdown("#### Select protein models and retained pockets")
        st.caption(
            "Use the member and pocket-rank controls inside the report to choose "
            "which protein and which retained P2Rank pocket are displayed."
        )
        with st.expander("❓ What do the protein and pocket choices mean?"):
            st.markdown(pocket_choice_help_markdown())
        _render_selected_pocket_review(
            bundle=bundle,
            focus="structure",
            group_page=group_page,
            key_prefix="human_plant_structure",
            include_evidence_matrix=False,
            connection=connection,
        )
    with review_tabs[2]:
        st.markdown("#### Pocket positions on the aligned protein sequences")
        st.caption(
            "The schematic maps retained pocket residues onto the published "
            "MAFFT alignment. The exact gapped FASTA is downloadable below it."
        )
        _render_selected_pocket_review(
            bundle=bundle,
            focus="alignment",
            group_page=group_page,
            key_prefix="human_plant_alignment",
            include_evidence_matrix=False,
            connection=connection,
        )
    with review_tabs[3]:
        st.markdown("#### Human-and-plant review index")
        _display_dataframe(frame=bundle.index, height=520)
        render_table_downloads(
            frame=bundle.index,
            file_stem="human_plant_structural_review_index",
            tsv_label="Download review index as TSV",
            excel_label="Download review index as Excel",
            key="human_plant_review_index_download",
        )
        st.markdown("#### Pairwise structural superpositions")
        _display_dataframe(frame=bundle.structural_viewers, height=620)
        render_table_downloads(
            frame=bundle.structural_viewers,
            file_stem="human_plant_structural_superpositions",
            tsv_label="Download superposition evidence as TSV",
            excel_label="Download superposition evidence as Excel",
            key="human_plant_superpositions_download",
        )


def _render_search(*, connection: object, config: AppConfig) -> None:
    """Render top-level full-resource search and complete group dossiers."""
    render_resource_search(connection=connection, config=config)


def _render_prepared_hog_model(
    *, bundle: AlphaFoldHogBundle, selected_hog: str, key_prefix: str, include_protein_imager: bool,
) -> None:
    """Offer one audited full model for scoring and manual Protein Imager loading.

    Args:
        bundle: Prepared AlphaFold Database coordinate models and their source audit.
        selected_hog: HOG containing the prepared proteins.
        key_prefix: Widget namespace for the calling view.
        include_protein_imager: Also offer the manual Protein Imager hand-off.
    """
    included = [row.accession for row in bundle.records if row.status == "included"]
    label = (
        "Prepared model for Protein Imager"
        if include_protein_imager else "Prepared AlphaFold model"
    )
    accession = st.selectbox(
        label=label, options=included,
        key=f"{key_prefix}_protein_imager_model_{selected_hog}",
        help="Choose one protein from the models already prepared for this HOG.",
    )
    try:
        model = prepared_hog_model(bundle=bundle, accession=str(accession))
    except AppError as exc:
        st.error(str(exc))
        return
    if include_protein_imager:
        st.download_button(
            "Download selected model for Protein Imager (mmCIF)", data=model,
            file_name=f"{safe_file_stem(value=selected_hog)}__{accession}_alphafold.cif",
            mime="chemical/x-mmcif", key=f"{key_prefix}_protein_imager_download",
        )
        st.link_button("Open Protein Imager for the downloaded model", PROTEIN_IMAGER_URL)
        st.caption(
            "Load the downloaded mmCIF manually. These are current AlphaFold Database models; "
            "use the original pipeline-retained model when inspecting recorded pocket residue IDs. "
            "The bundle audit records the source URL and checksum."
        )
    render_whatres(
        models=(WhatResTarget(
            label=f"{accession} · AlphaFold Database", content=model, filename="alphafold.cif",
            from_alphafold_database=True,
        ),),
        key=f"{key_prefix}_prepared_hog_model",
    )


def _render_hog_model_bundle(
    *, selected_hog: str, members: pd.DataFrame, key_prefix: str = "within_hog",
    context_identity: str = "", include_protein_imager: bool = False,
) -> None:
    """Render the selected-member AlphaFold DB compatibility hand-off."""
    st.markdown("#### AlphaFold models for this HOG")
    st.info(
        "Choose the HOG members to include; all members with a canonical UniProt "
        "accession are selected by default. Preparing the ZIP contacts AlphaFold "
        "Database and can take several minutes for a large HOG. Keep this browser "
        "tab open while it runs. Missing models are skipped and reported rather "
        "than causing the whole export to fail."
    )
    try:
        candidates = hog_model_candidates(members=members)
    except AppError as exc:
        st.warning(str(exc))
        return
    if not candidates:
        st.warning(
            "No canonical UniProt accessions are available for AlphaFold Database "
            "lookup in the loaded member rows."
        )
        return

    labels = {candidate.accession: candidate.label for candidate in candidates}
    species = {
        candidate.accession: candidate.species for candidate in candidates
    }
    accessions = tuple(labels)
    selection_key = f"{key_prefix}_alphafold_members_{selected_hog}"
    selected_accessions = st.multiselect(
        "HOG members to include in the model ZIP",
        options=accessions,
        default=accessions,
        format_func=labels.__getitem__,
        key=selection_key,
        help=(
            "The selection lists canonical UniProt accessions from the currently "
            "loaded HOG. Model availability is checked only when the ZIP is prepared."
        ),
    )
    st.caption(
        "This is an exploratory compatibility bundle: the selected files are "
        "different AlphaFold Database HOG-member models, not alternative AlphaFold "
        "3 conformers or seeds of one protein. In the Inspector, use the 3D overlay, "
        "pLDDT and any available PAE panels. Do not interpret absent AF3-specific "
        "pTM, ipTM, ranking, contact or chain-pair values as zero."
    )

    bundle_state_key = f"{key_prefix}_alphafold_bundle"
    fingerprint = (context_identity, selected_hog, tuple(selected_accessions))
    stored = st.session_state.get(bundle_state_key)
    if isinstance(stored, dict) and stored.get("fingerprint") != fingerprint:
        st.session_state.pop(bundle_state_key, None)
    if len(selected_accessions) > MAX_BUNDLE_MODELS:
        st.warning(f"Select at most {MAX_BUNDLE_MODELS:,} models for one prepared ZIP.")
    if st.button(
        "Prepare models for external tools" if include_protein_imager else (
            "Prepare Inspector ZIP for selected members"
        ),
        type="primary",
        disabled=not selected_accessions or len(selected_accessions) > MAX_BUNDLE_MODELS,
        key=f"{key_prefix}_prepare_alphafold_{selected_hog}",
        help=(
            "Downloads available mmCIF models and PAE documents from AlphaFold "
            "Database, then creates one ZIP. You can download it or score the models below."
        ),
    ):
        try:
            with st.spinner(
                "Downloading available AlphaFold models and preparing the ZIP. "
                "This may take several minutes..."
            ):
                bundle = build_alphafold_hog_bundle(
                    hog_id=selected_hog,
                    accessions=selected_accessions,
                    species_by_accession=species,
                )
            st.session_state[bundle_state_key] = {
                "fingerprint": fingerprint,
                "bundle": bundle,
            }
        except AppError as exc:
            st.session_state.pop(bundle_state_key, None)
            st.error(str(exc))

    stored = st.session_state.get(bundle_state_key)
    bundle = None
    if (
        isinstance(stored, dict)
        and stored.get("fingerprint") == fingerprint
        and isinstance(stored.get("bundle"), AlphaFoldHogBundle)
    ):
        bundle = stored["bundle"]
    if bundle is None:
        render_whatres_bundle(bundle=None, hog_id=selected_hog, key=key_prefix)
        render_whatres(
            models=(), key=f"{key_prefix}_prepared_hog_model",
            prompt="Prepare the model ZIP above, then choose an individual model to score.",
        )
        st.caption(
            "After the ZIP is prepared, download it here, open the external "
            "Inspector and upload the ZIP using its file chooser. The E3 app does "
            "not send files to the external website automatically."
        )
        return

    if bundle.included_count:
        st.success(
            f"Prepared {bundle.included_count:,} of {bundle.requested_count:,} "
            f"requested models; PAE was included for {bundle.pae_count:,}."
        )
    else:
        st.warning(
            "AlphaFold Database returned no downloadable model for the selected "
            "members. The audit ZIP contains the manifest and explanation only."
        )
    if bundle.skipped_accessions:
        st.warning(
            "No model was added for: "
            + ", ".join(bundle.skipped_accessions)
            + ". See the manifest below for the exact status."
        )
    audit = pd.DataFrame(asdict(record) for record in bundle.records)
    _display_dataframe(frame=audit, height=260)
    action_columns = st.columns(2)
    with action_columns[0]:
        st.download_button(
            "Download ZIP for manual Inspector upload",
            data=bundle.payload,
            file_name=(
                f"e3_{selected_hog}_alphafold_models_for_af3_inspector.zip"
            ),
            mime="application/zip",
            key=f"{key_prefix}_alphafold_zip_{selected_hog}",
            disabled=bundle.included_count == 0,
        )
    with action_columns[1]:
        st.link_button(
            "Open AlphaFold 3 Multi-Model Inspector",
            AF3_INSPECTOR_URL,
            help="Open the external site, then choose the ZIP downloaded here.",
        )
    st.caption(
        "Manual hand-off: download the ZIP, open the Inspector, choose the ZIP, "
        "and use manifest.tsv to map its Model numbers back to accessions and species."
    )
    render_whatres_bundle(bundle=bundle, hog_id=selected_hog, key=key_prefix)
    if bundle.included_count:
        _render_prepared_hog_model(
            bundle=bundle, selected_hog=selected_hog, key_prefix=key_prefix,
            include_protein_imager=include_protein_imager,
        )


def _render_hog_model_comparison(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render a dedicated HOG-to-external-Inspector model hand-off."""
    st.subheader("HOG AlphaFold model comparison")
    st.write(
        "Choose one root HOG and prepare its AlphaFold Database models. Download "
        "the ZIP, calculate WhatRes scores, or open the models in the external Inspector."
    )
    capability = enriched_hog_capability(connection=connection)
    if not capability["membership_available"]:
        st.warning(
            "HOG model comparison requires root-level hierarchical membership. "
            "The loaded source does not publish that relation."
        )
        return
    overview_columns = (
        "hog_id",
        "hog_prestructure_rank",
        "hog_poststructure_rank",
        "hog_member_count",
    )
    try:
        hogs = collect_enriched_hog_results(
            connection=connection,
            result=ENRICHED_HOG_OVERVIEW,
            selected_columns=overview_columns,
            maximum_rows=100_000,
        )
        hogs = hogs.loc[
            pd.to_numeric(hogs["hog_member_count"], errors="coerce") > 0
        ].reset_index(drop=True)
        choices = within_hog_choice_labels(hogs=hogs)
    except AppError as exc:
        st.warning(str(exc))
        return
    if not choices:
        st.info("No root HOG with member records is available in this resource.")
        return

    selected_hog = st.selectbox(
        "HOG to compare with AlphaFold models",
        options=list(choices),
        format_func=choices.__getitem__,
        key="hog_model_comparison_selected_hog",
        help=(
            "Search by HOG identifier or either recorded HOG-level rank. Member "
            "models are kept in the existing within-HOG review order."
        ),
    )
    available_columns = enriched_hog_columns(
        connection=connection,
        result=ENRICHED_HOG_MEMBERS,
    )
    requested_columns = (
        "hog_id",
        "member_parsed_accession",
        "member_structural_accession",
        "member_species",
        "member_raw_identifier",
        "member_structural_readiness_rank",
        "member_structural_readiness_status",
    )
    selected_columns = tuple(
        column for column in requested_columns if column in available_columns
    )
    if not {
        "member_parsed_accession",
        "member_structural_accession",
        "member_raw_identifier",
    }.intersection(selected_columns):
        st.warning(
            "The loaded HOG membership does not contain a usable accession source."
        )
        return
    try:
        members = collect_enriched_hog_results(
            connection=connection,
            result=ENRICHED_HOG_MEMBERS,
            selected_columns=selected_columns,
            maximum_rows=MAX_BUNDLE_MODELS,
            hog_ids=(str(selected_hog),),
        )
    except AppError as exc:
        st.warning(str(exc))
        return
    total_members = int(
        hogs.loc[hogs["hog_id"].eq(selected_hog), "hog_member_count"].iloc[0]
    )
    if len(members) < total_members:
        st.warning(
            f"This HOG contains {total_members:,} member rows. This view loads "
            f"{len(members):,}. Use External links to choose batches from the full membership."
        )
    try:
        composition_members = collect_hog_membership(
            connection=connection, hog_id=str(selected_hog),
        )
    except AppError as exc:
        LOGGER.debug("HOG species composition unavailable for %s: %s", selected_hog, exc)
    else:
        render_species_counts(
            counts=member_species_counts(rows=composition_members, species_column="member_species"),
            key=f"model_comparison_{selected_hog}",
            description=f"All published members of {selected_hog}.",
        )
    _render_hog_model_bundle(
        selected_hog=str(selected_hog), members=members,
        context_identity=source_identity(config=config),
    )


def _render_within_hog_ranking(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render a focused structural-review ordering for members of one HOG."""
    st.subheader("Within-HOG member ranking")
    st.info(
        "Choose one root HOG to see which member should be reviewed first. "
        "This ordering is calculated independently inside that HOG and does not "
        "replace either authoritative HOG-level rank. It prioritises available "
        "selected-pocket structural evidence; it is not an E3-function score."
    )
    capability = enriched_hog_capability(connection=connection)
    if not capability["membership_available"]:
        st.warning(
            "Within-HOG ranking requires root-level hierarchical membership. "
            "The loaded source does not publish that relation."
        )
        return
    overview_columns = (
        "hog_id",
        "hog_prestructure_rank",
        "hog_poststructure_rank",
        "hog_member_count",
    )
    try:
        hogs = collect_enriched_hog_results(
            connection=connection,
            result=ENRICHED_HOG_OVERVIEW,
            selected_columns=overview_columns,
            maximum_rows=100_000,
        )
        hogs = hogs.loc[
            pd.to_numeric(hogs["hog_member_count"], errors="coerce") > 0
        ].reset_index(drop=True)
        choices = within_hog_choice_labels(hogs=hogs)
    except AppError as exc:
        st.warning(str(exc))
        return
    if not choices:
        st.info("No root HOG with member records is available in this resource.")
        return

    selected_hog = st.selectbox(
        "HOG to rank members within",
        options=list(choices),
        format_func=choices.__getitem__,
        key="within_hog_selected_hog",
        help=(
            "Search by HOG identifier or either HOG-level rank. The member ranks "
            "shown below restart at 1 for every HOG."
        ),
    )
    available_columns = enriched_hog_columns(
        connection=connection,
        result=ENRICHED_HOG_MEMBERS,
    )
    selector_key = "within_hog_selected_columns"
    if selector_key not in st.session_state:
        st.session_state[selector_key] = [
            column
            for column in WITHIN_HOG_DEFAULT_COLUMNS
            if column in available_columns
        ]
    else:
        st.session_state[selector_key] = [
            column
            for column in st.session_state[selector_key]
            if column in available_columns
        ]
    selected_columns = st.multiselect(
        "Member evidence columns",
        options=available_columns,
        key=selector_key,
        help=(
            "The default fields expose every value used in the review order. "
            "Additional HOG and source-ranking fields remain available for audit."
        ),
    )
    control_one, control_two = st.columns(2)
    with control_one:
        include_unassessed = st.checkbox(
            "Include members without joined structural evidence",
            value=True,
            key="within_hog_include_unassessed",
            help=(
                "Keep this selected to see the complete HOG. Unassessed means no "
                "joined selected-pocket row; it does not mean poor structure."
            ),
        )
    with control_two:
        maximum_rows = int(
            st.number_input(
                "Maximum member rows",
                min_value=1,
                max_value=max(1, config.max_rows),
                value=min(1000, max(1, config.max_rows)),
                key="within_hog_maximum_rows",
                help="Limit the displayed proteins within the selected HOG.",
            )
        )
    if not selected_columns:
        st.warning("Select at least one member evidence column.")
        return
    summary_columns = (
        "hog_id",
        "member_raw_identifier",
        "member_parsed_accession",
        "member_parsed_entry",
        "member_species",
        "member_structural_readiness_rank",
        "member_structural_readiness_status",
        "member_structure_assessed",
    )
    query_columns = list(
        dict.fromkeys(
            [
                *selected_columns,
                *(column for column in summary_columns if column in available_columns),
            ]
        )
    )
    try:
        members = collect_enriched_hog_results(
            connection=connection,
            result=ENRICHED_HOG_MEMBERS,
            selected_columns=query_columns,
            maximum_rows=maximum_rows,
            hog_ids=(str(selected_hog),),
        )
        summary = summarise_within_hog_members(members=members)
    except AppError as exc:
        st.warning(str(exc))
        return
    displayed = members
    if not include_unassessed:
        displayed = members.loc[
            members["member_structure_assessed"].fillna(False).astype(bool)
        ].copy()
    metrics = st.columns(4)
    metrics[0].metric("Member rows returned", f"{summary.member_count:,}")
    metrics[1].metric(
        "With joined pocket evidence",
        f"{summary.structurally_assessed_count:,}",
    )
    metrics[2].metric(
        "Without joined pocket evidence",
        f"{summary.unassessed_count:,}",
    )
    metrics[3].metric(
        "First member in review order",
        summary.first_member,
        help=summary.first_member_status,
    )
    show_roles(
        connection=connection, hog=str(selected_hog), identity=source_identity(config=config),
        first=summary.first_member if summary.structurally_assessed_count else "None assessed",
    )
    selected_overview = hogs.loc[hogs["hog_id"].eq(selected_hog)].iloc[0]
    total_members = int(selected_overview["hog_member_count"])
    try:
        composition_members = collect_hog_membership(
            connection=connection, hog_id=str(selected_hog),
        )
    except AppError as exc:
        LOGGER.debug("HOG species composition unavailable for %s: %s", selected_hog, exc)
    else:
        render_species_counts(
            counts=member_species_counts(rows=composition_members, species_column="member_species"),
            key=f"within_hog_{selected_hog}",
            description=f"All published members of {selected_hog}.",
        )
    if summary.member_count < total_members:
        st.warning(
            f"This HOG contains {total_members:,} members, but the current bounded "
            f"query returned {summary.member_count:,}. Increase E3_MAX_TABLE_ROWS or "
            "--max-rows before treating the displayed ordering as complete."
        )
    _display_dataframe(frame=displayed.loc[:, selected_columns], height=680)
    render_table_downloads(
        frame=displayed.loc[:, selected_columns],
        file_stem=f"within_hog_member_ranking_{selected_hog}",
        tsv_label="Download this within-HOG ranking as TSV",
        excel_label="Download this within-HOG ranking as Excel",
        key="within_hog_member_ranking_download",
    )
    with st.expander("How the within-HOG review order is calculated"):
        st.dataframe(
            pd.DataFrame(
                WITHIN_HOG_ORDERING,
                columns=("priority", "evidence", "ordering"),
            ),
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Missing structural values sort after available values and remain "
            "missing; they are never replaced by zero. Stable text fields break "
            "ties reproducibly."
        )


def _render_all_results(
    *, connection: object, config: AppConfig, relations: Sequence[str],
) -> None:
    """Render independently bounded previews and complete result downloads."""
    render_all_results(connection=connection, config=config)


def _candidate_expression_link_column(
    *,
    landscape_columns: Sequence[str],
    expression_columns: Sequence[str],
) -> str | None:
    """Choose an exact identifier shared by candidate and expression relations."""
    return next(
        (
            column
            for column in ("primary_group_id", "cluster_id")
            if column in landscape_columns and column in expression_columns
        ),
        None,
    )


def _linked_candidate_row(
    frame: pd.DataFrame,
    candidate_key: str | None,
) -> pd.Series:
    """Return the linked candidate row, falling back to the first ranked row."""
    if candidate_key:
        matches = frame[frame["_candidate_key"].eq(candidate_key)]
        if not matches.empty:
            return matches.iloc[0]
    return frame.iloc[0]


def _render_candidate_landscape(
    *,
    connection: object,
    frame: pd.DataFrame,
    relation: str,
    identifier_column: str,
    rank_column: str | None,
    metric_columns: Sequence[str],
    colour_columns: Sequence[str],
    config: AppConfig,
) -> str:
    """Render the selectable multi-axis candidate landscape and evidence table."""
    st.subheader("Interactive candidate landscape")
    st.caption(
        "Choose any two documented evidence scales. Point colour and size add two "
        "further dimensions; selecting a point links the evidence tables and "
        "expression views below."
    )
    control_one, control_two, control_three, control_four = st.columns(4)
    default_x = (
        "expression_species_fraction"
        if "expression_species_fraction" in metric_columns
        else metric_columns[0]
    )
    default_y = (
        "final_score"
        if "final_score" in metric_columns
        else metric_columns[min(1, len(metric_columns) - 1)]
    )
    with control_one:
        x_column = st.selectbox(
            "X-axis",
            metric_columns,
            index=list(metric_columns).index(default_x),
            format_func=lambda column: CANDIDATE_METRIC_LABELS[column],
            key="visual_landscape_x",
            help="Choose the recorded measure along the horizontal axis.",
        )
    with control_two:
        y_column = st.selectbox(
            "Y-axis",
            metric_columns,
            index=list(metric_columns).index(default_y),
            format_func=lambda column: CANDIDATE_METRIC_LABELS[column],
            key="visual_landscape_y",
            help="Choose the recorded measure along the vertical axis.",
        )
    with control_three:
        colour_options = [None, *colour_columns]
        colour_column = st.selectbox(
            "Point colour",
            colour_options,
            format_func=lambda column: (
                "Single colour"
                if column is None
                else CANDIDATE_METRIC_LABELS.get(
                    column, column.replace("_", " ").title()
                )
            ),
            key="visual_landscape_colour",
            help="Colour points by a recorded field to compare groups in the same plot.",
        )
    with control_four:
        size_options = [None, *metric_columns]
        size_column = st.selectbox(
            "Point size",
            size_options,
            format_func=lambda column: (
                "Fixed size" if column is None else CANDIDATE_METRIC_LABELS[column]
            ),
            key="visual_landscape_size",
            help="Vary marker size using another measure or leave the size constant.",
        )
    figure = build_candidate_landscape_figure(
        frame=frame,
        x_column=x_column,
        y_column=y_column,
        colour_column=colour_column,
        size_column=size_column,
    )
    selection = st.plotly_chart(
        figure,
        width="stretch",
        key="visual_candidate_landscape_plot",
        on_select="rerun",
        selection_mode="points",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem="candidate_landscape",
        label="Download candidate landscape as PDF",
        key="visual_candidate_landscape_pdf",
    )
    selected_from_plot = selected_candidate_from_event(
        event=selection,
        frame=frame,
    )
    options = frame["_candidate_key"].astype(str).tolist()
    labels = candidate_display_labels(frame=frame, rank_column=rank_column)
    if selected_from_plot in options:
        st.session_state["visual_selected_candidate"] = selected_from_plot
    current = st.session_state.get("visual_selected_candidate")
    if current not in options:
        st.session_state["visual_selected_candidate"] = options[0]
    selected_key = st.selectbox(
        "Selected candidate",
        options,
        format_func=lambda value: labels[value],
        key="visual_selected_candidate",
        help="Select a point above or type to search the ranked candidate list.",
    )
    row = _linked_candidate_row(frame, selected_key)
    display_columns = [
        column
        for column in (
            rank_column,
            identifier_column,
            "primary_group_id",
            "cluster_id",
            "candidate_accessions",
            "final_score",
            "prestructure_score",
            "target_species_fraction",
            "domain_species_fraction",
            "expression_species_fraction",
            "expression_evidence_coverage_fraction",
            "ligandability_score",
            "pocket_conservation_score",
            "structural_species_fraction",
            "recommendation_status",
            "grant_aligned_prediction_status",
            "inclusion_reasons",
            "exclusion_reasons",
            "missing_evidence",
        )
        if column is not None and column in frame.columns
    ]
    st.markdown("#### Selected candidate summary")
    _display_dataframe(
        frame=pd.DataFrame([row[display_columns].to_dict()]),
    )
    identifiers = candidate_identifiers_from_row(row=row)
    group_id = identifiers.get("primary_group_id")
    if group_id and str(group_id).strip().casefold() not in {"none", "none:none"}:
        from e3app.research.expansion_ui import open_e3_viewer

        st.button(
            label=f"Open protein features for {group_id}",
            key="visual_candidate_protein_features",
            on_click=open_e3_viewer,
            kwargs={"page": "Protein feature browser", "group_id": str(group_id)},
        )
    evidence_relations = candidate_evidence_relations(
        connection=connection,
        identifiers=identifiers,
    )
    st.markdown("#### Evidence rows behind the selected candidate")
    if not evidence_relations:
        st.info("No loaded relation contains a compatible exact candidate identifier.")
        return selected_key
    evidence_relation = st.selectbox(
        "Supporting evidence table",
        evidence_relations,
        index=(
            evidence_relations.index(relation)
            if relation in evidence_relations
            else 0
        ),
        key="visual_evidence_relation",
        help="Choose the underlying table to inspect for the selected candidate.",
    )
    evidence_limit = st.number_input(
        "Maximum supporting rows",
        min_value=1,
        max_value=min(config.max_rows, 10_000),
        value=min(config.max_rows, 1000),
        key="visual_evidence_rows",
        help="Limit the number of evidence records shown for the selected candidate.",
    )
    evidence = collect_candidate_evidence(
        connection=connection,
        relation=evidence_relation,
        identifiers=identifiers,
        maximum_rows=int(evidence_limit),
    )
    _display_dataframe(frame=evidence, height=520)
    render_table_downloads(
        frame=evidence,
        file_stem=f"{selected_key}_{evidence_relation}",
        tsv_label="Download selected candidate evidence as TSV",
        excel_label="Download selected candidate evidence as Excel",
        key="visual_evidence_download",
    )
    return selected_key


def _expression_candidate_options(
    *,
    frame: pd.DataFrame,
    link_column: str,
    rank_column: str | None,
) -> tuple[list[str], dict[str, str]]:
    """Build de-duplicated expression-link choices from ranked candidates."""
    options = []
    labels = {}
    for _, row in frame.iterrows():
        value = row.get(link_column)
        if value is None or pd.isna(value) or not str(value).strip():
            continue
        key = str(value).strip()
        if key in labels:
            continue
        rank = row.get(rank_column) if rank_column is not None else None
        options.append(key)
        labels[key] = (
            key if rank is None or pd.isna(rank) else f"Rank {int(rank):,} — {key}"
        )
    return options, labels


def _render_expression_heatmap(
    *,
    connection: object,
    frame: pd.DataFrame,
    selected_key: str | None,
    rank_column: str | None,
    expression_relation: str,
    key_prefix: str = "visual",
) -> None:
    """Render a linked cross-species candidate expression heatmap."""
    st.subheader("Cross-species expression heatmap")
    st.caption(
        "Each cell is the median for one candidate, species and biological "
        "context. Blank cells are unavailable mapped contexts, not measured zero."
    )
    expression_columns = relation_columns(connection, expression_relation)
    link_column = _candidate_expression_link_column(
        landscape_columns=frame.columns,
        expression_columns=expression_columns,
    )
    if link_column is None:
        st.info("Candidate and expression relations have no shared exact group identifier.")
        return
    options, labels = _expression_candidate_options(
        frame=frame,
        link_column=link_column,
        rank_column=rank_column,
    )
    selected_row = _linked_candidate_row(frame, selected_key)
    linked_value = str(selected_row.get(link_column, "")).strip() if selected_key else ""
    focus = st.session_state.get(FOCUS) if link_column == "primary_group_id" else None
    if focus and focus not in options:
        options.append(focus)
        labels[focus] = focus
    candidate_key = f"{key_prefix}_heatmap_candidates"
    current = list(st.session_state.get(candidate_key, [focus] if focus else []))
    if linked_value and linked_value not in current and not focus:
        current = [linked_value, *current]
    if not current:
        current = options[: min(10, len(options))]
    st.session_state[candidate_key] = [
        value for value in current if value in options
    ][:25]
    selected_candidates = st.multiselect(
        "Candidate groups (maximum 25)",
        options,
        format_func=lambda value: labels[value],
        key=candidate_key,
        help=(
            "Choose up to 25 groups to compare in the heatmap. Missing measurements remain "
            "distinct."
        ),
    )
    if not selected_candidates:
        st.info("Select at least one candidate group.")
        return
    if len(selected_candidates) > 25:
        st.warning("Only the first 25 selected candidate groups are plotted.")
        selected_candidates = selected_candidates[:25]
    contexts = [
        column for column in EXPRESSION_CONTEXT_LABELS if column in expression_columns
    ]
    units = distinct_text_values(
        connection=connection,
        relation=expression_relation,
        column="expression_unit",
    )
    species_values = distinct_text_values(
        connection=connection,
        relation=expression_relation,
        column="species_column",
    )
    if not contexts or not units:
        st.info("This expression relation lacks context labels or expression units.")
        return
    per_member = False
    if focus:
        st.caption(
            "Recovered TPM is included. The group median counts each gene once per study "
            "and assay group. Hover over a cell for its source. Choose one HOG to see "
            "accession rows. A shared gene can supply the same TPM to several proteins."
        )
        if len(selected_candidates) == 1:
            per_member = st.radio(
                "Heatmap rows",
                ["Candidate group", "Protein accession"],
                horizontal=True, key=f"{key_prefix}_heatmap_rows",
                help="Compare the median across genes or show one row per protein accession.",
            ) == "Protein accession"
        if "TPM" in units:
            units = ["TPM", *(u for u in units if u != "TPM")]
        if "expression_context" in contexts:
            contexts.remove("expression_context")
            contexts.insert(0, "expression_context")
    control_one, control_two, control_three, control_four = st.columns(4)
    with control_one:
        context_column = st.selectbox(
            "Heatmap context",
            contexts,
            format_func=lambda column: EXPRESSION_CONTEXT_LABELS[column],
            key=f"{key_prefix}_heatmap_context",
            help="Choose which recorded tissue or condition field defines the heatmap columns.",
        )
    with control_two:
        expression_unit = st.selectbox(
            "Expression unit",
            units,
            key=f"{key_prefix}_heatmap_unit",
            help="Compare one unit at a time. TPM and FPKM use different normalisation methods.",
        )
    with control_three:
        species = st.selectbox(
            "Species",
            ["All", *species_values],
            key=f"{key_prefix}_heatmap_species",
            help=(
                "Restrict the heatmap to contexts from one species or include all available "
                "species."
            ),
        )
    with control_four:
        log_transform = st.checkbox(
            "Use log2(1 + expression)",
            value=True,
            key=f"{key_prefix}_heatmap_log",
            help="Compress large differences for display. A measured zero remains zero.",
        )
    cells = collect_expression_heatmap(
        connection=connection,
        relation=expression_relation,
        candidate_column=link_column,
        candidate_ids=selected_candidates,
        per_member=per_member,
        context_column=context_column,
        expression_unit=expression_unit,
        species=species,
    )
    if cells.empty:
        st.info("No mapped expression rows match the selected candidates and filters.")
        return
    figure = build_expression_heatmap_figure(
        cells=cells,
        log_transform=log_transform,
    )
    if per_member:
        figure.update_yaxes(title="Protein accession")
        figure.update_layout(height=min(2000, 240 + 21 * cells["candidate_id"].nunique()))
    st.plotly_chart(
        figure,
        width="stretch",
        key=f"{key_prefix}_expression_heatmap_plot",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem=f"{key_prefix}_candidate_expression_heatmap",
        label="Download expression heatmap as PDF",
        key=f"{key_prefix}_expression_heatmap_pdf",
    )
    st.markdown("#### Aggregated heatmap cells")
    _display_dataframe(frame=cells, height=460)
    render_table_downloads(
        frame=cells,
        file_stem=f"{key_prefix}_candidate_expression_heatmap_cells",
        tsv_label="Download expression heatmap cells as TSV",
        excel_label="Download expression heatmap cells as Excel",
        key=f"{key_prefix}_heatmap_download",
    )


def _render_expression_section_visualisations(
    *,
    connection: object,
    expression_relation: str,
) -> None:
    """Place the heatmap and volcano views beside expression evidence tables."""
    st.markdown("### Expression visualisations")
    st.caption(
        "Select groups below to compare their expression in a heatmap. Volcano plots "
        "require a differential-expression table with fold changes and significance values."
    )
    visual_tabs = st.tabs(("Expression heatmap", "Volcano eligibility"))
    with visual_tabs[0]:
        expression_columns = relation_columns(connection, expression_relation)
        link_column = next(
            (
                column
                for column in ("primary_group_id", "cluster_id")
                if column in expression_columns
            ),
            None,
        )
        if link_column is None:
            st.info(
                "The expression relation has no stable candidate-group identifier "
                "for a heatmap."
            )
        else:
            identifiers = distinct_text_values(
                connection=connection,
                relation=expression_relation,
                column=link_column,
            )
            if not identifiers:
                st.info("No mapped candidate groups are available for a heatmap.")
            else:
                frame = pd.DataFrame(
                    {
                        link_column: identifiers,
                        "_candidate_key": identifiers,
                    }
                )
                _render_expression_heatmap(
                    connection=connection,
                    frame=frame,
                    selected_key=None,
                    rank_column=None,
                    expression_relation=expression_relation,
                    key_prefix="expression_section",
                )
    with visual_tabs[1]:
        _render_volcano_view(
            connection=connection,
            key_prefix="expression_section",
        )


def _render_species_tissue_profiles(
    *,
    connection: object,
    frame: pd.DataFrame,
    selected_key: str,
    rank_column: str | None,
    expression_relation: str,
) -> None:
    """Render every mapped tissue profile for a linked candidate by species."""
    st.subheader("Linked species and tissue expression profiles")
    st.caption(
        "Select a candidate once and inspect all available tissue-annotated Atlas "
        "contexts separately for each species. The plot aggregates every matching "
        "context before applying its output bound, so the source-row display limit "
        "cannot truncate a tissue profile. Error bars span the observed range."
    )
    expression_columns = relation_columns(connection, expression_relation)
    link_column = _candidate_expression_link_column(
        landscape_columns=frame.columns,
        expression_columns=expression_columns,
    )
    if link_column is None:
        st.info("Candidate and expression relations have no shared exact group identifier.")
        return
    options, labels = _expression_candidate_options(
        frame=frame,
        link_column=link_column,
        rank_column=rank_column,
    )
    selected_row = _linked_candidate_row(frame, selected_key)
    linked_value = str(selected_row.get(link_column, "")).strip()
    if linked_value in options:
        st.session_state["visual_profile_candidate"] = linked_value
    current = st.session_state.get("visual_profile_candidate")
    if current not in options:
        st.session_state["visual_profile_candidate"] = options[0]
    candidate_id = st.selectbox(
        "Candidate group",
        options,
        format_func=lambda value: labels[value],
        key="visual_profile_candidate",
        help="Choose the group whose member expression profiles you want to inspect.",
    )
    units = distinct_text_values(
        connection=connection,
        relation=expression_relation,
        column="expression_unit",
    )
    species_values = distinct_text_values(
        connection=connection,
        relation=expression_relation,
        column="species_column",
    )
    if not units:
        st.info("The candidate expression relation has no explicit expression unit.")
        return
    control_one, control_two, control_three, control_four = st.columns(4)
    with control_one:
        expression_unit = st.selectbox(
            "Expression unit",
            units,
            key="visual_profile_unit",
            help=(
                "Compare like units within the selected group. TPM and FPKM are distinct "
                "measures."
            ),
        )
    with control_two:
        species = st.selectbox(
            "Species filter",
            ["All", *species_values],
            key="visual_profile_species",
            help="Restrict the profile to measurements from a selected species.",
        )
    with control_three:
        log_transform = st.checkbox(
            "Use log2(1 + expression)",
            value=True,
            key="visual_profile_log",
            help="Compress the expression scale for display while preserving measured zeros.",
        )
    with control_four:
        maximum_rows = st.number_input(
            "Maximum exact source rows",
            min_value=100,
            max_value=50_000,
            value=10_000,
            step=100,
            key="visual_profile_rows",
            help="Set the maximum number of underlying observations to inspect.",
        )
    summary = collect_expression_tissue_summary(
        connection=connection,
        relation=expression_relation,
        candidate_column=link_column,
        candidate_id=candidate_id,
        expression_unit=expression_unit,
        species=species,
    )
    if summary.empty:
        st.info("No mapped expression rows match the selected candidate and filters.")
        return
    rows = collect_expression_profile_rows(
        connection=connection,
        relation=expression_relation,
        candidate_column=link_column,
        candidate_id=candidate_id,
        expression_unit=expression_unit,
        species=species,
        maximum_rows=int(maximum_rows),
    )
    profile = prepare_species_tissue_summary(
        summary=summary,
        log_transform=log_transform,
    )
    figure = build_species_tissue_profile_figure(
        profile=profile,
        expression_unit=expression_unit,
        log_transform=log_transform,
    )
    st.plotly_chart(
        figure,
        width="stretch",
        key="visual_species_tissue_profile_plot",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem=f"{candidate_id}_species_tissue_profile",
        label="Download species/tissue graph as PDF",
        key="visual_species_tissue_profile_pdf",
    )
    evidence_state_columns = [
        column
        for column in (
            "expression_supported_species",
            "expression_assessed_negative_species",
            "expression_unavailable_species",
            "lead_expression_supported_species",
            "lead_expression_assessed_negative_species",
            "lead_expression_unavailable_species",
            "expression_species_fraction",
            "expression_evidence_coverage_fraction",
        )
        if column in selected_row.index
    ]
    if evidence_state_columns:
        st.markdown("#### Group-level expression evidence states")
        _display_dataframe(
            frame=pd.DataFrame(
                [selected_row[evidence_state_columns].to_dict()]
            ),
        )
    st.markdown("#### Aggregated species/tissue profile")
    _display_dataframe(frame=profile)
    st.markdown("#### Exact Expression Atlas rows behind the profile")
    if len(rows) >= int(maximum_rows):
        st.info(
            "The exact-row table reached its selected display/download limit. "
            "The plotted species/tissue summary is still complete because it was "
            "aggregated before that limit."
        )
    _display_dataframe(frame=rows, height=620)
    render_table_downloads(
        frame=rows,
        file_stem=f"{candidate_id}_species_tissue_expression",
        tsv_label="Download exact species/tissue expression rows as TSV",
        excel_label="Download exact species/tissue expression rows as Excel",
        key="visual_profile_download",
    )


def _render_volcano_view(
    *,
    connection: object,
    key_prefix: str = "visual",
) -> None:
    """Render a volcano plot only when a real differential relation exists."""
    st.subheader("Differential-expression volcano plot")
    capabilities = differential_expression_relations(connection=connection)
    if not capabilities:
        st.info(
            "This release contains absolute Expression Atlas context summaries, "
            "not candidate-level differential tests with both log2 fold changes "
            "and P/FDR/Q values. A volcano plot would therefore be statistically "
            "invalid and is not fabricated. This tab activates automatically if a "
            "future release includes those fields."
        )
        return
    labels = {
        capability["relation"]: (
            f"{capability['relation']} — {capability['effect_column']} versus "
            f"{capability['significance_column']}"
        )
        for capability in capabilities
    }
    relation = st.selectbox(
        "Differential-expression relation",
        list(labels),
        format_func=lambda value: labels[value],
        key=f"{key_prefix}_volcano_relation",
        help=(
            "Choose a table of statistical contrasts. Baseline abundances alone cannot form a "
            "volcano plot."
        ),
    )
    capability = next(
        item for item in capabilities if item["relation"] == relation
    )
    threshold_one, threshold_two = st.columns(2)
    with threshold_one:
        effect_threshold = st.number_input(
            "Absolute log2 fold-change threshold",
            min_value=0.0,
            max_value=20.0,
            value=1.0,
            step=0.1,
            key=f"{key_prefix}_volcano_effect",
            help=(
                "Highlight changes of this magnitude in either direction. One corresponds to a "
                "twofold change."
            ),
        )
    with threshold_two:
        significance_threshold = st.number_input(
            "Significance threshold",
            min_value=0.000001,
            max_value=1.0,
            value=0.05,
            format="%.6f",
            key=f"{key_prefix}_volcano_significance",
            help=(
                "Set the significance cut-off for the probability field identified in this "
                "comparison."
            ),
        )
    rows = collect_differential_expression(
        connection=connection,
        capability=capability,
    )
    figure = build_volcano_figure(
        rows=rows,
        effect_threshold=float(effect_threshold),
        significance_threshold=float(significance_threshold),
        significance_label=capability["significance_column"],
    )
    st.plotly_chart(
        figure,
        width="stretch",
        key=f"{key_prefix}_volcano_plot",
    )
    render_plotly_pdf_download(
        figure=figure,
        file_stem=f"{relation}_volcano_plot",
        label="Download volcano graph as PDF",
        key=f"{key_prefix}_volcano_pdf",
    )
    _display_dataframe(frame=rows, height=520)
    render_table_downloads(
        frame=rows,
        file_stem=f"{relation}_volcano_rows",
        tsv_label="Download plotted differential-expression rows as TSV",
        excel_label="Download plotted differential-expression rows as Excel",
        key=f"{key_prefix}_volcano_download",
    )


def _render_visual_explorer(
    *,
    connection: object,
    config: AppConfig,
) -> None:
    """Render linked candidate, heatmap, species/tissue and volcano views."""
    relation = select_candidate_landscape_relation(connection=connection)
    if relation is None:
        st.info("No recognised candidate-level relation is available for visualisation.")
        return
    available = relation_columns(connection, relation)
    selected_columns = candidate_landscape_columns(available=available)
    identifier_column = candidate_identifier_column(available=available)
    if identifier_column is None:
        st.info("The candidate relation has no stable identifier.")
        return
    metric_columns = candidate_metric_columns(available=available)
    colour_columns = candidate_colour_columns(available=available)
    rank_column = candidate_rank_column(available=available)
    raw_frame = collect_candidate_landscape(
        connection=connection,
        relation=relation,
        selected_columns=selected_columns,
        maximum_rows=5000,
    )
    frame = prepare_candidate_landscape(
        frame=raw_frame,
        identifier_column=identifier_column,
        metric_columns=metric_columns,
    )
    st.caption(
        f"Authoritative visualisation relation: `{relation}`; "
        f"{len(frame):,} distinct candidate groups loaded."
    )
    visual_tabs = st.tabs(
        [
            "Candidate landscape",
            "Expression heatmap",
            "Species & tissue expression",
            "Volcano eligibility",
        ]
    )
    with visual_tabs[0]:
        selected_key = _render_candidate_landscape(
            connection=connection,
            frame=frame,
            relation=relation,
            identifier_column=identifier_column,
            rank_column=rank_column,
            metric_columns=metric_columns,
            colour_columns=colour_columns,
            config=config,
        )
    expression_relation = "candidate_expression_context_summary"
    if expression_relation not in list_relations(connection):
        with visual_tabs[1]:
            st.info("This release has no candidate-by-context expression relation.")
        with visual_tabs[2]:
            st.info("This release has no candidate-by-context expression relation.")
    else:
        with visual_tabs[1]:
            _render_expression_heatmap(
                connection=connection,
                frame=frame,
                selected_key=selected_key,
                rank_column=rank_column,
                expression_relation=expression_relation,
            )
        with visual_tabs[2]:
            _render_species_tissue_profiles(
                connection=connection,
                frame=frame,
                selected_key=selected_key,
                rank_column=rank_column,
                expression_relation=expression_relation,
            )
    with visual_tabs[3]:
        _render_volcano_view(connection=connection)


def render_app() -> None:
    """Render the complete point-and-click ARIA E3 resource explorer."""
    st.set_page_config(page_title="ARIA Plant E3 Resource", layout="wide")
    st.markdown(_WRAPPED_TAB_CSS, unsafe_allow_html=True)
    with st.container(key="e3_header"):
        title, finder = st.columns([3, 2], vertical_alignment="center")
        title.title("ARIA plant E3 discovery and ligandability resource")
        with finder:
            render_finder()
    try:
        config = config_from_environment()
        validate_config(config)
    except AppError as exc:
        st.error(str(exc))
        st.stop()
        return
    pocket_review_dir = discover_pocket_review_dir(config)
    human_plant_review_dir = config.human_plant_review_dir
    LOGGER.info(
        "Opening E3 app source_mode=%s source=%s pocket_review=%s "
        "human_plant_review=%s taxonomy_map=%s",
        config.source_mode,
        config.source_path,
        pocket_review_dir,
        human_plant_review_dir,
        config.taxonomy_map,
    )

    st.session_state.setdefault("e3_navigation_stage", navigation_stage_labels()[1])
    with st.sidebar.container(key="e3_sections"):
        selected_stage_label = st.radio(
            "Analysis section",
            options=navigation_stage_labels(),
            key="e3_navigation_stage",
            help=(
                "Choose an area here, then pick a page above the results. "
                "Information → Overview returns to the starting shortcuts. "
                "Only the page you open loads its analysis."
            ),
        )
    st.sidebar.divider()
    st.sidebar.header("Data release")
    st.sidebar.caption(f"E3 Python app v{__version__}")
    st.sidebar.caption(f"{config.source_path.name} · {config.source_mode}")
    if pocket_review_dir is not None:
        st.sidebar.success("Plant pocket review configured")
    else:
        st.sidebar.warning("Portable pocket review is not configured.")
    if human_plant_review_dir is not None:
        st.sidebar.success("Human + plant review configured")
    else:
        st.sidebar.caption("Human + plant structural extension is not configured.")
    st.sidebar.caption(f"Maximum screen-preview rows: {config.max_rows:,}")
    if config.taxonomy_map:
        st.sidebar.success("Custom taxonomy mapping configured")
    else:
        st.sidebar.caption("Taxonomy: packaged 13-species E3 snapshot")
    with st.sidebar.expander(label="Data source paths"):
        for label, path in (
            ("Primary resource", config.source_path),
            ("Raw Expression Atlas", config.expression_duckdb),
            ("Plant pocket review", pocket_review_dir),
            ("Human + plant pocket review", human_plant_review_dir),
            ("Custom taxonomy mapping", config.taxonomy_map),
        ):
            if path is not None:
                st.caption(label)
                st.code(str(path), language=None, wrap_lines=True)
    st.sidebar.info(
        "Missing annotation or expression resources are shown as unavailable "
        "evidence, never silently converted into a biological negative."
    )

    try:
        with open_resource(config) as connection:
            relations = list_relations(connection)
            validate_navigation()
            from e3app.research.ui import render_research_workbench

            page_renderers = {
                "DeepClust results & FASTA": lambda: render_research_workbench(
                    connection=connection, initial_section="Discover", dedicated=True,
                    external_search=True, title="DeepClust results & FASTA",
                ),
                "DeepClust workbench": lambda: render_research_workbench(
                    connection=connection, initial_section="Discover", external_search=True,
                    title="DeepClust workbench", app_config=config,
                ),
                "JBrowse MSA": lambda: render_research_workbench(
                    connection=connection, initial_section="Alignments and trees",
                    title="JBrowse MSA",
                    dedicated=True, app_config=config,
                ),
                "ESMFold & models": lambda: render_research_workbench(
                    connection=connection, initial_section="Models", title="ESMFold & models",
                    dedicated=True,
                ),
                "Protein feature browser": lambda: render_research_workbench(
                    connection=connection, initial_section="Protein features",
                    title="Protein feature browser", dedicated=True, app_config=config,
                ),
                "Protein research workbench": lambda: render_research_workbench(
                    connection=connection, initial_section="Discover", external_search=True,
                    app_config=config,
                ),
                "Overview": lambda: _render_overview(
                    connection=connection,
                    config=config,
                ),
                "Workflow schematic": _render_workflow_schematic,
                "External links": lambda: _render_external_links(
                    connection=connection, config=config,
                ),
                "Glossary": lambda: _render_glossary(connection=connection),
                "Provenance and QC": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="provenance",
                ),
                "Computational recommendations": lambda: (
                    _render_computational_recommendations(
                        connection=connection,
                        config=config,
                    )
                ),
                "Independent structural-review shortlist": lambda: (
                    _render_prestructure_ranked_hogs(
                        connection=connection,
                        config=config,
                    )
                ),
                "Within-HOG ranking": lambda: _render_within_hog_ranking(
                    connection=connection,
                    config=config,
                ),
                "All results": lambda: _render_all_results(
                    connection=connection,
                    config=config,
                    relations=relations,
                ),
                "Candidates": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="candidates",
                ),
                "E3 seed catalogue": lambda: _render_seed_catalogue(
                    connection=connection,
                    config=config,
                ),
                "Domains": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="domains",
                ),
                "Expression": lambda: _render_expression_section(
                    connection=connection,
                    config=config,
                ),
                "Threshold explorer": lambda: _render_threshold_explorer(
                    connection=connection,
                    config=config,
                ),
                "Visual explorer": lambda: _render_visual_explorer(
                    connection=connection,
                    config=config,
                ),
                "Orthology": lambda: _render_orthology_explorer(
                    connection=connection,
                    config=config,
                ),
                "C-terminal conservation": lambda: _render_terminal_conservation(
                    connection=connection,
                    config=config,
                ),
                "Human HOGs": lambda: _render_human_hog_explorer(
                    connection=connection,
                    config=config,
                    plant_required=False,
                ),
                "Plant & human HOGs": lambda: _render_human_hog_explorer(
                    connection=connection,
                    config=config,
                    plant_required=True,
                ),
                "Seed & HOG explorer": lambda: _render_seed_group_explorer(
                    connection=connection,
                    config=config,
                ),
                "Ligandability": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="ligandability",
                ),
                "Pocket conservation": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="pocket_conservation",
                ),
                "3D structures & pockets": lambda: _render_pocket_review(
                    bundle=prepare_pocket_review(config),
                    focus="structure", connection=connection,
                ),
                "Pocket-aligned sequences": lambda: _render_pocket_review(
                    bundle=prepare_pocket_review(config),
                    focus="alignment", connection=connection,
                ),
                "3D alignment": lambda: _render_structural_alignment_section(
                    connection=connection,
                    config=config,
                    bundle=prepare_pocket_review(config),
                ),
                "Human & plant 3D alignment": lambda: (
                    _render_human_plant_structural_review(
                        bundle=prepare_human_plant_review(config), connection=connection,
                    )
                ),
                "HOG model comparison": lambda: _render_hog_model_comparison(
                    connection=connection,
                    config=config,
                ),
                "Computational chemistry": lambda: _render_section(
                    connection=connection,
                    config=config,
                    section="computational_chemistry",
                ),
                "Protein & HOG search": lambda: _render_search(
                    connection=connection,
                    config=config,
                ),
            }
            selected_stage = navigation_stage(label=selected_stage_label)
            with st.container(key="e3_pages"):
                selected_page_title = st.radio(
                    "Page",
                    options=tuple(page.title for page in selected_stage.pages),
                    horizontal=True,
                    key=f"e3_navigation_page_{selected_stage_label}",
                    help=selected_stage.description,
                )
            selected_page = navigation_page(
                stage=selected_stage,
                title=selected_page_title,
            )
            LOGGER.info(
                "Rendering selected application stage=%s page=%s",
                selected_stage.label,
                selected_page.title,
            )
            with st.container(key="e3_page_help"):
                st.caption(f"**{selected_stage.label}  /  {selected_page.title}**"
                           f"  ·  {TASKS[selected_page.title]}")
                if selected_page.method_annotation:
                    guide, methods = st.columns(2)
                    with guide:
                        _render_tab_help(tab_name=selected_page.title)
                    with methods:
                        _render_method_annotation(tab_name=selected_page.title)
                else:
                    _render_tab_help(tab_name=selected_page.title)
            if selected_page.title in {"Expression", "Visual explorer"}:
                show_session(connection=connection, config=config)
            page_renderers[selected_page.title]()
    except AppError as exc:
        LOGGER.exception("The E3 application could not render")
        st.error(str(exc))
        st.stop()


if __name__ == "__main__":
    render_app()
