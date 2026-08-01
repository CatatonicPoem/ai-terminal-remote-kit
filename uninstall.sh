#!/usr/bin/env bash
set -euo pipefail

printf 'This removes only the three AI Terminal services and installed attach helper.\n'
printf 'It does not remove packages, projects, sessions, Tailscale, or this folder.\n'
read -r -p 'Continue? [y/N] ' answer
[[ "$answer" =~ ^[Yy]$ ]] || exit 0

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

