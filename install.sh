#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
service_user="$(id -un)"
service_group="$(id -gn)"

require_command() {
    local command="$1"
    local guidance="$2"
    if command -v "$command" >/dev/null 2>&1; then
        return
    fi
    printf 'Missing required command: %s\n' "$command" >&2
    printf '%s\n' "$guidance" >&2
    exit 1
}

load_and_validate_env() {
    chmod 0600 "$root/.env"
    set -a
    # shellcheck disable=SC1091
    source "$root/.env"
    set +a

    : "${AI_TERMINAL_PROJECTS:?Set AI_TERMINAL_PROJECTS in .env}"
    if [[ ! -d "$AI_TERMINAL_PROJECTS" ]]; then
        printf 'AI_TERMINAL_PROJECTS is not a directory: %s\n' "$AI_TERMINAL_PROJECTS" >&2
        exit 1
    fi
    if [[ "${AI_TERMINAL_HOST:-127.0.0.1}" != "127.0.0.1" ]]; then
        printf 'AI_TERMINAL_HOST must be 127.0.0.1.\n' >&2
        exit 1
    fi
}

xml_escape() {
    local value="$1"
    value="${value//&/&amp;}"
    value="${value//</&lt;}"
    value="${value//>/&gt;}"
    printf '%s' "$value"
}

current_tailscale_login() {
    local python_bin="$1"
    tailscale status --json 2>/dev/null | "$python_bin" -c \
        'import json, sys; data=json.load(sys.stdin); print(data.get("User", {}).get(str(data.get("Self", {}).get("UserID", "")), {}).get("LoginName", ""))'
}

install_macos() {
    require_command brew 'Install Homebrew from https://brew.sh and rerun.'
    require_command python3 'Run: brew install python'
    require_command tmux 'Run: brew install tmux'
    require_command ttyd 'Run: brew install ttyd'
    require_command tailscale 'Install and sign in to Tailscale before rerunning.'
    require_command launchctl 'launchctl is required on macOS.'
    local python_bin tmux_bin ttyd_bin launch_domain launch_agents logs_dir path_value tailscale_login
    local codex_bin claude_bin enabled_kinds
    python_bin="$(command -v python3)"
    tmux_bin="$(command -v tmux)"
    ttyd_bin="$(command -v ttyd)"
    launch_domain="gui/$(id -u)"
    launch_agents="$HOME/Library/LaunchAgents"
    logs_dir="$HOME/Library/Logs"
    codex_bin="$(command -v codex || true)"
    claude_bin="$(command -v claude || true)"
    enabled_kinds=""
    path_value=""
    if [[ -n "$codex_bin" ]]; then
        enabled_kinds="macos-codex"
        path_value="$(dirname "$codex_bin"):"
    fi
    if [[ -n "$claude_bin" ]]; then
        enabled_kinds="${enabled_kinds:+$enabled_kinds,}macos-claude"
        path_value+="$(dirname "$claude_bin"):"
    fi
    if [[ -z "$enabled_kinds" ]]; then
        printf 'Install and authenticate Codex, Claude, or both before rerunning.\n' >&2
        exit 1
    fi
    path_value+="$(dirname "$python_bin"):$(dirname "$tmux_bin"):$(dirname "$ttyd_bin"):/usr/local/bin:/usr/bin:/bin"
    tailscale_login=""
    tailscale_login="$(current_tailscale_login "$python_bin" 2>/dev/null || true)"
    if [[ -z "$tailscale_login" ]]; then
        printf 'Could not determine the signed-in Tailscale login.\n' >&2
        exit 1
    fi

    if [[ ! -f "$root/.env" ]]; then
        {
            printf 'AI_TERMINAL_HOST=127.0.0.1\n'
            printf 'AI_TERMINAL_PORT=7690\n'
            printf 'AI_TERMINAL_PROJECTS=%q\n' "$HOME/projects"
            printf 'AI_TERMINAL_PYTHON_BIN=%q\n' "$python_bin"
            printf 'AI_TERMINAL_TMUX_BIN=%q\n' "$tmux_bin"
            printf 'AI_TERMINAL_TTYD_BIN=%q\n' "$ttyd_bin"
            printf 'AI_TERMINAL_ENABLED_KINDS=%s\n' "$enabled_kinds"
            if [[ -n "$tailscale_login" ]]; then
                printf 'AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=%q\n' "$tailscale_login"
            fi
        } >"$root/.env"
        chmod 0600 "$root/.env"
        printf 'Created private macOS configuration at %s/.env.\n' "$root"
    fi
    if [[ -n "$tailscale_login" ]] && ! grep -q '^AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=' "$root/.env"; then
        printf 'AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=%q\n' "$tailscale_login" >>"$root/.env"
    fi
    if ! grep -q '^AI_TERMINAL_TTYD_BIN=' "$root/.env"; then
        printf 'AI_TERMINAL_TTYD_BIN=%q\n' "$ttyd_bin" >>"$root/.env"
    fi
    load_and_validate_env

    mkdir -p "$launch_agents" "$logs_dir"

    local escaped_root escaped_home escaped_projects escaped_path escaped_python escaped_tmux
    escaped_root="$(xml_escape "$root")"
    escaped_home="$(xml_escape "$HOME")"
    escaped_projects="$(xml_escape "$AI_TERMINAL_PROJECTS")"
    escaped_path="$(xml_escape "$path_value")"
    escaped_python="$(xml_escape "$python_bin")"
    escaped_tmux="$(xml_escape "$tmux_bin")"

    local tmux_plist dashboard_plist ttyd_plist terminal_proxy_plist
    tmux_plist="$launch_agents/io.github.ai-terminal-remote-kit.tmux.plist"
    dashboard_plist="$launch_agents/io.github.ai-terminal-remote-kit.dashboard.plist"
    ttyd_plist="$launch_agents/io.github.ai-terminal-remote-kit.ttyd.plist"
    terminal_proxy_plist="$launch_agents/io.github.ai-terminal-remote-kit.terminal-proxy.plist"

    cat >"$tmux_plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.ai-terminal-remote-kit.tmux</string>
<key>ProgramArguments</key><array>
<string>$escaped_tmux</string><string>-f</string><string>$escaped_root/tmux.conf</string>
<string>start-server</string><string>;</string><string>set-option</string>
<string>-g</string><string>exit-empty</string><string>off</string>
</array>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>$escaped_home</string></dict>
<key>RunAtLoad</key><true/>
</dict></plist>
EOF

    cat >"$dashboard_plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.ai-terminal-remote-kit.dashboard</string>
<key>ProgramArguments</key><array><string>$escaped_root/run-dashboard.sh</string></array>
<key>WorkingDirectory</key><string>$escaped_root</string>
<key>EnvironmentVariables</key><dict>
<key>HOME</key><string>$escaped_home</string>
<key>PATH</key><string>$escaped_path</string>
<key>AI_TERMINAL_PYTHON_BIN</key><string>$escaped_python</string>
<key>AI_TERMINAL_TMUX_BIN</key><string>$escaped_tmux</string>
</dict>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>$escaped_home/Library/Logs/ai-terminal-dashboard.log</string>
<key>StandardErrorPath</key><string>$escaped_home/Library/Logs/ai-terminal-dashboard.log</string>
</dict></plist>
EOF

    cat >"$ttyd_plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.ai-terminal-remote-kit.ttyd</string>
<key>ProgramArguments</key><array><string>$escaped_root/run-ttyd.sh</string></array>
<key>WorkingDirectory</key><string>$escaped_projects</string>
<key>EnvironmentVariables</key><dict>
<key>HOME</key><string>$escaped_home</string>
<key>PATH</key><string>$escaped_path</string>
<key>AI_TERMINAL_TMUX_BIN</key><string>$escaped_tmux</string>
</dict>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>$escaped_home/Library/Logs/ai-terminal-ttyd.log</string>
<key>StandardErrorPath</key><string>$escaped_home/Library/Logs/ai-terminal-ttyd.log</string>
</dict></plist>
EOF

    cat >"$terminal_proxy_plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.ai-terminal-remote-kit.terminal-proxy</string>
<key>ProgramArguments</key><array><string>$escaped_root/run-terminal-proxy.sh</string></array>
<key>WorkingDirectory</key><string>$escaped_root</string>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>$escaped_home</string></dict>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>$escaped_home/Library/Logs/ai-terminal-terminal-proxy.log</string>
<key>StandardErrorPath</key><string>$escaped_home/Library/Logs/ai-terminal-terminal-proxy.log</string>
</dict></plist>
EOF

    chmod 0644 "$tmux_plist" "$dashboard_plist" "$ttyd_plist" "$terminal_proxy_plist"
    plutil -lint "$tmux_plist" "$dashboard_plist" "$ttyd_plist" "$terminal_proxy_plist"
    launchctl bootout "$launch_domain" "$terminal_proxy_plist" 2>/dev/null || true
    launchctl bootout "$launch_domain" "$dashboard_plist" 2>/dev/null || true
    launchctl bootout "$launch_domain" "$ttyd_plist" 2>/dev/null || true
    launchctl bootout "$launch_domain" "$tmux_plist" 2>/dev/null || true
    launchctl bootstrap "$launch_domain" "$tmux_plist"
    launchctl bootstrap "$launch_domain" "$dashboard_plist"
    launchctl bootstrap "$launch_domain" "$ttyd_plist"
    launchctl bootstrap "$launch_domain" "$terminal_proxy_plist"

    for _ in {1..50}; do
        if curl -fsS http://127.0.0.1:7690/health >/dev/null 2>&1 \
            && curl -fsS -H "Tailscale-User-Login: $tailscale_login" \
                http://127.0.0.1:7682/health >/dev/null 2>&1 \
            && curl -fsS -H "Tailscale-User-Login: $tailscale_login" \
                http://127.0.0.1:7682/terminal/ >/dev/null 2>&1; then
            printf '\nmacOS services are running on loopback only.\n'
            printf '\nStep 1 - restrict your Tailscale policy BEFORE exposing anything.\n'
            printf 'A tailnet without an ACL section allows every device by default.\n'
            printf 'In the Tailscale admin console (Access controls), scope this host\n'
            printf 'to your own identity, for example:\n\n'
            printf '  "acls": [\n'
            printf '    {"action": "accept",\n'
            printf '     "src": ["<your-tailscale-login>"],\n'
            printf '     "dst": ["<this-host>:9443"]}\n'
            printf '  ]\n\n'
            printf 'Step 2 - enable private HTTPS routing (never Funnel):\n\n'
            printf '  tailscale serve --https=9443 --bg 7682\n\n'
            printf 'Step 3 - verify: open the URL from tailscale serve status on YOUR\n'
            printf 'device (it should load), then from a device or identity outside the\n'
            printf 'ACL (it must fail to connect).\n'
            return
        fi
        sleep 0.1
    done
    printf 'Dashboard failed to become healthy. Inspect %s/ai-terminal-dashboard.log\n' "$logs_dir" >&2
    exit 1
}

install_wsl() {
    if ! grep -qi microsoft /proc/version 2>/dev/null; then
        printf 'Supported platforms are macOS and Ubuntu WSL with systemd enabled.\n' >&2
        exit 1
    fi
    require_command python3 'On Ubuntu WSL: sudo apt update && sudo apt install python3'
    require_command tmux 'On Ubuntu WSL: sudo apt update && sudo apt install tmux'
    require_command ttyd 'On Ubuntu 24.04 WSL: sudo apt install ttyd. Debian does not package ttyd; install the release binary from https://github.com/tsl0922/ttyd/releases'
    require_command tailscale 'Install and sign in to Tailscale inside WSL, then rerun.'
    require_command systemctl 'Enable systemd in WSL and rerun.'
    require_command sudo 'sudo is required to install system services.'

    if [[ ! -f "$root/.env" ]]; then
        cp "$root/.env.example" "$root/.env"
        chmod 0600 "$root/.env"
        printf 'Created %s/.env.\n' "$root"
        printf 'Edit the example username and paths, then rerun this installer.\n'
        exit 2
    fi
    if grep -q 'YOUR_WINDOWS_USER' "$root/.env"; then
        printf 'Replace every YOUR_WINDOWS_USER placeholder in .env first.\n' >&2
        exit 1
    fi
    load_and_validate_env

    local tailscale_login
    tailscale_login="$(current_tailscale_login "${AI_TERMINAL_PYTHON_BIN:-$(command -v python3)}" 2>/dev/null || true)"
    if [[ -z "$tailscale_login" ]]; then
        printf 'Could not determine the signed-in Tailscale login.\n' >&2
        exit 1
    fi
    if ! grep -q '^AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=' "$root/.env"; then
        printf 'AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=%q\n' "$tailscale_login" >>"$root/.env"
        load_and_validate_env
    fi

    local tmux_bin ttyd_bin
    tmux_bin="$(command -v tmux)"
    ttyd_bin="$(command -v ttyd)"
    sudo install -m 0755 "$root/attach-session" /usr/local/bin/ai-terminal-attach

    local dashboard_unit tmux_unit ttyd_unit
    dashboard_unit="$(mktemp)"
    tmux_unit="$(mktemp)"
    ttyd_unit="$(mktemp)"
    trap 'rm -f "$dashboard_unit" "$tmux_unit" "$ttyd_unit"' EXIT

    cat >"$tmux_unit" <<EOF
[Unit]
Description=Persistent tmux server for AI Terminal Remote Kit
After=local-fs.target

[Service]
Type=oneshot
User=$service_user
Group=$service_group
Environment=HOME="$HOME"
ExecStart="$tmux_bin" -f "$root/tmux.conf" start-server \; set-option -g exit-empty off
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

    cat >"$dashboard_unit" <<EOF
[Unit]
Description=AI Terminal Remote Kit dashboard
After=network.target ai-terminal-tmux.service
Requires=ai-terminal-tmux.service

[Service]
Type=simple
User=$service_user
Group=$service_group
WorkingDirectory=$root
Environment=HOME="$HOME"
Environment=AI_TERMINAL_TMUX_BIN="$tmux_bin"
ExecStart="$root/run-dashboard.sh"
KillMode=process
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

    cat >"$ttyd_unit" <<EOF
[Unit]
Description=Writable terminal transport for AI Terminal Remote Kit
After=network.target ai-terminal-tmux.service
Requires=ai-terminal-tmux.service

[Service]
Type=simple
User=$service_user
Group=$service_group
WorkingDirectory=$AI_TERMINAL_PROJECTS
Environment=HOME="$HOME"
Environment=AI_TERMINAL_TMUX_BIN="$tmux_bin"
ExecStart="$ttyd_bin" --interface 127.0.0.1 --port 7681 --writable --check-origin --url-arg --base-path /terminal --ping-interval 10 --client-option fontSize=14 --client-option customGlyphs=false --client-option titleFixed=AI-Terminal --client-option disableLeaveAlert=true /usr/local/bin/ai-terminal-attach
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

    sudo install -m 0644 "$tmux_unit" /etc/systemd/system/ai-terminal-tmux.service
    sudo install -m 0644 "$dashboard_unit" /etc/systemd/system/ai-terminal-dashboard.service
    sudo install -m 0644 "$ttyd_unit" /etc/systemd/system/ai-terminal-ttyd.service
    sudo systemctl daemon-reload
    sudo systemctl enable --now ai-terminal-tmux ai-terminal-dashboard ai-terminal-ttyd

    printf '\nServices are running on loopback only.\n'
    printf '\nStep 1 - restrict your Tailscale policy BEFORE exposing anything.\n'
    printf 'A tailnet without an ACL section allows every device by default, and on\n'
    printf 'WSL the /terminal route is a writable shell with no login of its own.\n'
    printf 'In the Tailscale admin console (Access controls), scope this host to\n'
    printf 'your own identity, for example:\n\n'
    printf '  "acls": [\n'
    printf '    {"action": "accept",\n'
    printf '     "src": ["<your-tailscale-login>"],\n'
    printf '     "dst": ["<this-host>:443"]}\n'
    printf '  ]\n\n'
    printf 'Step 2 - enable private Tailscale routing (never Funnel):\n\n'
    printf '  sudo tailscale serve --https=443 --set-path=/ --bg 7690\n'
    printf '  sudo tailscale serve --https=443 --set-path=/terminal --bg http://127.0.0.1:7681/terminal\n\n'
    printf 'Step 3 - verify: open the URL from tailscale serve status on YOUR\n'
    printf 'device (it should load), then from a device or identity outside the\n'
    printf 'ACL (it must fail to connect).\n'
}

if [[ "$(uname -s)" == "Darwin" ]]; then
    install_macos
else
    install_wsl
fi
