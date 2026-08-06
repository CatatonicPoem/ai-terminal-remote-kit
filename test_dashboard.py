#!/usr/bin/env python3
from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import zlib
from contextlib import redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import dashboard
import terminal_proxy


class DashboardTests(unittest.TestCase):
    def completed(
        self, stdout: str = "", returncode: int = 0
    ) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess((), returncode, stdout=stdout, stderr="")

    def test_sessions_parses_printable_separator_with_macos_kind(self) -> None:
        separator = dashboard.TMUX_FIELD_SEPARATOR

        def fake_run_tmux(
            *args: str, check: bool = True
        ) -> subprocess.CompletedProcess:
            if args[0] == "list-sessions":
                return self.completed(
                    separator.join(("macos-codex", "1", "0", "123")) + "\n"
                )
            if args[0] == "list-panes":
                return self.completed(
                    separator.join(
                        (
                            "macos-codex",
                            "zsh",
                            "1",
                            "zsh",
                            "0",
                            "/Users/example/projects/demo",
                            "0",
                            "0",
                        )
                    )
                    + "\n"
                )
            if args[0] == "show-option" and args[-1] == "@ai_kind":
                return self.completed("macos-codex\n")
            if args[0] == "show-option" and args[-1] == "@ai_project":
                return self.completed("demo\n")
            raise AssertionError(args)

        with patch.object(dashboard, "run_tmux", side_effect=fake_run_tmux):
            self.assertEqual(
                dashboard.sessions(),
                [
                    {
                        "name": "macos-codex",
                        "windows": 1,
                        "attached": 0,
                        "activity": 123,
                        "window": "zsh",
                        "process": "macOS · Codex",
                        "dead": False,
                        "kind": "macos-codex",
                        "project": "demo",
                        "copy_mode": False,
                        "scroll_position": 0,
                    }
                ],
            )

    def test_macos_commands_use_native_login_shell(self) -> None:
        self.assertEqual(
            dashboard.session_command("macos-codex", "."),
            ("/bin/zsh", "-lc", "codex --no-alt-screen; exec /bin/zsh -l"),
        )
        self.assertEqual(
            dashboard.session_command("macos-claude", "."),
            (
                "/bin/zsh",
                "-lc",
                "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 claude; exec /bin/zsh -l",
            ),
        )

    def test_macos_commands_resume_validated_conversations(self) -> None:
        conversation = "12345678-1234-1234-1234-123456789abc"
        self.assertEqual(
            dashboard.session_command("macos-codex", ".", True, conversation),
            (
                "/bin/zsh",
                "-lc",
                f"codex resume {conversation} --no-alt-screen; exec /bin/zsh -l",
            ),
        )
        self.assertEqual(
            dashboard.session_command("macos-claude", ".", True, conversation),
            (
                "/bin/zsh",
                "-lc",
                (
                    "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 "
                    f"claude --resume {conversation}; exec /bin/zsh -l"
                ),
            ),
        )

    def test_resume_rejects_unvalidated_conversation_identifier(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid conversation"):
            dashboard.session_command("macos-codex", ".", True, "$(touch nope)")

    def test_loopback_requests_do_not_require_tailscale_identity(self) -> None:
        handler = object.__new__(dashboard.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "127.0.0.1:7690"
        self.assertTrue(handler.authorized_request())

    def test_remote_requests_require_configured_tailscale_identity(self) -> None:
        handler = object.__new__(dashboard.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "device.invalid:9443"
        handler.headers["Tailscale-User-Login"] = "owner-login"
        with patch.object(dashboard, "ALLOWED_TAILSCALE_LOGIN", "owner-login"):
            self.assertTrue(handler.authorized_request())
        with patch.object(dashboard, "ALLOWED_TAILSCALE_LOGIN", "other-login"):
            self.assertFalse(handler.authorized_request())

    def test_tailscale_identity_cannot_bypass_auth_with_loopback_host(self) -> None:
        handler = object.__new__(dashboard.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "127.0.0.1:7690"
        handler.headers["Tailscale-User-Login"] = "other-login"
        with patch.object(dashboard, "ALLOWED_TAILSCALE_LOGIN", "owner-login"):
            self.assertFalse(handler.authorized_request())


class UploadHygieneTests(unittest.TestCase):
    @staticmethod
    def jpeg_segment(marker: int, payload: bytes) -> bytes:
        return bytes((0xFF, marker)) + (len(payload) + 2).to_bytes(2, "big") + payload

    @staticmethod
    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data)
        return len(data).to_bytes(4, "big") + chunk_type + data + crc.to_bytes(4, "big")

    def test_jpeg_exif_and_comment_segments_are_stripped(self) -> None:
        body = (
            b"\xff\xd8"
            + self.jpeg_segment(0xE0, b"JFIF\x00\x01\x02\x01\x00\x48\x00\x48\x00\x00")
            + self.jpeg_segment(0xE1, b"Exif\x00\x00SYNTHETIC-GPS-PAYLOAD")
            + self.jpeg_segment(0xFE, b"synthetic comment")
            + self.jpeg_segment(0xDB, bytes(65))
            + self.jpeg_segment(0xDA, b"\x01\x00")
            + b"\x12\x34\xff\xd9"
        )
        sanitized = dashboard.sanitize_image("image/jpeg", body)
        self.assertNotIn(b"Exif", sanitized)
        self.assertNotIn(b"SYNTHETIC-GPS-PAYLOAD", sanitized)
        self.assertNotIn(b"synthetic comment", sanitized)
        self.assertIn(b"JFIF", sanitized)
        self.assertIn(self.jpeg_segment(0xDB, bytes(65)), sanitized)
        self.assertTrue(sanitized.startswith(b"\xff\xd8"))
        self.assertTrue(sanitized.endswith(b"\x12\x34\xff\xd9"))

    def test_png_text_chunks_are_stripped(self) -> None:
        body = (
            b"\x89PNG\r\n\x1a\n"
            + self.png_chunk(b"IHDR", bytes(13))
            + self.png_chunk(b"tEXt", b"Author\x00placeholder-person")
            + self.png_chunk(b"tIME", bytes(7))
            + self.png_chunk(b"IDAT", b"\x00")
            + self.png_chunk(b"IEND", b"")
        )
        sanitized = dashboard.sanitize_image("image/png", body)
        self.assertNotIn(b"tEXt", sanitized)
        self.assertNotIn(b"placeholder-person", sanitized)
        self.assertNotIn(b"tIME", sanitized)
        self.assertIn(self.png_chunk(b"IHDR", bytes(13)), sanitized)
        self.assertIn(self.png_chunk(b"IDAT", b"\x00"), sanitized)
        self.assertTrue(sanitized.endswith(self.png_chunk(b"IEND", b"")))

    def test_unsanitizable_uploads_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "JPEG and PNG"):
            dashboard.sanitize_image("image/webp", b"RIFF0000WEBP")
        with self.assertRaisesRegex(ValueError, "valid JPEG"):
            dashboard.sanitize_image("image/jpeg", b"\x89PNG\r\n\x1a\n")
        with self.assertRaisesRegex(ValueError, "valid PNG"):
            dashboard.sanitize_image("image/png", b"\xff\xd8\xff\xd9")

    def test_jpeg_restart_marker_cannot_smuggle_exif(self) -> None:
        # A standalone RST marker before an APP1 segment used to desync the
        # length walk and let the whole EXIF block through verbatim.
        body = (
            b"\xff\xd8"
            + b"\xff\xd0"  # RST0: no length field
            + self.jpeg_segment(0xE1, b"Exif\x00\x00SYNTHETIC-GPS-PAYLOAD")
            + self.jpeg_segment(0xDA, b"\x01\x00")
            + b"\x12\x34\xff\xd9"
        )
        sanitized = dashboard.sanitize_image("image/jpeg", body)
        self.assertNotIn(b"SYNTHETIC-GPS-PAYLOAD", sanitized)
        self.assertNotIn(b"Exif", sanitized)

    def test_jpeg_drops_data_appended_after_end_of_image(self) -> None:
        # Motion-photo / MPF files append a second image with its own GPS after
        # the first frame's EOI; nothing past EOI may survive.
        second_image = (
            b"\xff\xd8"
            + self.jpeg_segment(0xE1, b"Exif\x00\x00APPENDED-SECOND-IMAGE-GPS")
            + self.jpeg_segment(0xDA, b"\x01\x00")
            + b"\x00\xff\xd9"
        )
        body = (
            b"\xff\xd8"
            + self.jpeg_segment(0xDA, b"\x01\x00")
            + b"\x12\x34\xff\xd9"
            + second_image
            + b"TRAILING-BLOB"
        )
        sanitized = dashboard.sanitize_image("image/jpeg", body)
        self.assertNotIn(b"APPENDED-SECOND-IMAGE-GPS", sanitized)
        self.assertNotIn(b"TRAILING-BLOB", sanitized)
        self.assertTrue(sanitized.endswith(b"\xff\xd9"))

    def test_jpeg_drops_oversized_app0_and_app14_payloads(self) -> None:
        body = (
            b"\xff\xd8"
            + self.jpeg_segment(0xE0, b"JFIF\x00" + b"HIDDEN-IN-APP0" * 4)
            + self.jpeg_segment(0xEE, b"Adobe" + b"HIDDEN-IN-APP14" * 4)
            + self.jpeg_segment(0xDA, b"\x01\x00")
            + b"\x12\x34\xff\xd9"
        )
        sanitized = dashboard.sanitize_image("image/jpeg", body)
        self.assertNotIn(b"HIDDEN-IN-APP0", sanitized)
        self.assertNotIn(b"HIDDEN-IN-APP14", sanitized)

    def test_png_allowlist_drops_iccp_and_unknown_chunks(self) -> None:
        body = (
            b"\x89PNG\r\n\x1a\n"
            + self.png_chunk(b"IHDR", bytes(13))
            + self.png_chunk(b"iCCP", b"name\x00\x00DEVICE-PROFILE-TEXT")
            + self.png_chunk(b"prVw", b"PRIVATE-CHUNK-PAYLOAD")
            + self.png_chunk(b"IDAT", b"\x00")
            + self.png_chunk(b"IEND", b"")
        )
        sanitized = dashboard.sanitize_image("image/png", body)
        self.assertNotIn(b"DEVICE-PROFILE-TEXT", sanitized)
        self.assertNotIn(b"PRIVATE-CHUNK-PAYLOAD", sanitized)
        self.assertIn(self.png_chunk(b"IDAT", b"\x00"), sanitized)

    def test_upload_gitignore_is_written_once_for_any_layout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_dir = Path(temporary_directory) / ".ai-uploads"
            upload_dir.mkdir()
            dashboard.ensure_upload_gitignore(upload_dir)
            dashboard.ensure_upload_gitignore(upload_dir)
            marker = upload_dir / ".gitignore"
            self.assertEqual(marker.read_text(encoding="utf-8"), "*\n")

    def test_cleanup_removes_only_uploads_older_than_a_day(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_dir = Path(temporary_directory)
            stale = upload_dir / "stale.jpg"
            fresh = upload_dir / "fresh.jpg"
            stale.write_bytes(b"\xff\xd8\xff\xd9")
            fresh.write_bytes(b"\xff\xd8\xff\xd9")
            expired = time.time() - dashboard.UPLOAD_MAX_AGE_SECONDS - 60
            os.utime(stale, (expired, expired))
            dashboard.cleanup_uploads(upload_dir)
            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())

    def test_upload_response_excludes_absolute_host_path(self) -> None:
        minimal_png = (
            b"\x89PNG\r\n\x1a\n"
            + self.png_chunk(b"IHDR", bytes(13))
            + self.png_chunk(b"IDAT", b"\x00")
            + self.png_chunk(b"IEND", b"")
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            projects_path = Path(temporary_directory).resolve()
            session = {
                "name": "wsl-claude",
                "project": ".",
                "kind": "wsl-claude",
            }
            with patch.object(dashboard, "PROJECTS_PATH", projects_path), patch.object(
                dashboard, "sessions", return_value=[session]
            ), patch.object(
                dashboard, "run_tmux", return_value=self.completed()
            ):
                result = dashboard.attach_upload(
                    "wsl-claude", "private-photo.png", "image/png", minimal_png
                )
        # The response must carry no absolute path and no path separators at
        # all: only the opaque stored basename.
        self.assertNotIn("path", result)
        self.assertNotIn(str(projects_path), json.dumps(result))
        self.assertNotIn("/", result["name"])
        self.assertNotIn("\\", result["name"])
        self.assertTrue(result["name"].endswith(".png"))

    def completed(
        self, stdout: str = "", returncode: int = 0
    ) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess((), returncode, stdout=stdout, stderr="")


class LogAndErrorHygieneTests(unittest.TestCase):
    def test_log_message_strips_query_string(self) -> None:
        handler = object.__new__(dashboard.Handler)
        handler.client_address = ("198.51.100.7", 54321)
        handler.command = "POST"
        handler.request_version = "HTTP/1.1"
        handler.path = "/api/uploads?session=secret-session&filename=private-photo.png"
        handler.requestline = (
            "POST /api/uploads?session=secret-session"
            "&filename=private-photo.png HTTP/1.1"
        )
        stream = io.StringIO()
        with redirect_stdout(stream):
            handler.log_message('"%s" %s %s', handler.requestline, "201", "-")
        logged = stream.getvalue()
        self.assertIn("/api/uploads", logged)
        self.assertNotIn("secret-session", logged)
        self.assertNotIn("private-photo.png", logged)
        self.assertNotIn("?", logged)

    def test_subprocess_error_maps_to_fixed_client_message(self) -> None:
        error = subprocess.CalledProcessError(
            1, ["/usr/bin/tmux", "new-session", "-c", "/home/example/projects/secret"]
        )
        message = dashboard.public_error(error)
        self.assertEqual(message, dashboard.GENERIC_REQUEST_ERROR)
        self.assertNotIn("tmux", message)
        self.assertNotIn("secret", message)
        self.assertNotIn("/home/example", message)

    def test_os_error_maps_to_fixed_client_message(self) -> None:
        error = OSError(2, "No such file or directory: /home/example/projects/secret")
        message = dashboard.public_error(error)
        self.assertEqual(message, dashboard.GENERIC_REQUEST_ERROR)
        self.assertNotIn("secret", message)

    def test_value_error_message_is_preserved(self) -> None:
        self.assertEqual(
            dashboard.public_error(ValueError("invalid session")),
            "invalid session",
        )


class TerminalProxyTests(unittest.TestCase):
    def test_terminal_proxy_routes_dashboard_and_ttyd_paths(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.path = "/api/sessions"
        self.assertEqual(handler.upstream_port(), terminal_proxy.DASHBOARD_PORT)
        handler.path = "/terminal/?arg=macos-codex"
        self.assertEqual(handler.upstream_port(), terminal_proxy.TTYD_PORT)

    def test_terminal_proxy_supports_dashboard_mutation_methods(self) -> None:
        for method in ("do_POST", "do_PATCH", "do_DELETE"):
            self.assertTrue(hasattr(terminal_proxy.Handler, method))

    def test_terminal_proxy_requires_exact_tailscale_identity(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Tailscale-User-Login"] = "owner-login"
        with patch.object(terminal_proxy, "ALLOWED_TAILSCALE_LOGIN", "owner-login"):
            self.assertTrue(handler.authorized_request())
        with patch.object(terminal_proxy, "ALLOWED_TAILSCALE_LOGIN", "other-login"):
            self.assertFalse(handler.authorized_request())

    def test_terminal_proxy_fails_closed_without_configured_identity(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Tailscale-User-Login"] = "owner-login"
        with patch.object(terminal_proxy, "ALLOWED_TAILSCALE_LOGIN", ""):
            self.assertFalse(handler.authorized_request())

    def test_terminal_proxy_rejects_cross_site_origin(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "mac.tailnet.invalid:9443"
        handler.headers["Origin"] = "https://evil.example"
        self.assertFalse(handler.valid_client_origin())

    def test_terminal_proxy_accepts_matching_origin(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "mac.tailnet.invalid:9443"
        handler.headers["Origin"] = "https://mac.tailnet.invalid:9443"
        self.assertTrue(handler.valid_client_origin())

    def test_terminal_proxy_allows_missing_origin_for_native_clients(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "mac.tailnet.invalid:9443"
        self.assertTrue(handler.valid_client_origin())

    def test_terminal_proxy_handle_request_enforces_origin_gate(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "mac.tailnet.invalid:9443"
        handler.headers["Origin"] = "https://evil.example"
        handler.headers["Tailscale-User-Login"] = "owner-login"
        rejections = []
        handler.reject_unauthorized_request = lambda: rejections.append(True)
        with patch.object(terminal_proxy, "ALLOWED_TAILSCALE_LOGIN", "owner-login"):
            handler.handle_request()
        self.assertEqual(rejections, [True])

    def test_terminal_proxy_rejects_null_and_empty_origin(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Host"] = "mac.tailnet.invalid:9443"
        handler.headers["Origin"] = "null"
        self.assertFalse(handler.valid_client_origin())
        handler.headers.replace_header("Origin", "")
        self.assertFalse(handler.valid_client_origin())

    def test_terminal_proxy_rejects_origin_without_host(self) -> None:
        handler = object.__new__(terminal_proxy.Handler)
        handler.headers = Message()
        handler.headers["Origin"] = "https://mac.tailnet.invalid:9443"
        self.assertFalse(handler.valid_client_origin())


if __name__ == "__main__":
    unittest.main()
