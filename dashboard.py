#!/usr/bin/env python3
import json
import mimetypes
import os
import re
import shlex
import subprocess
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


HOST = os.environ.get("AI_TERMINAL_HOST", "127.0.0.1")
PORT = int(os.environ.get("AI_TERMINAL_PORT", "7690"))
PROJECTS = os.environ.get(
    "AI_TERMINAL_PROJECTS", str(Path.home() / "projects")
)
PROJECTS_PATH = Path(PROJECTS).resolve()
STATIC = Path(__file__).with_name("web")
HISTORY_LINE_LIMIT = 50000
SESSION_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$")
WINDOWS_POWERSHELL = os.environ.get(
    "AI_TERMINAL_WINDOWS_POWERSHELL",
    "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
)
WINDOWS_PROJECTS = os.environ.get("AI_TERMINAL_WINDOWS_PROJECTS", "")
WINDOWS_NPM_BIN = os.environ.get("AI_TERMINAL_WINDOWS_NPM_BIN", "")
KINDS = {"wsl-codex", "wsl-claude", "windows-codex", "windows-claude"}
WSL_COMMANDS = {
    "wsl-codex": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_WSL_CODEX_COMMAND",
                "/bin/bash -lc 'codex --no-alt-screen; exec /bin/bash -l'",
            )
        )
    ),
    "wsl-claude": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_WSL_CLAUDE_COMMAND",
                "/bin/bash -lc 'CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "
                "claude; exec /bin/bash -l'",
            )
        )
    ),
}
SCROLL_LOCKS = {}
SCROLL_LOCKS_GUARD = threading.Lock()


def run_tmux(*args, check=True):
    return subprocess.run(
        ("/usr/bin/tmux", *args),
        check=check,
        text=True,
        capture_output=True,
        timeout=5,
    )


def scroll_lock(session_name):
    with SCROLL_LOCKS_GUARD:
        return SCROLL_LOCKS.setdefault(session_name, threading.Lock())


def scroll_state(session_name):
    state = run_tmux(
        "display-message",
        "-p",
        "-t",
        session_name,
        "#{pane_in_mode}\x1f#{scroll_position}\x1f#{history_size}",
    ).stdout.strip().split("\x1f")
    return {
        "copy_mode": state[0] == "1",
        "scroll_position": int(state[1] or 0),
        "history_size": int(state[2] or 0),
    }


def session_history(session_name, line_limit=HISTORY_LINE_LIMIT):
    """Return a read-only snapshot of one session's active pane.

    This deliberately uses capture-pane instead of copy-mode. History viewing
    must not change the pane mode or interfere with the attached terminal.
    """
    if not SESSION_RE.fullmatch(session_name):
        raise ValueError("invalid session")
    if run_tmux("has-session", "-t", session_name, check=False).returncode != 0:
        raise ValueError("session not found")

    line_limit = max(100, min(int(line_limit), HISTORY_LINE_LIMIT))
    pane_id = run_tmux(
        "display-message", "-p", "-t", f"{session_name}:.", "#{pane_id}"
    ).stdout.strip()
    if not re.fullmatch(r"%\d+", pane_id):
        raise ValueError("active pane not found")

    state = run_tmux(
        "display-message",
        "-p",
        "-t",
        pane_id,
        "#{history_size}\x1f#{pane_height}\x1f#{pane_width}\x1f#{pane_in_mode}",
    ).stdout.strip().split("\x1f")
    history_size = int(state[0] or 0)
    pane_height = int(state[1] or 0)
    pane_width = int(state[2] or 0)
    text = run_tmux(
        "capture-pane",
        "-p",
        "-J",
        "-t",
        pane_id,
        "-S",
        f"-{line_limit}",
        "-E",
        "-",
    ).stdout
    return {
        "session": session_name,
        "pane": pane_id,
        "text": text,
        "history_size": history_size,
        "pane_height": pane_height,
        "pane_width": pane_width,
        "line_limit": line_limit,
        "truncated": history_size > line_limit,
        "pane_in_mode": state[3] == "1",
    }


def sessions():
    session_rows = run_tmux(
        "list-sessions",
        "-F",
        "#{session_name}\x1f#{session_windows}\x1f#{session_attached}\x1f#{session_activity}",
        check=False,
    )
    if session_rows.returncode != 0:
        return []

    pane_rows = run_tmux(
        "list-panes",
        "-a",
        "-F",
        "#{session_name}\x1f#{window_name}\x1f#{pane_active}\x1f#{pane_current_command}\x1f#{pane_dead}\x1f#{pane_current_path}\x1f#{pane_in_mode}\x1f#{scroll_position}",
        check=False,
    )
    active = {}
    for line in pane_rows.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 8 and (parts[2] == "1" or parts[0] not in active):
            active[parts[0]] = {
                "window": parts[1],
                "process": parts[3],
                "dead": parts[4] == "1",
                "cwd": parts[5],
                "copy_mode": parts[6] == "1",
                "scroll_position": int(parts[7] or 0),
            }

    result = []
    for line in session_rows.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 4:
            continue
        name, windows, attached, activity = parts
        pane = active.get(name, {})
        process = pane.get("process", "shell")
        kind = ""
        if name.startswith("wsl-codex"):
            process = "WSL · Codex"
            kind = "wsl-codex"
        elif name.startswith("wsl-claude"):
            process = "WSL · Claude"
            kind = "wsl-claude"
        elif name.startswith("windows-codex"):
            process = "Windows · Codex"
            kind = "windows-codex"
        elif name.startswith("windows-claude"):
            process = "Windows · Claude"
            kind = "windows-claude"
        kind_option = run_tmux(
            "show-option", "-qv", "-t", name, "@ai_kind", check=False
        ).stdout.strip()
        project_option = run_tmux(
            "show-option", "-qv", "-t", name, "@ai_project", check=False
        ).stdout.strip()
        kind = kind_option or kind
        process = {
            "wsl-codex": "WSL · Codex",
            "wsl-claude": "WSL · Claude",
            "windows-codex": "Windows · Codex",
            "windows-claude": "Windows · Claude",
        }.get(kind, process)
        project = project_option
        if not project:
            try:
                project = str(Path(pane.get("cwd", PROJECTS)).resolve().relative_to(PROJECTS_PATH))
            except ValueError:
                project = "."
        if project in {"", "."}:
            project = "."
        result.append(
            {
                "name": name,
                "windows": int(windows),
                "attached": int(attached),
                "activity": int(activity),
                "window": pane.get("window", ""),
                "process": process,
                "dead": pane.get("dead", False),
                "kind": kind,
                "project": project,
                "copy_mode": pane.get("copy_mode", False),
                "scroll_position": pane.get("scroll_position", 0),
            }
        )
    return sorted(result, key=lambda item: item["activity"], reverse=True)


def unique_name(kind):
    existing = {item["name"] for item in sessions()}
    if kind not in existing:
        return kind
    index = 2
    while f"{kind}-{index}" in existing:
        index += 1
    return f"{kind}-{index}"


def project_path(project):
    project = str(project or ".").replace("\\", "/").strip("/")
    target = (PROJECTS_PATH / project).resolve()
    if target != PROJECTS_PATH and PROJECTS_PATH not in target.parents:
        raise ValueError("invalid project")
    if not target.is_dir():
        raise ValueError("project not found")
    relative = "." if target == PROJECTS_PATH else str(target.relative_to(PROJECTS_PATH))
    return target, relative


def session_command(kind, project):
    if kind in WSL_COMMANDS:
        return WSL_COMMANDS[kind]
    if not WINDOWS_PROJECTS or not WINDOWS_NPM_BIN:
        raise ValueError(
            "Windows launchers are not configured; set "
            "AI_TERMINAL_WINDOWS_PROJECTS and AI_TERMINAL_WINDOWS_NPM_BIN"
        )
    windows_project = WINDOWS_PROJECTS
    if project != ".":
        windows_project += "\\" + project.replace("/", "\\")
    windows_project = windows_project.replace("'", "''")
    tool = "codex.ps1" if kind == "windows-codex" else "claude.ps1"
    launch_prefix = (
        ""
        if kind == "windows-codex"
        else "$env:CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN='1'; "
    )
    launch_args = " --no-alt-screen" if kind == "windows-codex" else ""
    return (
        WINDOWS_POWERSHELL,
        "-NoLogo",
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        f"Set-Location -LiteralPath '{windows_project}'; "
        f"{launch_prefix}"
        f"& '{WINDOWS_NPM_BIN}\\{tool}'{launch_args}",
    )


def create_session(kind, project="."):
    cwd, project = project_path(project)
    command = session_command(kind, project)
    name = unique_name(kind)
    run_tmux("new-session", "-d", "-s", name, "-c", str(cwd), *command)
    run_tmux("set-option", "-t", name, "@ai_kind", kind)
    run_tmux("set-option", "-t", name, "@ai_project", project)
    return name


def attach_upload(session_name, filename, content_type, body):
    if not SESSION_RE.fullmatch(session_name):
        raise ValueError("invalid session")
    session = next((item for item in sessions() if item["name"] == session_name), None)
    if not session:
        raise ValueError("session not found")
    allowed_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    suffix = allowed_types.get(content_type.split(";", 1)[0].lower())
    if not suffix:
        raise ValueError("Use a JPEG, PNG, WebP, or GIF image")
    _, project = project_path(session.get("project", "."))
    upload_dir = PROJECTS_PATH / ("" if project == "." else project) / ".ai-uploads"
    upload_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stem = re.sub(r"[^a-zA-Z0-9_.-]+", "-", Path(filename).stem).strip(".-")
    stem = (stem or "image")[:48]
    saved_name = f"{int(time.time())}-{stem}{suffix}"
    target = upload_dir / saved_name
    target.write_bytes(body)
    relative = target.relative_to(PROJECTS_PATH)
    if session.get("kind", "").startswith("windows-"):
        if not WINDOWS_PROJECTS:
            raise ValueError("Windows projects path is not configured")
        visible_path = (
            WINDOWS_PROJECTS.rstrip("\\")
            + "\\"
            + str(relative).replace("/", "\\")
        )
    else:
        visible_path = str(target)
    prompt = f'Please inspect the image at "{visible_path}" and '
    buffer_name = f"ai-upload-{uuid.uuid4().hex[:10]}"
    run_tmux("set-buffer", "-b", buffer_name, prompt)
    run_tmux("paste-buffer", "-d", "-b", buffer_name, "-t", session_name)
    return {"path": visible_path, "name": saved_name}


def scroll_session(session_name, action, lines=5):
    if not SESSION_RE.fullmatch(session_name):
        raise ValueError("invalid session")
    if run_tmux("has-session", "-t", session_name, check=False).returncode != 0:
        raise ValueError("session not found")
    if action not in {"up", "down", "page-up", "page-down"}:
        if action != "live":
            raise ValueError("invalid scroll action")
    with scroll_lock(session_name):
        if action == "live":
            run_tmux("send-keys", "-X", "-t", session_name, "cancel", check=False)
            return {"mode": "live", **scroll_state(session_name)}

        state = scroll_state(session_name)
        if not state["copy_mode"]:
            # Do not use `copy-mode -e`: `-e` exits copy mode when a downward
            # scroll reaches the bottom, which makes a delayed touch event look
            # like history mode reset itself.
            run_tmux("copy-mode", "-t", session_name)
        if action in {"page-up", "page-down"}:
            run_tmux("send-keys", "-X", "-t", session_name, action)
        else:
            lines = max(1, min(int(lines), 30))
            run_tmux(
                "send-keys",
                "-X",
                "-t",
                session_name,
                "-N",
                str(lines),
                f"scroll-{action}",
            )
        return {"mode": "scroll", **scroll_state(session_name)}


class Handler(BaseHTTPRequestHandler):
    server_version = "AI-Terminal-Dashboard/1"

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    def send_headers(self, status, content_type, length=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; frame-src 'self' "
            "http://localhost:7681 http://127.0.0.1:7681 "
            "http://*:7681; "
            "connect-src 'self' ws: wss:; img-src 'self' data:",
        )
        self.end_headers()

    def send_json(self, value, status=200):
        body = json.dumps(value, separators=(",", ":")).encode()
        self.send_headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def valid_origin(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if not origin or not host:
            return False
        return urllib.parse.urlparse(origin).netloc == host

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/sessions":
            self.send_json({"sessions": sessions()})
            return
        history_match = re.fullmatch(r"/api/sessions/([^/]+)/history", path)
        if history_match:
            try:
                query = urllib.parse.parse_qs(parsed.query)
                line_limit = int(
                    query.get("limit", [str(HISTORY_LINE_LIMIT)])[0]
                )
                self.send_json(
                    session_history(
                        urllib.parse.unquote(history_match.group(1)), line_limit
                    )
                )
            except (ValueError, subprocess.SubprocessError) as exc:
                self.send_json({"error": str(exc)}, 400)
            return
        if path == "/api/projects":
            projects = [
                {"value": ".", "label": "All projects"}
            ] + [
                {"value": item.name, "label": item.name}
                for item in sorted(PROJECTS_PATH.iterdir(), key=lambda item: item.name.lower())
                if item.is_dir() and not item.name.startswith(".") and item.name != "\\"
            ]
            self.send_json({"projects": projects})
            return
        if path == "/health":
            self.send_json({"ok": True})
            return

        relative = "index.html" if path == "/" else path.lstrip("/")
        target = (STATIC / relative).resolve()
        if STATIC.resolve() not in target.parents and target != STATIC.resolve():
            self.send_error(404)
            return
        if not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/manifest+json",
        }:
            content_type += "; charset=utf-8"
        self.send_headers(200, content_type, len(body))
        self.wfile.write(body)

    def do_POST(self):
        if not self.valid_origin():
            self.send_json({"error": "invalid origin"}, 403)
            return
        parsed = urllib.parse.urlparse(self.path)
        scroll_match = re.fullmatch(r"/api/sessions/([^/]+)/scroll", parsed.path)
        if scroll_match:
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                payload = json.loads(self.rfile.read(length))
                result = scroll_session(
                    urllib.parse.unquote(scroll_match.group(1)),
                    payload.get("action", ""),
                    payload.get("lines", 5),
                )
                self.send_json(result)
            except (
                ValueError,
                json.JSONDecodeError,
                subprocess.SubprocessError,
            ) as exc:
                self.send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/uploads":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 20 * 1024 * 1024:
                    raise ValueError("Image must be between 1 byte and 20 MB")
                query = urllib.parse.parse_qs(parsed.query)
                session_name = query.get("session", [""])[0]
                filename = query.get("filename", ["image"])[0]
                result = attach_upload(
                    session_name,
                    filename,
                    self.headers.get("Content-Type", ""),
                    self.rfile.read(length),
                )
                self.send_json(result, 201)
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                self.send_json({"error": str(exc)}, 400)
            return
        if parsed.path != "/api/sessions":
            self.send_json({"error": "not found"}, 404)
            return
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            payload = json.loads(self.rfile.read(length))
            kind = payload.get("kind")
            if kind not in KINDS:
                raise ValueError("invalid session kind")
            name = create_session(kind, payload.get("project", "."))
            self.send_json({"name": name}, 201)
        except (ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
            self.send_json({"error": str(exc)}, 400)

    def do_PATCH(self):
        if not self.valid_origin():
            self.send_json({"error": "invalid origin"}, 403)
            return
        prefix = "/api/sessions/"
        if not self.path.startswith(prefix):
            self.send_json({"error": "not found"}, 404)
            return
        old_name = urllib.parse.unquote(self.path[len(prefix) :])
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            payload = json.loads(self.rfile.read(length))
            new_name = str(payload.get("name", "")).strip()
            if not SESSION_RE.fullmatch(old_name) or not SESSION_RE.fullmatch(new_name):
                raise ValueError("Use letters, numbers, dots, dashes, or underscores")
            if run_tmux("has-session", "-t", new_name, check=False).returncode == 0:
                raise ValueError("That name already exists")
            run_tmux("rename-session", "-t", old_name, new_name)
            self.send_json({"name": new_name})
        except (ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
            self.send_json({"error": str(exc)}, 400)

    def do_DELETE(self):
        if not self.valid_origin():
            self.send_json({"error": "invalid origin"}, 403)
            return
        prefix = "/api/sessions/"
        if not self.path.startswith(prefix):
            self.send_json({"error": "not found"}, 404)
            return
        name = urllib.parse.unquote(self.path[len(prefix) :])
        if not SESSION_RE.fullmatch(name):
            self.send_json({"error": "invalid session"}, 400)
            return
        result = run_tmux("kill-session", "-t", name, check=False)
        if result.returncode != 0:
            self.send_json({"error": "session not found"}, 404)
            return
        self.send_json({"ok": True})


if __name__ == "__main__":
    os.chdir(STATIC)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
