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

exec /usr/bin/python3 "$root/dashboard.py"

