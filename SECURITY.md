# Security

This application provides an interactive shell with the permissions and
credentials of the account running it. Anyone who can reach it can read
terminal history and saved conversation titles, resume conversations, launch
authenticated AI CLIs, inspect project names, upload files, and end sessions.

Required deployment rules:

- Bind the dashboard, `ttyd`, and any terminal proxy to `127.0.0.1`.
- Put them behind Tailscale Serve with restrictive tailnet grants or ACLs.
- Never use Tailscale Funnel, public port forwarding, or a `0.0.0.0` bind.
- Deploy on the recipient's own laptop and tailnet. Do not share someone
  else's live endpoint.
- Keep `.env`, browser profiles, screenshots, logs, uploads, SSH material,
  terminal transcripts, and generated test reports out of source control.

Uploaded photos are re-encoded through a canvas in the browser before upload,
which strips EXIF/GPS and other metadata on the device — this is the primary
guarantee. The server independently re-parses each JPEG and PNG and drops all
metadata segments as a backstop (keeping only rendering-relevant data and
truncating any bytes appended after the image), and rejects anything it cannot
sanitize as well as any format other than JPEG or PNG. Uploads live in
`<project>/.ai-uploads/` with private permissions, are kept out of git by a
`*` `.gitignore` inside that directory, and are deleted after 24 hours. Note
that submitting the inserted prompt may send the image to the configured AI
provider.
- Treat access to the dashboard as equivalent to local terminal access.

The Origin check reduces cross-site request attacks; it is not user
authentication. The macOS terminal proxy and dashboard require the exact
`Tailscale-User-Login` selected during installation. Tailscale policy remains
a required outer boundary, especially for WSL installations that expose ttyd
directly.

Before sharing a release, run `python3 audit_release.py` and inspect every file
in the archive manually.
