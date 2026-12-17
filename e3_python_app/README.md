# ARIA plant E3 Python reporter

The Python reporter complements the project's Shiny app for browsing completed
E3 discovery and ligandability results.

Both applications use the same release contract and answer the same grant-facing
questions across candidate prioritisation, OrthoFinder grouping, domains,
expression, ligandability, pocket conservation, 3D alignment and provenance.

The app is read-only. It opens a completed DuckDB directly or registers Parquet
files as views in an in-memory DuckDB. Screen previews have a row cap and only
bounded preview tables are collected into pandas. Explicit complete exports
stream every matching row in batches and include every field. The final
download is held by Streamlit until the session/download cache is released;
large exports should therefore be requested deliberately. The Python app uses
the native `duckdb` Python client for SQL execution; it does not use `duckplyr`,
which is an R-specific dplyr translation layer.

## Contents

- [Install and validate](#install-and-validate)
- [Result-source modes](#result-source-modes)
- [Interface](#interface)
- [Portable top-200 visualisation release](#portable-top-200-visualisation-release)
- [WhatRes model geometry](#whatres-model-geometry)
- [Protein research workbench](#protein-research-workbench-v0191)
- [Interpretation boundary](#interpretation-boundary)
- [Release history](#release-history)

## Install and validate

For an existing Mac environment, activate it and run these commands from the
repository root after applying a code update.

```bash
conda activate e3_python_app
bash e3_python_app/install_e3_python_app.sh --dev
bash e3_python_app/install_e3_python_app.sh --check-only
```

The installer checks the selected interpreter's dependencies and imports. Use
`--python /path/to/python` with the installer and launcher to choose the same
interpreter explicitly. The launcher uses that interpreter to run the local checkout.
RapidFuzz accelerates edit distance. Biopython computes the same score if RapidFuzz
is unavailable. MAFFT is a separate executable required for aligned identity.

See [RNA-seq recovery and HOG medoids](../E3_EXPRESSION_AND_MEDOIDS.md) for
the reference choices, per-pair identity report and optional RNA-seq downloads.

**Find missing TPM for this HOG** lists the available EMBL-EBI Expression Atlas
and NCBI GEO studies. It labels gene-matching resources separately and shows
which matrices contributed measurements. Offline checks use `E3_TPM_CACHE`
or `~/.cache/e3/tpm` by default. An incomplete cache offers a one-time
online retry. The release database stays local and read-only.

Successful lookups feed the RNA-seq tables, exports and expression heatmaps
during this session. The last recovered HOG opens in the heatmap with TPM
selected. Switch **Heatmap rows** to **Protein accession** to inspect members.
The `tpm_origin` column distinguishes original and recovered evidence.
Use **Clear recovered TPM** to return to the release view. The separate
recovery ZIP contains the new evidence for use in a later workflow rebuild.

Create the app environment on each machine that runs the app or research worker.
It includes FastTree, DIAMOND and MAFFT.

```bash
cd e3_python_app
conda env create --file environment.yml
conda activate e3_python_app
bash install_e3_python_app.sh --dev
./run_tests.sh
```

For an existing installation, use
`conda env update --name e3_python_app --file environment.yml` in place of
`conda env create`.

`run_tests.sh` also puts this checkout's `src/` directory on `PYTHONPATH`, so its
source tests can run before editable installation. The editable install remains
required for the `e3-python-app` command.

The release checks require **more than 95% combined statement and branch
coverage** across the Python package, including the Streamlit entry point and
research workbench. Tests exercise all 35 page destinations, group selection,
exports and older data releases. With Node.js installed, the same command
also runs the JavaScript checks for trimming and colouring.

Legacy resources without `candidate_expression_context_summary` remain
readable. The Expression tab then shows the older candidate summary plus a
warning that zero count fields on `NOT_MAPPED` rows mean absent mapping, not
measured zero expression.

For the persistent University RHEL 9 deployment of this milestone application, see
the [tested server deployment guide](deployment/rhel9/README.md). That deployment is
separate from the experimental OrthoFinder interrogation viewer.

## Result-source modes

Choose exactly one:

```bash
# Recommended complete release
./run_e3_python_app.sh \
  --resource-duckdb /path/to/e3_integrated_resource.duckdb \
  --pocket-review-dir /path/to/portable_release/pocket_review \
  --human-plant-review-dir /path/to/human_plant_extension/pocket_review \
  --taxonomy-map /path/to/reviewed_taxonomy_mapping.tsv \
  --max-rows 1000 \
  --host 127.0.0.1 \
  --port 8501

# One candidate-level hand-off
./run_e3_python_app.sh \
  --resource-parquet /path/to/e3_candidate_master_results.parquet \
  --max-rows 1000

# Current workflow stage Parquets
./run_e3_python_app.sh \
  --resource-run-dir /path/to/completed_workflow_run \
  --max-rows 1000
```

Run-directory mode excludes hidden and `superseded` paths, discovers all
remaining Parquets recursively and assigns deterministic relation names.

Environment equivalents are `E3_RESOURCE_DUCKDB`, `E3_RESOURCE_PARQUET`,
`E3_RESOURCE_RUN_DIR`, `E3_EXPRESSION_DUCKDB`, `E3_POCKET_REVIEW_DIR`,
`E3_HUMAN_PLANT_REVIEW_DIR`, `E3_TAXONOMY_MAP` and `E3_MAX_TABLE_ROWS`.

The pocket-review option is additive and optional. When it is omitted, the app
auto-discovers the bundle only if exactly one valid direct child beginning with
`pocket_review` is beside the selected DuckDB/Parquet, or inside the selected
run directory. It never guesses between multiple bundles. The separate
human-and-plant review is never auto-discovered: it must be selected explicitly
so it cannot be confused with the immutable plant-only baseline.

The taxonomy-map option is also optional. Without it, the app uses its packaged
13-species snapshot. With it, exact source labels and reviewed lineages can
cover new species, subspecies, varieties and cultivars. The complete schema and
fail-closed review rules are documented in
[`docs/CUSTOM_TAXONOMY_MAPPING.md`](docs/CUSTOM_TAXONOMY_MAPPING.md).

The integrated DuckDB remains the complete relational authority. The single
master Parquet is a portable wide compatibility summary. The definitive
one-row-per-evolutionary-group table is
`final_results/final_evolutionary_candidate_prioritisation.parquet`, available
through integrated-DuckDB and run-directory modes, while one-to-many group
members, pockets, domain hits and residue matches remain detailed DuckDB
relations.
The structural-completion release also publishes the decision-facing workbook
and normalised tables under `10_integrated_resource/final_results`.

## Interface

Start on **Information → Overview**. The six shortcuts open common tasks.
For any of the 35 pages, type a task such as `RNA-seq`, `WhatRes`, `MAFFT`
or `export` in **Find a page or task** and select a result. This searches the
page guide. Use **Find a protein or HOG** to search the loaded data.

Choose an **Analysis section** in the sidebar and a **Page** above the results
to browse manually. On narrow screens the top-left arrow opens the sidebar.
Search & results and DeepClust research sit alongside the six numbered
scientific sections. The selected section and page are highlighted. Tab to
a menu and use the arrow keys to move between its choices.

| To answer this question | Start here |
| --- | --- |
| Why did my protein’s group receive this rank? | Find a protein or HOG → select the group → Why did this HOG receive this rank? → Show score breakdown and recorded reasons |
| Which members have expression measurements? | In the group dossier choose Explore RNA-seq for this group, or enter one exact ID on Expression |
| Which tissues have measurements? | Expression → Find RNA-seq evidence → choose the species, study, unit and statistic under Expression by tissue |
| Where are the domains and pockets? | Protein feature browser → choose a protein → Linked structure and pockets |
| Can I change a cut-off? | Threshold explorer tests the effect of other settings without rewriting the release |
| How do I export more than the preview? | Use the complete export in the relevant search or open All results |

The question mark beside each input explains that choice. **How to use this tab**
gives the steps and expected results. **Methods and thresholds** explains the
scientific criteria on relevant pages. The **Glossary** defines terms such as
HOG (hierarchical orthogroup), pLDDT and WhatRes surprise.

In the RNA-seq coverage plot, proteins with measurement evidence form a subset
of the distinct recorded proteins. A measured zero counts towards coverage.
The tissue plot shows the median of the member–context values for the selected
study, with protein and observation counts in the table. Keep TPM and FPKM
separate. A missing measurement leaves expression unknown. The exact lookup,
release-wide table and heatmap have independent filters. The preview downloads
use the displayed rows and fields.

On **Human HOGs** and **Plant & human HOGs**, a blank pass flag or input
candidate flag means the source did not provide a value. An explicit false
value remains a recorded negative. These pages read the ranks from the release.

Only the selected page loads its analysis. Immutable structural-review bundles
are fully validated once per application process and then reused. Explicit
deployment validation is unchanged.

Recorded structure pairs provide validated EMERALD hand-offs for canonical
UniProt accessions, exact selected-pair FASTA export and AlphaFold Database
links. Mol* actions now load each exact AlphaFold accession rather than an empty
viewer; the unreliable RCSB computed-model pair hand-off is deliberately not
offered. External results are not scraped or written back into the read-only
release. The enriched member result also adds a deterministic
structural-readiness rank within each HOG without changing the authoritative
HOG ranking.

The embedded group and pairwise 3D views provide reversible N- and C-terminal
display trimming. The viewer presents a sustained low-confidence recommendation
first, keeps its sensitivity settings collapsed, and offers manual fine-tuning
separately. Pair reviewers may apply independent recommendations to both
structures. When residue-level pLDDT is present, a 460-pixel full-width graph shows
confidence zones, exact hover values, coverage, current retained residues,
full-model and retained-core mean pLDDT, their difference, and applied versus
proposed terminal regions. Missing pLDDT produces an explicit
recovery message rather than an empty plot. These controls never rewrite the
model, alignment, pocket evidence, score or ranking, and low pLDDT is not
labelled as proof of intrinsic disorder.

The human-and-plant 3D tab now uses one synchronised evolutionary-group
selection for its explicit reference/mobile protein comparison, selectable
structures and retained pockets, and pocket-annotated MAFFT/FASTA view. Its
methods state how plant representatives and structural references were chosen,
how all exact human HOG members were handled and why extension ranks can be
non-contiguous.

This reporting release foregrounds strict 3D pocket-position support, the
separate conserved-pocket/chemical gate and assessed-member druggability in
the complete HOG results. Human, Arabidopsis, rice and barley representatives
are reported separately. Unified-search matches now have selectable/exportable
columns, expression identifiers accept pasted lists with direct value-table
downloads, and expression heatmaps use a white-to-red low-to-high scale.

The reporter provides:

- a top-level Search & results section and six ordered, colour-marked
  scientific stages covering 30 maintained pages, from release information
  through discovery, orthology, structure and outputs;
- a responsive Workflow schematic tracing the complete method from validated
  inputs through sequence discovery, OrthoFinder reconciliation, biological
  evidence, structure and pocket analysis, 3D comparison, integrated ranking
  and app-ready recommendations;
- a searchable, substantially expanded Glossary combining project-wide
  technical terms with the complete 218-field final-candidate data dictionary,
  recorded gates, thresholds, result labels and interpretation cautions;
- a dedicated Computational recommendations view containing the ordered top-50 review
  shortlist, strict grant-aligned predictions, named gate-sensitivity
  scenarios, evolutionary-group scorecard, contributors, representative audit
  and exclusion reasons. A focused final-gate slider varies only the inclusive
  all-members druggability threshold while preserving the recorded 0.50 result,
  with member-level box plots for every lead cluster reaching that last gate,
  followed by a full methods-style explanation of every recorded score,
  missing-data rule, effective weight and deterministic tie-break;
- a grant overview separating Milestone 1 conservation evidence from Milestone
  2 conserved structural/chemical starting space;
- focused Candidates, Domains, Expression, Ligandability, Pocket conservation
  and 3D alignment sections. Expression embeds the same heatmap and
  scientifically gated volcano views as the Visual explorer;
- an expanded Orthology section reporting membership-sequence, species,
  group, E3-seeded-group, all-species-group and largest-group metrics; exact
  multi-species, breadth, seed-evidence and curated taxonomy-role filters; and
  a full group-size distribution that explicitly retains one-species groups,
  with independently selectable linear/logarithmic x and y axes. Its grouping
  selector distinguishes recommended root-level phylogenetic hierarchical
  orthogroups (`N0.HOG…`) from the broader original MCL orthogroups (`OG…`);
- a dedicated **C-terminal conservation** page that groups proteins by HOG or
  OG before applying an exact terminal-sequence rule. It defaults to `N` and an
  80% plant-member match, accepts multi-residue endings, lets users narrow the
  reviewed target-plant set, reports plant-member and plant-species breadth
  separately, can require an Arabidopsis match, keeps human evidence outside
  the plant denominator, and exports group/member tables plus available sequence
  FASTA. The current candidate-linked sequence relation is labelled as a
  pilot-data scope rather than a whole-proteome screen;
- separate lazy-loaded **Human HOGs** and **Plant & human HOGs** views. The
  first retains every root-level `N0.HOG…` containing `Homo_sapiens`; the
  second requires both a human member and at least one of the 12 curated target
  plant species. Both expose one-row-per-HOG composition and candidate-ranking
  annotations, all human sequence identifiers, every co-member, available gene
  aliases and candidate-linked protein sequences, with TSV, formatted Excel
  and available-sequence FASTA downloads. A HOG absent from candidate ranking
  is explicitly `NOT_IN_CANDIDATE_RANKING`, not a biological failure;
- a scientifically separate DeepClust and 1KP sequence-neighbourhood panel,
  using the full 1KP+ candidate-evidence summaries for raw/strict member,
  sample and parsed-species coverage, inherited-seed filters, optional links to
  reconciled evolutionary groups, a log-switchable coverage graph and TSV/Excel
  downloads without relabelling sequence clusters as orthology;
- a separate Seed & HOG explorer supporting one or several inherited E3 seed
  identifiers, Any/All matching, matching-group summaries for the selected
  phylogenetic or legacy grouping, member-table species filters, associated
  evidence, and filtered member protein FASTA export;
- an **E3 seed catalogue** listing the exact inherited identifiers and, when
  published, their exact authority-level names, annotations and provenance.
  Older resources fall back to clearly labelled cluster-associated annotation;
  accession-matched sequences can be downloaded as FASTA, and the displayed
  catalogue is also downloadable as TSV or formatted Excel. Its dedicated hard
  cap can be increased to 100,000 records independently of normal previews;
- species, tissue/organism-part and identifier filters for the normalised
  candidate-by-expression-context relation, when supplied by workflow v0.13.0
  or later;
- a separate Threshold explorer with the completed analysis defaults, paired
  sliders and typed values, simultaneously displayed pre-structure and
  structurally informed candidate lists, explicit `PASS`, `NEAR_MISS`, `FAIL`
  and `NOT_STRUCTURALLY_ASSESSED` labels, expanded candidate, seed, domain,
  expression and missing-evidence fields, HOG composition, human and
  Arabidopsis representatives, plus separate TSV and formatted Excel exports;
- a dedicated **Independent structural-review shortlist** returning the top
  200 root-level `N0.HOG…` groups by default, expandable to an explicitly
  exploratory top-1,000 queue. It uses the
  authoritative ranking from all recorded discovery, orthology/species,
  E3-domain and expression evidence, with an optional pre-structure-pass filter.
  Existing AlphaFold models, pockets, druggability, mapping, alignment and 3D
  results are excluded from this decision table but retained in other tabs;
- a dedicated **Within-HOG ranking** page where one root HOG can be selected
  directly. Its independently numbered member rows expose the exact structural
  evidence used in the deterministic review order, keep unassessed members
  visible by default and provide focused TSV and Excel downloads. This review
  order does not replace the HOG-level ranks or claim E3 function;
- a separate **HOG model comparison** page where one root HOG and any subset of
  its recognised UniProt members can be selected. All members are selected by
  default. The app retrieves each available AlphaFold Database mmCIF model and
  optional PAE document, skips unavailable models with an explicit audit record,
  and creates one ZIP for the user to download and manually upload to the
  external AlphaFold 3 Multi-Model Inspector. The archive includes
  `manifest.tsv`, source URLs, checksums and an interpretation guide. These are
  models of different HOG members, not alternative AF3 conformers of one
  protein; unavailable AF3-specific scores must not be treated as zero;
- a linked Visual explorer containing a selectable multi-axis candidate
  landscape, a cross-species expression heatmap, exact species-by-tissue
  profiles and the bounded evidence tables behind every selected candidate;
- a scientifically gated Volcano eligibility view, which activates only when a
  relation contains both a recognised differential-expression effect size and
  a P/FDR/Q-value field; the current absolute Expression Atlas release is not
  misrepresented as a differential analysis;
- a plant-only 3D-alignment view that opens the exact self-contained,
  interactive US-align/TM-align structural superpositions used by the analysis,
  alongside the established evidence map and tables. A separate **Human & plant
  3D alignment** view retains the recorded plant reference, adds exact human HOG
  members, and provides the combined superpositions, rotatable structures and
  pockets, pocket-annotated MAFFT alignments, evidence tables, HTML, TSV, Excel
  and FASTA downloads. Human members without an assessable AlphaFold model or
  qualifying pocket remain visible in a separate exact-sequence inventory and
  are not mislabelled as pocket-aligned evidence. Current report pages download
  the rotated 3D canvas and complete alignment directly as PDFs;
- a reproducible external follow-up panel for every selected structure pair,
  with pair roles, validated EMERALD and AlphaFold links where canonical
  UniProt accessions exist, exact two-sequence FASTA, and RCSB Mol* and pairwise
  structure-alignment actions. EMERALD safety windows are labelled as alignment
  robustness rather than disorder calls;
- searchable HOG/orthogroup, DeepClust cluster, rank and accession choices,
  alongside downloadable OrthoFinder member sequence/model identifiers;
- a separate column multiselect and row limit for every section;
- a replacement complete-resource search accepting one item or a pasted
  newline/comma/semicolon/tab list. Smart, exact and literal-contains modes
  recognise names, root HOG IDs, legacy OG IDs, E3 seeds, accessions, entries,
  genes and DeepClust identifiers; every hit retains the input term, relation,
  matched fields and all source columns, with TSV and Excel downloads;
- complete selected-group dossiers following recorded group, contributing-cluster
  and protein identifiers. Rankings, members, annotation and other linked raw
  evidence retain separate source tables and linking-column provenance. Original
  group ranks are resolved independently for each stage, with their exact source;
- an **All results** browser whose default enriched overview joins one row per
  root HOG to human and Arabidopsis representatives, canonical pre-structure
  and post-structure ranks, complete source-ranking fields and membership
  summaries. A separate enriched member view repeats that context beside every
  HOG member; all unmodified raw relations remain selectable for exact audit;
- the same within-HOG structural-readiness rank in the enriched member result. Joined
  structural evidence and its component values remain visible, missing evidence
  is not converted to zero, and the rank is not presented as an E3-function
  score;
- provenance and QC views; and
- a collapsed **❓ How to use this tab** panel on every primary tab, with
  tab-specific operating instructions followed by an explicit description of
  the tables, plots or downloads that the tab yields;
- a separate collapsed **ⓘ Methods and thresholds** panel on each relevant
  scientific tab. These panels record the production methods, gates, ranking
  weights, missing-evidence rules and interpretation boundaries without
  duplicating or changing the active sensitivity controls. The 3D-alignment
  panel includes the clickable Xu and Zhang (2010) reference supporting the
  approximate TM-score 0.50 fold-similarity boundary;
- on-demand vector-PDF downloads for every native application graph. These use
  the packaged Kaleido renderer and are prepared only when requested; and
- separate complete TSV archives and Excel workbooks on Search and All results;
  these include every matching row and field, have count manifests and field
  dictionaries, and split Excel tables across worksheets rather than dropping
  excess rows. Excel refuses overlong cells with guidance to use TSV;
- paired TSV and formatted Excel downloads of other displayed result tables.
  These preview exports contain the same bounded rows and selected columns, with visible cell
  gridlines, explicit borders, filter arrows, frozen headers, banded rows,
  centred body values, 10-point wrapped narrative text, bounded readable widths
  and capped long-text row heights, plus data-appropriate display formats. A
  second **Column definitions** worksheet defines every exact exported header,
  including its type, unit, rule, caution, source and related fields. Numeric
  source values remain exact;
  only their display is shortened.

Wide in-app result tables give every column an explicit readable minimum width,
then use a horizontal scrollbar and a bounded vertical viewport with a
stationary header. Numeric display is shortened to three
decimal places (or three significant figures for P/E/FDR/Q values) without
changing the exported data. Page buttons wrap to fit the available width.

The phased scientific and technical contract for top-1,000 processing,
terminal-disorder sensitivity, external Mol* hand-offs, taxonomy selectors,
motif analysis, incremental updates and standalone OrthoFinder ownership is recorded in
[`docs/E3_SCIENTIFIC_EXTENSION_ROADMAP.md`](docs/E3_SCIENTIFIC_EXTENSION_ROADMAP.md).


  for the generic selection-coverage tree in the standalone
  `orthofinder-results` repository.

The Computational recommendations view points readers from the top of the page
to a detailed methodology below the authoritative table. The explanation
records every discovery, orthology, domain, expression, pre-structure,
ligandability, pocket-conservation, structural and final-score equation,
including production defaults, neutral unavailable-denominator handling,
hard-gate separation, tie-breaks and evolutionary-group consolidation. An
expandable slider panel normalises alternative weights within each layer and
can download an explicitly non-authoritative what-if ranking as TSV or Excel.
It never changes the recorded rank, mandatory gates, database or pipeline.

The same page includes a focused final-gate sensitivity card. Its slider starts
at the recorded inclusive rule, `minimum_druggability_score >= 0.50`, and changes
only that one requirement while every other recorded gate remains fixed. The
app shows the selected passing list, recorded-versus-selected counts, and groups
entering or leaving the strict intersection. The source authority and recorded
recommendation table are unchanged, and the sensitivity list can be downloaded
as paired TSV and Excel files.

Directly above that list, horizontal box plots show retained selected-pocket
scores for assessed members. A searchable selector lists every structurally
assessed group with member-level scores and defaults to the highest-ranked group
reaching the last gate. The selected-group summary reports its evolutionary-
group ID, lead cluster, assessed-member count, minimum score and complete status
at the slider threshold. An **All groups reaching the last gate** option retains
the ranked comparison view, bounded to 30 groups for readable plotting.
Individual member points remain visible, the shared axis is fixed from zero to
one, and the dashed threshold line moves with the slider.

## Portable top-200 visualisation release

The expected local layout is:

```text
portable_visualisation_release_top200_20260803/
├── e3_integrated_resource.duckdb
├── e3_candidate_master_results.parquet
├── pocket_review/
│   ├── groups/
│   ├── sequences/
│   ├── tables/
│   ├── provenance/
│   └── index.html
├── human_plant_structural_extension/
│   ├── plant_pocket_review/
│   │   ├── structural_alignment/
│   │   ├── groups/
│   │   ├── sequences/
│   │   ├── tables/
│   │   ├── provenance/
│   │   └── index.html
│   └── pocket_review/
│       ├── structural_alignment/
│       ├── groups/
│       ├── sequences/
│       ├── tables/
│       ├── provenance/
│       └── index.html
└── SHA256SUMS.txt
```

Launch it on macOS with:

```bash
PORTABLE_ROOT="/Volumes/One Touch/2026_E3_protac/portable_visualisation_release_top200_20260803"

./run_e3_python_app.sh \
  --resource-duckdb "${PORTABLE_ROOT}/e3_integrated_resource.duckdb" \
  --pocket-review-dir \
    "${PORTABLE_ROOT}/human_plant_structural_extension/plant_pocket_review" \
  --human-plant-review-dir \
    "${PORTABLE_ROOT}/human_plant_structural_extension/pocket_review" \
  --max-rows 1000 \
  --host 127.0.0.1 \
  --port 8501
```

The portable HTML pages embed the C-alpha traces, pocket mappings, alignment,
CSS and JavaScript. The app does not need cluster access or a remote structure
service after the release has been copied.

Pocket-review bundles generated by structural-alignment v0.6.0 retain explicit
ModelCIF local pLDDT in their browser payloads, enabling quality-aware terminal
suggestions and pLDDT colouring in Python app v0.18.0. Bundles generated by
structural-alignment v0.5.0 still receive manual N/C residue-count trimming in
memory; regenerate only the portable review report when the pLDDT-aware controls
are required. No structure prediction or structural alignment rerun is needed.

Pocket-review bundles also provide direct
**Download current view PDF** and **Download alignment PDF** controls. The app
also injects these offline controls into compatible legacy group pages at read
time, without changing the source bundle. Native
app plots use `kaleido>=0.2.1,<1`, which is installed with the declared Python
dependencies.

The structure control is labelled **Fit and centre**. It restores the default
orientation and auto-fit zoom and displays a confirmation, including for older
portable pages upgraded in memory by this app.

### Investigate a protein or HOG

Under **Search & results → Protein & HOG search**, submit an accession and open **Why did this HOG receive this rank?** The breakdown shows recorded components, gate decisions, contributing discovery clusters and evidence for the selected member. A direct HOG membership takes precedence over incidental references to another HOG.

Under **Candidate discovery → Expression**, use **Look up by** to select a protein, HOG/OG or Atlas gene. The species distribution gives recorded, mapped, measured and broadly supported proteins. Choose a species, experiment, unit and statistic to inspect its tissues. Missing mappings, absent tissue rows and measured zero expression have separate meanings. Use the complete export for all selected observations. A configured raw Atlas DuckDB also permits species- and gene-specific measurement lookup.

In a structure or pair review, open **Model geometry (WhatRes)**, choose a member and retrieve the AlphaFold Database model or supply a coordinate file. **Full-atom 3D model, quality and trimming** shows the atomic model, original file download, per-chain display controls and local pLDDT where available. The same viewer opens for prepared HOG members, linked features and ESMFold models. The archived pair keeps its alignment when confidence can be transferred from matching coordinates. The native viewer is available independently of the optional WhatRes installation.

The Q5E916 example lists the domain families used in scoring and explains how the original ranking and both pocket choices can be traced to the release data. [Worked HOG example and domain catalogue](docs/Q5E916.md) · [Dundee rebuild](../e3_end_to_end_workflow/docs/FULL_RELEASE_DUNDEE.md)

## WhatRes model geometry

**Model geometry (WhatRes)** shows whether WhatRes is ready on the machine
running the app. **❓ WhatRes help** explains the inputs, scores and setup.

| App page | Where to score a model |
| --- | --- |
| **ESMFold & models** | Choose **Open an existing PDB** and upload a full-atom PDB. The panel is just below the PDB upload. The FASTA is optional for scoring. For an ESMFold prediction, select its PDB under **Inspect completed models**. |
| **Protein feature browser** | Select a protein and switch **Protein view** to **Linked structure and pockets**. The panel is above the linked viewer. |
| **3D structures & pockets**, **3D alignment**, or **Human & plant 3D alignment** | Select a group or pair. Choose a member under **Model geometry (WhatRes)** above the viewer. |
| **HOG model comparison** or **External links** | Prepare the model ZIP. Use **HOG geometry (WhatRes)** for all prepared models, or choose one model for individual scoring. |

Portable reports store Cα positions for the viewer. WhatRes also needs the
backbone and side-chain atoms. For a member with a UniProt accession, choose
**AlphaFold Database** and click **Retrieve full model from AlphaFold Database**.
You can save the returned mmCIF. When its SHA-256 matches the review, WhatRes
assigns the score to the reviewed model. Other downloaded files are scored
under **current AlphaFold Database**. Choose **Original review file** to upload
the unchanged full-atom PDB or mmCIF from the run where its SHA-256 is available.

Choose **Calculate WhatRes scores** to assess the full model before any viewer
trimming. **Download WhatRes scores (TSV)** includes both geometry metrics and
the coordinate checksums. Realism ranges from 0 to 100. Higher values indicate
geometry more typical of experimental structures at a similar apparent
resolution. Apparent resolution is an estimate in Å from the coordinates.
Read these diagnostics alongside pLDDT, pocket and alignment evidence.

### Inspect residue and pocket geometry

In **Protein feature browser → Linked structure and pockets**, retrieve the full
AlphaFold Database model or supply the original review file. Open **Model geometry
(WhatRes) → Calculate per-residue geometry**. This uses the same WhatRes v1.0.0
installation as whole-model scoring. Individual models in the other pages listed
above also have this control. A prepared HOG's bulk score table describes whole models.

The sequence strip shows **geometry surprise** for each residue. Dark ticks mark
residues with flagged measurements. Click the strip, use its arrow keys or pick a
point on the Cα trace to see the numerical value, outlier count and worst metric.
Under **Colour trace by**, choose surprise, outlier count, neutral, or pLDDT when
available. Surprise colours saturate at the full model's 95th percentile. The raw
numbers retain their full range. Zoom the sequence ruler to separate nearby marks.
The downloadable viewer HTML works offline and the 3D PDF uses the active colour key.

For a coordinate-matched review, **Pocket geometry** compares the number assessed,
the number mapped, flagged residues, total outliers, median surprise and peak
residue for each pocket. Median pLDDT is shown when available. Click a pocket
track to outline its residues or **Inspect peak** to select its highest-surprise
residue. The pocket bars show unflagged, flagged and unavailable residues. The
flagged percentage uses assessed residues. Each overlapping pocket is summarised
independently from the full-model measurements.

The residue and pocket **TSV** downloads include both coordinate checksums and the
WhatRes version. The residue TSV retains author numbering, insertion codes, mmCIF
sequence labels and the status of every observed amino acid. The pocket TSV also
lists mapped and flagged sequence positions. With a different model file, inspect
its native residue geometry. A pocket summary requires the original review checksum
and an unambiguous amino-acid and Cα coordinate match.

#### What does “surprise” mean?

WhatRes measures how unusual a residue's local geometry is compared with
experimental structures. For a bond length, it compares the same amino acid
at a similar degree of burial. The reference median contributes 0. A measurement
at the 5th or 95th percentile contributes about 3.32. WhatRes adds the
contributions from the available measurements to give **geometry surprise** for
that residue. The number of measurements depends on the amino acid and the atoms
present. Read the total as a raw score. There is no fixed pass/fail mark for the
total.

An **outlier** is one measurement that crosses its reference threshold. With the
published settings, the ordinary measurements are flagged below the 1st or above
the 99th percentile. The Ramachandran check (`rama2D`) flags rare combinations
of the backbone torsion angles φ and ψ below the 2nd density percentile for that
amino acid. Several moderately unusual measurements can raise a residue's
surprise even when it has zero outliers. **Worst metric** identifies the
measurement that contributed most to that residue's total.

| Pocket table column | Meaning |
| --- | --- |
| Pocket / Rank | Pocket identifier and selection rank from the original review. Rank 1 is the first selected pocket. |
| Mapped / Assessed | Distinct residues mapped to the pocket / those with a usable geometry score. |
| Flagged residues / Flagged (%) | Assessed residues with at least one outlier, and that count as a percentage of assessed residues. |
| Total outliers | Number of individual outlier measurements across the pocket. One residue can contribute several. |
| Median surprise | Middle of the assessed residues' surprise totals. With an even count, average the middle two. |
| Peak residue / Peak surprise | Sequence position of the pocket residue with the highest total, and that total. A tie uses the lowest position. |
| Median pLDDT | Median local prediction confidence across pocket residues with a pLDDT value. Higher values on the 0–100 scale indicate greater confidence. |

For example, if 4 of 12 assessed residues are flagged, the flagged percentage
is 33.3%. If one of those four has two outliers and the other three have one
each, the pocket has five outlier measurements. Use **Inspect peak** to examine
the residue with the highest surprise. Realism and apparent resolution describe
the whole model. [WhatRes preprint by van der Kant et al. (2026)](https://doi.org/10.64898/2026.11.06.764824)
and [WhatRes v1.0.0 scoring implementation](https://github.com/Schymkowitz/WhatRes/blob/v1.0.0/whatres-features/pdb_quality_check_command.cpp).

Point at a table header or open **❓ Residue geometry help** or **❓ Pocket
geometry help** for the definitions. They are also searchable under **Glossary
→ WhatRes residue and pocket geometry**.

### Confidence on downloaded AlphaFold models

In **Protein feature browser → Linked structure and pockets**, retrieve the
full model from AlphaFold Database. The viewer displays a per-residue pLDDT
track, the mean across residues with a value, and coverage. **Colour trace by
pLDDT** switches between confidence colours and a neutral trace. Click a
residue to read its pLDDT. Domain, pocket and sequence highlights have their
own colours. The confidence display works with the AlphaFold download alone.

When the original file and Cα mapping match the review, the existing trace
and pocket tracks receive the downloaded confidence values. Otherwise, a
sequence-matched download appears as its own trace. Use **3D trace → Reviewed
model and pockets** to return to the pocket tracks.

### Download and score a HOG

1. Open **Structural comparison → HOG model comparison** and choose a root
   HOG. All listed canonical UniProt accessions are selected by default.
2. Select **Prepare Inspector ZIP for selected members**, then use
   **Download ZIP for manual Inspector upload** to save the available mmCIFs,
   any available PAE and the retrieval manifest.
3. Under **HOG geometry (WhatRes)**, select **Calculate WhatRes scores for
   prepared HOG models**. This uses the mmCIFs in the prepared ZIP. Keep the
   browser tab open while the app processes them.
4. Use **Download HOG WhatRes scores (TSV)** to save realism, apparent
   resolution, coordinate provenance and status for each requested accession.
   Missing downloads and failed scores have blank metric cells. The app shows
   the median of each metric across the models scored successfully.

The same workflow is available under **External links** after **Prepare models
for external tools**. Models require a canonical UniProt accession and
coordinates available in AlphaFold Database. For a HOG beyond the 1,000-model
ZIP limit, choose batches from the complete member list in **External links**.

van der Kant, R., Delgado Blanco, J., Serrano, L., Schymkowitz, J., & Rousseau, F.
(2026). *Realism and resolution: How AI-predicted protein structures differ
from experimental structures*. bioRxiv preprint.
[doi:10.64898/2026.11.06.764824](https://doi.org/10.64898/2026.11.06.764824)

### Optional local setup

Install WhatRes v1.0.0 on the machine running Streamlit. It requires a C++14
compiler, `make` and Python 3.11 or later. This release supplies the required
atom-parameter library for Linux x86-64 and both Mac architectures.

```bash
E3_WHATRES_DIR="$HOME/github_repos/WhatRes"
git clone --depth 1 --branch v1.0.0 https://github.com/Schymkowitz/WhatRes.git "$E3_WHATRES_DIR" &&
  make -C "$E3_WHATRES_DIR/whatres-features" &&
  conda run --name e3_python_app python -m venv "$E3_WHATRES_DIR/.venv" &&
  "$E3_WHATRES_DIR/.venv/bin/python" -m pip install -r "$E3_WHATRES_DIR/requirements.txt" &&
  (cd "$E3_WHATRES_DIR" && .venv/bin/python -m whatres.cli fetch-models) &&
  export E3_WHATRES_DIR
```

For an existing installation, export the checkout path again in the terminal
you use to launch Streamlit and restart the app.

```bash
export E3_WHATRES_DIR="$HOME/github_repos/WhatRes"
```

Scoring uses the first model in a coordinate file. mmCIF inputs must fit the
PDB format used by WhatRes. The TSV records the original and scored PDB
checksums and any out-of-fold note returned for a standard PDB ID filename.
[WhatRes v1.0.0](https://github.com/Schymkowitz/WhatRes/tree/v1.0.0)

## Protein research workbench (v0.19.1)

For selected DeepClust exports without a global database on your laptop, see
[DEEPCLUST_EXCHANGE.md](DEEPCLUST_EXCHANGE.md). Stage 3 → Protein research workbench
→ Discover → Import extracted cluster accepts the upstream tool's per-cluster
FASTA files. Extraction still requires a database holder; cloning its tool alone
does not provide remote sequence access. The official `SEQID/CLUSTERID` sequence
map schema is supported.

Stage 3 now includes a generic protein-family workbench: global DeepClust linking
and complete indexed retrieval, audited stricter subclusters, MAFFT/statistics,
JBrowse MSA, Alignment Viewer 2, Nightingale, self-hosted Auspice integration and
optional ESMFold/InterProScan/eggNOG jobs. The E3 input adapter is separate from the
generic engine, which also runs without an E3 resource.

See [PROTEIN_RESEARCH.md](PROTEIN_RESEARCH.md) for prerequisites, source schemas,
scientific limits, worker/service setup and a complete walkthrough. Configure a
writable sidecar using `config/protein_research.example.toml`, then add
`--research-config /absolute/path/research.toml` to your existing E3 launch command.
The DeepClust release and optional annotation/model databases are separate operator
installations; they are not downloaded automatically when installing the app.

## Interpretation boundary

These are computational recommendations. OrthoFinder membership, E3-domain
support, RNA expression, predicted cavities, pocket-region conservation and
US-align/TM-align agreement do not prove E3 activity, compound binding or
induced degradation.

## Release history

Version **0.22.1** makes search downloads visible beside their preparation
controls. After preparation, **Download ready** confirms the filename and size;
select the enabled download button to save the file to your computer. Search
results and linked group evidence have separate download controls, outside
collapsed previews. See [Search and complete downloads](docs/SEARCH_AND_DOWNLOADS.md).

Version **0.22.0** adds **🧬 DeepClust research**: prepare complete Top-200
E3 primary-group inputs, map through the mounted worker or existing SSH
connection, and retrieve chosen size-ranked external clusters. Refine with
adjustable mutual coverage, align subclusters, inspect JBrowse MSA with a
reviewed species tree, and compare proteins/species using hierarchical
heatmaps and species Venn diagrams. The shared **Protein feature browser**
adds recorded E3 domains in Nightingale and access to InterProScan,
eggNOG-mapper and ESMFold for selected/uploaded/pasted proteins. Install on
both ends of an SSH exchange and include the new SciPy dependency. See the
[DeepClust workbench guide](docs/DEEPCLUST_WORKBENCH.md) for setup and scope.

Version **0.21.5** includes **recorded pocket inspection files** in Protein
Imager preparation when the matching plant or human/plant review is configured.
Download separate protein/pocket mmCIFs and exact residue/score TSVs, then load
the matching protein and pocket files together. Protein Imager can colour or
style each pocket as a separate structure. An exact original-model checksum
and trace match are required for atom-level export; supply the original mmCIF
if the current download differs. Otherwise files are clearly marked `CA_only`:
these show pocket location but lack side chains and atomic surface detail.
See [the upload and pocket guide](docs/EXTERNAL_LINKS.md).

Version **0.21.4** adds **Prepare Protein Imager data** beside each relevant
link: External links, Ligandability, and the plant and human/plant structure
reviews. Choose a HOG or protein, prepare the files, download an individual
mmCIF or a HOG ZIP, then load its `.cif` files in Protein Imager. Selected
reviews supply their current group automatically. Preparation retrieves full
AlphaFold coordinate files without fetching unnecessary PAE data.

Version 0.21.3 makes **External links** a working HOG-based preparation page.
Choose a HOG, select proteins, open populated Mol*/AlphaFold/EMERALD links,
download an exact pair FASTA, or explicitly prepare selected-member models.
The prepared models can be downloaded as an Inspector ZIP or an individual
mmCIF for manual Protein Imager loading. Source, HOG and selection changes
invalidate prepared downloads. Existing links remain in place.

Version 0.21.2 adds **Protein Imager** to Ligandability and the selected
structure/pocket reviews. A shared **External links** page under Information
and Structural prioritisation lists the existing tools and explains their
required inputs. Pair-specific links and model-bundle preparation remain on
their existing pages. Protein Imager uses a manual upload of the retained
PDB/mmCIF model and manual pocket-residue selection; the link does not transfer
models or annotations. See [the external tools guide](docs/EXTERNAL_LINKS.md).

Version 0.21.1 restores **All results** under **Candidate discovery** and
keeps its **Search & results** shortcut. Both locations provide identical
complete downloads. Complete HOG/OG searches now open stored ranks and member
metadata directly; full evidence dossiers/counts are loaded on request and
cached while you inspect them. Timed spinners show work in progress. All results
defaults to the published candidate table, with joined previews/counts optional;
complete downloads always include every matching row and field.

Version **0.21.0** adds a top-level **🔎 Search & results** section. **Protein &
HOG search** searches the complete loaded resource, resolves proteins to their
recorded groups, shows original ranks with their source fields, and exports a
complete linked evidence dossier. **All results** now filters before preview
limiting and offers separate complete TSV/Excel downloads containing every
matching row and field, regardless of `--max-rows` or hidden preview columns.
See [Search and complete downloads](docs/SEARCH_AND_DOWNLOADS.md).

Version **0.20.0** refines the **Protein research workbench** with a Start here
page, a generic three-step workflow, optional E3 entry point, contextual
question-mark help, FASTA examples, a glossary and downloadable guidance.
Mapping-to-retrieval and result-to-analysis buttons carry exact selections
between pages. Jobs now explains status and next steps; technical JSON and logs
sit inside expanders. Optional model/annotation forms explain missing setup and
show only relevant controls. The installed research profile and existing jobs
remain compatible. See [the workbench guide](PROTEIN_RESEARCH.md).

Version 0.18.8 introduced the Streamlit companion's **C-terminal
conservation** page. It presents a compact selectable group summary, reviewed
taxonomy filters, species and sequence-coverage evidence, available E3/seed
annotations and independently filterable member detail. The orthology-first
screen retains the default of terminal asparagine (`N`) in at least 80% of
assessed plant members. Arabidopsis supports experimental follow-up and human
members remain a separate comparison. See the
[C-terminal review guide](docs/C_TERMINAL_CONSERVATION_REVIEW.md) for exact
denominators, taxon semantics and export scope.

Version 0.18.4 introduced an
easy-to-find **Within-HOG ranking** page, extended composable exact-taxon and
clade filters to reviewed input-specific taxonomy mappings, and compared
full-model with retained-core mean pLDDT in the reversible terminal-display
workflow. Unknown species remain explicitly unmapped.
