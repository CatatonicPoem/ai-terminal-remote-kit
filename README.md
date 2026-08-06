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

- native macOS, WSL, and Windows Codex/Claude launchers
- multiple independent sessions
- project-aware continuation of the 10 most recent Codex and Claude conversations
- project picker, cloning, renaming, reconnecting, and ending sessions
- persistent 50,000-line read-only history
- image upload from Photos, Camera, clipboard, or drag-and-drop
- installable mobile PWA

## Quick start for friends

You need a Mac or a Windows laptop with WSL, plus your own Tailscale and Codex
and/or Claude accounts.

### macOS

1. Install the local dependencies:

   ```bash
   brew install python tmux ttyd
   ```

2. Install Tailscale, Codex, and/or Claude, then authenticate each CLI locally.
3. Clone this repository under `~/projects`, then install and start it:

   ```bash
   chmod +x install.sh uninstall.sh run-dashboard.sh attach-session
   ./install.sh
   ```

   The installer creates a private `.env`, restricts proxied requests to the
   current Tailscale login, installs four user LaunchAgents, and prints private
   Tailscale Serve commands for HTTPS port 9443. It does not replace existing
   Serve routes on ports 443 or 8443.

4. Run the printed Tailscale command, then open the HTTPS address with
   `:9443` from your Tailscale-connected phone or iPad. The entire remote app
   passes through the exact-identity proxy; ports 7681, 7682, and 7690 remain
   loopback-only.

### Windows with WSL

1. Download this repo and open its folder from Ubuntu WSL. This is tested on
   Ubuntu 24.04 LTS (which ships `ttyd` 1.7.4).
2. Install the small Linux dependencies:

   ```bash
   sudo apt update
   sudo apt install python3 tmux ttyd
   ```

   Debian does not package `ttyd` (`apt install ttyd` reports "no installation
   candidate"). On Debian, install `python3` and `tmux` with apt and install
   `ttyd` from its official release binary at
   https://github.com/tsl0922/ttyd/releases.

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

This is a private remote shell, not a public website. Run every service on
loopback and expose it only through Tailscale Serve. On macOS, the installer
adds an identity-checking proxy for the writable terminal and restricts both
the dashboard and terminal to the Tailscale login that ran the installer.
Still restrict the host with Tailscale policy, and never use Tailscale Funnel
or public port forwarding. Read [SECURITY.md](SECURITY.md) before setup.

Install this on the laptop whose terminals will be controlled. Do not give a
recipient access to somebody else's existing installation.

## Requirements

- macOS with Homebrew, or Windows with Ubuntu WSL and systemd enabled
  (tested on Ubuntu 24.04 LTS)
- Python 3, tmux, and ttyd on the host running the dashboard
- Tailscale installed on that host and signed into the recipient's tailnet
- Codex and/or Claude installed and already authenticated on that laptop

On Ubuntu WSL (tested on 24.04 LTS):

```bash
sudo apt update
sudo apt install python3 tmux ttyd
```

On Debian, `ttyd` is not in the apt repositories — install `python3` and
`tmux` with apt and add `ttyd` from its official release binary at
https://github.com/tsl0922/ttyd/releases.

Install Tailscale using its current official WSL/Linux instructions. Do not
copy another person's Tailscale state, SSH keys, browser profile, or CLI
credential folders.

## Setup

On macOS, run `./install.sh`; it creates a working `.env` from the current
Homebrew and home-directory paths. On WSL, create the configuration first:

```bash
cp .env.example .env
```

Replace `YOUR_WINDOWS_USER` and adjust the project paths, then:

```bash
chmod +x install.sh uninstall.sh run-dashboard.sh attach-session
./install.sh
```

### Restrict Tailscale access first

Do this **before** running any `tailscale serve` command. This app has no
login of its own — the Origin check only blocks cross-site request forgery,
it is not authentication — so your Tailscale policy is the only thing
deciding who gets a writable shell. A tailnet whose policy has no ACL
section allows **every device and shared user** by default.

In the Tailscale admin console, open **Access controls** and scope this host
to your own identity. Minimal example (adding any `acls` section replaces
the default allow-all):

```jsonc
"acls": [
  {
    "action": "accept",
    "src": ["<your-tailscale-login>"],
    "dst": ["<this-host>:443", "<this-host>:9443"]
  }
]
```

### Enable private Serve routing

The WSL installer creates three system services and prints the private
Tailscale Serve commands:

```bash
sudo tailscale serve --https=443 --set-path=/ --bg 7690
sudo tailscale serve --https=443 --set-path=/terminal --bg http://127.0.0.1:7681/terminal
tailscale serve status
```

### Verify who can reach it

Open the HTTPS URL shown by `tailscale serve status` from your own signed-in
phone or iPad — it should load. Then confirm the lockout: from a device or
identity **not** listed in your ACL (or with your ACL rule temporarily
removed), the same URL must fail to connect. If it loads for an identity you
did not list, stop and fix the policy before using the terminal remotely.
Never use Tailscale Funnel, public port forwarding, or a non-loopback bind.

## Upgrading from an earlier version

The dashboard now rejects remote requests unless the caller's Tailscale login
matches `AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN`. Existing installs that pull
this version will see `403 Forbidden` on remote dashboard requests until that
value is set. Rerun `./install.sh` (it records the current Tailscale login in
`.env`), or add the line manually:

```bash
AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN=<your-tailscale-login>
```

Local access from the same machine (`127.0.0.1`) keeps working either way.

Note for WSL installs: the `/terminal` Serve route connects to ttyd directly
and is **not** covered by this identity check — anyone in your tailnet who can
reach the machine can open the terminal. Restrict access with Tailscale ACLs
(the macOS layout routes the terminal through an identity-checking proxy).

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

On macOS:

```bash
launchctl print gui/$(id -u)/io.github.ai-terminal-remote-kit.dashboard
launchctl print gui/$(id -u)/io.github.ai-terminal-remote-kit.ttyd
launchctl print gui/$(id -u)/io.github.ai-terminal-remote-kit.terminal-proxy
curl http://127.0.0.1:7690/health
```

On WSL:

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
