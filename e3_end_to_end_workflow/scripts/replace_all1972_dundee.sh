#!/usr/bin/env bash
# Replace the 2 December All-1972 build with the approved 37-entry catalogue.
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
project="${E3_PROJECT:-/gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac}"
repo="${E3_REPO:-$project/E3_project_draft}"
runs="${E3_RUNS:-$project/analysis/e3_end_to_end_runs}"
workflow="$repo/e3_end_to_end_workflow"
build="$workflow/scripts/rebuild_full_release_dundee.sh"
old_name=grant_aligned_all1972_cult_rnaseq_20261202
new_name=grant_aligned_all1972_domains37_rnaseq_20261203
controller=634817
old="$runs/$old_name"
new="$runs/$new_name"
control="$old/workflow_control"
config_dir="$runs/workflow_configs"
source_yaml="$config_dir/$old_name.yaml"
retired="$control/retired_shards_$controller"
helper="$workflow/src/e3workflow/dundee_replacement.py"
catalogue="$workflow/data/e3_domain_catalogue.tsv"
if [[ -f "$here/dundee_replacement.py" ]]; then
    helper="$here/dundee_replacement.py"
    catalogue="$here/e3_domain_catalogue.tsv"
fi
export E3_PROJECT="$project" E3_REPO="$repo" E3_RUNS="$runs"
export E3_RUN_NAME="$new_name" E3_NEW_CONFIG="$config_dir/$new_name.yaml"
export E3_BASE_CONFIG="$source_yaml"
export E3_BASELINE_DB="${E3_BASELINE_DB:-$runs/grant_aligned_corrected_expression_structural_all1972_v0_16_0_20260909/10_integrated_resource/duckdb/e3_integrated_resource.duckdb}"
conda_cmd=(conda run --no-capture-output --name "${E3_WORKFLOW_ENV:-e3_end_to_end_workflow}")
action="${1:-help}"
case "$action" in
    domains)
        exec "${conda_cmd[@]}" python "$helper" --action verify --config "$E3_NEW_CONFIG"
        ;;
    status|verify|resume)
        if [[ "$action" == verify ]]; then
            "${conda_cmd[@]}" python "$helper" --action verify --config "$E3_NEW_CONFIG"
        fi
        if [[ "$action" == resume ]]; then
            bash "$build" unlock
        fi
        exec bash "$build" "$action"
        ;;
    prepare|replace|purge-retired-shards) ;;
    help|-h|--help)
        printf 'Usage: bash %s {prepare|replace|status|domains|resume|verify|purge-retired-shards}\n' "$0"
        exit 0 ;;
    *) printf 'Unknown action %s\n' "$action" >&2; exit 2 ;;
esac
[[ -z "${SLURM_JOB_ID:-}" && -f "$source_yaml" && -f "$helper" && -f "$build" ]] || {
    printf 'Run on the Dundee login node with the December configuration and workflow installed.\n' >&2
    exit 1
}
mkdir -p -- "$config_dir"
exec 7>>"$config_dir/$new_name.replacement.lock"
flock --nonblock 7 || { printf 'Another replacement operation is running.\n' >&2; exit 1; }
if [[ "$action" == purge-retired-shards ]]; then
    [[ -s "$new/workflow_control/controller.slurm.tsv" && -s "$E3_NEW_CONFIG" &&
       -s "$config_dir/$new_name.inputs/receipt.json" && ! -L "$old" && ! -L "$control" &&
       ! -L "$retired" ]] || { printf 'Cannot identify the retired shard directory.\n' >&2; exit 1; }
    for stage in 09_ligandability 09b_structural_alignment; do
        if [[ -d "$retired/$stage" && ! -L "$retired/$stage" ]]; then
            printf 'Removing retired %s shards from %s\n' "$stage" "$retired"
            rm -rf --one-file-system -- "$retired/$stage"
        fi
    done
    exit 0
fi
"${conda_cmd[@]}" python "$helper" --action prepare --config "$source_yaml" \
    --output "$E3_NEW_CONFIG" --catalogue "$catalogue" \
    --expression-threads "${E3_EXPRESSION_THREADS:-8}" \
    --expression-memory-mb "${E3_EXPRESSION_MEMORY_MB:-256000}" \
    --expression-runtime-minutes "${E3_EXPRESSION_RUNTIME_MINUTES:-1440}"
[[ "$action" == replace ]] || exit 0
for tool in squeue scancel sbatch; do
    command -v "$tool" >/dev/null
done
user_name="$(id -un)"
queued="$(squeue --noheader --user "$user_name" --name "e3ctl_$new_name" --format='%i|%T')"
if [[ -s "$new/workflow_control/controller.slurm.tsv" || -n "$queued" ]]; then
    printf 'Replacement submission already recorded or queued. Use status or resume.\n%s\n' "$queued"
    bash "$build" status
    exit 0
fi
[[ -f "$control/controller.slurm.tsv" && ! -L "$old" && ! -L "$control" ]] || {
    printf 'Missing or unexpected old controller directory %s\n' "$control" >&2
    exit 1
}
actual_old="$("${conda_cmd[@]}" e3-workflow run-root --config "$source_yaml")"
actual_new="$("${conda_cmd[@]}" e3-workflow run-root --config "$E3_NEW_CONFIG")"
[[ "$actual_old" -ef "$old" && "$(dirname -- "$actual_new")" -ef "$runs" &&
   "${actual_new##*/}" == "$new_name" ]] || {
    printf 'The prepared configurations refer to unexpected run directories.\n' >&2; exit 1
}
for setting in "${E3_MAX_JOBS:-150}" "${E3_EXPRESSION_THREADS:-8}" \
    "${E3_EXPRESSION_MEMORY_MB:-256000}" "${E3_EXPRESSION_RUNTIME_MINUTES:-1440}"; do
    [[ "$setting" =~ ^[1-9][0-9]*$ ]] || { printf 'Invalid resource budget.\n' >&2; exit 2; }
done
"${conda_cmd[@]}" e3-workflow diagnose-install --source-root "$workflow" --require-source-match
cd -- "$workflow"
exec 8>>"$control/controller_submission.lock"
flock --nonblock 8 || { printf 'Old controller submission is in progress.\n' >&2; exit 1; }
if command -v sacct >/dev/null; then
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    timeout 20 sacct -X -j "$controller,637956,637957,637959,637960,637961" \
        --format=JobID,JobName%48,State,ExitCode,Elapsed > "$control/before_replacement_$stamp.txt" ||
        printf 'Slurm accounting is unavailable. Checking the live queue.\n' >&2
fi
"${conda_cmd[@]}" python "$helper" --action stop --config "$source_yaml" --workflow "$workflow" \
    --controller-id "$controller"
exec 9>>"$control/controller.lock"
flock --nonblock 9 || { printf 'Old controller lock is still held. Retry replace.\n' >&2; exit 1; }
for lock in .snakemake/locks/*.output.lock; do
    [[ -f "$lock" ]] || continue
    while IFS= read -r item || [[ -n "$item" ]]; do
        [[ -z "$item" || "$item" == "$actual_old/"* ]] || {
            printf 'Another run owns a Snakemake output lock for %s\n' "$item" >&2; exit 1
        }
    done < "$lock"
done
"${conda_cmd[@]}" snakemake --snakefile "$workflow/workflow/Snakefile" \
    --configfile "$source_yaml" --cores 1 --unlock
bash "$build" plan
bash "$build" submit
[[ -s "$new/workflow_control/controller.slurm.tsv" ]] || {
    printf 'Submission metadata unavailable. Inspect squeue before retrying.\n' >&2; exit 1
}
for stage in 09_ligandability 09b_structural_alignment; do
    shards="$old/.work_cache/$stage"
    if [[ -d "$shards" && ! -e "$old/$stage/stage_manifest.json" && ! -L "$shards" &&
          ! -L "$old/.work_cache" && ! -L "$retired" && ! -e "$retired/$stage" ]]; then
        mkdir -p -- "$retired"
        mv -- "$shards" "$retired/$stage"
        printf 'Retired partial shards at %s/%s\n' "$retired" "$stage"
    fi
done
bash "$build" status
