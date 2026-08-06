#!/usr/bin/env python3
import hmac
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = os.environ.get("AI_TERMINAL_HOST", "127.0.0.1")
PORT = int(os.environ.get("AI_TERMINAL_PORT", "7690"))
PROJECTS = os.environ.get("AI_TERMINAL_PROJECTS", str(Path.home() / "projects"))
PROJECTS_PATH = Path(PROJECTS).resolve()
STATIC = Path(__file__).with_name("web")
HISTORY_LINE_LIMIT = 50000
CONVERSATION_LIMIT = 10
SESSION_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$")
CONVERSATION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
TMUX_BIN = os.environ.get("AI_TERMINAL_TMUX_BIN", "/usr/bin/tmux")
TMUX_FIELD_SEPARATOR = "__AI_TERMINAL_FIELD_7E3C9D__"
ALLOWED_TAILSCALE_LOGIN = os.environ.get("AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN", "")
WINDOWS_POWERSHELL = os.environ.get(
    "AI_TERMINAL_WINDOWS_POWERSHELL",
    "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
)
WINDOWS_PROJECTS = os.environ.get("AI_TERMINAL_WINDOWS_PROJECTS", "")
WINDOWS_NPM_BIN = os.environ.get("AI_TERMINAL_WINDOWS_NPM_BIN", "")
KINDS = {
    "macos-codex",
    "macos-claude",
    "wsl-codex",
    "wsl-claude",
    "windows-codex",
    "windows-claude",
}
DEFAULT_KINDS = (
    {"macos-codex", "macos-claude"}
    if sys.platform == "darwin"
    else {"wsl-codex", "wsl-claude", "windows-codex", "windows-claude"}
)
ENABLED_KINDS = {
    kind.strip()
    for kind in os.environ.get(
        "AI_TERMINAL_ENABLED_KINDS", ",".join(sorted(DEFAULT_KINDS))
    ).split(",")
    if kind.strip()
}
if not ENABLED_KINDS or not ENABLED_KINDS <= KINDS:
    raise RuntimeError("AI_TERMINAL_ENABLED_KINDS contains an unsupported launcher")
SHELL_COMMANDS = {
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
    "macos-codex": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_MACOS_CODEX_COMMAND",
                "/bin/zsh -lc 'codex --no-alt-screen; exec /bin/zsh -l'",
            )
        )
    ),
    "macos-claude": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_MACOS_CLAUDE_COMMAND",
                "/bin/zsh -lc 'CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "
                "claude; exec /bin/zsh -l'",
            )
        )
    ),
}
SHELL_RESUME_COMMANDS = {
    "wsl-codex": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_WSL_CODEX_RESUME_COMMAND",
                "/bin/bash -lc 'codex resume {conversation} --no-alt-screen; "
                "exec /bin/bash -l'",
            )
        )
    ),
    "wsl-claude": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_WSL_CLAUDE_RESUME_COMMAND",
                "/bin/bash -lc 'CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "
                "claude --resume {conversation}; exec /bin/bash -l'",
            )
        )
    ),
    "macos-codex": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_MACOS_CODEX_RESUME_COMMAND",
                "/bin/zsh -lc 'codex resume {conversation} --no-alt-screen; "
                "exec /bin/zsh -l'",
            )
        )
    ),
    "macos-claude": tuple(
        shlex.split(
            os.environ.get(
                "AI_TERMINAL_MACOS_CLAUDE_RESUME_COMMAND",
                "/bin/zsh -lc 'CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "
                "claude --resume {conversation}; exec /bin/zsh -l'",
            )
        )
    ),
}
CONVERSATION_ROOTS = {
    "wsl-codex": Path(
        os.environ.get(
            "AI_TERMINAL_WSL_CODEX_SESSIONS",
            str(Path.home() / ".codex" / "sessions"),
        )
    ),
    "wsl-claude": Path(
        os.environ.get(
            "AI_TERMINAL_WSL_CLAUDE_PROJECTS",
            str(Path.home() / ".claude" / "projects"),
        )
    ),
    "macos-codex": Path(
        os.environ.get(
            "AI_TERMINAL_MACOS_CODEX_SESSIONS",
            str(Path.home() / ".codex" / "sessions"),
        )
    ),
    "macos-claude": Path(
        os.environ.get(
            "AI_TERMINAL_MACOS_CLAUDE_PROJECTS",
            str(Path.home() / ".claude" / "projects"),
        )
    ),
}
for conversation_kind, variable in {
    "windows-codex": "AI_TERMINAL_WINDOWS_CODEX_SESSIONS",
    "windows-claude": "AI_TERMINAL_WINDOWS_CLAUDE_PROJECTS",
}.items():
    if os.environ.get(variable):
        CONVERSATION_ROOTS[conversation_kind] = Path(os.environ[variable])
SCROLL_LOCKS = {}
SCROLL_LOCKS_GUARD = threading.Lock()
UPLOAD_DIR_NAME = ".ai-uploads"
UPLOAD_MAX_AGE_SECONDS = 24 * 60 * 60
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# PNG is sanitized with an allowlist: only chunks needed to render the image
# are kept, so unknown/private chunks and metadata (tEXt/zTXt/iTXt/eXIf/tIME,
# iCCP profile descriptions, and anything else) are dropped by default. APNG
# animation chunks are included so animated PNGs survive.
PNG_KEEP_CHUNKS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM",
    b"sRGB", b"bKGD", b"sBIT", b"pHYs", b"acTL", b"fcTL", b"fdAT",
}
# JPEG markers that carry no length field and are handled without a payload.
JPEG_STANDALONE_MARKERS = {0x01} | set(range(0xD0, 0xD8))  # TEM, RST0..RST7
# Segments that can hold EXIF/XMP/ICC/comment metadata. APP0 (JFIF) and APP14
# (Adobe) are dropped too unless they carry only their expected identifier, so
# oversized or spoofed APP0/APP14 payloads cannot smuggle data through.
JPEG_METADATA_MARKERS = set(range(0xE0, 0xF0)) | {0xFE}
JPEG_APP_SIGNATURES = {0xE0: (b"JFIF\x00", b"JFXX\x00"), 0xEE: (b"Adobe",)}


def run_tmux(*args, check=True):
    return subprocess.run(
        (TMUX_BIN, *args),
        check=check,
        text=True,
        capture_output=True,
        timeout=5,
    )


def scroll_lock(session_name):
    with SCROLL_LOCKS_GUARD:
        return SCROLL_LOCKS.setdefault(session_name, threading.Lock())


def scroll_state(session_name):
    state = (
        run_tmux(
            "display-message",
            "-p",
            "-t",
            session_name,
            f"#{{pane_in_mode}}{TMUX_FIELD_SEPARATOR}"
            f"#{{scroll_position}}{TMUX_FIELD_SEPARATOR}#{{history_size}}",
        )
        .stdout.strip()
        .split(TMUX_FIELD_SEPARATOR)
    )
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

    state = (
        run_tmux(
            "display-message",
            "-p",
            "-t",
            pane_id,
            f"#{{history_size}}{TMUX_FIELD_SEPARATOR}#{{pane_height}}"
            f"{TMUX_FIELD_SEPARATOR}#{{pane_width}}{TMUX_FIELD_SEPARATOR}#{{pane_in_mode}}",
        )
        .stdout.strip()
        .split(TMUX_FIELD_SEPARATOR)
    )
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
        f"#{{session_name}}{TMUX_FIELD_SEPARATOR}#{{session_windows}}"
        f"{TMUX_FIELD_SEPARATOR}#{{session_attached}}"
        f"{TMUX_FIELD_SEPARATOR}#{{session_activity}}",
        check=False,
    )
    if session_rows.returncode != 0:
        return []

    pane_rows = run_tmux(
        "list-panes",
        "-a",
        "-F",
        f"#{{session_name}}{TMUX_FIELD_SEPARATOR}#{{window_name}}"
        f"{TMUX_FIELD_SEPARATOR}#{{pane_active}}"
        f"{TMUX_FIELD_SEPARATOR}#{{pane_current_command}}"
        f"{TMUX_FIELD_SEPARATOR}#{{pane_dead}}"
        f"{TMUX_FIELD_SEPARATOR}#{{pane_current_path}}"
        f"{TMUX_FIELD_SEPARATOR}#{{pane_in_mode}}"
        f"{TMUX_FIELD_SEPARATOR}#{{scroll_position}}",
        check=False,
    )
    active = {}
    for line in pane_rows.stdout.splitlines():
        parts = line.split(TMUX_FIELD_SEPARATOR)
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
        parts = line.split(TMUX_FIELD_SEPARATOR)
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
        elif name.startswith("macos-codex"):
            process = "macOS · Codex"
            kind = "macos-codex"
        elif name.startswith("macos-claude"):
            process = "macOS · Claude"
            kind = "macos-claude"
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
            "macos-codex": "macOS · Codex",
            "macos-claude": "macOS · Claude",
        }.get(kind, process)
        project = project_option
        if not project:
            try:
                project = str(
                    Path(pane.get("cwd", PROJECTS)).resolve().relative_to(PROJECTS_PATH)
                )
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
    relative = (
        "." if target == PROJECTS_PATH else str(target.relative_to(PROJECTS_PATH))
    )
    return target, relative


def clean_title(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:117] + "…" if len(text) > 118 else text


def expected_conversation_cwd(kind, project):
    root = WINDOWS_PROJECTS if kind.startswith("windows-") else PROJECTS
    root = root.replace("\\", "/").rstrip("/")
    return root if project == "." else f"{root}/{project}"


def same_cwd(left, right):
    def canonical(value):
        return str(value or "").replace("\\", "/").rstrip("/").casefold()

    return canonical(left) == canonical(right)


def read_json_lines(path):
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    yield json.loads(line)
                except (json.JSONDecodeError, TypeError):
                    continue
    except OSError:
        return


def read_json_tail(path, byte_limit=256 * 1024):
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            start = max(0, size - byte_limit)
            stream.seek(start)
            if start:
                stream.readline()
            for line in stream:
                try:
                    yield json.loads(line.decode("utf-8", errors="replace"))
                except (json.JSONDecodeError, TypeError):
                    continue
    except OSError:
        return


def conversation_item(path, kind, project, conversation_id, title):
    modified = path.stat().st_mtime
    return {
        "id": conversation_id,
        "kind": kind,
        "project": project,
        "title": title or "Untitled conversation",
        "updated": datetime.fromtimestamp(modified, timezone.utc).isoformat(),
        "modified": modified,
    }


def codex_conversation(path, kind, project):
    records = read_json_lines(path)
    meta = next(records, None)
    if not meta or meta.get("type") != "session_meta":
        return None
    payload = meta.get("payload", {})
    conversation_id = payload.get("id")
    if (
        payload.get("source") != "cli"
        or not CONVERSATION_ID_RE.fullmatch(str(conversation_id or ""))
        or not same_cwd(payload.get("cwd"), expected_conversation_cwd(kind, project))
    ):
        return None
    title = ""
    for record in records:
        event = record.get("payload", {})
        if record.get("type") == "event_msg" and event.get("type") == "user_message":
            title = clean_title(event.get("message"))
            if title:
                break
    return conversation_item(path, kind, project, conversation_id, title)


def claude_conversation(path, kind, project):
    conversation_id = path.stem
    if not CONVERSATION_ID_RE.fullmatch(conversation_id):
        return None
    ai_title = ""
    last_prompt = ""
    for record in read_json_tail(path):
        if record.get("type") == "ai-title":
            ai_title = clean_title(record.get("aiTitle")) or ai_title
        elif record.get("type") == "last-prompt":
            value = record.get("lastPrompt", {})
            if isinstance(value, dict):
                last_prompt = clean_title(value.get("lastPrompt")) or last_prompt
    first_prompt = ""
    if not ai_title and not last_prompt:
        for record in read_json_lines(path):
            if record.get("type") != "user":
                continue
            content = record.get("message", {}).get("content")
            if isinstance(content, str) and not content.lstrip().startswith("<"):
                first_prompt = clean_title(content)
                break
    return conversation_item(
        path, kind, project, conversation_id, ai_title or first_prompt or last_prompt
    )


def conversations(project="."):
    _, project = project_path(project)
    result = []
    for kind, root in CONVERSATION_ROOTS.items():
        if kind not in ENABLED_KINDS:
            continue
        if not root.is_dir() or (kind.startswith("windows-") and not WINDOWS_PROJECTS):
            continue
        if kind.endswith("codex"):
            paths = root.glob("*/*/*/*.jsonl")
            parser = codex_conversation
        else:
            encoded = re.sub(
                r"[^a-zA-Z0-9]", "-", expected_conversation_cwd(kind, project)
            ).casefold()
            project_dir = next(
                (
                    path
                    for path in root.iterdir()
                    if path.is_dir() and path.name.casefold() == encoded
                ),
                None,
            )
            paths = project_dir.glob("*.jsonl") if project_dir else ()
            parser = claude_conversation
        try:
            recent = sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)[:50]
        except OSError:
            continue
        for path in recent:
            try:
                item = parser(path, kind, project)
                if item:
                    result.append(item)
            except OSError:
                continue
    result.sort(key=lambda item: item["modified"], reverse=True)
    for item in result:
        item.pop("modified", None)
    return result[:CONVERSATION_LIMIT]


def session_command(kind, project, resume=False, conversation_id=None):
    conversation_id = str(conversation_id or "")
    if resume and not conversation_id:
        raise ValueError("Choose a conversation to continue")
    if conversation_id and not CONVERSATION_ID_RE.fullmatch(conversation_id):
        raise ValueError("invalid conversation")
    if kind in SHELL_COMMANDS:
        if resume:
            return tuple(
                part.replace("{conversation}", conversation_id)
                for part in SHELL_RESUME_COMMANDS[kind]
            )
        return SHELL_COMMANDS[kind]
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
    if kind == "windows-codex":
        launch_args = (
            f" resume {conversation_id} --no-alt-screen"
            if resume and conversation_id
            else " --no-alt-screen"
        )
    else:
        launch_args = f" --resume {conversation_id}" if resume and conversation_id else ""
    return (
        WINDOWS_POWERSHELL,
        "-NoLogo",
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        (
            f"Set-Location -LiteralPath '{windows_project}'; "
            f"{launch_prefix}"
            f"& '{WINDOWS_NPM_BIN}\\{tool}'{launch_args}"
        ),
    )


def create_session(kind, project=".", resume=False, conversation_id=None):
    cwd, project = project_path(project)
    command = session_command(kind, project, resume, conversation_id)
    name = unique_name(kind)
    run_tmux("new-session", "-d", "-s", name, "-c", str(cwd), *command)
    run_tmux("set-option", "-t", name, "@ai_kind", kind)
    run_tmux("set-option", "-t", name, "@ai_project", project)
    return name


def _keep_jpeg_app_segment(marker, payload):
    """Decide whether an APPn/COM segment is safe to keep.

    Only APP0 (JFIF) and APP14 (Adobe) are kept, and only when they carry
    exactly their expected identifier and no more than their standard size.
    That drops JFXX thumbnails, oversized/spoofed APP0/APP14 payloads, and
    every other APPn/COM segment (EXIF, XMP, ICC, comments).
    """
    signatures = JPEG_APP_SIGNATURES.get(marker)
    if not signatures or not payload.startswith(signatures):
        return False
    if marker == 0xE0:  # JFIF header is 14 bytes; anything longer is a thumbnail
        return payload.startswith(b"JFIF\x00") and len(payload) <= 14
    if marker == 0xEE:  # Adobe APP14 is 12 bytes
        return len(payload) <= 12
    return False


def sanitize_jpeg(body):
    """Return the JPEG stripped of every metadata-bearing segment.

    Walks the full marker structure, including scan (SOS) data and any markers
    that follow it, dropping APPn/COM metadata everywhere and truncating at the
    end-of-image marker so appended images or trailing bytes are discarded.
    Raises ValueError on anything that does not parse as a JPEG, so
    unsanitizable uploads are rejected rather than written.
    """
    if body[:2] != b"\xff\xd8":
        raise ValueError("Upload is not a valid JPEG image")
    length_total = len(body)
    output = bytearray(b"\xff\xd8")
    index = 2
    while index + 2 <= length_total:
        if body[index] != 0xFF:
            raise ValueError("Upload is not a valid JPEG image")
        marker = body[index + 1]
        if marker == 0xFF:
            index += 1  # fill byte
            continue
        if marker == 0xD9:  # EOI: stop; drop anything appended after it
            output += b"\xff\xd9"
            return bytes(output)
        if marker in JPEG_STANDALONE_MARKERS:
            output += body[index : index + 2]
            index += 2
            continue
        if index + 4 > length_total:
            raise ValueError("Upload is not a valid JPEG image")
        length = int.from_bytes(body[index + 2 : index + 4], "big")
        segment_end = index + 2 + length
        if length < 2 or segment_end > length_total:
            raise ValueError("Upload is not a valid JPEG image")
        payload = bytes(body[index + 4 : segment_end])
        if marker == 0xDA:  # SOS: keep the header, then copy entropy-coded data
            output += body[index:segment_end]
            scan_start = segment_end
            cursor = scan_start
            while True:
                nxt = body.find(b"\xff", cursor)
                if nxt == -1 or nxt + 1 >= length_total:
                    raise ValueError("Upload is not a valid JPEG image")
                following = body[nxt + 1]
                if following == 0x00 or 0xD0 <= following <= 0xD7:
                    cursor = nxt + 2  # byte-stuffing or restart marker
                    continue
                output += body[scan_start:nxt]  # scan bytes, up to next marker
                index = nxt
                break
            continue
        if marker not in JPEG_METADATA_MARKERS or _keep_jpeg_app_segment(
            marker, payload
        ):
            output += body[index:segment_end]
        index = segment_end
    raise ValueError("Upload is not a valid JPEG image")


def sanitize_png(body):
    """Return the PNG with only rendering-relevant chunks (allowlist)."""
    if not body.startswith(PNG_SIGNATURE):
        raise ValueError("Upload is not a valid PNG image")
    output = bytearray(PNG_SIGNATURE)
    index = len(PNG_SIGNATURE)
    while index + 8 <= len(body):
        length = int.from_bytes(body[index : index + 4], "big")
        chunk_type = body[index + 4 : index + 8]
        chunk_end = index + 12 + length  # length + type + data + CRC
        if chunk_end > len(body):
            raise ValueError("Upload is not a valid PNG image")
        if chunk_type in PNG_KEEP_CHUNKS:
            output += body[index:chunk_end]
        if chunk_type == b"IEND":
            return bytes(output)
        index = chunk_end
    raise ValueError("Upload is not a valid PNG image")


def sanitize_image(content_type, body):
    if content_type == "image/jpeg":
        return sanitize_jpeg(body)
    if content_type == "image/png":
        return sanitize_png(body)
    raise ValueError("Only JPEG and PNG uploads can be sanitized")


def ensure_upload_gitignore(upload_dir):
    """Keep uploaded files out of git for any repository layout.

    A `*` .gitignore inside .ai-uploads/ makes git ignore every file there
    (including itself), whether the selected project is a repo root, a nested
    subdirectory, a linked worktree, or a submodule. This is self-contained in
    the private uploads directory and never touches the repo's tracked files.
    """
    marker = upload_dir / ".gitignore"
    if marker.exists():
        return
    try:
        marker.write_text("*\n", encoding="utf-8")
    except OSError:
        pass


def cleanup_uploads(upload_dir, max_age=UPLOAD_MAX_AGE_SECONDS):
    """Delete uploaded files older than max_age seconds."""
    if upload_dir.is_symlink() or not upload_dir.is_dir():
        return
    cutoff = time.time() - max_age
    for item in upload_dir.iterdir():
        try:
            if (
                not item.is_symlink()
                and item.is_file()
                and item.name != ".gitignore"
                and item.stat().st_mtime < cutoff
            ):
                item.unlink()
        except OSError:
            continue


def cleanup_all_uploads():
    try:
        upload_dirs = [PROJECTS_PATH / UPLOAD_DIR_NAME] + [
            item / UPLOAD_DIR_NAME
            for item in PROJECTS_PATH.iterdir()
            if item.is_dir() and not item.is_symlink()
        ]
    except OSError:
        return
    for upload_dir in upload_dirs:
        cleanup_uploads(upload_dir)


def attach_upload(session_name, filename, content_type, body):
    if not SESSION_RE.fullmatch(session_name):
        raise ValueError("invalid session")
    session = next((item for item in sessions() if item["name"] == session_name), None)
    if not session:
        raise ValueError("session not found")
    allowed_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
    }
    content_type = content_type.split(";", 1)[0].lower()
    suffix = allowed_types.get(content_type)
    if not suffix:
        raise ValueError(
            "Use a JPEG or PNG image; the dashboard re-encodes other formats"
        )
    body = sanitize_image(content_type, body)
    _, project = project_path(session.get("project", "."))
    project_dir = PROJECTS_PATH / ("" if project == "." else project)
    upload_dir = project_dir / UPLOAD_DIR_NAME
    upload_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    ensure_upload_gitignore(upload_dir)
    stem = re.sub(r"[^a-zA-Z0-9_.-]+", "-", Path(filename).stem).strip(".-")
    stem = (stem or "image")[:48]
    saved_name = f"{int(time.time())}-{uuid.uuid4().hex[:6]}-{stem}{suffix}"
    target = upload_dir / saved_name
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(target, flags, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(body)
    cleanup_uploads(upload_dir)
    relative = target.relative_to(PROJECTS_PATH)
    if session.get("kind", "").startswith("windows-"):
        if not WINDOWS_PROJECTS:
            raise ValueError("Windows projects path is not configured")
        visible_path = (
            WINDOWS_PROJECTS.rstrip("\\") + "\\" + str(relative).replace("/", "\\")
        )
    else:
        visible_path = str(target)
    prompt = f'Please inspect the image at "{visible_path}" and '
    buffer_name = f"ai-upload-{uuid.uuid4().hex[:10]}"
    run_tmux("set-buffer", "-b", buffer_name, prompt)
    run_tmux("paste-buffer", "-d", "-b", buffer_name, "-t", session_name)
    # Return only the stored basename. The absolute host path (visible_path)
    # is pasted into the session for the agent to read, but must never be sent
    # back to the remote client.
    return {"name": saved_name}


def scroll_session(session_name, action, lines=5):
    if not SESSION_RE.fullmatch(session_name):
        raise ValueError("invalid session")
    if run_tmux("has-session", "-t", session_name, check=False).returncode != 0:
        raise ValueError("session not found")
    if action not in {"up", "down", "page-up", "page-down"} and action != "live":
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


GENERIC_REQUEST_ERROR = "The terminal service could not complete that request"


def public_error(exc):
    """Map an exception to a client-safe error message.

    Curated ValueError (and its json.JSONDecodeError subclass) messages are
    intentional, non-revealing text and are returned verbatim. Subprocess and
    OS errors can carry full command lines and absolute host paths, so they are
    collapsed to a fixed message; the caller logs the exception type only.
    """
    if isinstance(exc, (OSError, subprocess.SubprocessError)):
        return GENERIC_REQUEST_ERROR
    return str(exc)


class Handler(BaseHTTPRequestHandler):
    server_version = "AI-Terminal-Dashboard/1"

    def log_message(self, fmt, *args):
        # Strip the query string before logging so upload metadata (session
        # names, filenames) sent in the URL never lands in journald. Mirrors
        # the sanitizing done in terminal_proxy.py's log_message override.
        message = fmt % args
        requestline = getattr(self, "requestline", "")
        if requestline:
            sanitized_path = self.path.split("?", 1)[0]
            sanitized_request_line = (
                f"{self.command} {sanitized_path} {self.request_version}"
            )
            message = message.replace(requestline, sanitized_request_line)
        print(f"{self.address_string()} - {message}", flush=True)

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

    def send_error_json(self, exc, status=400):
        # Log the exception type only. The full exception text can contain the
        # tmux/PowerShell command line and absolute paths, and stdout here is
        # captured by journald, so only a non-revealing breadcrumb is recorded.
        if isinstance(exc, (OSError, subprocess.SubprocessError)):
            self.log_message("request failed: %s", type(exc).__name__)
        self.send_json({"error": public_error(exc)}, status)

    def valid_origin(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host")
        if not origin or not host:
            return False
        return urllib.parse.urlparse(origin).netloc == host

    def authorized_request(self):
        login = self.headers.get("Tailscale-User-Login", "")
        if login:
            return bool(ALLOWED_TAILSCALE_LOGIN) and hmac.compare_digest(
                login, ALLOWED_TAILSCALE_LOGIN
            )
        host = urllib.parse.urlparse(f"//{self.headers.get('Host', '')}").hostname
        return host in {"127.0.0.1", "::1", "localhost"}

    def reject_unauthorized_request(self):
        if self.authorized_request():
            return False
        if self.headers.get("Tailscale-User-Login") and not ALLOWED_TAILSCALE_LOGIN:
            self.send_json(
                {
                    "error": (
                        "remote access now requires "
                        "AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN in .env; "
                        "rerun ./install.sh to add it"
                    )
                },
                403,
            )
            return True
        self.send_json({"error": "unauthorized Tailscale identity"}, 403)
        return True

    def do_GET(self):
        if self.reject_unauthorized_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/sessions":
            self.send_json({"sessions": sessions()})
            return
        if path == "/api/conversations":
            try:
                query = urllib.parse.parse_qs(parsed.query)
                self.send_json(
                    {"conversations": conversations(query.get("project", ["."])[0])}
                )
            except (ValueError, OSError) as exc:
                self.send_error_json(exc)
            return
        history_match = re.fullmatch(r"/api/sessions/([^/]+)/history", path)
        if history_match:
            try:
                query = urllib.parse.parse_qs(parsed.query)
                line_limit = int(query.get("limit", [str(HISTORY_LINE_LIMIT)])[0])
                self.send_json(
                    session_history(
                        urllib.parse.unquote(history_match.group(1)), line_limit
                    )
                )
            except (ValueError, subprocess.SubprocessError) as exc:
                self.send_error_json(exc)
            return
        if path == "/api/projects":
            projects = [{"value": ".", "label": "All projects"}] + [
                {"value": item.name, "label": item.name}
                for item in sorted(
                    PROJECTS_PATH.iterdir(), key=lambda item: item.name.lower()
                )
                if item.is_dir() and not item.name.startswith(".") and item.name != "\\"
            ]
            self.send_json({"projects": projects})
            return
        if path == "/api/config":
            self.send_json({"enabled_kinds": sorted(ENABLED_KINDS)})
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
        content_type = (
            mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        if target.name == "manifest.json":
            content_type = "application/manifest+json"
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/manifest+json",
        }:
            content_type += "; charset=utf-8"
        self.send_headers(200, content_type, len(body))
        self.wfile.write(body)

    def do_POST(self):
        if self.reject_unauthorized_request():
            return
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
                self.send_error_json(exc)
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
                self.send_error_json(exc)
            return
        if parsed.path != "/api/sessions":
            self.send_json({"error": "not found"}, 404)
            return
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            payload = json.loads(self.rfile.read(length))
            kind = str(payload.get("kind", ""))
            if kind not in ENABLED_KINDS:
                raise ValueError("invalid session kind")
            mode = str(payload.get("mode", "new"))
            if mode not in {"new", "continue"}:
                raise ValueError("invalid launch mode")
            name = create_session(
                kind,
                payload.get("project", "."),
                mode == "continue",
                payload.get("conversation"),
            )
            self.send_json({"name": name}, 201)
        except (ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
            self.send_error_json(exc)

    def do_PATCH(self):
        if self.reject_unauthorized_request():
            return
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
            self.send_error_json(exc)

    def do_DELETE(self):
        if self.reject_unauthorized_request():
            return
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
    cleanup_all_uploads()
    os.chdir(STATIC)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
