"""Contextual operating help for every top-level application tab."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from e3app.errors import AppError

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class TabHelpEntry:
    """Operating instruction and expected output for one tab."""

    instruction: str
    yields: str


TOP_LEVEL_TAB_HELP = {
    "DeepClust workbench": TabHelpEntry(
        instruction="Prepare search FASTA or import DeepClust results, then refine families, "
        "inspect alignments, or prepare jobs for a worker on another machine.",
        yields="Selected protein FASTA, portable analysis requests, alignments, feature tracks "
        "and family comparison summaries.",
    ),
    "DeepClust results & FASTA": TabHelpEntry(
        instruction="Select query proteins for Ken’s app or upload its Parquet export. "
        "Choose the identifier and sequence columns if the export includes amino acids.",
        yields="Query FASTA with a HOG identifier map, a preview of the imported results, "
        "and selected protein FASTA when the export contains sequences.",
    ),
    "JBrowse MSA": TabHelpEntry(
        instruction="Choose Align a HOG to collect its released protein sequences. Run MAFFT "
        "on the machine hosting the app, queue a worker job, or download the inputs. You can "
        "also open an aligned FASTA, a completed job, or a published alignment.",
        yields="Unaligned HOG FASTA and its identifier map, or an interactive alignment "
        "with an optional tree and a portable HTML download.",
    ),
    "ESMFold & models": TabHelpEntry(
        instruction="Upload a full-atom PDB under Open an existing PDB and use Model geometry "
        "(WhatRes) below it. Add the original FASTA for the linked viewer. To score an "
        "ESMFold prediction, select its PDB under Inspect completed models.",
        yields="Interactive structure and confidence plots, or downloadable prediction inputs "
        "for a configured CPU or GPU worker. WhatRes exports whole-model scores and individual "
        "residue geometry measurements as TSV.",
    ),
    "Protein feature browser": TabHelpEntry(
        instruction="Choose a HOG and then one of its protein members, search by accession, "
        "or upload the normalised annotation table and its original FASTA. A selected record "
        "can open the matching HOG alignment or its protein in the models page. Choose "
        "Linked structure and pockets to see Model geometry (WhatRes) above the viewer. "
        "Retrieve the full model from AlphaFold Database to see its pLDDT, or upload the "
        "original review file. Choose Calculate per-residue geometry for the surprise strip, "
        "3D colouring and summaries of pockets mapped to that model.",
        yields="Clickable domain tracks, mapped pocket residues, model pLDDT and a linked "
        "C-alpha trace for exact sequence matches, with a standalone HTML download.",
    ),
    "External links": TabHelpEntry(
        instruction=(
            "Choose a HOG and its proteins here for populated Mol*/AlphaFold/EMERALD links "
            "and exact pair FASTA. Select members and explicitly prepare models for the "
            "Inspector ZIP or an individual Protein Imager mmCIF download. Use HOG geometry "
            "(WhatRes) to score all prepared models together."
        ),
        yields=(
            "Selected-HOG protein/pair links and auditable model/sequence downloads, plus "
            "generic tool start pages. External uploads remain manual, and changing the "
            "source, HOG or model selection invalidates prepared downloads. Existing links remain."
        ),
    ),
    "Protein research workbench": TabHelpEntry(
        instruction=(
            "Link exact E3 member/seed accessions or generic protein inputs to global "
            "DeepClust clusters, then queue family analysis on a configured research worker."
        ),
        yields=(
            "Audited mappings and complete indexed cluster retrieval; stricter subclusters; "
            "alignments, trees and statistics; optional ESMFold and InterProScan/eggNOG "
            "predictions with checksummed downloadable evidence."
        ),
    ),
    "Overview": TabHelpEntry(
        instruction=(
            "Review the release-wide counts and evidence scope first; counts describe "
            "computational groups, not experimentally validated E3 ligases."
        ),
        yields=(
            "A compact release summary showing the number of evolutionary groups, candidate "
            "stages, available evidence classes and key Milestone 1 and 2 outcomes in the "
            "currently loaded resource."
        ),
    ),
    "Workflow schematic": TabHelpEntry(
        instruction=(
            "Follow the workflow from controlled inputs to reporting to identify where each "
            "result was calculated and which evidence streams are independent."
        ),
        yields=(
            "A stage-by-stage process map linking discovery, orthology, domains, expression, "
            "structures, pockets, conservation, ranking and reporting, including the main "
            "handoff files between stages."
        ),
    ),
    "Glossary": TabHelpEntry(
        instruction=(
            "Choose a section or search the browser table to define fields, thresholds and "
            "statuses before interpreting or exporting results."
        ),
        yields=(
            "Searchable definitions, recorded threshold values, missing-evidence states and "
            "field-level interpretations, plus a downloadable glossary for use outside the app."
        ),
    ),
    "Computational recommendations": TabHelpEntry(
        instruction=(
            "Start with Recorded recommendations for ranks and exclusion reasons. Test a "
            "druggability cut-off or try alternative weights in their own tabs. Open How "
            "ranks are calculated for the formulas and tie-break rules."
        ),
        yields=(
            "The authoritative recommendation table, a focused all-members druggability "
            "sensitivity analysis, the complete ranking formulas and an optional exploratory "
            "reweighting table with TSV and Excel downloads."
        ),
    ),
    "Threshold explorer": TabHelpEntry(
        instruction=(
            "Change documented gates only when creating a sensitivity list, and compare the "
            "separate pre-structure and structurally informed results."
        ),
        yields=(
            "Matched pre-structure and structural candidate tables labelled PASS, NEAR_MISS or "
            "FAIL under the active controls, with counts, reasons, HOG context and downloadable "
            "TSV and Excel files."
        ),
    ),
    "Independent structural-review shortlist": TabHelpEntry(
        instruction=(
            "Start with the first 200 HOGs or choose up to 1,000 from the recorded "
            "pre-structure ranking, subject to the display limit. Check the saved structural "
            "evidence separately to see which groups were assessed."
        ),
        yields=(
            "An independent root-HOG review queue with authoritative pre-structure rank, pass "
            "status, candidate and seed context, species coverage, domain and expression evidence, "
            "human, Arabidopsis, rice and barley representatives and table downloads."
        ),
    ),
    "Within-HOG ranking": TabHelpEntry(
        instruction=(
            "Choose one root HOG, review its member-specific structural evidence in rank order "
            "and retain unassessed members unless you deliberately want a focused evidence view."
        ),
        yields=(
            "A separately numbered member review order within the chosen HOG, with the exact "
            "druggability, pocket mapping, pocket confidence and predictor-agreement fields, "
            "plus TSV and Excel downloads."
        ),
    ),
    "Visual explorer": TabHelpEntry(
        instruction=(
            "Choose candidate metrics and a group to connect overview plots to the exact "
            "candidate, expression and differential-expression eligibility evidence."
        ),
        yields=(
            "Interactive candidate-landscape, expression and volcano-style views, a selected-group "
            "evidence table and reproducible PDF figures with supporting TSV or Excel downloads."
        ),
    ),
    "Candidates": TabHelpEntry(
        instruction=(
            "Select a candidate relation and the columns required for review, increasing the "
            "bounded row count before downloading when more records are needed."
        ),
        yields=(
            "A configurable preview of candidate-level source fields from the selected relation, "
            "with the displayed bounded rows available as TSV and formatted Excel."
        ),
    ),
    "Orthology": TabHelpEntry(
        instruction=(
            "Choose root HOGs or legacy orthogroups, then apply species, taxonomy, breadth and "
            "seed filters; group membership does not prove conserved function."
        ),
        yields=(
            "OrthoFinder release metrics, group-size plots, filtered HOG or OG summaries and "
            "member tables, plus a separate DeepClust and 1KP sequence-neighbourhood view and "
            "downloadable supporting data."
        ),
    ),
    "C-terminal conservation": TabHelpEntry(
        instruction=(
            "Enter an exact one-letter C-terminal sequence, set the required plant-member "
            "percentage and optionally apply reviewed group-taxonomy filters. Click a "
            "qualifying summary row or select its HOG, then review species evidence and "
            "filter member detail without changing the conservation calculation."
        ),
        yields=(
            "An orthology-first screen of exact protein endings, with separate plant-member and "
            "plant-species breadth, Arabidopsis follow-up evidence, an independent human "
            "comparison, available E3/seed annotations, unlimited screen counts and "
            "downloadable settings, group, species, member and sequence records."
        ),
    ),
    "Human HOGs": TabHelpEntry(
        instruction=(
            "Load root HOGs containing human sequence input, search identifiers or names and "
            "inspect human annotations alongside every other member."
        ),
        yields=(
            "A one-row-per-HOG summary, the matching human member records and the complete "
            "cross-species membership for each selected HOG, with TSV, Excel and available FASTA "
            "downloads."
        ),
    ),
    "Plant & human HOGs": TabHelpEntry(
        instruction=(
            "Load HOGs containing human and at least one curated target plant, using the member "
            "rows rather than the summary alone for exact species composition."
        ),
        yields=(
            "A filtered HOG summary with ranking and human context, plus human members and all "
            "plant and non-plant co-members for the selected evolutionary groups and matching "
            "downloads."
        ),
    ),
    "Seed & HOG explorer": TabHelpEntry(
        instruction=(
            "Paste one or several E3 seed identifiers, choose Any or All matching and inspect "
            "every member of the matching HOGs before downloading sequence data."
        ),
        yields=(
            "A seed-to-group match summary, complete group-member table, associated evidence for "
            "a single selected group and downloadable protein FASTA where sequences are available."
        ),
    ),
    "E3 seed catalogue": TabHelpEntry(
        instruction=(
            "Search inherited known-E3 identifiers, names and source annotations, noting whether "
            "the release provides exact seed authority or a cluster-associated fallback."
        ),
        yields=(
            "One searchable row per available seed record with source-scope provenance, associated "
            "annotations where necessary, TSV and Excel tables and accession-matched FASTA only "
            "where an exact sequence is available."
        ),
    ),
    "Domains": TabHelpEntry(
        instruction=(
            "Select summary or hit-level domain evidence, keeping assessed negatives separate "
            "from unavailable annotation when interpreting support fractions."
        ),
        yields=(
            "Group or member domain-support summaries and exact InterPro/Pfam hit rows, including "
            "catalogue matches, E3-family interpretation, availability states and downloadable "
            "source fields."
        ),
    ),
    "Expression": TabHelpEntry(
        instruction=(
            "Choose Protein, HOG / OG or Atlas gene, enter one complete identifier and "
            "select Find RNA-seq evidence. Compare coverage by species, then choose one "
            "study for tissue medians. Browse the full release has its own table filters."
        ),
        yields=(
            "Distinct protein counts, tissue medians in the study’s unit and the records "
            "behind each result. Missing mappings do not establish zero expression. The "
            "table downloads cover its preview. Use the exact lookup for complete exports."
        ),
    ),
    "Ligandability": TabHelpEntry(
        instruction=(
            "Inspect retained pockets, predictor evidence and member-level druggability, treating "
            "predicted pockets as computational starting points rather than binding validation."
        ),
        yields=(
            "Selected and ranked pocket tables with FPocket and P2Rank evidence, druggability, "
            "residue-mapping quality, pocket-local pLDDT and explicit pass or availability fields "
            "for each assessed structural representative."
        ),
    ),
    "Pocket conservation": TabHelpEntry(
        instruction=(
            "Use summaries for group status and detailed rows for residues and sequence "
            "coordinates; conserved sequence position is distinct from conserved 3D shape."
        ),
        yields=(
            "Group-level pocket-region conservation summaries, member and residue mappings, "
            "aligned coordinate evidence, conservation scores and tables suitable for tracing a "
            "call back to the selected pocket residues."
        ),
    ),
    "3D structures & pockets": TabHelpEntry(
        instruction=(
            "Select a group and member, rotate the structure and inspect the mapped pocket "
            "location. Model geometry (WhatRes) above the viewer offers full coordinates "
            "for scoring."
        ),
        yields=(
            "Portable interactive C-alpha and pocket-residue views, selected-group and member "
            "summaries, downloadable review images where supported and links to the exact recorded "
            "structure and pocket evidence."
        ),
    ),
    "Pocket-aligned sequences": TabHelpEntry(
        instruction=(
            "Select a group to inspect its pocket-annotated alignment and use aligned FASTA, not "
            "unaligned member FASTA, for alignment-aware downstream work."
        ),
        yields=(
            "A portable alignment view highlighting the selected pocket-associated residues, a "
            "member summary and the exact aligned protein FASTA used for the pocket-region "
            "analysis."
        ),
    ),
    "3D alignment": TabHelpEntry(
        instruction=(
            "Select a plant group, aligned member and aligner to rotate the recorded "
            "superposition. Choose the reference or mobile member in Model geometry (WhatRes) "
            "to calculate scores from full atomic coordinates."
        ),
        yields=(
            "A rotatable pairwise C-alpha and pocket-residue superposition, a downloadable "
            "self-contained viewer, the TM-score versus 3D pocket-overlap evidence map, exact "
            "pairwise rows, local residue evidence and a vector PDF of the summary plot."
        ),
    ),
    "Human & plant 3D alignment": TabHelpEntry(
        instruction=(
            "Select a ranked HOG and compare each human or plant member with the preserved "
            "plant reference; use the sequence and structure sub-tabs to inspect the supporting "
            "pocket evidence. Find Model geometry (WhatRes) above the structure and pair views."
        ),
        yields=(
            "A separate human-inclusive set of rotatable structural superpositions, "
            "pocket-annotated MAFFT alignments, aligned FASTA, individual structure and pocket "
            "views, pairwise evidence tables and portable HTML, TSV and Excel downloads."
        ),
    ),
    "HOG model comparison": TabHelpEntry(
        instruction=(
            "Choose one root HOG, keep all canonical UniProt members selected or narrow the "
            "list, then prepare the model ZIP. Download it to inspect the coordinates or upload "
            "it to the external Inspector. Use HOG geometry (WhatRes) to score all prepared models."
        ),
        yields=(
            "An audited ZIP containing every available selected AlphaFold Database mmCIF model, "
            "optional PAE data, and a Model-number-to-accession manifest. Download a WhatRes TSV "
            "with realism, apparent resolution and the retrieval and scoring status per accession."
        ),
    ),
    "Computational chemistry": TabHelpEntry(
        instruction=(
            "Review chemistry readiness, pharmacophore features and method status, recognising "
            "that blank or NOT_RUN does not mean a chemistry criterion failed."
        ),
        yields=(
            "The available group readiness summaries, residue-derived pharmacophore feature "
            "rows, method execution states and hand-off fields prepared for computational "
            "chemistry review."
        ),
    ),
    "Protein & HOG search": TabHelpEntry(
        instruction=(
            "Paste HOG/OG IDs, protein accessions, gene names or name fragments. Search the full "
            "resource, select a discovered group and inspect its original ranks and "
            "evidence dossier."
        ),
        yields=(
            "Complete match counts, group-level ranks and members, and raw evidence linked through "
            "recorded group, cluster and protein IDs. Download every matching row and field as a "
            "TSV archive or Excel workbook, independently of the screen preview."
        ),
    ),
    "All results": TabHelpEntry(
        instruction=(
            "Use the enriched HOG overview for one row per HOG, member detail for every HOG member "
            "and raw relations for exact source-level audit. An optional HOG/protein/name filter "
            "runs before the preview limit; leave it blank to export every row in the chosen view."
        ),
        yields=(
            "Joined HOG overview and member-detail views containing rankings, human and "
            "Arabidopsis, rice and barley representatives, membership, species context and an "
            "auditable within-HOG structural-readiness order, plus every raw DuckDB relation "
            "with bounded screen previews and separate complete downloads of all rows and fields."
        ),
    ),
    "Provenance and QC": TabHelpEntry(
        instruction=(
            "Inspect release identifiers, source files, checksums and validation outcomes before "
            "citing or transferring results; any failed QC requires investigation."
        ),
        yields=(
            "Run, source-manifest, software-version, checksum, validation and quality-control "
            "tables that identify the producing stage and evidence state behind the scientific "
            "outputs."
        ),
    ),
}


def tab_help_entry(*, tab_name: str) -> TabHelpEntry:
    """Return structured operating help for one top-level tab.

    Args:
        tab_name: Exact user-facing tab label.

    Returns:
        Maintained operating instruction and expected output.

    Raises:
        AppError: If no maintained help entry exists.
    """
    try:
        entry = TOP_LEVEL_TAB_HELP[tab_name]
    except KeyError as exc:
        raise AppError(f"No contextual help is defined for tab: {tab_name}") from exc
    LOGGER.debug("Loaded operating help for tab=%s", tab_name)
    return entry


def tab_help_text(*, tab_name: str) -> str:
    """Return formatted operating help for one top-level tab.

    Args:
        tab_name: Exact user-facing tab label.

    Returns:
        Markdown with an instruction and explicit description of yielded content.
    """
    entry = tab_help_entry(tab_name=tab_name)
    return f"{entry.instruction}\n\n**What this tab yields:** {entry.yields}"
