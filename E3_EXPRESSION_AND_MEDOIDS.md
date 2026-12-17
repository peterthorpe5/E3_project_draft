# RNA-seq recovery and HOG medoids

## Which member should I look at?

Open **Within-HOG member ranking** in the E3 Python app. Expand **Which proteins were chosen and why? • Sequence medoid**. The table identifies each choice and the DuckDB relation that records it, where available. A blank or absent assignment means the release does not provide that information.

| Question | Which selection answers it? |
| --- | --- |
| How was the HOG found? | The lead discovery cluster is the best ranked contributing cluster. Its seed protein(s) are recorded separately. A 1KP cluster label can differ from a seed accession. |
| Which member represents one plant in the structural screen? | Selection favours plausible length (75–135% of the median of per-species maxima), reviewed status, seed membership, mapping and then length and identifier. |
| Which model fixes the 3D alignment? | Read the fixed reference from the alignment evidence. Automatic selection favours confidence, predictor agreement, pocket mapping fraction, pocket pLDDT, druggability and then accession. A supplied or inherited reference may take precedence. For manual external pairs the first chosen structure is fixed. |
| Which protein should I inspect first? | Assessed members rank first, followed by druggability, mapping, pocket pLDDT and predictor agreement. Species and ID resolve remaining ties. |
| Which sequence is most central? | **Calculate whole-HOG medoid** minimises summed sequence distance. Every member contributes equally, including paralogues. The result is independent of the filters, pocket scores and TPM. |

The update corrects two status tests in representative selection. Older code could treat `unreviewed` as reviewed and `NOT_MAPPED` as mapped. Previously published selections remain in their own release. Recalculate the relevant selection and downstream structural stages when comparing a new run with an older one.

## Compute medoids from the stored proteins

Use the app's Python environment in the repository root. Install the updated app and restart the existing launcher. Replace the example paths with the release and **new** output names you want.

```bash
bash e3_python_app/install_e3_python_app.sh --dev
DB="$HOME/Downloads/release.duckdb"
e3-hog-medoids --database "$DB" --hog N0.HOG0006943 --output "$HOME/Downloads/medoid_6943.tsv"
e3-hog-medoids --database "$DB" --all --output "$HOME/Downloads/medoids_all_root_hogs.tsv"
```

The read-only export takes membership from `hierarchical_membership`. It checks sequences in the available `orthology_group_member_sequences` and `candidate_group_member_sequences` relations against species and original member ID. The batch option visits all N0.HOG groups in the membership inventory. A group with missing or conflicting sequences is marked `INCOMPLETE` with the reason. Use a release with its member sequences to obtain a whole-group result. The app offers a per-member distance TSV. The batch TSV contains every tied medoid plus incomplete groups.

Each substitution, insertion and deletion costs one. For each pair the global amino-acid edit distance is divided by the longer sequence length. This controls for length and avoids a choice of substitution matrix or alignment reference. It measures sequence differences, including changes at the termini. It is not a phylogenetic distance or a measure of structural quality. We compare distinct sequences once and weight the sums by their multiplicities. Mean distance divides by the number of other members. A singleton has distance zero. Ties use absolute and relative tolerance of 1e-13. The UI defers groups with over 100,000 distinct sequence pairs to the batch command, which scales quadratically.

### Calculate percentage identity from a MAFFT alignment

Choose **MAFFT aligned identity** in the app or add `--metric identity`. The original edit distance remains the default. Install the MAFFT executable in the app environment to enable the alignment option.

```bash
e3-hog-medoids --database "$DB" --hog N0.HOG0006943 --metric identity \
    --output "$HOME/Downloads/identity_6943.zip"
e3-hog-medoids --database "$DB" --all --metric identity \
    --output "$HOME/Downloads/identity_medoids.tsv"
```

MAFFT runs with `--amino --auto --thread 1 --inputorder` on all members sorted by species and original ID. The program checks that the returned ungapped sequences and IDs are unchanged. For each pair, count only alignment columns where both residues belong to ACDEFGHIKLMNPQRSTVWY. If M residues match among C comparable columns, identity is 100 × M/C percent. The distance is 1 − M/C. Any pair with C = 0 makes the result incomplete.

Minimising summed distance is equivalent to maximising mean identity to the other members. All pairs carry equal weight, so a fragment can have high identity over a short overlap. The ZIP provides the exact alignment, member identities, matched and comparable residue counts for every pair and the method. The all-HOG option realigns each complete HOG separately and can take substantial time. Use a TSV for batch runs.

## Recover RNA-seq evidence

### Where the measurements come from

The main RNA-seq search reads the attached E3 release. The additional lookup checks a selected set of processed plant RNA-seq studies. It does not search every public experiment. Expand **Which studies and gene references are available?** to see the catalogue, species and links to the original data files. The study table after a run lists only the matrices checked for that lookup. Each row shows the number of matched genes and measured gene–context pairs. A measured zero contributes to these counts. A study with no match provides no evidence of expression or absence.

| Resource | Role in recovery |
| --- | --- |
| EMBL-EBI Expression Atlas | Baseline RNA-seq TPM matrices and assay-group labels. Use the reported median for each group. |
| NCBI Gene Expression Omnibus (GEO) | Study-specific processed TPM tables. Use replicate medians for each sampled condition. |
| UniProtKB, Ensembl Plants, TAIR and Gramene | Protein sequences and cross-references for assigning the correct plant gene. They contribute no TPM values. |
| Archived Ensembl Plants peptide FASTA | Exact protein-to-gene matching for study annotation versions in barley, Medicago and poplar. |

The example Medicago lookup uses the Mt4.0 peptide file to match proteins. Its expression values come from GSE118893 and GSE155682. A missing peptide file means the link could not be checked.

### In the app

Open **RNA-seq → Protein, HOG or gene → HOG / OG**. Enter an exact root HOG and select **Find RNA-seq evidence**. Expand **Find missing TPM for this HOG**. Tick **Allow public downloads for this lookup** or leave it unticked to work offline. Select **Find missing TPM**. Download the evidence ZIP for the study accessions, labelled measurements, gene links, source hashes and import files.

Offline is the default. The panel shows the cache directory on the computer running Streamlit. An incomplete cache identifies the first file needed. **Download missing files and retry once** authorises that request only. To stay offline, supply a populated cache with matching study files and the exact UniProtKB accession batch. If you change the cache location in the environment, restart the app from that terminal.

The recovery panel reports just the additional studies. A successful lookup also updates the species counts, tissue measurements, mapping, member summaries, browse table, complete expression downloads and both expression heatmaps in this Streamlit session. The `tpm_origin` column marks each original or recovered record. Recovered rows appear first in bounded previews. The complete expression export includes both sources. The separate recovery ZIP contains only the lookup evidence. The raw Atlas database, published ranks and the underlying release remain unchanged.

The latest HOG is selected in **Heatmap & volcano → Expression heatmap** with TPM and the expression context selected. Choose **Protein accession** under **Heatmap rows** to see individual members. For the group median, each gene contributes once per study and assay group even if several proteins share a locus. The same gene can appear on multiple accession rows. Hover over cells to see the study and source. A blank means missing evidence. A zero is an observed measurement. Use the species selector or tissue context to narrow wide plots.

Recoveries for different HOGs can be compared in one session. Repeating a lookup replaces its previous result. **Clear recovered TPM** restores the original release view. Starting a new session also clears these temporary results. The verified input cache remains available for future lookups. To make the changes permanent for the whole team, review the recovered studies and rebuild Stage 07 and its downstream stages as described below.

The normal source checkout finds the sibling downloader automatically. On a standalone installation set `E3_TPM_DOWNLOADER` to the updated `expression_downloader/inst/python` directory. Set `E3_TPM_CACHE` before launch to use a cache other than `~/.cache/e3/tpm`.

Online lookups send public accession IDs in batches of up to 50 to UniProtKB. Matrices and reference files come from EMBL-EBI and NCBI. The database stays local. The app limits a request to 1,000 distinct gaps. Use the batch downloader for larger groups.

### From a DuckDB, including a whole release

Run from the repository root on the host that can read the original Stage 07 manifest and all its files. Replace the example paths. Use `--hog N0.HOG0006943` in place of `--all` for one group. Choose a new output directory for every invocation. Omit `--fetch-public` for a verified cache only. Omit `--input-manifest` for a standalone lookup.

```bash
python -m pip install duckdb pyarrow openpyxl
OLD="/path/to/e3_workflow_expression_resources.tsv"
DB="/path/to/release.duckdb"
NEW="/path/to/analysis/expression_recovery_01"
CACHE="/path/to/analysis/tpm_cache"
python expression_downloader/inst/python/recover_missing_tpm.py \
    --database "$DB" --all --cache-dir "$CACHE" --fetch-public \
    --input-manifest "$OLD" --output-dir "$NEW"
```

Inspect `recovery.tsv`, `members.tsv`, `contexts.tsv`, `sources_used.tsv` and `run.json`. With the original manifest supplied, the **combined workflow manifest** is `$NEW/supplement/expression_manifest.tsv`. It retains absolute references to the original resources and relative references to the supplement. Keep both sets in place. Existing species-study combinations are retained to avoid double counting. Use a single complete batch against the original manifest. Repeatedly appending one-HOG subsets from the same study can retain only the first subset. Check partial or metadata-only studies separately.

The inventory deduplicates species-accession pairs across candidate root HOGs present in expression or evolutionary ranking tables. It includes members omitted from earlier summaries. A specific HOG can be searched directly. Explicit ambiguities and measured TPM records remain protected. Existing unique gene IDs are reused for members lacking TPM, including FPKM-only evidence.

The bundled catalogue covers 11 Atlas experiments and four GEO series across the 12 target plants and moss. Add baseline Atlas experiments via paired `atlas` and `groups` rows in a copy of `expression_downloader/inst/extdata/baseline_tpm.tsv` supplied with `--catalogue`. Supply peptide references as `protein_reference` rows. Every public file is pinned by SHA-256. Additional GEO layouts need a validated parser. Biological contexts include malting, photoperiod treatments and induced hairy roots. Review which studies to include before extending a baseline-only analysis.

For species with reference proteomes, the full UniProt peptide must match a single gene in the corresponding annotation release. The reviewed poplar revision is pinned to species, accession, sequence digest and reference digest. In other species direct Ensembl Plants gene IDs and Arabidopsis TAIR loci take priority. Gramene gene IDs are used when these are absent. Multiple competing genes at the same priority stay unresolved. There is no transfer of a paralogue's expression to an unknown member.

Atlas cells use the middle of the ordered five-number summary. GEO records use replicate medians. The preview calls broad expression at ≥0.5 TPM in at least half of measured contexts. A workflow rebuild uses the configured positive cut-offs. `tpm_context_count` gives the support denominator. `context_count` retains all measured contexts. FPKM remains available for inspection, with no call against a TPM threshold.

### Import a saved result without a new lookup

Set `EVIDENCE` to a directory containing the extracted `run.json` and its tables. The following alternative import writes the combined manifest directly in the chosen directory.

```bash
EVIDENCE="$HOME/Downloads/E3_update_v3/example/recovery"
python expression_downloader/inst/python/supplement_expression.py \
    --input-manifest "$OLD" --output-dir "${NEW}_import" --evidence-dir "$EVIDENCE"
```

Use `${NEW}_import/expression_manifest.tsv` for this import. For a separate identifier-only pass the same script accepts `--database "$DB" --cache-dir "$CACHE" --fetch-uniprot` and optionally `--references references.tsv`. The TSV columns are species, path and sha256. Supply the verified full peptide FASTA for each listed species. This mode supplies links for the existing matrices and does not retrieve new expression studies.

### Integrate and verify

1. In a copy of the production YAML, set `inputs.expression_manifest` to the chosen new `expression_manifest.tsv`. Set a fresh run name and preserve the original release. Follow the existing workflow instructions for valid upstream reuse. A fresh run needs its inputs and prerequisite stages.
2. Run Stage 07 and its downstream stages including the integration and release build. Do not reuse a completed expression stage from the old manifest. Start with a dry run. Use the same expression threshold when comparing releases.
3. Compare `mapping_audit.tsv` with the new Stage 07 mapping evidence and `candidate_expression_summary`. A `LINKED` record confirms a gene identifier. A measured call additionally needs a matrix row and the intended unit. Compare TPM with TPM. Older FPKM resources retain their original units. The identifier search does not fetch new RNA-seq experiments by itself.
4. Check `verified_gene_absent_from_matrix`, `no_expression_partition_for_species` and ambiguous assignments separately. Missing evidence is unknown. A measured zero only describes the sampled contexts. A measured gene does not identify a translated protein isoform.

Stage 07 uses the additional species represented in expression partitions. The configured target species for scoring remain unchanged. Verified same-species links are matched only to exact gene IDs. Conflicting verified assignments abort the run, even if only one candidate occurs in the expression table. Lower-priority aliases cannot substitute for a verified gene missing from that table.

## Quality checks

Run each command in its corresponding development environment. The application and workflow provide `requirements-dev.txt`. For the downloader install DuckDB, PyArrow, openpyxl, coverage, pycodestyle and pydocstyle along with its normal dependencies. Install Snakemake for the workflow's full synthetic test and Node for the app's JavaScript tests.

```bash
bash expression_downloader/inst/scripts/09_run_python_tests.sh
bash e3_end_to_end_workflow/run_tests.sh
bash e3_python_app/run_tests.sh
```

Each Python suite measures lines and branches and requires coverage above 95%. Use the expression manifest and batch output audits to evaluate recovery on a new database. The example group alone cannot establish a recovery rate for other HOGs.
