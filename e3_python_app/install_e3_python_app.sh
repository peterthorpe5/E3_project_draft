#!/usr/bin/env bash
# Install into the selected interpreter and validate the exact checkout.
set -Eeuo pipefail
# Prevent another checkout's editable metadata from contaminating this pip check.
unset PYTHONPATH
app_dir="$(cd -- "$(dirname -- "$0")" && pwd -P)"
interpreter="python"
package="$app_dir"
check_only="false"
while (( $# )); do
    case "$1" in
        --python) interpreter="$2"; shift 2 ;;
        --dev) package="$app_dir[dev]"; shift ;;
        --check-only) check_only="true"; shift ;;
        --help|-h)
            printf '%s\n' 'Usage: install_e3_python_app.sh [--python PATH] [--dev] [--check-only]'
            exit 0 ;;
        *) printf 'Unknown option: %s\n' "$1" >&2; exit 2 ;;
    esac
done
if [[ "$check_only" == "false" ]]; then
    "$interpreter" -m pip install --editable "$package"
fi
"$interpreter" -m pip check
"$interpreter" "$app_dir/src/e3app/dependencies.py" --strict
printf 'E3 Python dependencies verified.\n'
