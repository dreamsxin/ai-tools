from __future__ import annotations

import base64
import http.client
from dataclasses import dataclass
from typing import Iterable, Mapping
from urllib.parse import unquote, urlsplit, urlunsplit


HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


@dataclass
class UpstreamResponse:
    connection: http.client.HTTPConnection
    response: http.client.HTTPResponse

    @property
    def status(self) -> int:
        return self.response.status

    @property
    def reason(self) -> str:
        return self.response.reason

    def headers(self) -> Iterable[tuple[str, str]]:
        return self.response.headers.raw_items()

    def read(self, size: int = -1) -> bytes:
        return self.response.read(size)

    def close(self) -> None:
        try:
            self.response.close()
        finally:
            self.connection.close()


class HttpTransport:
    def __init__(self, timeout_seconds: int):
        self._timeout = timeout_seconds

    def request(
        self,
        method: str,
        target_url: str,
        headers: Mapping[str, str],
        body: bytes,
        egress_proxy: str | None,
    ) -> UpstreamResponse:
        target = urlsplit(target_url)
        if target.scheme not in {"http", "https"} or not target.hostname:
            raise ValueError("target URL must be http:// or https://")

        request_headers = dict(headers)
        request_target = _origin_form(target)
        if egress_proxy:
            proxy = urlsplit(egress_proxy)
            if proxy.scheme != "http" or not proxy.hostname:
                raise ValueError("egress proxy must use http://")
            proxy_port = proxy.port or 80
            proxy_auth = _proxy_authorization(proxy.username, proxy.password)
            if target.scheme == "https":
                connection = http.client.HTTPSConnection(proxy.hostname, proxy_port, timeout=self._timeout)
                tunnel_headers = {"Proxy-Authorization": proxy_auth} if proxy_auth else {}
                connection.set_tunnel(target.hostname, target.port or 443, headers=tunnel_headers)
            else:
                connection = http.client.HTTPConnection(proxy.hostname, proxy_port, timeout=self._timeout)
                request_target = target_url
                if proxy_auth:
                    request_headers["Proxy-Authorization"] = proxy_auth
        elif target.scheme == "https":
            connection = http.client.HTTPSConnection(target.hostname, target.port or 443, timeout=self._timeout)
        else:
            connection = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=self._timeout)

        try:
            connection.request(method, request_target, body=body, headers=request_headers)
            response = connection.getresponse()
            return UpstreamResponse(connection, response)
        except Exception:
            connection.close()
            raise


def build_target_url(base_url: str, incoming_target: str) -> str:
    base = urlsplit(base_url.rstrip("/"))
    incoming = urlsplit(incoming_target)
    incoming_path = incoming.path or "/"
    base_path = base.path.rstrip("/")

    if base_path and (incoming_path == base_path or incoming_path.startswith(base_path + "/")):
        path = incoming_path
    elif base_path:
        path = base_path + "/" + incoming_path.lstrip("/")
    else:
        path = incoming_path

    return urlunsplit((base.scheme, base.netloc, path, incoming.query, ""))


def prepare_upstream_headers(headers: Mapping[str, str], api_key: str, body_length: int) -> dict[str, str]:
    result: dict[str, str] = {}
    connection_tokens = _connection_tokens(headers.items())
    for name, value in headers.items():
        lowered = name.lower()
        if lowered in HOP_BY_HOP_HEADERS or lowered in connection_tokens or lowered in {"authorization", "host", "content-length"}:
            continue
        result[name] = value
    result["Authorization"] = f"Bearer {api_key}"
    result["Content-Length"] = str(body_length)
    result["Connection"] = "close"
    return result


def safe_response_headers(headers: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    items = list(headers)
    blocked = HOP_BY_HOP_HEADERS | _connection_tokens(items)
    return [(name, value) for name, value in items if name.lower() not in blocked]


def mask_url(url: str | None) -> str:
    if not url:
        return "direct"
    parsed = urlsplit(url)
    if not parsed.hostname:
        return "invalid-proxy"
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"


def _origin_form(parsed) -> str:
    path = parsed.path or "/"
    return f"{path}?{parsed.query}" if parsed.query else path


def _proxy_authorization(username: str | None, password: str | None) -> str | None:
    if username is None:
        return None
    credentials = f"{unquote(username)}:{unquote(password or '')}".encode("utf-8")
    return "Basic " + base64.b64encode(credentials).decode("ascii")


def _connection_tokens(headers: Iterable[tuple[str, str]]) -> set[str]:
    tokens: set[str] = set()
    for name, value in headers:
        if name.lower() == "connection":
            tokens.update(token.strip().lower() for token in value.split(",") if token.strip())
    return tokens
