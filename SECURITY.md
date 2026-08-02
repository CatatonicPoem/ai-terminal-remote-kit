# Security

This application provides an interactive shell with the permissions and
credentials of the account running it. Anyone who can reach it can read
terminal history and saved conversation titles, resume conversations, launch
authenticated AI CLIs, inspect project names, upload files, and end sessions.

Required deployment rules:

- Bind both the dashboard and `ttyd` to `127.0.0.1`.
- Put them behind Tailscale Serve with restrictive tailnet grants or ACLs.
- Never use Tailscale Funnel, public port forwarding, or a `0.0.0.0` bind.
- Deploy on the recipient's own laptop and tailnet. Do not share someone
  else's live endpoint.
- Keep `.env`, browser profiles, screenshots, logs, uploads, SSH material,
  terminal transcripts, and generated test reports out of source control.
- Treat access to the dashboard as equivalent to local terminal access.

The Origin check reduces cross-site request attacks; it is not user
authentication. Tailscale access control is the security boundary.

Before sharing a release, run `python3 audit_release.py` and inspect every file
in the archive manually.
