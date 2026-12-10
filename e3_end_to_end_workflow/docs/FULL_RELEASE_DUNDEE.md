# Rebuilding the All-1972 E3 resource on Dundee

## Correct the December RNA-seq cutoff

The 3 December v0.17.3 build inherited a cutoff of zero. Stage 07 used an inclusive comparison.
All 32,981,864 measured context rows qualified, including 13,566,332 exact zeroes. These rows
include observations repeated across discovery clusters. All 86 selected experiments used TPM.
Broad support required at least half the measured contexts for a uniquely mapped member.

Start a sibling run from the completed December configuration. The example selects at least
0.5 TPM in each context, the project's earlier corrected-expression setting. The generic workflow
prefers TPM within an experiment and records any FPKM fallback in the original units. A measured
zero counts in the breadth denominator. Missing and ambiguous expression mappings remain unknown.

On the Dundee login node, after pulling and installing v0.17.4, run these commands in one shell.
For another cutoff, set both a new run name and its numerical value.

```bash
cd /gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac/E3_project_draft
export E3_RUNS="$PWD/../analysis/e3_end_to_end_runs"
E3_PREVIOUS=grant_aligned_all1972_domains37_rnaseq_20261203
export E3_BASE_CONFIG="$E3_RUNS/workflow_configs/$E3_PREVIOUS.yaml"
export E3_DOMAIN_CATALOGUE="$E3_RUNS/workflow_configs/$E3_PREVIOUS.inputs/catalogue.tsv"
export E3_RUN_NAME=grant_aligned_all1972_domains37_rnaseq_tpm0p5_20261208
export E3_MINIMUM_EXPRESSION_VALUE=0.5
export E3_NEW_CONFIG="$E3_RUNS/workflow_configs/$E3_RUN_NAME.yaml"
export E3_BASELINE_DB="$E3_RUNS/$E3_PREVIOUS/10_integrated_resource/duckdb/e3_integrated_resource.duckdb"
export E3_MAX_JOBS=150
E3_BUILD=e3_end_to_end_workflow/scripts/rebuild_full_release_dundee.sh
bash "$E3_BUILD" prepare && bash "$E3_BUILD" plan && bash "$E3_BUILD" submit
```

The new configuration reuses the Atlas inputs specified in the source YAML, derives Stage 07
and rebuilds the shortlist, integrated rankings and review bundles. Inspect the controller with
`bash "$E3_BUILD" status`. After completion, run `bash "$E3_BUILD" verify` with the same
settings. Verify the cutoff and breadth in `07_expression/qc/expression_validation.tsv`, check
for zero flag disagreements in `qc/full_release_comparison.tsv` and use
`qc/full_release_rank_changes.tsv` to compare final ranks with the December source release.

For the 3 December rebuild using all 37 accepted domain accessions, use the [expanded catalogue and replacement build](DUNDEE_DOMAINS37.md). The recovery procedure below applies to the earlier 2 December configuration.

The app reads published scores and expression tables. Correcting the biochemical catalogue changes those results when the workflow regenerates them. Keep the existing All-1972 configuration, DuckDB and review bundles in place. Use a new run directory and keep the inputs from the original cluster installation accessible.

## Recover an interrupted run

The 2 December All-1972 run stopped in `07_expression`. Slurm recorded an out-of-memory kill for the Python worker in step `634747.0` after 18 minutes 28 seconds. The worker had requested 16000 MB and two CPU threads. The last retained application log records DuckDB setup. The operation running when Slurm killed the process is unknown.

Once workflow v0.17.2 is on `main`, run the following commands on a Dundee login node. The launcher defaults to the existing `grant_aligned_all1972_cult_rnaseq_20261202.yaml`. Its digest is recorded in the upstream manifests, so use that same file for this recovery.

```bash
cd /gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac/E3_project_draft
git switch main && git pull --ff-only origin main &&
  conda run --name e3_end_to_end_workflow python -m pip install --no-deps --editable ./e3_end_to_end_workflow
```

```bash
E3_BUILD="$PWD/e3_end_to_end_workflow/scripts/rebuild_full_release_dundee.sh"
export E3_MAX_JOBS=150 E3_EXPRESSION_THREADS=8
export E3_EXPRESSION_MEMORY_MB=256000 E3_EXPRESSION_RUNTIME_MINUTES=1440
bash "$E3_BUILD" unlock && bash "$E3_BUILD" plan && bash "$E3_BUILD" resume
```

`unlock` invokes Snakemake in the controller’s working directory. It checks the controller and submission locks, the user’s active Slurm jobs in that directory and the run paths in Snakemake’s output locks before releasing them. A failed check stops the three-command sequence. `plan` is a dry run. `resume` requests one new controller and lets Snakemake reuse completed stages. Reserve `prepare` for a fresh run with a new name.

| Setting | Default | Scope |
| --- | ---: | --- |
| `E3_MAX_JOBS` | 150 | Upper bound on simultaneous scientific jobs for this controller. The DAG, partition and account limits determine how many run. |
| `E3_EXPRESSION_MEMORY_MB` | 256000 | Slurm memory requested by the single Stage 07 worker. DuckDB sets its internal memory limit to 192000 MB at this allocation and can spill into the stage directory. |
| `E3_EXPRESSION_THREADS` | 8 | CPU threads for Stage 07 and its DuckDB connection. |
| `E3_EXPRESSION_RUNTIME_MINUTES` | 1440 | Stage 07 wall time in minutes, equivalent to 24 hours. |

The existing YAML may display its original 16000 MB budget in the configuration summary. The dry run must show `run_expression`, `--allocated-threads 8` and `--allocated-memory-mb 256000` in the rendered expression job when using the defaults. The higher job limit takes effect when independent pocket and alignment jobs become ready. Each of those jobs uses its own configured resources.

Check the controller and the live worker log from the same shell.

```bash
bash "$E3_BUILD" status
E3_RUN="/gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac/analysis/e3_end_to_end_runs/grant_aligned_all1972_cult_rnaseq_20261202"
tail -n 35 "$E3_RUN/workflow_logs/07_expression.snakemake.log"
```

After the worker starts, look for the new requested resources and DuckDB limit in that log. After the entire run completes, `bash "$E3_BUILD" verify` checks the release, the two review bundles and the rank comparison with the earlier All-1972 database.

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

## Compare a proposed domain catalogue before a full build

Once Stage 06 has published its Parquets, compare a candidate catalogue on the same annotations. Point `--config` at the run that produced the Parquets and choose a new output directory outside that run. The audit can run while Stage 07 is active. It uses two DuckDB threads and requires no Atlas data or network access.

```bash
cd /gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac/E3_project_draft
E3_RUNS="$(dirname "$PWD")/analysis/e3_end_to_end_runs"
E3_DECEMBER=grant_aligned_all1972_cult_rnaseq_20261202
E3_CONFIG="$E3_RUNS/workflow_configs/$E3_DECEMBER.yaml"
E3_PILOT="$PWD/e3_end_to_end_workflow/data/e3_domain_catalogue_pilot_20261203.tsv"
E3_AUDIT="$E3_RUNS/catalogue_audits/${E3_DECEMBER}_pilot_20261203"
conda run --no-capture-output --name e3_end_to_end_workflow \
  python -m e3workflow.domain_catalogue_audit \
  --config "$E3_CONFIG" --catalogue "$E3_PILOT" --output-dir "$E3_AUDIT"
```

`member_changes.tsv` lists changes of status with their matching accessions. `species_support.tsv` retains all target species present in each group and the number of assessed proteins. In `group_support.tsv`, each row is a discovery cluster plus its primary HOG or orthogroup. One HOG can have several contributing discovery clusters. The two gate columns refer to the domain criterion alone. An empty fraction denotes zero assessed species. `inputs.tsv` records the input paths and SHA-256 digests.

For a fresh sibling run with the same source settings, set `E3_BASE_CONFIG` to the source YAML, `E3_RUN_NAME` to an unused name and `E3_NEW_CONFIG` to its matching new YAML path. Set `E3_DOMAIN_CATALOGUE` to the accepted catalogue before calling the launcher's `prepare`, `plan` and `submit` commands. The default catalogue is `data/e3_domain_catalogue.tsv`. The launcher inherits the Atlas manifest from an explicitly selected source YAML. Set `E3_ATLAS_MANIFEST` to choose a different one. See the [catalogue review](DOMAIN_CATALOGUE_REVIEW_20261203.md) and [accession decisions](domain_catalogue_decisions_20261203.tsv).
