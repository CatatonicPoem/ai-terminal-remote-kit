#!/usr/bin/env python3
"""Fail if a release tree contains common secrets or identifying artifacts."""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SKIP_DIRS = {".git", ".ruff_cache", "dist", "__pycache__"}
FORBIDDEN_NAMES = {
    "known_hosts",
    "login data",
    "history",
    "web data",
    "vpn tokens",
}
FORBIDDEN_SUFFIXES = {
    ".jsonl",
    ".key",
    ".log",
    ".p12",
    ".pem",
    ".pfx",
    ".png",
    ".pyc",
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


def release_problems(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in SKIP_DIRS for part in relative.parts) or not path.is_file():
            continue
        # This script necessarily contains the signatures it searches for.
        if path.resolve() == Path(__file__).resolve():
            continue
        lower_name = path.name.lower()
        if lower_name == ".env" or (
            lower_name.startswith(".env.") and lower_name != ".env.example"
        ):
            problems.append(f"forbidden artifact (local config): {relative}")
            continue
        if (
            lower_name in FORBIDDEN_NAMES
            or lower_name.startswith("id_")
            or "ed25519" in lower_name
            or (
                path.suffix.lower() in FORBIDDEN_SUFFIXES
                and relative not in ALLOWED_BINARY_PATHS
            )
        ):
            problems.append(f"forbidden artifact: {relative}")
            continue
        if relative in ALLOWED_BINARY_PATHS:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            problems.append(f"unreviewed binary file: {relative}")
            continue
        for label, pattern in TEXT_PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                problems.append(f"{label}: {relative}:{line}")
    return problems


def main() -> int:
    problems = release_problems()

    if problems:
        print("Release audit FAILED:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("Release audit passed: no blocked artifacts or identity patterns found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
