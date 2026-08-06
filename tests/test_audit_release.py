"""Tests for audit_release.py.

All fixture strings are assembled at runtime from inert fragments so that the
literals in this file never form a match for audit_release's own patterns --
otherwise the release audit would flag its own test file. The `@`, the CGNAT
prefix, the `.ts.net` suffix, the `PRIVATE KEY` marker and the Windows path
separators are each kept split across a `+` so no contiguous match exists in
the source text, while the concatenated *runtime* value is a valid probe.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import audit_release  # noqa: E402


# --- inert fixture builders (see module docstring) ---------------------------
def real_email():
    return "dev" + "@" + "corp.acme-internal.io"


def placeholder_email():
    return "you" + "@" + "example.com"


def real_tailnet():
    return "host" + "." + "acmenet" + ".ts.net"


def placeholder_tailnet():
    return "mac" + "." + "example-tailnet" + ".ts.net"


def cgnat_ip():
    return "100." + "70.1.2"


def private_key_marker():
    return "-----BEGIN " + "OPENSSH PRIVATE KEY-----"


def windows_user_path():
    return "C:" + "\\Users\\" + "realperson"


class TestForbiddenArtifacts(unittest.TestCase):
    def _problems_for(self, filename, data=b"x"):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / filename).write_bytes(data)
            return audit_release.release_problems(root)

    def test_broadened_image_suffixes_are_rejected(self):
        for name in [
            "screenshot.jpg",
            "screenshot.jpeg",
            "photo.heic",
            "photo.heif",
            "clip.webp",
            "capture.gif",
            "scan.tiff",
            "scan.tif",
            "image.bmp",
            "old.png",
        ]:
            with self.subTest(name=name):
                self.assertEqual(
                    self._problems_for(name),
                    [f"forbidden artifact: {name}"],
                )

    def test_secret_files_are_rejected(self):
        for name in ["secret.pem", "server.key", "id_rsa", ".netrc", ".npmrc"]:
            with self.subTest(name=name):
                self.assertEqual(
                    self._problems_for(name),
                    [f"forbidden artifact: {name}"],
                )

    def test_local_env_is_rejected_but_example_allowed(self):
        self.assertEqual(
            self._problems_for(".env", b"SECRET=1"),
            ["forbidden artifact (local config): .env"],
        )
        self.assertEqual(self._problems_for(".env.example", b"SECRET="), [])

    def test_allowlisted_icons_still_pass(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            web = root / "web"
            web.mkdir()
            for icon in [
                "apple-touch-icon.png",
                "icon-192.png",
                "icon-512.png",
                "icon-maskable-512.png",
            ]:
                (web / icon).write_bytes(b"\x89PNG\r\n")
            self.assertEqual(audit_release.release_problems(root), [])


class TestTextPatterns(unittest.TestCase):
    def _scan(self, text):
        problems = []
        audit_release._scan_text(text, "probe", problems)
        return problems

    def test_detects_real_identifiers(self):
        self.assertTrue(any("email" in p for p in self._scan(real_email())))
        self.assertTrue(any("Tailscale DNS" in p for p in self._scan(real_tailnet())))
        self.assertTrue(any("CGNAT" in p for p in self._scan(cgnat_ip())))
        self.assertTrue(any("private key" in p for p in self._scan(private_key_marker())))
        self.assertTrue(any("Windows user path" in p for p in self._scan(windows_user_path())))

    def test_ignores_reserved_placeholders(self):
        self.assertEqual(self._scan(placeholder_email()), [])
        self.assertEqual(self._scan(placeholder_tailnet()), [])


class TestHistoryScan(unittest.TestCase):
    def setUp(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        import tempfile

        self._tmp = tempfile.mkdtemp()
        self.repo = Path(self._tmp)
        self._saved_root = audit_release.ROOT
        audit_release.ROOT = self.repo
        self._run("git", "init", "-q")
        self._run("git", "config", "user.email", "ci" + "@" + "example.com")
        self._run("git", "config", "user.name", "ci")

    def tearDown(self):
        audit_release.ROOT = self._saved_root
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _run(self, *args):
        subprocess.run(args, cwd=self.repo, check=True, capture_output=True)

    def _commit(self, message):
        self._run("git", "add", "-A")
        self._run("git", "commit", "-q", "-m", message)

    def test_flags_deleted_artifact_in_history(self):
        (self.repo / "screenshot.png").write_bytes(b"\x89PNG\r\n")
        self._commit("add screenshot")
        (self.repo / "screenshot.png").unlink()
        self._commit("delete screenshot")
        problems = audit_release.history_problems()
        self.assertTrue(
            any("git history" in p and "screenshot.png" in p for p in problems),
            problems,
        )

    def test_flags_deleted_secret_in_history(self):
        (self.repo / "notes.txt").write_text(
            "key: " + private_key_marker() + "\n", encoding="utf-8"
        )
        self._commit("add notes")
        (self.repo / "notes.txt").unlink()
        self._commit("remove notes")
        problems = audit_release.history_problems()
        self.assertTrue(
            any("history" in p and "private key" in p for p in problems), problems
        )


class TestDistScan(unittest.TestCase):
    def test_archive_flags_image_and_secret(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "release.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("screenshot.jpg", "binary-ish")
                zf.writestr("config/host.txt", "endpoint = " + real_tailnet())
            problems = audit_release._archive_problems(archive, Path("dist/release.zip"))
            self.assertTrue(any("screenshot.jpg" in p for p in problems), problems)
            self.assertTrue(any("Tailscale DNS" in p for p in problems), problems)

    def test_archive_allows_icons(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "release.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("web/icon-192.png", "\x89PNG")
            self.assertEqual(
                audit_release._archive_problems(archive, Path("dist/release.zip")), []
            )


if __name__ == "__main__":
    unittest.main()
