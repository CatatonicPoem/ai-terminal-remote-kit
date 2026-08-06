#!/usr/bin/env python3
"""Fail if a release tree, its Git history, or the built artifact contains
common secrets or identifying artifacts.

Three surfaces are audited:
  * the working tree (what a fresh clone shows),
  * the full reachable Git history (every blob ever committed on any ref,
    including files that were later deleted), and
  * the built artifact under ``dist/`` (the zip that actually ships).

The history and archive scans shell out to ``git`` and use only the standard
library on purpose: this kit is deliberately dependency-light, so there is no
trufflehog/gitleaks requirement. Automated scanning is a floor, not a ceiling --
manual inspection is still the final gate before anything goes public.
"""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SELF_NAME = Path(__file__).name
DIST_DIR = ROOT / "dist"

# Directories skipped only for the working-tree walk. ``dist`` is not skipped
# outright any more: it is audited separately as the shipped artifact.
WALK_SKIP_DIRS = {".git", ".ruff_cache", "__pycache__", "dist"}

FORBIDDEN_NAMES = {
    "known_hosts",
    "login data",
    "history",
    "web data",
    "vpn tokens",
    ".netrc",
    ".npmrc",
    "credentials",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
}
FORBIDDEN_SUFFIXES = {
    # secrets / keys / logs
    ".jsonl",
    ".key",
    ".log",
    ".p12",
    ".pem",
    ".pfx",
    ".pyc",
    # photo / metadata-bearing image formats (screenshots leak EXIF, paths)
    ".png",
    ".jpg",
    ".jpeg",
    ".heic",
    ".heif",
    ".webp",
    ".gif",
    ".tif",
    ".tiff",
    ".bmp",
}
ALLOWED_BINARY_PATHS = {
    Path("web/apple-touch-icon.png"),
    Path("web/icon-192.png"),
    Path("web/icon-512.png"),
    Path("web/icon-maskable-512.png"),
}
TEXT_PATTERNS = {
    "private key": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
    "email address": re.compile(
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE
    ),
    "real Tailscale DNS name": re.compile(
        r"\b(?!example\.)[a-z0-9-]+\.[a-z0-9-]+\.ts\.net\b", re.IGNORECASE
    ),
    "Tailscale/CGNAT IP": re.compile(
        r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2}\b"
    ),
    "Windows user path": re.compile(
        r"C:\\Users\\(?!YOUR_WINDOWS_USER\b)[^\\\s]+", re.IGNORECASE
    ),
    "WSL Windows user path": re.compile(
        r"/mnt/c/Users/(?!YOUR_WINDOWS_USER\b)[^/\s]+", re.IGNORECASE
    ),
}

# Reserved documentation placeholders (RFC 2606 / RFC 6761) that intentionally
# appear in this kit's docs and fixtures. Real values are still flagged; these
# are not, so a historical README example never fails the audit.
_PLACEHOLDER_EMAIL_DOMAIN = re.compile(
    r"(?:^|\.)(?:example(?:\.(?:com|org|net))?|test|invalid|localhost)$",
    re.IGNORECASE,
)


def _is_placeholder(label, matched):
    """True if a pattern match is a documented placeholder, not a real value."""
    if label == "email address":
        domain = matched.rsplit("@", 1)[-1]
        return bool(_PLACEHOLDER_EMAIL_DOMAIN.search(domain))
    if label == "real Tailscale DNS name":
        return "example" in matched.lower()
    return False


def _artifact_reason(name, relative):
    """Return a reason string if ``name`` is a forbidden artifact, else None.

    ``relative`` is the path used for the icon allowlist; pass the entry path
    for archive members so the allowlisted icons still pass inside the zip.
    """
    lower = name.lower()
    if lower == ".env" or (
        lower.startswith(".env.") and lower != ".env.example"
    ):
        return "forbidden artifact (local config)"
    if (
        lower in FORBIDDEN_NAMES
        or lower.startswith("id_")
        or "ed25519" in lower
        or (
            Path(name).suffix.lower() in FORBIDDEN_SUFFIXES
            and relative not in ALLOWED_BINARY_PATHS
        )
    ):
        return "forbidden artifact"
    return None


def _scan_text(text, location, problems):
    for label, pattern in TEXT_PATTERNS.items():
        for match in pattern.finditer(text):
            if _is_placeholder(label, match.group(0)):
                continue
            line = text.count("\n", 0, match.start()) + 1
            problems.append(f"{label}: {location}:{line}")


def release_problems(root: Path = ROOT) -> list[str]:
    """Audit a working tree rooted at ``root`` (no history, no archive).

    Kept as the stable entry point used by the test suite.
    """
    problems: list[str] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in WALK_SKIP_DIRS for part in relative.parts) or not path.is_file():
            continue
        # This script necessarily contains the signatures it searches for.
        if path.resolve() == Path(__file__).resolve():
            continue
        reason = _artifact_reason(path.name, relative)
        if reason:
            problems.append(f"{reason}: {relative}")
            continue
        if relative in ALLOWED_BINARY_PATHS:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            problems.append(f"unreviewed binary file: {relative}")
            continue
        _scan_text(text, relative, problems)
    return problems


def _git_output(*args):
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )


def _in_git_repo():
    try:
        _git_output("rev-parse", "--git-dir")
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def history_problems() -> list[str]:
    """Audit every blob reachable from any ref, including deleted files.

    Enumerates objects with ``git rev-list --objects --all`` and streams their
    contents through a single ``git cat-file --batch`` so even a large history
    is one subprocess, not one per blob.
    """
    problems: list[str] = []
    if not _in_git_repo():
        # Unpacked tarball or non-repo checkout: nothing to scan here.
        return problems

    listing = _git_output("rev-list", "--objects", "--all").stdout
    sha_to_path = {}
    for line in listing.decode("utf-8", "replace").splitlines():
        if " " in line:
            sha, path = line.split(" ", 1)
            sha_to_path[sha] = path
    if not sha_to_path:
        return problems

    batch = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=ROOT,
        input=("\n".join(sha_to_path) + "\n").encode(),
        capture_output=True,
        check=True,
    ).stdout

    reported_artifacts = set()
    index = 0
    total = len(batch)
    while index < total:
        newline = batch.find(b"\n", index)
        if newline == -1:
            break
        header = batch[index:newline].decode("utf-8", "replace").split()
        index = newline + 1
        if len(header) != 3:
            break
        sha, object_type, size = header[0], header[1], int(header[2])
        data = batch[index : index + size]
        index += size + 1  # skip the trailing newline cat-file appends
        if object_type != "blob":
            continue
        path = sha_to_path.get(sha)
        if path is None:
            continue
        relative = Path(path)
        name = relative.name
        # The audit script necessarily contains its own signatures.
        if name == SELF_NAME:
            continue
        reason = _artifact_reason(name, relative)
        if reason:
            key = (reason, path)
            if key not in reported_artifacts:
                reported_artifacts.add(key)
                problems.append(f"{reason} in git history: {path}")
            continue
        if relative in ALLOWED_BINARY_PATHS:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            # Unknown binary blobs in history are handled by the name/suffix
            # checks above; we do not text-scan them.
            continue
        _scan_text(text, f"(history) {path}", problems)
    return problems


def _archive_problems(archive, relative):
    problems: list[str] = []
    try:
        zip_file = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        return [f"unreadable archive: {relative}"]
    with zip_file:
        for info in zip_file.infolist():
            if info.is_dir():
                continue
            entry = info.filename
            entry_path = Path(entry)
            name = entry_path.name
            if name == SELF_NAME:
                continue
            reason = _artifact_reason(name, entry_path)
            if reason:
                problems.append(f"{reason} in archive {relative}: {entry}")
                continue
            if entry_path in ALLOWED_BINARY_PATHS:
                continue
            try:
                text = zip_file.read(info).decode("utf-8")
            except UnicodeDecodeError:
                problems.append(
                    f"unreviewed binary file in archive {relative}: {entry}"
                )
                continue
            _scan_text(text, f"(archive {relative}) {entry}", problems)
    return problems


def dist_problems(dist: Path = DIST_DIR) -> list[str]:
    """Audit the built artifact(s) under ``dist/`` -- what actually ships."""
    problems: list[str] = []
    if not dist.exists():
        return problems
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if path.suffix.lower() == ".zip":
            problems.extend(_archive_problems(path, relative))
            continue
        reason = _artifact_reason(path.name, Path(path.name))
        if reason:
            problems.append(f"{reason} in dist: {relative}")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            problems.append(f"unreviewed binary file in dist: {relative}")
            continue
        _scan_text(text, f"(dist) {relative}", problems)
    return problems


def all_problems() -> list[str]:
    problems = release_problems() + history_problems() + dist_problems()
    seen = set()
    unique: list[str] = []
    for problem in problems:
        if problem not in seen:
            seen.add(problem)
            unique.append(problem)
    return unique


def main() -> int:
    problems = all_problems()

    if problems:
        print("Release audit FAILED:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "\nAutomated scanning is a floor, not a ceiling: still inspect the "
            "tree by hand before publishing.",
            file=sys.stderr,
        )
        return 1
    print("Release audit passed: no blocked artifacts or identity patterns found.")
    print("Reminder: automated scanning is a floor, not a ceiling -- do a final "
          "manual pass before going public.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
