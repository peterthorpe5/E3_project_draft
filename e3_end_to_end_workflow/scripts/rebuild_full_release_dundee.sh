#!/usr/bin/env bash
# Build and verify a fresh All-1972 plant release and its portable review bundles.
set -euo pipefail

project="${E3_PROJECT:-/gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac}"
repo="${E3_REPO:-$project/E3_project_draft}"
runs="${E3_RUNS:-$project/analysis/e3_end_to_end_runs}"
source_name=grant_aligned_corrected_expression_structural_all1972_v0_16_0_20260909
source_config="${E3_BASE_CONFIG:-$runs/workflow_configs/$source_name.yaml}"
run_name="${E3_RUN_NAME:-grant_aligned_all1972_cult_rnaseq_20261202}"
new_config="${E3_NEW_CONFIG:-$(dirname "$source_config")/$run_name.yaml}"
atlas="${E3_ATLAS_MANIFEST:-}"
if [[ -z "$atlas" && -z "${E3_BASE_CONFIG:-}" ]]; then
  atlas="$project/analysis/expression_atlas_rebuild_v0_5_1_20260804/manifests/e3_workflow_expression_resources.tsv"
fi
workflow="$repo/e3_end_to_end_workflow"
catalogue="${E3_DOMAIN_CATALOGUE:-$workflow/data/e3_domain_catalogue.tsv}"
environment="${E3_WORKFLOW_ENV:-e3_end_to_end_workflow}"
account="${E3_SLURM_ACCOUNT:-barton}"
partition="${E3_SLURM_PARTITION:-barton}"
conda_cmd=(conda run --no-capture-output --name "$environment")
max_jobs="${E3_MAX_JOBS:-150}"
expression_memory="${E3_EXPRESSION_MEMORY_MB:-256000}"
expression_threads="${E3_EXPRESSION_THREADS:-8}"
expression_runtime="${E3_EXPRESSION_RUNTIME_MINUTES:-1440}"
case "${1:-help}" in
  prepare|plan|submit|resume)
    for setting in max_jobs expression_memory expression_threads expression_runtime; do
      if [[ ! "${!setting}" =~ ^[1-9][0-9]*$ ]]; then
        printf 'Expected a positive integer for %s, received %s\n' "$setting" "${!setting}" >&2
        exit 2
      fi
    done
    printf 'Dundee job limit %s. Stage 07 requests %s threads, %s MB and %s minutes.\n' \
      "$max_jobs" "$expression_threads" "$expression_memory" "$expression_runtime"
    ;;
esac
scheduler_args=(--slurm-status-command sacct --set-threads "run_expression=$expression_threads"
  --set-resources "run_expression:mem_mb=$expression_memory" "run_expression:runtime=$expression_runtime")

case "${1:-help}" in
  prepare)
    expression_args=()
    if [[ -n "$atlas" ]]; then
      expression_args+=(--expression-manifest "$atlas")
    fi
    if [[ -n "${E3_MINIMUM_EXPRESSION_VALUE:-}" ]]; then
      expression_args+=(--minimum-expression-value "$E3_MINIMUM_EXPRESSION_VALUE")
    fi
    "${conda_cmd[@]}" python -m pip install --no-deps --editable "$workflow"
    "${conda_cmd[@]}" python -m e3workflow.full_release prepare \
      --source "$source_config" --output "$new_config" --run-name "$run_name" \
      --catalogue "$catalogue" \
      --with-human-review \
      --expression-threads "$expression_threads" --expression-memory-mb "$expression_memory" \
      --expression-runtime-minutes "$expression_runtime" ${expression_args[@]+"${expression_args[@]}"}
    ;;
  unlock)
    cd -- "$workflow"
    run_dir="$("${conda_cmd[@]}" e3-workflow run-root --config "$new_config")"
    control="$run_dir/workflow_control"
    [[ -n "$run_dir" && -d "$control" ]] || { printf 'No existing run at %s\n' "$run_dir" >&2; exit 1; }
    exec 8>>"$control/controller_submission.lock" 9>>"$control/controller.lock"
    if ! flock --nonblock 8 || ! flock --nonblock 9; then
      printf 'A controller is active or being submitted for %s\n' "$run_dir" >&2
      exit 1
    fi
    queue="$(squeue --noheader --user "$(id -un)" --states=PD,R,CG,CF,S,ST --format='%i|%Z')"
    while IFS='|' read -r job workdir; do
      if [[ -n "$workdir" && "$workdir" -ef "$PWD" ]]; then
        printf 'Slurm job %s still uses %s. Check it before unlocking.\n' "$job" "$PWD" >&2
        exit 1
      fi
    done <<< "$queue"
    # Snakemake unlocks the working directory shared by the controllers.
    for lock in .snakemake/locks/*.output.lock; do
      [[ -f "$lock" ]] || continue
      while IFS= read -r output || [[ -n "$output" ]]; do
        if [[ -n "$output" && "$output" != "$run_dir/"* ]]; then
          printf 'Another run has a lock in %s for %s\n' "$PWD" "$output" >&2
          exit 1
        fi
      done < "$lock"
    done
    "${conda_cmd[@]}" snakemake --snakefile "$workflow/workflow/Snakefile" \
      --configfile "$new_config" --cores 1 --unlock
    ;;
  plan)
    cd -- "$workflow"
    # Snakemake dry runs default to one local core. Render each remote worker at its own size.
    "${conda_cmd[@]}" bash "$workflow/run_e3_end_to_end.sh" --config "$new_config" \
      --profile slurm --dry-run --account "$account" --partition "$partition" \
      --max-jobs "$max_jobs" -- --cores 2147483647 "${scheduler_args[@]}"
    ;;
  submit|resume)
    bash "$repo/run_e3_pipeline.sh" --config "$new_config" --mode slurm \
      --controller-account "$account" --controller-partition "$partition" \
      --controller-qos "${E3_CONTROLLER_QOS:-4week}" \
      --controller-runtime "${E3_CONTROLLER_RUNTIME:-28-00:00:00}" \
      --conda-environment "$environment" --account "$account" --partition "$partition" \
      --max-jobs "$max_jobs" --resume -- "${scheduler_args[@]}"
    ;;
  status)
    bash "$repo/run_e3_pipeline.sh" --config "$new_config" --mode slurm --status
    ;;
  verify)
    new_dir="$("${conda_cmd[@]}" e3-workflow run-root --config "$new_config")"
    if [[ -n "${E3_BASELINE_DB:-}" ]]; then
      old_db="$E3_BASELINE_DB"
    else
      old_dir="$("${conda_cmd[@]}" e3-workflow run-root --config "$source_config")"
      old_db="$old_dir/10_integrated_resource/duckdb/e3_integrated_resource.duckdb"
    fi
    new_db="$new_dir/10_integrated_resource/duckdb/e3_integrated_resource.duckdb"
    review_dir="$new_dir/human_plant_structural_extension"
    "${conda_cmd[@]}" python -m e3workflow.full_release audit \
      --database "$new_db" --baseline-database "$old_db" --expression-config "$new_config" \
      --report "$new_dir/qc/full_release_comparison.tsv" \
      --rank-changes "$new_dir/qc/full_release_rank_changes.tsv"
    for manifest in "$new_dir/11_app_ready/stage_manifest.json" \
      "$review_dir/plant_pocket_review/provenance/run_manifest.json" \
      "$review_dir/pocket_review/provenance/run_manifest.json"; do
      [[ -s "$manifest" ]] || { printf 'Missing release manifest: %s\n' "$manifest" >&2; exit 1; }
    done
    printf 'Verified database: %s\nPlant review: %s\nHuman and plant review: %s\nRank comparison: %s\n' \
      "$new_db" "$review_dir/plant_pocket_review" "$review_dir/pocket_review" \
      "$new_dir/qc/full_release_rank_changes.tsv"
    ;;
  help|-h|--help)
    printf 'Usage: bash %s {prepare|unlock|plan|submit|resume|status|verify}\n' "$0"
    printf 'Dundee defaults: 150 jobs, with 8 threads, 256000 MB and 1440 minutes for Stage 07.\n'
    ;;
  *)
    printf 'Unknown action: %s\n' "$1" >&2
    exit 2
    ;;
esac
