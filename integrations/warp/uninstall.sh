#!/usr/bin/env bash
set -euo pipefail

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

if [[ -L "$command_link" && "$(readlink "$command_link")" == "$installed_helper" ]]; then
    rm "$command_link"
fi
if [[ -f "$workflow_file" ]] && grep -Fqx "$marker" "$workflow_file"; then
    rm "$workflow_file"
fi
if [[ -f "$launch_config_file" ]] && grep -Fqx "$marker" "$launch_config_file"; then
    rm "$launch_config_file"
fi
if [[ -f "$tab_config_file" ]] && grep -Fqx "$marker" "$tab_config_file"; then
    rm "$tab_config_file"
fi
if [[ -f "$installed_helper" ]]; then
    rm "$installed_helper"
fi
rmdir "$data_dir" 2>/dev/null || true
rmdir "$launch_config_dir" 2>/dev/null || true
rmdir "$tab_config_dir" 2>/dev/null || true

printf 'Removed the optional Warp integration. Existing shared tmux sessions were left running.\n'
