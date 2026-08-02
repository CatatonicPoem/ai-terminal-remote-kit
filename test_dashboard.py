#!/usr/bin/env python3
from __future__ import annotations

import subprocess
import unittest
from email.message import Message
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
                    separator.join(
                        (
                            "macos-codex",
                            "1",
                            "0",
                            "123",
                            "macos-codex",
                            "demo",
                            "macos-codex",
                            "ai-deck",
                            "",
                        )
                    )
                    + "\n"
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
                        "display_name": "macos-codex",
                        "source": "ai-deck",
                        "focus_url": "",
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

    def test_sessions_exposes_valid_warp_companion_metadata(self) -> None:
        separator = dashboard.TMUX_FIELD_SEPARATOR
        focus_url = "warp://session/0123456789abcdef0123456789abcdef"

        def fake_run_tmux(
            *args: str, check: bool = True
        ) -> subprocess.CompletedProcess:
            if args[0] == "list-sessions":
                return self.completed(
                    separator.join(
                        (
                            "warp-0123456789ab",
                            "1",
                            "1",
                            "456",
                            "warp",
                            "ARG",
                            "ARG",
                            "warp",
                            focus_url,
                        )
                    )
                    + "\n"
                )
            if args[0] == "list-panes":
                return self.completed(
                    separator.join(
                        (
                            "warp-0123456789ab",
                            "ARG",
                            "1",
                            "zsh",
                            "0",
                            "/Users/example/projects/ARG",
                            "0",
                            "0",
                        )
                    )
                    + "\n"
                )
            raise AssertionError(args)

        with patch.object(dashboard, "run_tmux", side_effect=fake_run_tmux):
            session = dashboard.sessions()[0]

        self.assertEqual(session["kind"], "warp")
        self.assertEqual(session["process"], "Warp · ARG")
        self.assertEqual(session["display_name"], "ARG")
        self.assertEqual(session["source"], "warp")
        self.assertEqual(session["focus_url"], focus_url)

    def test_sessions_drops_untrusted_focus_url(self) -> None:
        self.assertEqual(dashboard.valid_focus_url("https://attacker.invalid"), "")
        self.assertEqual(dashboard.valid_focus_url("javascript:alert(1)"), "")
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


if __name__ == "__main__":
    unittest.main()
