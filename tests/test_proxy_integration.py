"""End-to-end forwarding tests for terminal_proxy.

Unlike the unit tests in test_dashboard.py, these start real loopback
upstreams and drive actual HTTP and WebSocket traffic through the proxy, so a
regression in request forwarding, body handling, header stripping, or the
WebSocket relay fails loudly instead of shipping silently.
"""

import http.client
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import terminal_proxy  # noqa: E402

OWNER_LOGIN = "owner-login"


class RecordingUpstream(BaseHTTPRequestHandler):
    """Fake dashboard/ttyd HTTP upstream that records what it received."""

    protocol_version = "HTTP/1.1"

    def _record_and_reply(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.received.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": body,
            }
        )
        payload = b"upstream-said-ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("X-Upstream-Marker", "from-upstream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _record_and_reply
    do_POST = _record_and_reply

    def log_message(self, *args):
        pass


def start_http_upstream():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RecordingUpstream)
    server.received = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class WebSocketUpstream:
    """Minimal raw-socket ttyd stand-in: completes the WS handshake, greets,
    then echoes any bytes it receives."""

    def __init__(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.handshake_headers = {}
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return
        with conn:
            request = b""
            while b"\r\n\r\n" not in request:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                request += chunk
            header_block = request.split(b"\r\n\r\n", 1)[0].decode("latin-1")
            for line in header_block.split("\r\n")[1:]:
                if ":" in line:
                    name, value = line.split(":", 1)
                    self.handshake_headers[name.strip().lower()] = value.strip()
            conn.sendall(
                b"HTTP/1.1 101 Switching Protocols\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n\r\n"
            )
            conn.sendall(b"hello-from-ttyd")
            while True:
                try:
                    data = conn.recv(4096)
                except OSError:
                    return
                if not data:
                    return
                conn.sendall(data)  # echo

    def close(self):
        try:
            self.listener.close()
        except OSError:
            pass


class ProxyForwardingTests(unittest.TestCase):
    def setUp(self):
        self.dashboard = start_http_upstream()
        self.ttyd = start_http_upstream()
        self._saved = {
            "UPSTREAM_HOST": terminal_proxy.UPSTREAM_HOST,
            "DASHBOARD_PORT": terminal_proxy.DASHBOARD_PORT,
            "TTYD_PORT": terminal_proxy.TTYD_PORT,
            "ALLOWED_TAILSCALE_LOGIN": terminal_proxy.ALLOWED_TAILSCALE_LOGIN,
        }
        terminal_proxy.UPSTREAM_HOST = "127.0.0.1"
        terminal_proxy.DASHBOARD_PORT = self.dashboard.server_address[1]
        terminal_proxy.TTYD_PORT = self.ttyd.server_address[1]
        terminal_proxy.ALLOWED_TAILSCALE_LOGIN = OWNER_LOGIN
        self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), terminal_proxy.Handler)
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.proxy_host = "127.0.0.1"
        self.proxy_port = self.proxy.server_address[1]

    def tearDown(self):
        for server in (self.proxy, self.dashboard, self.ttyd):
            server.shutdown()
            server.server_close()
        for name, value in self._saved.items():
            setattr(terminal_proxy, name, value)

    def authed_headers(self, extra=None):
        host = f"{self.proxy_host}:{self.proxy_port}"
        headers = {
            "Host": host,
            "Origin": f"http://{host}",
            "Tailscale-User-Login": OWNER_LOGIN,
        }
        if extra:
            headers.update(extra)
        return headers

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(
            self.proxy_host, self.proxy_port, timeout=5
        )
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_get_routes_to_dashboard_and_preserves_method_and_path(self):
        status, headers, body = self.request(
            "GET", "/api/sessions", headers=self.authed_headers()
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, b"upstream-said-ok")
        self.assertEqual(headers.get("X-Upstream-Marker"), "from-upstream")
        self.assertEqual(len(self.dashboard.received), 1)
        self.assertEqual(len(self.ttyd.received), 0)
        received = self.dashboard.received[0]
        self.assertEqual(received["method"], "GET")
        self.assertEqual(received["path"], "/api/sessions")

    def test_post_body_and_custom_header_reach_upstream_intact(self):
        payload = b'{"name":"placeholder-session"}'
        status, _, _ = self.request(
            "POST",
            "/api/sessions",
            body=payload,
            headers=self.authed_headers(
                {"Content-Type": "application/json", "X-Client-Note": "keep-me"}
            ),
        )
        self.assertEqual(status, 200)
        received = self.dashboard.received[0]
        self.assertEqual(received["method"], "POST")
        self.assertEqual(received["body"], payload)
        self.assertEqual(received["headers"].get("x-client-note"), "keep-me")

    def test_terminal_path_routes_to_ttyd_and_strips_identity_header(self):
        status, _, _ = self.request(
            "GET", "/terminal/", headers=self.authed_headers()
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(self.ttyd.received), 1)
        self.assertEqual(len(self.dashboard.received), 0)
        received = self.ttyd.received[0]
        # The proxy is the identity boundary; ttyd must never see the header.
        self.assertNotIn("tailscale-user-login", received["headers"])
        self.assertEqual(
            received["headers"].get("host"),
            f"127.0.0.1:{terminal_proxy.TTYD_PORT}",
        )

    def test_missing_identity_is_rejected(self):
        headers = self.authed_headers()
        del headers["Tailscale-User-Login"]
        status, _, _ = self.request("GET", "/api/sessions", headers=headers)
        self.assertEqual(status, 403)
        self.assertEqual(len(self.dashboard.received), 0)

    def test_cross_site_origin_is_rejected(self):
        status, _, _ = self.request(
            "GET",
            "/api/sessions",
            headers=self.authed_headers({"Origin": "https://evil.example"}),
        )
        self.assertEqual(status, 403)
        self.assertEqual(len(self.dashboard.received), 0)

    def test_websocket_relays_both_directions_and_strips_identity(self):
        ws_upstream = WebSocketUpstream()
        saved_ttyd_port = terminal_proxy.TTYD_PORT
        terminal_proxy.TTYD_PORT = ws_upstream.port
        try:
            client = socket.create_connection(
                (self.proxy_host, self.proxy_port), timeout=5
            )
            client.settimeout(5)
            host = f"{self.proxy_host}:{self.proxy_port}"
            handshake = (
                "GET /terminal/?arg=macos-codex HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                f"Origin: http://{host}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Tailscale-User-Login: {OWNER_LOGIN}\r\n"
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            client.sendall(handshake.encode("latin-1"))

            received = b""
            while b"\r\n\r\n" not in received:
                chunk = client.recv(4096)
                self.assertTrue(chunk, "proxy closed before completing handshake")
                received += chunk
            self.assertTrue(received.startswith(b"HTTP/1.1 101 "))

            # Upstream-initiated greeting relays through to the client.
            after_headers = received.split(b"\r\n\r\n", 1)[1]
            while b"hello-from-ttyd" not in after_headers:
                after_headers += client.recv(4096)
            self.assertIn(b"hello-from-ttyd", after_headers)

            # Client-initiated payload is echoed back through the relay.
            client.sendall(b"ping-from-client")
            echoed = b""
            while b"ping-from-client" not in echoed:
                echoed += client.recv(4096)
            self.assertIn(b"ping-from-client", echoed)

            client.close()
            for _ in range(50):
                if ws_upstream.handshake_headers:
                    break
                threading.Event().wait(0.02)
            self.assertNotIn(
                "tailscale-user-login", ws_upstream.handshake_headers
            )
            self.assertEqual(
                ws_upstream.handshake_headers.get("host"),
                f"127.0.0.1:{ws_upstream.port}",
            )
        finally:
            terminal_proxy.TTYD_PORT = saved_ttyd_port
            ws_upstream.close()


if __name__ == "__main__":
    unittest.main()
