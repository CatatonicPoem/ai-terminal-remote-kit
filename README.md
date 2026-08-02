# AI Terminal Remote Kit

A touch-friendly terminal dashboard for using Codex or Claude from an iPad or
phone. Each tab is backed by tmux, so sessions survive browser disconnects.

In plain English: your laptop runs everything, and your phone or iPad becomes
a comfy remote control for it. This repo contains only the interface and setup
scripts. It does not include anyone's projects, accounts, credentials, or
Tailscale connection.

This is an independent community project and is not affiliated with or
endorsed by OpenAI, Anthropic, Tailscale, or Microsoft.

Features include:

- WSL and Windows Codex/Claude launchers
- multiple independent sessions
- project-aware continuation of the 10 most recent Codex and Claude conversations
- project picker, cloning, renaming, reconnecting, and ending sessions
- persistent 50,000-line read-only history
- image upload from Photos, Camera, clipboard, or drag-and-drop
- installable mobile PWA

## Quick start for friends

You need a Windows laptop with WSL, plus your own Tailscale and Codex and/or
Claude accounts.

1. Download this repo and open its folder from WSL.
2. Install the small Linux dependencies:

   ```bash
   sudo apt update
   sudo apt install python3 tmux ttyd
   ```

3. Install Tailscale inside WSL, sign in to your own tailnet, and make sure
   WSL has systemd enabled.
4. Copy the example settings:

   ```bash
   cp .env.example .env
   ```

5. Open `.env` and replace `YOUR_WINDOWS_USER` with your Windows username.
   Change the project folders too if yours live somewhere else.
6. Install and start the dashboard:

   ```bash
   chmod +x install.sh uninstall.sh run-dashboard.sh attach-session
   ./install.sh
   ```

7. Run the three Tailscale commands printed by the installer, then open the
   HTTPS address from your Tailscale-connected phone or iPad.

That's it — launch a tab and your agent will keep running even if your phone
locks or the browser disconnects.

The launcher has `New` and `Continue` modes. Continue shows a touch-friendly
list of saved Codex and Claude conversations for the selected project and
resumes the exact conversation you tap, without opening a terminal picker.

> **Tiny but important safety note:** this is a real remote terminal, not a
> demo webpage. Never use Tailscale Funnel or public port forwarding. A new
> tailnet may allow all of its devices to connect by default, so only include
> devices and people you trust or restrict access in your Tailscale policy.

## Security model

This is a private remote shell, not a public website. It has no application
login. Run both services on loopback and expose them only through Tailscale
Serve with access limited to the intended user/device. Never use Tailscale
Funnel or public port forwarding. Read [SECURITY.md](SECURITY.md) before setup.

Install this on the laptop whose terminals will be controlled. Do not give a
recipient access to somebody else's existing installation.

## Requirements

- Windows with WSL and systemd enabled
- Python 3, tmux, and ttyd inside WSL
- Tailscale installed inside WSL and signed into the recipient's tailnet
- Codex and/or Claude installed and already authenticated on that laptop

On Ubuntu/Debian WSL:

```bash
sudo apt update
sudo apt install python3 tmux ttyd
```

Install Tailscale using its current official WSL/Linux instructions. Do not
copy another person's Tailscale state, SSH keys, browser profile, or CLI
credential folders.

## Setup

From WSL:

```bash
cp .env.example .env
```

Edit `.env`, replacing `YOUR_WINDOWS_USER` and adjusting the project paths.
Then:

```bash
chmod +x install.sh uninstall.sh run-dashboard.sh attach-session
./install.sh
```

The installer creates three system services and prints the private Tailscale
Serve commands:

```bash
sudo tailscale serve --https=443 --set-path=/ --bg 7690
sudo tailscale serve --https=443 --set-path=/terminal --bg 7681
tailscale serve status
```

Open the HTTPS URL shown by `tailscale serve status` from a signed-in phone or
iPad in the same tailnet. Use Tailscale access controls to restrict which
identities or devices can reach the laptop.

## Install on a phone or tablet

AI Deck installs directly from its private HTTPS page; no app store package or
developer account is required.

- On iPhone or iPad, open AI Deck in Safari, tap **Share**, choose **Add to Home
  Screen**, enable **Open as Web App**, and tap **Add**.
- On Android, open AI Deck in Chrome and choose **Install app** from the browser
  menu. AI Deck also shows an install action when Chrome makes its native prompt
  available.

The installed app still requires Tailscale and the host laptop. It deliberately
does not cache terminal output, project names, session data, or an offline copy
of the dashboard. If the phone suspends the app, tmux keeps the agent alive on
the host and ttyd reconnects the terminal view when the app returns.

## Checks

```bash
systemctl status ai-terminal-tmux ai-terminal-dashboard ai-terminal-ttyd
curl http://127.0.0.1:7690/health
```

Before sharing this folder with anyone else, run `python3 audit_release.py`.
It rejects common private-key files, browser/profile artifacts, logs,
screenshots, real Tailscale addresses, email addresses, and personal
Windows/WSL paths. A configured install is expected to fail the audit because
of your local `.env` — that file must never be shared; audit a clean copy
without it.

## Remove

```bash
./uninstall.sh
```

The uninstall script deliberately leaves projects, tmux/ttyd/Tailscale
packages, Tailscale identity, and this source folder untouched.
