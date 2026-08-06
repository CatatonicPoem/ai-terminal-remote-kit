import json
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT))

import audit_release
import dashboard


def png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise AssertionError(f"not a PNG: {path}")
    return struct.unpack(">II", data[16:24])


class PwaAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads((WEB / "manifest.json").read_text())
        cls.html = (WEB / "index.html").read_text()

    def test_manifest_has_stable_standalone_identity(self) -> None:
        self.assertEqual(self.manifest["id"], "/")
        self.assertEqual(self.manifest["start_url"], "/")
        self.assertEqual(self.manifest["scope"], "/")
        self.assertEqual(self.manifest["display"], "standalone")
        self.assertTrue(self.manifest["name"])
        self.assertTrue(self.manifest["short_name"])

    def test_manifest_icons_exist_at_declared_dimensions(self) -> None:
        icons = self.manifest["icons"]
        declared = {(icon["src"], icon["sizes"], icon["purpose"]) for icon in icons}
        self.assertEqual(
            declared,
            {
                ("/icon-192.png", "192x192", "any"),
                ("/icon-512.png", "512x512", "any"),
                ("/icon-maskable-512.png", "512x512", "maskable"),
            },
        )
        for source, sizes, _ in declared:
            expected = tuple(int(value) for value in sizes.split("x"))
            self.assertEqual(png_dimensions(WEB / source.lstrip("/")), expected)

    def test_apple_touch_icon_is_png_with_expected_size(self) -> None:
        self.assertIn(
            '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">',
            self.html,
        )
        self.assertEqual(png_dimensions(WEB / "apple-touch-icon.png"), (180, 180))

    def test_install_ui_supports_native_prompt_and_apple_instructions(self) -> None:
        self.assertIn('window.addEventListener("beforeinstallprompt"', self.html)
        self.assertIn('window.addEventListener("appinstalled"', self.html)
        self.assertIn("Add to Home Screen", self.html)
        self.assertIn("Open as Web App", self.html)
        self.assertIn('(display-mode: standalone)', self.html)
        self.assertIn('id="installHero"', self.html)
        self.assertIn('id="installMenu"', self.html)

    def test_no_service_worker_can_intercept_terminal_or_api_traffic(self) -> None:
        self.assertNotIn("serviceWorker", self.html)
        self.assertFalse((WEB / "sw.js").exists())

    def test_release_audit_accepts_only_the_declared_app_icons(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "audit_release.py")],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_release_audit_still_rejects_arbitrary_png_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "screenshot.png").write_bytes(b"not a release asset")
            self.assertEqual(
                audit_release.release_problems(root),
                ["forbidden artifact: screenshot.png"],
            )

    def test_mobile_runtime_limits_terminal_connections_and_hidden_polling(self) -> None:
        self.assertIn('window.matchMedia("(max-width: 700px)").matches', self.html)
        self.assertIn("if (frameName === name) continue", self.html)
        self.assertIn("if (!document.hidden) refresh()", self.html)

    def test_continue_mode_is_explicit_and_does_not_leak_into_new_sessions(self) -> None:
        self.assertIn('mode = "new", conversation = null', self.html)
        self.assertIn('create(item.kind,item.project,"continue",item.id)', self.html)


class DashboardPwaResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, path: str) -> urllib.response.addinfourl:
        return urllib.request.urlopen(f"{self.base_url}{path}", timeout=2)

    def test_manifest_is_served_with_security_headers(self) -> None:
        with self.request("/manifest.json") as response:
            self.assertIn("application/manifest+json", response.headers["Content-Type"])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(json.load(response)["id"], "/")

    def test_icons_are_served_and_api_responses_remain_no_store(self) -> None:
        with self.request("/icon-192.png") as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        with self.request("/health") as response:
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(json.load(response), {"ok": True})

    def test_service_worker_route_is_absent(self) -> None:
        try:
            self.request("/sw.js")
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 404)
            error.close()
        else:
            self.fail("unexpected service worker response")


if __name__ == "__main__":
    unittest.main()
