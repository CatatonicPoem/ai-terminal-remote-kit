#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
data_dir="${AI_DECK_WARP_DATA_DIR:-$HOME/.local/share/ai-deck/warp}"
bin_dir="${AI_DECK_WARP_BIN_DIR:-$HOME/.local/bin}"
workflow_dir="${AI_DECK_WARP_WORKFLOW_DIR:-$HOME/.warp/workflows}"
installed_helper="$data_dir/ai-deck-warp"
command_link="$bin_dir/ai-deck-warp"
workflow_file="$workflow_dir/ai-deck.yaml"
marker="# Managed by AI Deck Warp integration"

if [[ "$(uname -s)" != "Darwin" ]]; then
    printf 'The optional Warp integration currently supports macOS only.\n' >&2
    exit 1
fi
if [[ "${AI_DECK_WARP_SKIP_APP_CHECK:-0}" != "1" \
    && ! -d "/Applications/Warp.app" \
    && ! -d "$HOME/Applications/Warp.app" ]]; then
    printf 'Warp is not installed. Install Warp before enabling this integration.\n' >&2
    exit 1
fi
command -v tmux >/dev/null 2>&1 || {
    printf 'tmux is required by the Warp integration.\n' >&2
    exit 1
}

if [[ -e "$command_link" && ! -L "$command_link" ]]; then
    printf 'Refusing to replace existing file: %s\n' "$command_link" >&2
    exit 1
fi
if [[ -f "$workflow_file" ]] && ! grep -Fqx "$marker" "$workflow_file"; then
    printf 'Refusing to replace unmanaged Warp workflow: %s\n' "$workflow_file" >&2
    exit 1
fi

mkdir -p "$data_dir" "$bin_dir" "$workflow_dir"
install -m 0755 "$root/ai-deck-warp" "$installed_helper"
ln -sfn "$installed_helper" "$command_link"

yaml_command="${command_link//\'/\'\'}"
cat >"$workflow_file" <<EOF
$marker
name: Share this Warp terminal in AI Deck
command: '$yaml_command'
tags:
  - ai-deck
  - remote
  - warp
description: Enter a persistent terminal shared privately through AI Deck.
shells:
  - zsh
  - bash
  - fish
EOF
chmod 0644 "$workflow_file"

printf 'Installed optional Warp integration.\n'
printf 'Open Warp Workflows and choose "Share this Warp terminal in AI Deck".\n'
