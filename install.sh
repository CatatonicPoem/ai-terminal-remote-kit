#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
service_user="$(id -un)"
service_group="$(id -gn)"

if ! grep -qi microsoft /proc/version 2>/dev/null; then
    printf 'This installer currently supports WSL with systemd enabled.\n' >&2
    exit 1
fi

for command in python3 tmux ttyd systemctl sudo; do
    if ! command -v "$command" >/dev/null 2>&1; then
        printf 'Missing required command: %s\n' "$command" >&2
        printf 'On Ubuntu/Debian: sudo apt update && sudo apt install python3 tmux ttyd\n' >&2
        exit 1
    fi
done

if [[ ! -f "$root/.env" ]]; then
    cp "$root/.env.example" "$root/.env"
    printf 'Created %s/.env.\n' "$root"
    printf 'Edit the example username and paths, then rerun this installer.\n'
    exit 2
fi

set -a
# shellcheck disable=SC1091
source "$root/.env"
set +a

if grep -q 'YOUR_WINDOWS_USER' "$root/.env"; then
    printf 'Replace every YOUR_WINDOWS_USER placeholder in .env first.\n' >&2
    exit 1
fi
: "${AI_TERMINAL_PROJECTS:?Set AI_TERMINAL_PROJECTS in .env}"
if [[ ! -d "$AI_TERMINAL_PROJECTS" ]]; then
    printf 'AI_TERMINAL_PROJECTS is not a directory: %s\n' "$AI_TERMINAL_PROJECTS" >&2
    exit 1
fi

sudo install -m 0755 "$root/attach-session" /usr/local/bin/ai-terminal-attach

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
Environment=HOME=$HOME
ExecStart=/usr/bin/tmux -f $root/tmux.conf start-server \\; set-option -g exit-empty off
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
Environment=HOME=$HOME
ExecStart=$root/run-dashboard.sh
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
Environment=HOME=$HOME
ExecStart=/usr/bin/ttyd --interface 127.0.0.1 --port 7681 --writable --check-origin --url-arg --base-path /terminal --ping-interval 10 --client-option fontSize=14 --client-option titleFixed=AI-Terminal --client-option disableLeaveAlert=true /usr/local/bin/ai-terminal-attach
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
printf 'Next, configure private Tailscale routing (never Funnel):\n\n'
printf '  sudo tailscale serve --https=443 --set-path=/ --bg 7690\n'
printf '  sudo tailscale serve --https=443 --set-path=/terminal --bg 7681\n\n'
printf 'Then run: tailscale serve status\n'
