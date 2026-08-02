#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
data_dir="${AI_DECK_WARP_DATA_DIR:-$HOME/.local/share/ai-deck/warp}"
bin_dir="${AI_DECK_WARP_BIN_DIR:-$HOME/.local/bin}"
workflow_dir="${AI_DECK_WARP_WORKFLOW_DIR:-$HOME/.warp/workflows}"
launch_config_dir="${AI_DECK_WARP_LAUNCH_CONFIG_DIR:-$HOME/.warp/launch_configurations}"
tab_config_dir="${AI_DECK_WARP_TAB_CONFIG_DIR:-$HOME/.warp/tab_configs}"
installed_helper="$data_dir/ai-deck-warp"
command_link="$bin_dir/ai-deck-warp"
workflow_file="$workflow_dir/ai-deck.yaml"
launch_config_file="$launch_config_dir/ai-deck.yaml"
tab_config_file="$tab_config_dir/ai-deck.toml"
marker="# Managed by AI Deck Warp integration"
launch_cwd="${AI_DECK_WARP_LAUNCH_CWD:-$HOME}"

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
if [[ "$launch_cwd" != /* || ! -d "$launch_cwd" ]]; then
    printf 'AI Deck Warp launch directory must be an existing absolute path: %s\n' "$launch_cwd" >&2
    exit 1
fi

if [[ -e "$command_link" && ! -L "$command_link" ]]; then
    printf 'Refusing to replace existing file: %s\n' "$command_link" >&2
    exit 1
fi
if [[ -f "$workflow_file" ]] && ! grep -Fqx "$marker" "$workflow_file"; then
    printf 'Refusing to replace unmanaged Warp workflow: %s\n' "$workflow_file" >&2
    exit 1
fi
if [[ -f "$launch_config_file" ]] && ! grep -Fqx "$marker" "$launch_config_file"; then
    printf 'Refusing to replace unmanaged Warp launch configuration: %s\n' "$launch_config_file" >&2
    exit 1
fi
if [[ -f "$tab_config_file" ]] && ! grep -Fqx "$marker" "$tab_config_file"; then
    printf 'Refusing to replace unmanaged Warp tab configuration: %s\n' "$tab_config_file" >&2
    exit 1
fi

mkdir -p "$data_dir" "$bin_dir" "$workflow_dir" "$launch_config_dir" "$tab_config_dir"
install -m 0755 "$root/ai-deck-warp" "$installed_helper"
ln -sfn "$installed_helper" "$command_link"

yaml_command="${command_link//\'/\'\'}"
yaml_launch_cwd="${launch_cwd//\'/\'\'}"
toml_command="${command_link//\\/\\\\}"
toml_command="${toml_command//\"/\\\"}"
toml_launch_cwd="${launch_cwd//\\/\\\\}"
toml_launch_cwd="${toml_launch_cwd//\"/\\\"}"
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
cat >"$launch_config_file" <<EOF
$marker
---
name: AI Deck Shared Terminal
windows:
  - tabs:
      - title: AI Deck Shared
        layout:
          cwd: '$yaml_launch_cwd'
          commands:
            - exec: '$yaml_command'
EOF
cat >"$tab_config_file" <<EOF
$marker
name = "AI Deck Shared Terminal"
title = "AI Deck Shared"
color = "cyan"

[[panes]]
id = "main"
type = "terminal"
directory = "$toml_launch_cwd"
commands = ["$toml_command"]
is_focused = true
EOF
chmod 0644 "$workflow_file" "$launch_config_file" "$tab_config_file"

printf 'Installed optional Warp integration.\n'
printf 'Open Warp Workflows and choose "Share this Warp terminal in AI Deck".\n'
printf 'For a new shared tab, open the "AI Deck Shared Terminal" Launch Configuration.\n'
printf 'The same entry is available in Warp Tab Configs.\n'
