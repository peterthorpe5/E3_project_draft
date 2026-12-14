"""Task-based shortcuts for the existing, lazy Streamlit page registry."""

from __future__ import annotations

import logging

import streamlit as st

from e3app.errors import AppError
from e3app.navigation import NAVIGATION_STAGES, navigation_page_titles

LOGGER = logging.getLogger(__name__)

# Keep stable page titles as the only routing keys, including for shared pages.
TASKS = {
    "Protein & HOG search": "Find an accession or gene and explain a group rank",
    "All results": "Filter tables and export complete results to Excel or TSV",
    "Overview": "Start here and check the loaded release",
    "Workflow schematic": "Trace the steps from input to recommendation",
    "Glossary": "Look up definitions, scores and abbreviations",
    "Provenance and QC": "Check data sources and quality control",
    "External links": "Open databases or prepare AlphaFold models for download",
    "Computational recommendations": "See ranked groups and why they passed or failed",
    "Independent structural-review shortlist": "Review structural candidates independently",
    "Within-HOG ranking": "Compare the proteins in one group",
    "Candidates": "Browse discovery evidence and scores",
    "E3 seed catalogue": "Find the proteins used to start discovery",
    "Domains": "Check InterPro and Pfam evidence",
    "Protein feature browser": "Explore domains, pockets, pLDDT and WhatRes geometry",
    "JBrowse MSA": "Align a HOG with MAFFT or view a multiple sequence alignment",
    "ESMFold & models": "Predict a structure or check a PDB with WhatRes",
    "Expression": "Explore RNA-seq by gene, protein, HOG, tissue or species",
    "Threshold explorer": "Test alternative cut-offs without changing saved ranks",
    "Visual explorer": "Plot candidates, expression heatmaps and volcano plots",
    "Orthology": "Inspect OrthoFinder group membership",
    "C-terminal conservation": "Compare sequence ends across species",
    "Protein research workbench": "Prepare sequence analyses and inspect jobs",
    "Human HOGs": "Find groups with human members",
    "Plant & human HOGs": "Compare plant and human membership",
    "Seed & HOG explorer": "Trace E3 seeds to their evolutionary groups",
    "DeepClust results & FASTA": "Export query sequences or import clustering results",
    "DeepClust workbench": "Analyse selected clusters and sequences",
    "Ligandability": "Inspect predicted binding sites and pocket scores",
    "Pocket conservation": "Compare pocket evidence across members",
    "3D structures & pockets": "View plant models, trim termini and inspect pLDDT",
    "Pocket-aligned sequences": "Map pocket residues onto a sequence alignment",
    "3D alignment": "Superpose plant structures and inspect matching residues",
    "Human & plant 3D alignment": "Compare plant models with human structures",
    "HOG model comparison": "Download group models and compare WhatRes scores",
    "Computational chemistry": "Review recorded chemistry results and outputs",
}

SHORTCUTS = (
    ("Find a protein or HOG", "Protein & HOG search", "search"),
    ("Explain the rankings", "Computational recommendations", "leaderboard"),
    ("Explore RNA-seq", "Expression", "bar_chart"),
    ("Inspect protein features", "Protein feature browser", "view_timeline"),
    ("Compare sequences", "JBrowse MSA", "align_horizontal_left"),
    ("View 3D pockets", "3D structures & pockets", "view_in_ar"),
)


def open_page(*, title: str) -> None:
    """Select a registered page before Streamlit creates its radio controls.

    Args:
        title: Exact stable page title.

    Raises:
        AppError: If no stage contains the requested page.
    """
    labels = [
        stage.label for stage in NAVIGATION_STAGES
        if any(page.title == title for page in stage.pages)
    ]
    if not labels:
        raise AppError(f"Unknown application page {title!r}")
    current = st.session_state.get("e3_navigation_stage")
    label = current if current in labels else labels[0]
    LOGGER.info("Opening page %s in %s", title, label)
    st.session_state["e3_navigation_stage"] = label
    st.session_state[f"e3_navigation_page_{label}"] = title


def open_group_expression(*, group_id: str, identity: str) -> None:
    """Open the selected group's exact lookup, retaining its release identity.

    Args:
        group_id: Complete group identifier from the selected dossier.
        identity: Fingerprint of the release from which the group came.
    """
    st.session_state["expression_exact"] = (identity, "HOG / OG", group_id)
    open_page(title="Expression")


def _choose_task() -> None:
    """Open the chosen task once and reset the finder for the next search."""
    title = st.session_state.get("e3_task_finder")
    if title:
        open_page(title=title)
        st.session_state["e3_task_finder"] = None


def task_label(title: str) -> str:
    """Build searchable option text for Streamlit's single-argument formatter.

    Args:
        title: Registered page title.

    Returns:
        Page title and its plain-language task description.
    """
    return f"{title}  ·  {TASKS[title]}"


def render_finder() -> None:
    """Offer one searchable option per destination without loading its data."""
    st.selectbox(
        "Find a page or task",
        options=sorted(navigation_page_titles(), key=str.casefold),
        index=None,
        placeholder="Try RNA-seq, WhatRes, HOG or export…",
        format_func=task_label,
        key="e3_task_finder",
        on_change=_choose_task,
        help=(
            "Type a task or page name and select a match to open it. For a protein "
            "accession or group ID, choose Protein & HOG search. On a small screen "
            "use the menu at the top left to see all analysis sections."
        ),
    )


def render_shortcuts() -> None:
    """Provide the most common starting points without running any analyses."""
    with st.container(key="e3_start", border=True):
        st.subheader(
            "What would you like to do?",
            help=(
                "A HOG is a hierarchical orthogroup, a family of related proteins. "
                "Start with a protein accession to find its HOG, then inspect the "
                "evidence behind its rank. Use the page finder for other tasks."
            ),
        )
        for offset in (0, 3):
            for column, (label, title, icon) in zip(
                st.columns(3), SHORTCUTS[offset:offset + 3], strict=True
            ):
                column.button(
                    label,
                    icon=f":material/{icon}:",
                    help=TASKS[title],
                    key=f"e3_start_{icon}",
                    on_click=open_page,
                    kwargs={"title": title},
                    width="stretch",
                )
