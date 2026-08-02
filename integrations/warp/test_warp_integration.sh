#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
test_root="$(mktemp -d)"
socket_name="ai-deck-warp-test-$$"

cleanup() {
    tmux -L "$socket_name" kill-server 2>/dev/null || true
    rm -rf "$test_root"
}
trap cleanup EXIT

export HOME="$test_root/home"
export AI_DECK_WARP_DATA_DIR="$test_root/data"
export AI_DECK_WARP_BIN_DIR="$test_root/bin"
export AI_DECK_WARP_WORKFLOW_DIR="$test_root/workflows"
export AI_DECK_WARP_LAUNCH_CONFIG_DIR="$test_root/launch-configurations"
export AI_DECK_WARP_TAB_CONFIG_DIR="$test_root/tab-configurations"
export AI_DECK_WARP_LAUNCH_CWD="$HOME/projects/demo"
export AI_DECK_WARP_SKIP_APP_CHECK=1
mkdir -p "$HOME/projects/demo"

"$root/install.sh" >/dev/null
"$root/install.sh" >/dev/null

[[ -x "$AI_DECK_WARP_DATA_DIR/ai-deck-warp" ]]
[[ -L "$AI_DECK_WARP_BIN_DIR/ai-deck-warp" ]]
grep -Fqx '# Managed by AI Deck Warp integration' "$AI_DECK_WARP_WORKFLOW_DIR/ai-deck.yaml"
grep -Fq "command: '$AI_DECK_WARP_BIN_DIR/ai-deck-warp'" "$AI_DECK_WARP_WORKFLOW_DIR/ai-deck.yaml"
grep -Fqx '# Managed by AI Deck Warp integration' "$AI_DECK_WARP_LAUNCH_CONFIG_DIR/ai-deck.yaml"
grep -Fq 'name: AI Deck Shared Terminal' "$AI_DECK_WARP_LAUNCH_CONFIG_DIR/ai-deck.yaml"
grep -Fq "cwd: '$AI_DECK_WARP_LAUNCH_CWD'" "$AI_DECK_WARP_LAUNCH_CONFIG_DIR/ai-deck.yaml"
grep -Fq "exec: '$AI_DECK_WARP_BIN_DIR/ai-deck-warp'" "$AI_DECK_WARP_LAUNCH_CONFIG_DIR/ai-deck.yaml"
grep -Fqx '# Managed by AI Deck Warp integration' "$AI_DECK_WARP_TAB_CONFIG_DIR/ai-deck.toml"
grep -Fq 'name = "AI Deck Shared Terminal"' "$AI_DECK_WARP_TAB_CONFIG_DIR/ai-deck.toml"
grep -Fq "directory = \"$AI_DECK_WARP_LAUNCH_CWD\"" "$AI_DECK_WARP_TAB_CONFIG_DIR/ai-deck.toml"
grep -Fq "commands = [\"$AI_DECK_WARP_BIN_DIR/ai-deck-warp\"]" "$AI_DECK_WARP_TAB_CONFIG_DIR/ai-deck.toml"
if AI_DECK_WARP_LAUNCH_CWD=relative/path "$root/install.sh" >/dev/null 2>&1; then
    printf 'relative Warp launch directory was accepted\n' >&2
    exit 1
fi

export TERM_PROGRAM=WarpTerminal
export WARP_TERMINAL_SESSION_UUID=0123456789abcdef0123456789abcdef
export WARP_FOCUS_URL="warp://session/$WARP_TERMINAL_SESSION_UUID"
export AI_DECK_WARP_TMUX_SOCKET="$socket_name"
AI_DECK_WARP_TMUX_BIN="$(command -v tmux)"
export AI_DECK_WARP_TMUX_BIN
export SHELL=/bin/zsh
export TERM=xterm-256color

cd "$HOME/projects/demo"
expected_cwd="$(pwd -P)"
session_name="$("$AI_DECK_WARP_BIN_DIR/ai-deck-warp" --prepare)"
[[ "$session_name" == "warp-$WARP_TERMINAL_SESSION_UUID" ]]
[[ "$(tmux -L "$socket_name" show-option -qv -t "$session_name" @ai_kind)" == "warp" ]]
[[ "$(tmux -L "$socket_name" show-option -qv -t "$session_name" @ai_source)" == "warp" ]]
[[ "$(tmux -L "$socket_name" show-option -qv -t "$session_name" @ai_display_name)" == "demo" ]]
[[ "$(tmux -L "$socket_name" show-option -qv -t "$session_name" @ai_focus_url)" == "$WARP_FOCUS_URL" ]]
[[ "$(tmux -L "$socket_name" show-window-option -v -t "$session_name:" window-size)" == "largest" ]]
[[ "$(tmux -L "$socket_name" show-option -v -t "$session_name" status)" == "off" ]]
for _ in {1..20}; do
    [[ "$(tmux -L "$socket_name" display-message -p -t "$session_name:." '#{pane_current_path}')" == "$expected_cwd" ]] && break
    sleep 0.05
done
[[ "$(tmux -L "$socket_name" display-message -p -t "$session_name:." '#{pane_current_path}')" == "$expected_cwd" ]]

tmux -L "$socket_name" rename-session -t "$session_name" renamed-warp
[[ "$("$AI_DECK_WARP_BIN_DIR/ai-deck-warp" --prepare)" == "renamed-warp" ]]
[[ "$("$AI_DECK_WARP_BIN_DIR/ai-deck-warp" --status)" == "renamed-warp" ]]

expect -f - <<'EOF'
set timeout 5
log_user 0
spawn -noecho $env(AI_DECK_WARP_BIN_DIR)/ai-deck-warp
send -- "printf 'AI_DECK_%s\\n' WARP_ATTACH_OK\r"
expect "AI_DECK_WARP_ATTACH_OK"
send "\002d"
expect eof
EOF
[[ "$(tmux -L "$socket_name" display-message -p -t renamed-warp:. '#{session_attached}')" == "0" ]]
tmux -L "$socket_name" capture-pane -p -t renamed-warp:. | grep -Fq AI_DECK_WARP_ATTACH_OK

if WARP_FOCUS_URL=https://example.invalid "$AI_DECK_WARP_BIN_DIR/ai-deck-warp" --prepare >/dev/null 2>&1; then
    printf 'invalid focus URL was accepted\n' >&2
    exit 1
fi
if TMUX=already-inside "$AI_DECK_WARP_BIN_DIR/ai-deck-warp" --prepare >/dev/null 2>&1; then
    printf 'nested tmux invocation was accepted\n' >&2
    exit 1
fi

"$root/uninstall.sh" >/dev/null
[[ ! -e "$AI_DECK_WARP_BIN_DIR/ai-deck-warp" ]]
[[ ! -e "$AI_DECK_WARP_WORKFLOW_DIR/ai-deck.yaml" ]]
[[ ! -e "$AI_DECK_WARP_LAUNCH_CONFIG_DIR/ai-deck.yaml" ]]
[[ ! -e "$AI_DECK_WARP_TAB_CONFIG_DIR/ai-deck.toml" ]]
[[ ! -e "$AI_DECK_WARP_DATA_DIR/ai-deck-warp" ]]

printf 'Warp integration tests passed.\n'
