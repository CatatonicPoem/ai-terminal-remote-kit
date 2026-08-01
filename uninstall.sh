#!/usr/bin/env bash
set -euo pipefail

printf 'This removes only AI Terminal services and the installed attach helper.\n'
printf 'It does not remove packages, projects, sessions, Tailscale, or this folder.\n'
read -r -p 'Continue? [y/N] ' answer
[[ "$answer" =~ ^[Yy]$ ]] || exit 0

if [[ "$(uname -s)" == "Darwin" ]]; then
    launch_domain="gui/$(id -u)"
    launch_agents="$HOME/Library/LaunchAgents"
    for service in terminal-proxy dashboard ttyd tmux; do
        plist="$launch_agents/io.github.ai-terminal-remote-kit.$service.plist"
        launchctl bootout "$launch_domain" "$plist" 2>/dev/null || true
        rm -f "$plist"
    done
    printf 'Review "tailscale serve status" and remove these routes if desired:\n'
    printf '  tailscale serve --https=9443 off\n'
    exit 0
fi

sudo systemctl disable --now \
    ai-terminal-dashboard.service \
    ai-terminal-ttyd.service \
    ai-terminal-tmux.service 2>/dev/null || true
sudo rm -f \
    /etc/systemd/system/ai-terminal-dashboard.service \
    /etc/systemd/system/ai-terminal-ttyd.service \
    /etc/systemd/system/ai-terminal-tmux.service \
    /usr/local/bin/ai-terminal-attach
sudo systemctl daemon-reload

printf 'Review "tailscale serve status" and remove these routes if desired:\n'
printf '  sudo tailscale serve --https=443 --set-path=/terminal off\n'
printf '  sudo tailscale serve --https=443 --set-path=/ off\n'
