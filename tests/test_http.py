"""Automated tests for the `http` standard library module using a real local server."""

from __future__ import annotations

import json as py_json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator

import pytest

from compiler.errors import JavNetworkError, JavSecurityError, JavTypeError
from compiler.interpreter import Interpreter


class _TestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return  # Keep pytest output clean

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/hello":
            body = py_json.dumps(
                {
                    "message": "hello from server",
                    "custom_header": self.headers.get("X-Test", ""),
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/slow":
            time.sleep(0.5)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"late")
            return

        self.send_response(404)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"not found")

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        if self.path == "/echo":
            resp_payload = py_json.dumps(
                {
                    "content_type": self.headers.get("Content-Type", ""),
                    "received": py_json.loads(raw) if raw else None,
                    "token": self.headers.get("Authorization", ""),
                }
            ).encode("utf-8")
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp_payload)))
            self.end_headers()
            self.wfile.write(resp_payload)
            return

        self.send_response(400)
        self.end_headers()
        self.wfile.write(b"bad path")


@pytest.fixture()
def local_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _run(source: str) -> list[str]:
    out: list[str] = []
    interp = Interpreter(output_fn=out.append)
    interp.run_source(source, filename="http_test.jav")
    return out


def test_http_get_with_headers_and_404(local_server: str) -> None:
    source = f"""
    import http
    import json

    set res to http.get with "{local_server}/hello", {{"X-Test": "jav-ok"}}, 5
    show res.status
    show res.ok
    set data to json.parse with res.body
    show data.message
    show data.custom_header

    set missing to http.get with "{local_server}/does-not-exist", nothing, 5
    show missing.status
    show missing.ok
    show missing.body
    """
    assert _run(source) == [
        "200",
        "true",
        "hello from server",
        "jav-ok",
        "404",
        "false",
        "not found",
    ]


def test_http_post_json_and_headers(local_server: str) -> None:
    source = f"""
    import http
    import json

    set payload to {{name: "Javed", score: 99}}
    set hdrs to {{Authorization: "Bearer demo123"}}
    set res to http.post with "{local_server}/echo", payload, hdrs, 5
    show res.status
    show res.ok
    set data to json.parse with res.body
    show data.content_type
    show data.received.name
    show data.received.score
    show data.token
    """
    assert _run(source) == [
        "201",
        "true",
        "application/json",
        "Javed",
        "99",
        "Bearer demo123",
    ]


def test_http_timeout_and_security_validation(local_server: str) -> None:
    with pytest.raises(JavNetworkError) as timeout_exc:
        _run(f'import http\nhttp.get with "{local_server}/slow", nothing, 0.1')
    assert "timed out" in str(timeout_exc.value)

    with pytest.raises(JavSecurityError):
        _run('import http\nhttp.get with "file:///etc/passwd"')

    with pytest.raises(JavSecurityError):
        _run('import http\nhttp.get with "ftp://example.com/file"')

    with pytest.raises(JavSecurityError):
        _run(f'import http\nhttp.get with "{local_server}/hello", {{"X-Bad": "a\\nb"}}')

    with pytest.raises(JavTypeError):
        _run(f'import http\nhttp.get with "{local_server}/hello", nothing, -5')

    with pytest.raises(JavNetworkError):
        _run('import http\nhttp.get with "http://127.0.0.1:1/unreachable", nothing, 2')
