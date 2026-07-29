import http.client
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from api_key_proxy.config import (
    AppConfig,
    ClientAuthConfig,
    KeyConfig,
    ListenConfig,
    RoutingConfig,
    UpstreamConfig,
)
from api_key_proxy.server import create_server, serve_in_thread
from api_key_proxy.transport import HttpTransport


class RecordingUpstream(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        super().__init__(address, RecordingUpstreamHandler)
        self.requests = []
        self.statuses = []


class RecordingUpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(  # type: ignore[attr-defined]
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "body": body,
            }
        )
        status = self.server.statuses.pop(0) if self.server.statuses else 200  # type: ignore[attr-defined]
        if self.path.startswith("/v1/stream") and status == 200:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for chunk in (b"data: one\n\n", b"data: two\n\n"):
                self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii") + chunk + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            return

        payload = json.dumps({"status": status}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass


class RecordingEgressProxy(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        super().__init__(address, RecordingEgressHandler)
        self.requests = []


class RecordingEgressHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(  # type: ignore[attr-defined]
            {"path": self.path, "proxy_authorization": self.headers.get("Proxy-Authorization"), "body": body}
        )
        payload = b'{"proxied":true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass


class ProxyServerTests(unittest.TestCase):
    def setUp(self):
        self.upstream = RecordingUpstream(("127.0.0.1", 0))
        self.upstream_thread = _start(self.upstream)
        self.env = patch.dict(
            os.environ,
            {"CLIENT_TOKEN": "local-token", "KEY_ONE": "secret-one", "KEY_TWO": "secret-two"},
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        _stop(self.upstream, self.upstream_thread)

    def test_round_robin_replaces_client_token_and_preserves_path(self):
        server, thread = self._proxy(strategy="round_robin", max_attempts=1)
        try:
            first = _post(server.server_port, "/v1/responses?stream=false")
            second = _post(server.server_port, "/v1/responses?stream=false")
        finally:
            _stop(server, thread)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        self.assertEqual([item["authorization"] for item in self.upstream.requests], ["Bearer secret-one", "Bearer secret-two"])
        self.assertEqual(self.upstream.requests[0]["path"], "/v1/responses?stream=false")
        self.assertNotIn(b"local-token", self.upstream.requests[0]["body"])

    def test_403_is_returned_without_automatic_key_switch(self):
        self.upstream.statuses[:] = [403, 200]
        server, thread = self._proxy(strategy="priority", max_attempts=2)
        try:
            status, _, _ = _post(server.server_port, "/v1/responses")
        finally:
            _stop(server, thread)

        self.assertEqual(status, 403)
        self.assertEqual(len(self.upstream.requests), 1)
        self.assertEqual(self.upstream.requests[0]["authorization"], "Bearer secret-one")

    def test_5xx_can_fail_over_when_explicitly_enabled(self):
        self.upstream.statuses[:] = [503, 200]
        server, thread = self._proxy(strategy="priority", max_attempts=2)
        try:
            status, headers, _ = _post(server.server_port, "/v1/responses")
        finally:
            _stop(server, thread)

        self.assertEqual(status, 200)
        self.assertEqual([item["authorization"] for item in self.upstream.requests], ["Bearer secret-one", "Bearer secret-two"])
        self.assertEqual(headers["x-ai-tools-key-id"], "two")

    def test_chunked_upstream_is_streamed_without_invalid_transfer_header(self):
        server, thread = self._proxy(strategy="priority", max_attempts=1)
        try:
            status, headers, body = _post(server.server_port, "/v1/stream")
        finally:
            _stop(server, thread)

        self.assertEqual(status, 200)
        self.assertNotIn("transfer-encoding", headers)
        self.assertEqual(body, b"data: one\n\ndata: two\n\n")

    def test_invalid_client_token_is_rejected_before_upstream(self):
        server, thread = self._proxy(strategy="priority", max_attempts=1)
        try:
            status, _, _ = _post(server.server_port, "/v1/responses", token="wrong-token")
        finally:
            _stop(server, thread)

        self.assertEqual(status, 401)
        self.assertEqual(self.upstream.requests, [])

    def test_health_is_public_but_status_is_protected_and_redacted(self):
        server, thread = self._proxy(strategy="priority", max_attempts=1)
        try:
            health_status, _, health_body = _get(server.server_port, "/health", token=None)
            denied_status, _, _ = _get(server.server_port, "/status", token="wrong-token")
            status_status, _, status_body = _get(server.server_port, "/status", token="local-token")
        finally:
            _stop(server, thread)

        self.assertEqual(health_status, 200)
        self.assertTrue(json.loads(health_body)["ready"])
        self.assertEqual(denied_status, 401)
        self.assertEqual(status_status, 200)
        self.assertNotIn(b"secret-one", status_body)
        self.assertNotIn(b"secret-two", status_body)

    def _proxy(self, *, strategy: str, max_attempts: int):
        upstream_port = self.upstream.server_port
        config = AppConfig(
            listen=ListenConfig(host="127.0.0.1", port=0),
            client_auth=ClientAuthConfig(required=True, token_env="CLIENT_TOKEN"),
            routing=RoutingConfig(strategy=strategy, max_attempts=max_attempts, failure_threshold=2),
            upstream=UpstreamConfig(base_url=f"http://127.0.0.1:{upstream_port}/v1", timeout_seconds=5),
            keys=(
                KeyConfig(id="one", secret_env="KEY_ONE", priority=10),
                KeyConfig(id="two", secret_env="KEY_TWO", priority=20),
            ),
        )
        server = create_server(config)
        return server, serve_in_thread(server)


class EgressProxyTests(unittest.TestCase):
    def test_http_egress_proxy_supports_basic_auth_and_absolute_target(self):
        proxy = RecordingEgressProxy(("127.0.0.1", 0))
        thread = _start(proxy)
        try:
            transport = HttpTransport(timeout_seconds=5)
            response = transport.request(
                "POST",
                "http://api.example.test/v1/responses?stream=false",
                {"Content-Type": "application/json", "Content-Length": "2"},
                b"{}",
                f"http://user:pass@127.0.0.1:{proxy.server_port}",
            )
            try:
                body = response.read()
            finally:
                response.close()
        finally:
            _stop(proxy, thread)

        self.assertEqual(body, b'{"proxied":true}')
        self.assertEqual(proxy.requests[0]["path"], "http://api.example.test/v1/responses?stream=false")
        self.assertEqual(proxy.requests[0]["proxy_authorization"], "Basic dXNlcjpwYXNz")


def _post(port, path, token="local-token"):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = b'{"model":"test"}'
    connection.request(
        "POST",
        path,
        body=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Content-Length": str(len(body))},
    )
    response = connection.getresponse()
    payload = response.read()
    headers = {name.lower(): value for name, value in response.getheaders()}
    connection.close()
    return response.status, headers, payload


def _get(port, path, token=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    payload = response.read()
    response_headers = {name.lower(): value for name, value in response.getheaders()}
    connection.close()
    return response.status, response_headers, payload


def _start(server):
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return thread


def _stop(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
