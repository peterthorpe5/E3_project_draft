# Rebuilding the All-1972 E3 resource on Dundee

The app reads published scores and expression tables. Correcting the biochemical catalogue changes those results when the workflow regenerates them. Keep the existing All-1972 configuration, DuckDB and review bundles in place. Use a new run directory and keep the inputs from the original cluster installation accessible.

## Required inputs

- The production All-1972 YAML from the run whose ranking you wish to compare, plus its Stage 10 integrated DuckDB for the before/after report. The September run in the example uses `grant_aligned_corrected_expression_structural_all1972_v0_16_0_20260909.yaml`.
- The source files and earlier workflow stages named by that YAML. These include OrthoFinder membership, discovery evidence and the InterPro annotation cache or its manifest. The fresh run inherits its early-stage reuse settings.
- The Expression Atlas resource manifest with its readable expression matrix Parquets and wide sample metadata Parquets. The prepare step checks included files. The expression stage enforces the workflow's normal input checks. A summary of context counts alone cannot reconstruct tissue names.
- The installed Dundee workflow, ligandability and structural-alignment environments and the alignment executables selected in the source YAML. The review extension reads the new plant stages. The full resource uses every group selected by the All-1972 configuration. The default portable human/plant review covers the top 200 and retains any review limit explicitly set in that configuration.

## Prepare, submit and verify

The repository launcher is `e3_end_to_end_workflow/scripts/rebuild_full_release_dundee.sh`. The update bundle also includes a copy called `DUNDEE_REBUILD.sh`. Its defaults use the GPFS project, the September configuration, account and partition from the supplied Dundee launcher. Set `E3_BASE_CONFIG`, `E3_ATLAS_MANIFEST` or `E3_BASELINE_DB` in your shell for different source paths. Use the original non-LoL September configuration to compare with the case report. Selecting the October LoL-align configuration reproduces a different scientific baseline.

On Dundee, update the repository from main after the patch has been published and install the corrected workflow in its existing environment. From a shell with conda available, run the supplied rebuild script with `prepare`, `plan`, then `submit`. The plan uses the existing Slurm profile with a dry run. A successful submission gives a controller job ID. Use `status` to inspect it and `verify` after it completes. The wrapper in the bundle contains the exact commands and also supports `resume` after a recoverable interruption.

Preparation writes a new immutable YAML next to the source. It targets the updated domain catalogue and regenerates domains, RNA-seq, the shortlist, pocket calculations, structural comparison, integration and app hand-off. Established scoring weights and structural cut-offs are inherited from the source. Stage 07 must deliver `tables/candidate_expression_context_summary.parquet`. Stage 10 checks for measured values with mapped tissue labels, correct CULT classification and consistent group identities. The separate verification against the original DuckDB inventories all tables, their columns and counts. Inspect any count changes outside the expected recalculated evidence.

Verification writes `qc/full_release_comparison.tsv` and `qc/full_release_rank_changes.tsv` beneath the new run directory. The second TSV pairs group IDs, previous and corrected ranks, domain and expression denominators, and pre-structure, structural and final scores. Use the new run's `10_integrated_resource/duckdb/e3_integrated_resource.duckdb` together with its `human_plant_structural_extension/plant_pocket_review` and `human_plant_structural_extension/pocket_review` directories when updating the app. The integrated context table travels inside the DuckDB. Raw Atlas drill-down additionally needs the optional Atlas DuckDB and its referenced Parquets on the app host.

Sites using the workflow without the bundle can run the same preparation and acceptance checks directly:

```bash
python -m e3workflow.full_release prepare \
  --source "$E3_BASE_CONFIG" --output "$E3_NEW_CONFIG" --run-name "$E3_RUN_NAME" \
  --catalogue "$E3_REPO/e3_end_to_end_workflow/data/e3_domain_catalogue.tsv" \
  --expression-manifest "$E3_ATLAS_MANIFEST" --with-human-review

python -m e3workflow.full_release audit \
  --database "$E3_NEW_DB" --baseline-database "$E3_BASELINE_DB" \
  --report "$E3_RUN_DIR/qc/full_release_comparison.tsv" \
  --rank-changes "$E3_RUN_DIR/qc/full_release_rank_changes.tsv"
```

The standalone audit also checks that Q5E916 receives CULT credit in its member rows and that the corresponding HOG has at least one domain-supported species.

A failed audit names the missing evidence. Check the input manifest and the corresponding scientific stage before selecting the new release in the app. Observed zeros are valid RNA-seq values. Missing or ambiguous identifier mappings and missing tissue labels remain visible as separate states.
