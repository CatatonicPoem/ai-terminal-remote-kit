#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "$root/.env" ]]; then
    printf 'Missing %s/.env. Run the installer first.\n' "$root" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
source "$root/.env"
set +a

python_bin="${AI_TERMINAL_PYTHON_BIN:-python3}"
exec "$python_bin" "$root/terminal_proxy.py"
