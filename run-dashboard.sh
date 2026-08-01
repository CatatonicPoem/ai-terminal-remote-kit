#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "$root/.env" ]]; then
    printf 'Missing %s/.env. Copy .env.example and configure it first.\n' "$root" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
source "$root/.env"
set +a

python_bin="${AI_TERMINAL_PYTHON_BIN:-}"
if [[ -z "$python_bin" ]]; then
    python_bin="$(command -v python3 || true)"
fi
if [[ ! -x "$python_bin" ]]; then
    printf 'python3 executable is unavailable.\n' >&2
    exit 1
fi

exec "$python_bin" "$root/dashboard.py"
