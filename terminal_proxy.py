#!/usr/bin/env python3
"""Authenticated loopback proxy for ttyd HTTP and WebSocket traffic."""

from __future__ import annotations

import hmac
import http.client
import os
import select
import socket
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 7682
UPSTREAM_HOST = "127.0.0.1"
DASHBOARD_PORT = 7690
TTYD_PORT = 7681
ALLOWED_TAILSCALE_LOGIN = os.environ.get("AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN", "")
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def authorized_request(self) -> bool:
        supplied_login = self.headers.get("Tailscale-User-Login", "")
        return bool(ALLOWED_TAILSCALE_LOGIN) and hmac.compare_digest(
            supplied_login, ALLOWED_TAILSCALE_LOGIN
        )

    def valid_client_origin(self) -> bool:
        """Reject cross-site requests before the Origin header is rewritten.

        ttyd's own --check-origin can no longer protect against cross-site
        WebSocket hijacking once this proxy rewrites Origin to loopback, so
        the browser-supplied Origin must match the request Host here first.
        Requests without an Origin header (curl, native clients) are allowed;
        they are not subject to cross-site request forgery.
        """
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        host = self.headers.get("Host", "")
        return bool(host) and urllib.parse.urlparse(origin).netloc == host

    def reject_unauthorized_request(self) -> None:
        body = b"Forbidden\n"
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self) -> None:
        self.handle_request()

    def do_POST(self) -> None:
        self.handle_request()

    def do_PATCH(self) -> None:
        self.handle_request()

    def do_DELETE(self) -> None:
        self.handle_request()

    def handle_request(self) -> None:
        if not self.authorized_request():
            self.reject_unauthorized_request()
            return
        if not self.valid_client_origin():
            self.reject_unauthorized_request()
            return
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self.proxy_websocket()
            return
        self.proxy_http()

    def upstream_port(self) -> int:
        if self.path == "/terminal" or self.path.startswith("/terminal/"):
            return TTYD_PORT
        return DASHBOARD_PORT

    def proxy_http(self) -> None:
        upstream_port = self.upstream_port()
        connection = http.client.HTTPConnection(
            UPSTREAM_HOST, upstream_port, timeout=10
        )
        is_ttyd = upstream_port == TTYD_PORT
        headers = {
            name: value
            for name, value in self.headers.items()
            if name.lower() not in HOP_BY_HOP_HEADERS
            and (not is_ttyd or name.lower() != "tailscale-user-login")
        }
        if is_ttyd:
            headers["Host"] = f"{UPSTREAM_HOST}:{upstream_port}"
        content_length = int(self.headers.get("Content-Length", "0") or 0)
        request_body = self.rfile.read(content_length) if content_length else None
        try:
            connection.request(
                self.command, self.path, body=request_body, headers=headers
            )
            response = connection.getresponse()
            body = response.read()
        except (OSError, http.client.HTTPException):
            self.send_error(502, "upstream service is unavailable")
            return
        finally:
            connection.close()

        self.send_response(response.status, response.reason)
        for name, value in response.getheaders():
            if name.lower() not in HOP_BY_HOP_HEADERS and name.lower() not in {
                "content-length",
                "server",
                "date",
            }:
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def proxy_websocket(self) -> None:
        if self.upstream_port() != TTYD_PORT:
            self.send_error(400, "WebSocket upgrades are only supported for ttyd")
            return
        upstream = socket.create_connection((UPSTREAM_HOST, TTYD_PORT), timeout=10)
        upstream.settimeout(None)
        request_headers = [f"GET {self.path} HTTP/1.1"]
        for name, value in self.headers.items():
            if name.lower() == "tailscale-user-login":
                continue
            if name.lower() == "host":
                value = f"{UPSTREAM_HOST}:{TTYD_PORT}"
            if name.lower() == "origin":
                value = f"http://{UPSTREAM_HOST}:{TTYD_PORT}"
            request_headers.append(f"{name}: {value}")
        upstream.sendall(("\r\n".join(request_headers) + "\r\n\r\n").encode())

        response_headers = bytearray()
        while b"\r\n\r\n" not in response_headers:
            chunk = upstream.recv(4096)
            if not chunk:
                upstream.close()
                self.send_error(502, "ttyd closed the WebSocket handshake")
                return
            response_headers.extend(chunk)
            if len(response_headers) > 65536:
                upstream.close()
                self.send_error(502, "ttyd returned oversized headers")
                return

        self.connection.sendall(response_headers)
        if not response_headers.startswith(b"HTTP/1.1 101 "):
            upstream.close()
            self.close_connection = True
            return

        sockets = (self.connection, upstream)
        try:
            while True:
                readable, _, _ = select.select(sockets, (), (), 60)
                if not readable:
                    continue
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    destination = (
                        upstream if source is self.connection else self.connection
                    )
                    destination.sendall(data)
        except OSError:
            return
        finally:
            upstream.close()
            self.close_connection = True

    def log_message(self, format_string: str, *args: object) -> None:
        sanitized_path = self.path.split("?", 1)[0]
        sanitized_request_line = (
            f"{self.command} {sanitized_path} {self.request_version}"
        )
        message = format_string % args
        message = message.replace(self.requestline, sanitized_request_line)
        print(f"{self.client_address[0]} - {message}", flush=True)


def main() -> None:
    if not ALLOWED_TAILSCALE_LOGIN:
        raise RuntimeError("AI_TERMINAL_ALLOWED_TAILSCALE_LOGIN is required")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Authenticated app proxy listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
