from __future__ import annotations

import hmac
import http.client
import json
import logging
import os
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Mapping

from .config import AppConfig, ConfigError, resolve_egress_proxy
from .router import KeyPool
from .transport import (
    HttpTransport,
    UpstreamResponse,
    build_target_url,
    mask_url,
    prepare_upstream_headers,
    safe_response_headers,
)


LOGGER = logging.getLogger("api_key_proxy")
_RETRY_BODY_LIMIT = 1024 * 1024


@dataclass
class LocalResponse:
    status: int
    body: bytes
    headers: tuple[tuple[str, str], ...] = (("Content-Type", "application/json; charset=utf-8"),)


@dataclass
class ForwardResponse:
    upstream: UpstreamResponse
    key_id: str


class Gateway:
    def __init__(self, config: AppConfig, *, transport: HttpTransport | None = None):
        self.config = config
        self.pool = KeyPool(config)
        self.transport = transport or HttpTransport(config.upstream.timeout_seconds)
        self._started_at = time.time()

    def health(self) -> LocalResponse:
        snapshot = self.pool.snapshot()
        ready = any(item["available"] for item in snapshot["keys"])
        return _json_response(200 if ready else 503, {"status": "ok" if ready else "not_ready", "ready": ready})

    def status(self, headers: Mapping[str, str]) -> LocalResponse:
        auth_error = self._authorize(headers)
        if auth_error:
            return auth_error
        return _json_response(
            200,
            {
                "status": "running",
                "listen": {"host": self.config.listen.host, "port": self.config.listen.port},
                "routing": self.pool.snapshot(),
                "uptime_seconds": max(0, round(time.time() - self._started_at)),
            },
        )

    def forward(
        self,
        method: str,
        request_target: str,
        headers: Mapping[str, str],
        body: bytes,
    ) -> LocalResponse | ForwardResponse:
        auth_error = self._authorize(headers)
        if auth_error:
            return auth_error

        candidates = self.pool.select()
        if not candidates:
            return _json_response(503, {"error": {"message": "No API key is currently available", "type": "proxy_unavailable"}})

        request_id = uuid.uuid4().hex[:12]
        last_error = "upstream request failed"
        for index, selected in enumerate(candidates):
            key = selected.config
            base_url = key.base_url or self.config.upstream.base_url
            try:
                egress_proxy = resolve_egress_proxy(self.config, key)
                target_url = build_target_url(base_url, request_target)
                upstream_headers = prepare_upstream_headers(headers, selected.secret, len(body))
                LOGGER.info(
                    "request=%s method=%s key=%s upstream=%s egress=%s",
                    request_id,
                    method,
                    key.id,
                    _origin(base_url),
                    mask_url(egress_proxy),
                )
                response = self.transport.request(method, target_url, upstream_headers, body, egress_proxy)
            except (ConfigError, OSError, TimeoutError, ValueError, http.client.HTTPException) as exc:
                last_error = _safe_error(exc)
                self.pool.record_failure(key.id, last_error)
                LOGGER.warning("request=%s key=%s transport_error=%s", request_id, key.id, last_error)
                continue

            status = response.status
            retryable = status in self.config.routing.retry_statuses
            if retryable:
                self.pool.record_failure(key.id, f"upstream returned HTTP {status}", status)
                if index + 1 < len(candidates):
                    response.read(_RETRY_BODY_LIMIT)
                    response.close()
                    LOGGER.warning("request=%s key=%s status=%s action=retry", request_id, key.id, status)
                    continue
            elif status >= 400:
                self.pool.record_non_retryable(key.id, status)
            else:
                self.pool.record_success(key.id, status)

            LOGGER.info("request=%s key=%s status=%s", request_id, key.id, status)
            return ForwardResponse(response, key.id)

        return _json_response(502, {"error": {"message": last_error, "type": "proxy_upstream_error"}})

    def _authorize(self, headers: Mapping[str, str]) -> LocalResponse | None:
        if not self.config.client_auth.required:
            return None
        expected = os.environ.get(self.config.client_auth.token_env, "").strip()
        if not expected:
            return _json_response(503, {"error": {"message": "Proxy client token is not configured", "type": "proxy_unavailable"}})
        provided = _bearer_token(headers)
        if not provided or not hmac.compare_digest(provided, expected):
            return _json_response(
                401,
                {"error": {"message": "Missing or invalid proxy client token", "type": "authentication_error"}},
                extra_headers=(("WWW-Authenticate", "Bearer"),),
            )
        return None


class ProxyHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], gateway: Gateway):
        super().__init__(server_address, ProxyRequestHandler)
        self.gateway = gateway


class ProxyRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AI-Tools-Proxy/0.1"
    sys_version = ""

    def do_GET(self) -> None:
        self._handle()

    def do_HEAD(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PUT(self) -> None:
        self._handle()

    def do_PATCH(self) -> None:
        self._handle()

    def do_DELETE(self) -> None:
        self._handle()

    def do_OPTIONS(self) -> None:
        self._handle()

    def log_message(self, fmt: str, *args) -> None:
        LOGGER.debug("client=%s " + fmt, self.client_address[0], *args)

    def _handle(self) -> None:
        gateway: Gateway = self.server.gateway  # type: ignore[attr-defined]
        request_headers = {name: value for name, value in self.headers.items()}

        if self.path == "/health":
            self._send_local(gateway.health())
            return
        if self.path == "/status":
            self._send_local(gateway.status(request_headers))
            return

        try:
            body = self._read_body(gateway.config.upstream.max_body_bytes)
        except PayloadTooLarge:
            self._send_local(_json_response(413, {"error": {"message": "Request body is too large", "type": "invalid_request_error"}}))
            return
        except (OSError, ValueError) as exc:
            self._send_local(_json_response(400, {"error": {"message": _safe_error(exc), "type": "invalid_request_error"}}))
            return

        result = gateway.forward(self.command, self.path, request_headers, body)
        if isinstance(result, LocalResponse):
            self._send_local(result)
            return
        self._send_upstream(result)

    def _read_body(self, max_bytes: int) -> bytes:
        transfer_encoding = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in transfer_encoding:
            return self._read_chunked(max_bytes)
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return b""
        length = int(raw_length)
        if length < 0:
            raise ValueError("Content-Length cannot be negative")
        if length > max_bytes:
            raise PayloadTooLarge
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Request body ended before Content-Length bytes were received")
        return body

    def _read_chunked(self, max_bytes: int) -> bytes:
        chunks: list[bytes] = []
        total = 0
        while True:
            line = self.rfile.readline(128)
            if not line:
                raise ValueError("Unexpected end of chunked request")
            size_text = line.split(b";", 1)[0].strip()
            try:
                size = int(size_text, 16)
            except ValueError as exc:
                raise ValueError("Invalid chunk size") from exc
            if size == 0:
                while self.rfile.readline(8192) not in {b"\r\n", b"\n", b""}:
                    pass
                break
            total += size
            if total > max_bytes:
                raise PayloadTooLarge
            chunk = self.rfile.read(size)
            if len(chunk) != size or self.rfile.read(2) != b"\r\n":
                raise ValueError("Invalid chunk framing")
            chunks.append(chunk)
        return b"".join(chunks)

    def _send_local(self, response: LocalResponse) -> None:
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(response.body)
        self.close_connection = True

    def _send_upstream(self, result: ForwardResponse) -> None:
        upstream = result.upstream
        try:
            self.send_response(upstream.status, upstream.reason)
            headers = safe_response_headers(upstream.headers())
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("X-AI-Tools-Key-Id", result.key_id)
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                while True:
                    chunk = upstream.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            LOGGER.warning("client_stream_closed key=%s error=%s", result.key_id, _safe_error(exc))
        finally:
            upstream.close()
            self.close_connection = True


class PayloadTooLarge(Exception):
    pass


def create_server(config: AppConfig) -> ProxyHTTPServer:
    gateway = Gateway(config)
    return ProxyHTTPServer((config.listen.host, config.listen.port), gateway)


def serve(config: AppConfig) -> None:
    server = create_server(config)
    host, port = server.server_address[:2]
    LOGGER.info("listening=http://%s:%s", host, port)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        LOGGER.info("shutdown requested")
    finally:
        server.shutdown()
        server.server_close()


def serve_in_thread(server: ProxyHTTPServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return thread


def _json_response(status: int, payload: object, *, extra_headers: tuple[tuple[str, str], ...] = ()) -> LocalResponse:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = (("Content-Type", "application/json; charset=utf-8"),) + extra_headers
    return LocalResponse(status, body, headers)


def _bearer_token(headers: Mapping[str, str]) -> str | None:
    value = next((value for name, value in headers.items() if name.lower() == "authorization"), "")
    scheme, separator, token = value.partition(" ")
    if separator and scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return None


def _origin(url: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"


def _safe_error(exc: BaseException) -> str:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "upstream request timed out"
    if isinstance(exc, ConfigError):
        return str(exc)
    if isinstance(exc, ValueError):
        return str(exc)
    label = HTTPStatus.BAD_GATEWAY.phrase.lower()
    return f"{label}: {type(exc).__name__}"
