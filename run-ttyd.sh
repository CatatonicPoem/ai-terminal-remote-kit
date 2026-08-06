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

ttyd_bin="${AI_TERMINAL_TTYD_BIN:-}"
if [[ -z "$ttyd_bin" ]]; then
    ttyd_bin="$(command -v ttyd || true)"
fi
if [[ ! -x "$ttyd_bin" ]]; then
    printf 'ttyd executable is unavailable.\n' >&2
    exit 1
fi
exec "$ttyd_bin" \
    --interface 127.0.0.1 \
    --port 7681 \
    --writable \
    --check-origin \
    --url-arg \
    --base-path /terminal \
    --ping-interval 10 \
    --client-option fontSize=14 \
    --client-option customGlyphs=false \
    --client-option titleFixed=AI-Terminal \
    --client-option disableLeaveAlert=true \
    "$root/attach-session"
