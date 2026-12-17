# E3 end-to-end workflow

See [recover missing RNA-seq measurements](../E3_EXPRESSION_AND_MEDOIDS.md)
for an additive Stage 07 manifest. The expression summary retains the total
context count and records `tpm_context_count` as the denominator for TPM support.
FPKM-only measurements have no TPM call.

Version `0.17.0` adds configurable LoL-align comparisons alongside or in place of TM-align,
including both plant-only and human/plant structural tasks. See
[LoL-align configuration, installation and score interpretation](docs/LOLALIGN.md).
The [release validation record](docs/LOLALIGN_VALIDATION_v0_17_0_20261027.md) documents
the real-tool checks and component quality gates.

This package is the orchestration and evidence-integration layer above the existing E3 project
packages. Snakemake controls dependencies; each component package remains responsible for its
detailed scientific analysis, while the master package enforces shared manifests, missing-data
semantics, scoring, provenance, reporting and application hand-off.

Version `0.16.2` makes Stage 10 publish every configuration-declared named
Top-N review shortlist, so a required Top-50 release is independent of the
canonical `final_candidate_limit`. It also reports the effective Snakemake
Slurm status command rather than always labelling it as `squeue`. Version
`0.16.1` ensures that pocket-conservation alignments use only exact,
identity-validated FASTA coordinates. Model positions that are outside the
prepared sequence, disagree with its residue identity or cannot otherwise be
mapped remain explicit in the coordinate audit and are excluded from sequence
conservation without terminating unrelated groups. Version `0.16.0` added the
restartable human-and-plant structural extension while retaining the completed
plant analysis as an immutable comparison baseline.

The workflow supports five explicit production strategies:

- **reviewed reuse** for the current grant analysis: reuse checksum-bound Discovery/candidate,
  OrthoFinder 2.5.5, Expression Atlas and ligandability results, then rebuild every join, ranking,
  conserved-pocket comparison, report and application resource;
- **structural completion** for the grant decision: import the completed pre-structure stages from
  an immutable parent run, select one auditable representative per target species and evolutionary
  group, scatter ligandability and US-align/TM-align jobs, and publish an ordered, configurable
  top-review Excel/HTML scorecard without silently changing the reviewed rank;
- **Milestone-1 sensitivity closure**: preserve the stringent rank-one result while comparing
  each reference pocket with the top five member pockets, require both aligners to support the
  same alternative pocket, publish gate scenarios and expose the ordered top 50 for review; and
- **fresh scalable execution** for a future, larger proteome panel: prepare an arbitrary manifest
  of proteomes and run configured component adapters under the same output contracts; and
- **human-and-plant structural extension**: select exact human members of the
  same root HOGs, compute only missing human AlphaFold/FPocket/P2Rank evidence,
  preserve each established plant reference and publish a separate combined
  3D/pocket/alignment review bundle without rewriting plant conclusions.

Every enabled stage declares an `evidence_mode` (`validate`, `prepare`, `reuse`, `download`,
`derive` or `generate`). Reports and manifests therefore distinguish reused evidence from newly
computed evidence. Per-stage threads, memory and runtime are configuration values rather than fixed
species-count assumptions. Detailed resource measurements, stage HTML reports and the consolidated
full-run HTML report are produced automatically. An optional US-align/TM-align stage adds direct
three-dimensional pocket-position and local-residue conservation tests, a graphical scientific
report and an offline interactive alignment browser without making that evidence mandatory for
development runs.

The package Conda environment now installs both Snakemake 9 and OrthoFinder 2.5.5. A separately
prepared OrthoFinder environment is neither used nor required for fresh workflow runs.

The complete fourteen-stage DAG, manifests, atomic publication, local/Slurm profiles and synthetic
end-to-end test remain in place. The reusable current-study template contains the reviewed paths
already known to the project and fails closed only for the ligandability resource manifest that
must be built from the retained result roots. The future fresh template uses explicit
`CHANGE_ME` adapter paths and never treats a placeholder as a default.

Schema version 2 adds a central `tools` mapping for external executables, reviewed versions, Conda
environments and scalar component parameters. Stage argv templates use named values such as
`{tool_orthofinder_search_threads}`. The resolved tool registry is recorded in stage provenance.
The `prepare-sweep` and `compare-sweep` commands create immutable threshold experiments and
tab-separated sensitivity summaries. The repository-root `run_e3_pipeline_fresh.sh` rejects
previous-analysis authorities and submits the complete generation DAG through a Slurm-owned
controller.

Workflow v0.17.1 credits the cereblon CULT domain as substrate-receptor evidence. A separate full-release build regenerates the group ranks and tissue-level RNA-seq evidence and compares the release with its predecessor. [Dundee instructions](docs/FULL_RELEASE_DUNDEE.md)

For an interrupted Dundee All-1972 rebuild, v0.17.2 can unlock the existing run and retry the expression worker with more memory. The full-release launcher can submit up to 150 independent jobs. [Recover the Dundee run](docs/FULL_RELEASE_DUNDEE.md#recover-an-interrupted-run)

## How to start

The 3 December All-1972 release used 37 E3 domain entries and counted zero-TPM
measurements as positive. Workflow v0.17.4 supports a new sibling run with a positive
expression cutoff. [Dundee RNA-seq correction](docs/FULL_RELEASE_DUNDEE.md#correct-the-december-rna-seq-cutoff)

Workflow v0.17.3 introduced the 37-entry catalogue. [Historical domain rebuild](docs/DUNDEE_DOMAINS37.md)

For a future complete run, add an enabled `human_plant_extension` section to
the normal immutable workflow YAML and launch the repository as usual:

```bash
./run_e3_pipeline.sh \
    --config e3_end_to_end_workflow/config/my_complete_run.yaml \
    --mode slurm \
    --max-jobs 50 \
    --resume
```

The normal final target then depends on Stage 11 and on the separate
human-and-plant review manifest. No second manual command is required. The
extension reads the Stage 05 exact group-member sequences and reuses the newly
completed plant stages from that same run.

To extend an already completed plant release without rerunning it, copy
`config/human_plant_structural_extension.example.yaml`, set its immutable parent
configuration and a new output root, dry-run it, then submit its controller:

```bash
./run_human_plant_structural_extension.sh \
    --config config/my_human_plant_extension.yaml \
    --profile slurm \
    --max-jobs 50 \
    --dry-run

./submit_human_plant_extension_slurm.sh \
    --config config/my_human_plant_extension.yaml \
    --max-jobs 50 \
    --account barton \
    --partition general \
    --controller-log-dir /path/to/durable/workflow_logs
```

The second command returns after Slurm accepts the controller and is safe after
logout. Completed checksum-matching human accessions and combined group jobs are
reused on restart; the parent plant release is read-only. The extension output
contains both a refreshed reporting-only `plant_pocket_review` bundle and the
combined `pocket_review` bundle. Rebuilding the plant bundle copies the existing
alignment-derived viewers and does not rerun structural calculations.

For the grant structural-completion run, use the supplied immutable
`config/grant_aligned_structural_completion_top20_v0_10_0_20260728.cluster.yaml`.
It imports checksum-validated Stages 02-08 from the completed v0.9.7 parent,
selects at most 600 auditable primary structures across the top 50 distinct
evolutionary groups, and scatters four-core ligandability and structural jobs.
Submit with `--max-jobs 100`. The existing parent run is read-only and the new
results are written under the separate
`grant_aligned_structural_completion_top20_v0_10_0_20260728` run name.

Normal cluster use submits the Snakemake controller itself as a small Slurm job:

```bash
cd /home/pthorpe001/data/2026_E3_protac/E3_project_draft/e3_end_to_end_workflow
conda activate e3_end_to_end_workflow

./submit_e3_controller_slurm.sh \
    --config config/my_immutable_run.yaml \
    --max-jobs 50 \
    --account barton \
    --partition general \
    --resume
```

The command returns as soon as Slurm accepts the controller. The terminal can close immediately.
The controller uses one CPU and 4 GB by default, holds the per-run lock and submits the
stage-specific scientific jobs through the Snakemake Slurm executor. It runs through
`conda run`, so it does not depend on interactive `conda activate` state surviving inside the batch
shell. The default controller walltime is three days and can be changed with
`--controller-runtime`; it must cover the complete orchestration period.

Check it later with:

```bash
./submit_e3_controller_slurm.sh --config config/my_immutable_run.yaml --status
squeue -u "${USER}"
tail -F /path/reported/by/the/submission/command.log
```

For a workstation without Slurm, use the local profile:

```bash
./run_e3_end_to_end.sh \
    --config config/my_immutable_run.yaml \
    --profile local \
    --threads 8 \
    --resume
```

The local command stays in the foreground and uses the supplied total CPU budget. Closing that
terminal stops the controller, so use the Slurm-controller mode on the Dundee cluster.

`submit_e3_end_to_end.sh` remains as a legacy alternative for sites that permit a detached
login-node controller. It is no longer the recommended Dundee mode.

All launchers verify that the active `e3-workflow` command imports this exact source tree before
they validate or submit a run. This prevents an older editable install from silently executing
against a newer checkout.

To migrate an older controller that was started inside an interactive `srun` or through the legacy
login-node launcher, stop that controller cleanly first and allow Snakemake to account for its
submitted children. Check `squeue -u "${USER}"` and do not launch a replacement while stage jobs
belonging to that invocation remain active. Resume the same immutable configuration through
`submit_e3_controller_slurm.sh --resume`; complete checksum-valid stages are reused and incomplete
staging directories are not accepted as completed work.

Resuming an interrupted analysis and upgrading its scientific schema are different operations. The
same immutable YAML/run name is appropriate for completing the original analysis. To obtain newly
declared tables or altered scientific methods, create a new versioned run YAML/name or perform an
explicitly documented forced-stage migration; never silently rewrite the old run configuration.

Before the first submission, create an immutable run YAML:

1. For the reviewed 60-proteome `Results_Feb26` analysis, copy
   `config/grant_aligned_reuse.cluster.template.yaml`.
2. For a new larger proteome panel, copy `config/production.cluster.template.yaml`.
3. Set a new `run.name`; never reuse a name for a biologically different input panel.
4. Review `run.project_root` and `run.output_root`.
5. Replace every applicable `CHANGE_ME` input and component-adapter path.
6. For a fresh panel, add any number of rows to the proteome and orthology species manifests and
   review the target/mandatory species lists. Species are not hard-coded in the runner.
7. Review each stage's `threads`, `memory_mb` and `runtime_minutes`.
8. Leave `09b_structural_alignment` disabled for an orchestration test or when a group lacks
   sufficient compatible models. Enable it only after installing `e3_structural_alignment`.
9. Leave `09c_computational_chemistry` disabled unless the open-source chemistry package and its
   reviewed component YAML have been installed. Disabled is the default and does not block Stage 10.
10. Keep `analysis.structural_alignment.use_for_prioritisation: false` until the selected 3D
   thresholds have been reviewed on a multi-structure result.
11. To include human-and-plant structural evidence in a future complete run,
    enable `human_plant_extension` and give it a separate output root. Leave it
    disabled when only the plant analysis is required.
12. Validate and dry-run:

```bash
e3-workflow validate --config config/my_immutable_run.yaml
e3-workflow plan --config config/my_immutable_run.yaml --human
./submit_e3_controller_slurm.sh \
    --config config/my_immutable_run.yaml \
    --dry-run
```

Both cluster launchers share the same per-run lock. The Slurm launcher additionally records the
controller job in `workflow_control/controller.slurm.tsv`. Duplicate prevention uses `squeue`
only: an active controller blocks submission, an absent or terminal prior controller permits a
safe resume, and a failed or unrecognised scheduler query fails closed. The optional `sacct`
lookup is used only for bounded historical enrichment by `--status`; accounting availability
cannot block a new controller submission. The static `MinJobAge` compatibility check is
advisory when `scontrol` is unavailable, while any successfully observed value below 120 seconds
still blocks submission. The foreground `run_e3_end_to_end.sh` remains available for local tests
and diagnostics.

## DAG and package ownership

| Stage | Owner | Publication contract |
|---|---|---|
| `00_inputs` | master workflow | branch-aware, checksummed controlled-input inventory |
| `01_prepared_proteomes` | native master adapter | validated, isolated species/FASTA inventory |
| `02_discovery` | `e3_discovery_engine` | reused authority or fresh DIAMOND/DeepClust resource |
| `03_candidate_evidence` | `e3_source_to_parquet_seed` | reused or fresh candidate evidence authority |
| `04_orthofinder` | OrthoFinder 2.5.5 | reviewed archive reuse or fresh isolated result |
| `05_orthology` | `e3_orthology_integration` | run-specific group IDs, membership and candidate-group sequences |
| `06_domains` | native download/cache adapter | InterPro/Pfam hits and tri-state domain evidence |
| `07_expression` | native Expression Atlas adapter | selected-group mapping, evidence-state summary and tissue/sample context |
| `08_shortlist_gate` | native prioritisation | scored candidates, structural accessions and review template |
| `09_ligandability` | native reuse/conservation adapter | best pockets, pocket-region conservation and validated FASTA coordinates |
| `09b_structural_alignment` | `e3_structural_alignment` | optional US-align/TM-align pocket-position/conservation tests and interactive HTML |
| `09c_computational_chemistry` | `e3_structure_guided_chemistry` | optional residue-derived pharmacophores and open-fragment compatibility priorities; no FMOPhore, FrAncestor or AlphaFold3 execution |
| `10_integrated_resource` | native release assembler | complete DuckDB, candidate master Parquet, final TSV/Parquet and scientific HTML |
| `11_app_ready` | native hand-off | Python/Shiny configuration and release manifest |
| post-`11_app_ready` human-and-plant extension | master workflow plus structural packages | exact human HOG sequences, missing human structure/pocket work, reference-preserving combined superpositions and a separate app-ready review bundle |

DeepClust clusters and OrthoFinder groups remain different concepts. OrthoFinder labels are scoped
to a run. Final candidate records expose both the DeepClust cluster ID and the OrthoFinder
orthogroup/hierarchical-group IDs. Stage 05 also publishes a candidate-relevant group-member
sequence table, making every associated protein sequence retrievable without exporting unrelated
proteomes. The computational shortlist controls expensive structural analysis; it is a transparent
recommendation for human review, not a pre-existing signed approval falsely represented as evidence.

## Integrated resource and application sources

Stage 10 publishes three complementary decision and application resources:

- `duckdb/e3_integrated_resource.duckdb` contains every normalised result
  relation, including one-to-many OrthoFinder members and sequences, domain
  hits, expression mappings, pockets, FASTA coordinates and structural residue
  matches.
- `final_results/final_evolutionary_candidate_prioritisation.parquet` is the
  definitive one-row-per-evolutionary-group decision table.
- `tables/e3_candidate_master_results.parquet` contains one wide row per
  candidate/DeepClust cluster. It is a portable compatibility summary combining
  prioritisation, pre-structure metrics, prefixed discovery-evidence fields and
  useful detailed-relation counts.

The evolutionary-group table is the final group-level decision authority. The
cluster-level master Parquet remains useful for portable discovery review, but
does not replace either that table or the detailed DuckDB: forcing multiple
members, pockets and residues into one flat row would either duplicate records
or discard evidence.

Both the R Shiny and Python reporters can open:

1. the integrated DuckDB, which is the production default;
2. the candidate master Parquet alone; or
3. a current workflow run directory, in which case all non-superseded Parquets
   are discovered and queried lazily.

Stage 11 writes ready-to-use configuration examples for the DuckDB and
master-Parquet modes.

## Missing evidence policy

Missing coverage is allowed and is never silently converted to a biological failure.

- Domain evidence is `SUPPORTED`, `ANNOTATED_NO_CATALOGUED_E3_DOMAIN`, or
  `ANNOTATION_UNAVAILABLE`. Only the second state is a true annotated negative.
- Expression evidence distinguishes mapped support, limited/zero measurements, mapping failure and
  unavailable species resources.
- Structural evidence distinguishes a completed prediction below threshold from a protein with no
  available model or pocket result. Same-position support and local pocket-residue conservation are
  reported separately.
- Fractions use only species for which the relevant evidence could actually be assessed; separate
  completeness fields expose the missing denominator.

Stage 06 does not require a local InterProScan or Pfam HMM installation. It retrieves bounded
InterPro/Pfam annotation JSON for the accessions in the selected orthology groups, caches every
terminal response and can later run entirely from a checksum manifest. This makes the current reuse
analysis economical and lets a larger future run populate the same shared cache incrementally.

## Concurrent execution model

After controlled input preparation, Snakemake can submit fresh Discovery Engine and OrthoFinder
branches together. Candidate evidence waits for Discovery; orthology integration waits for both
candidate evidence and OrthoFinder. Domain and expression mapping then interrogate the complete
members of the selected run-specific groups before joining at prioritisation. Reuse stages can
replace either fresh branch without changing the downstream contracts.

This is concurrency between stages. Each component package remains responsible for safe
multithreading within its own stage. The structural package runs independent pairwise US-align and
TM-align comparisons concurrently up to its stage thread allocation. Each completed comparison is
also available as a rotatable, zoomable offline HTML view with both pocket residue sets marked.

## Install and prove the installation

```bash
cd e3_end_to_end_workflow
conda env create --file environment.yml
conda activate e3_end_to_end_workflow
python -m pip install --no-deps --editable .
e3-workflow diagnose-install \
    --source-root "$(pwd)" \
    --require-source-match
./run_e3_end_to_end.sh --check-install
./run_tests.sh
./run_e3_end_to_end.sh --dry-run
```

When replacing an older editable install, use:

```bash
conda run --name e3_end_to_end_workflow \
    python -m pip install \
    --no-deps \
    --force-reinstall \
    --editable "$(pwd)"
```

Running `./run_e3_end_to_end.sh --version` reports both the source release and the command resolved
from `PATH`; it no longer prints a hard-coded value that can conceal an older installation.

The environment pins OrthoFinder exactly because its output contract is part of the scientific
provenance. Recreate the environment from `environment.yml`; do not borrow `orthofinder` from a
different activated environment.

## OrthoFinder version policy

The OrthoFinder version is fixed across the inherited reference and new workflow runs:

- The inherited `Results_Feb26` result remains a frozen OrthoFinder 2.5.5 reference. It is never
  overwritten or extended.
- New isolated end-to-end runs use exactly OrthoFinder 2.5.5 from this package environment. This
  matches the boss-approved version, preserves the project-reviewed phylogeny that was preferred
  over the version-3 result, and follows the input contract already validated by
  `e3_orthology_integration`. This is a dataset-specific project decision rather than a claim that
  version 2 is universally more accurate than version 3.

Stage 04 requires both `Orthogroups/Orthogroups.tsv` and the version-2 root hierarchical grouping at
`Phylogenetic_Hierarchical_Orthogroups/N0.tsv`. Run-specific identifiers must not be merged with
identifiers from `Results_Feb26` merely because their labels look similar. Adding species creates a
new, separately versioned complete-proteome analysis rather than modifying the inherited result.

The committed synthetic configuration uses two tiny, visibly synthetic FASTAs and runs all stages.
Its outputs contain `TEST DATA ONLY` and are never production eligible.

## Production preparation

For the current reviewed-results analysis, copy
`config/grant_aligned_reuse.cluster.template.yaml` to an immutable run-specific YAML. Build the
Expression Atlas and ligandability manifests with the supplied CLI commands, keep the existing
OrthoFinder archive read-only, and validate the configuration. For a larger future analysis, copy
`config/production.cluster.template.yaml`, add any number of proteome rows/species and configure the
fresh component adapter argument vectors. Commands are YAML argv lists rather than shell strings.

Both modes use the same validation and submission interface:

```bash
e3-workflow validate --config /path/to/run.yaml
e3-workflow plan --config /path/to/run.yaml
./run_e3_end_to_end.sh --config /path/to/run.yaml --profile local --dry-run
./submit_e3_controller_slurm.sh \
    --config /path/to/run.yaml \
    --max-jobs 50 \
    --resume
```

The Slurm profile defaults to account `barton`, partition `general`. Stage-specific threads, memory
and runtime are declared in the YAML, with profile values used only as fallbacks. The fresh template
permits up to 32 threads and 180 GB for expensive components, while the current reuse stages request
substantially less. A production stage without an explicit command or a documented native
implementation is rejected at configuration load time. Every stage runs under
`.staging`, records file and console logs plus SHA-256 checksums, and is moved to its formal
directory only after its declared output contract passes.

`config/five_proteome_orthofinder.cluster.yaml` remains a bounded fresh-OrthoFinder demonstration.
It is not the current grant analysis and does not supersede the reviewed 60-proteome
`Results_Feb26` authority.

See [docs/EVIDENCE_MODES_AND_SCALING.md](docs/EVIDENCE_MODES_AND_SCALING.md) for the evidence-state,
reuse and larger-panel contracts.

## Benchmarking and resource provenance

Benchmarking is automatic for every full run; no separate profiling command is required. Multiple
scopes are retained:

- the stage monitor samples the stage process tree while its scientific command and output
  validation run;
- runner timestamps cover the broader stage orchestration through checksum inventory; and
- Slurm accounting, when available, independently describes the complete scheduled job.

Each stage publishes `benchmark/stage_resource_usage.tsv`, a matching JSON record and a compressed
`stage_resource_timeseries.tsv.gz`. The final aggregation rule writes run-wide outputs under
`benchmark_summary/`, including a one-row-per-stage comparison, whole-workflow metrics and optional raw
Slurm accounting records. CPU time, wall time, allocation efficiency, peak RSS/VMS, process and
thread counts, I/O counters, context switches, requested resources, output sizes and execution
context are retained where the operating system exposes them.

Set the sampling and accounting policy in the run YAML:

```yaml
benchmarking:
  sample_interval_seconds: 5.0
  collect_slurm_accounting: true
```

Measurements from a failed stage are retained under `failed/`. Slurm accounting is best-effort:
an unavailable or delayed `sacct` service is recorded in `slurm_accounting_status.tsv` but does not
invalidate successful process-tree measurements. See [docs/BENCHMARKING.md](docs/BENCHMARKING.md)
for field definitions and interpretation limits.

## Verbose HTML reports

Every successfully published stage contains:

```text
<run_root>/<stage>/report/stage_report.html
```

The report is generated after declared outputs validate and before atomic stage publication. It is
then included in the stage manifest's checksum inventory. Each stage report contains:

- what the stage did, why it was needed, the supported interpretation and an explicit scientific
  limitation;
- direct input paths, byte sizes and SHA-256 checksums;
- the exact external argument vector, or the named internal implementation;
- start/finish state, declared output validation and links to stage/tool logs;
- measured wall time, CPU, peak RSS/VMS, I/O, processes, threads, scheduler context and embedded
  CPU/RAM time-series graphics;
- declared-output sizes, checksums and evidence-based summaries; and
- bounded result previews for TSV/TSV.GZ, FASTA, Parquet, DuckDB, SQLite, JSON and text outputs.

Large data authorities are never embedded into HTML. TSV and FASTA files are inspected by streaming;
Parquet and database files are queried read-only. Preview rows and columns are bounded by the YAML:

```yaml
reporting:
  preview_rows: 10
  max_table_columns: 12
  max_chart_items: 20
```

After all thirteen stages and the benchmark aggregate complete, Snakemake publishes:

```text
<run_root>/reports/e3_workflow_summary.html
<run_root>/reports/report_manifest.json
<run_root>/reports/report_complete.tsv
```

The consolidated report includes the controlled inputs, full shell-to-Snakemake invocation history,
per-stage commands and summaries, workflow metrics, inline stage-comparison graphics and links to
every detailed stage report. It is self-contained HTML5 with embedded CSS/SVG and therefore remains
readable when copied away from the cluster, although links to the original result files naturally
require the run directory to remain together. A partial `--stop-after` run has reports for every
completed stage but does not claim a complete-run report.

When stage `09b_structural_alignment` is enabled, its specialised outputs are:

```text
09b_structural_alignment/structural_alignment/
├── reports/structural_alignment_summary.html
├── interactive/structural_alignment_browser.html
└── interactive/pairs/<tool>/<group>/<reference>__<member>.html
```

The first file is the scientific overview with SVG graphics, thresholds, versions, checksums,
group/pair evidence and residue correspondences. The browser links to one offline interactive
C-alpha superposition per US-align/TM-align result, with reference and member pockets marked
separately.

See [docs/REPORTING.md](docs/REPORTING.md) for the complete reporting contract and interpretation
rules.

## Restart behaviour

Normal Snakemake targets, `--rerun-incomplete`, checksum-bearing stage manifests and persistent stage
control tokens provide the restart boundary. Completed work is reused only when the configured
inputs and outputs remain valid. Completed-job metadata is dropped after success because the
configuration digest, control tokens and checksummed manifests are the workflow's authoritative
restart records; an interrupted job remains marked incomplete.

The profiles set `drop-metadata: true`, so Snakemake does not retain completed-job metadata after
successful jobs. After the complete default target succeeds, the wrapper also clears incomplete
markers for every declared, successfully published output. This narrow compatibility step addresses
a Snakemake 9 multi-output timing edge case; it runs only after the full DAG succeeds and tolerates
the expected "metadata was not present" return because completed metadata has already been dropped.
It never runs after a partial target or a failed/interrupted DAG. Checksummed manifests and control
tokens remain the restart authority.

Use named controls rather than deleting outputs:

```bash
./run_e3_end_to_end.sh --config /path/to/run.yaml --profile slurm --resume
./run_e3_end_to_end.sh --config /path/to/run.yaml --profile slurm \
    --start-at 04_orthofinder --stop-after 05_orthology
./run_e3_end_to_end.sh --config /path/to/run.yaml --profile slurm \
    --force-stage 07_expression
```

`--start-at` refreshes the selected stage control token and propagates the rerun through the DAG. It
does not bypass missing or invalid prerequisites. Existing stage directories are moved under
`superseded` when a rerun is published. Failed staging directories are retained under `failed`.

## Known-E3 evidence resource

The production seed evidence is a deterministic derivative of the discovery engine's authoritative
`prepared_inputs/known_e3_seeds.tsv`. It retains the accession, E3 category, GO evidence flags,
organism, taxon, sequence MD5 and source-row provenance without storing the full sequence-bearing
51 MB table in Git.

Build it on the cluster from the workflow package root:

```bash
e3-workflow build-seed-evidence \
    --source /home/pthorpe001/data/2026_E3_protac/e3_discovery_engine_results/full_onekp_plus_v0_1_14_20260715_100551/prepared_inputs/known_e3_seeds.tsv \
    --output data/known_e3_seed_evidence.tsv.gz
```

The command also writes `data/known_e3_seed_evidence.provenance.tsv`. Existing outputs are protected;
use `--force` only when intentionally rebuilding them from a reviewed source.

The seed archives and provenance sidecars committed in `data/` are controlled inputs. Workflow
upgrades must preserve them byte-for-byte; a run stages and checksums them but never rewrites them.
