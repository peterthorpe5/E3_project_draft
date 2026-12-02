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
atlas="${E3_ATLAS_MANIFEST:-$project/analysis/expression_atlas_rebuild_v0_5_1_20260804/manifests/e3_workflow_expression_resources.tsv}"
workflow="$repo/e3_end_to_end_workflow"
environment="${E3_WORKFLOW_ENV:-e3_end_to_end_workflow}"
account="${E3_SLURM_ACCOUNT:-barton}"
partition="${E3_SLURM_PARTITION:-barton}"
conda_cmd=(conda run --no-capture-output --name "$environment")

case "${1:-help}" in
  prepare)
    "${conda_cmd[@]}" python -m pip install --no-deps --editable "$workflow"
    "${conda_cmd[@]}" python -m e3workflow.full_release prepare \
      --source "$source_config" --output "$new_config" --run-name "$run_name" \
      --catalogue "$workflow/data/e3_domain_catalogue.tsv" \
      --expression-manifest "$atlas" --with-human-review
    ;;
  plan)
    "${conda_cmd[@]}" bash "$workflow/run_e3_end_to_end.sh" --config "$new_config" \
      --profile slurm --dry-run --account "$account" --partition "$partition" \
      --max-jobs "${E3_MAX_JOBS:-50}" -- --slurm-status-command sacct
    ;;
  submit|resume)
    bash "$repo/run_e3_pipeline.sh" --config "$new_config" --mode slurm \
      --controller-account "$account" --controller-partition "$partition" \
      --controller-qos "${E3_CONTROLLER_QOS:-4week}" \
      --controller-runtime "${E3_CONTROLLER_RUNTIME:-28-00:00:00}" \
      --conda-environment "$environment" --account "$account" --partition "$partition" \
      --max-jobs "${E3_MAX_JOBS:-50}" --resume -- --slurm-status-command sacct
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
      --database "$new_db" --baseline-database "$old_db" \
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
    printf 'Usage: bash %s {prepare|plan|submit|resume|status|verify}\n' "$0"
    ;;
  *)
    printf 'Unknown action: %s\n' "$1" >&2
    exit 2
    ;;
esac
