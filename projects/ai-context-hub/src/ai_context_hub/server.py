from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .service import ContextHubService


MAX_REQUEST_BYTES = 2 * 1024 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
STATIC_ASSETS = {"index.html", "styles.css", "app.js"}


class ContextHubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], service: ContextHubService) -> None:
        self.service = service
        super().__init__(server_address, ContextHubRequestHandler)


class ContextHubRequestHandler(BaseHTTPRequestHandler):
    server: ContextHubServer

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/api/health":
            self.send_json({"ok": True})
            return
        if path == "/api/status":
            self.send_json(self.server.service.store.status())
            return
        if path == "/api/projects":
            self.send_json({"projects": self.server.service.store.projects()})
            return
        if path == "/api/sessions":
            include_hidden = first_query(query, "include_hidden", "") in {"1", "true", "yes"}
            sessions = self.server.service.store.sessions(
                project=first_query(query, "project", ""),
                include_hidden=include_hidden,
            )
            self.send_json({"sessions": sessions, "count": len(sessions)})
            return
        if path == "/api/repair/status":
            self.send_json(self.server.service.repair_status())
            return
        if path.startswith("/api/sessions/") and path.endswith("/items"):
            session_id = unquote(path.removeprefix("/api/sessions/").removesuffix("/items").strip("/"))
            try:
                items = self.server.service.store.session_items(
                    session_id,
                    project=first_query(query, "project", ""),
                    include_hidden=True,
                )
            except ValueError as exc:
                self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self.send_json({"items": items, "count": len(items)})
            return
        if path == "/api/search":
            try:
                limit = int(first_query(query, "limit", "100"))
            except ValueError:
                self.send_json({"error": "limit must be an integer"}, HTTPStatus.BAD_REQUEST)
                return
            source_value = first_query(query, "source", "")
            sources = [value for value in source_value.split(",") if value]
            include_hidden = first_query(query, "include_hidden", "") in {"1", "true", "yes"}
            try:
                results = self.server.service.store.search(
                    query=first_query(query, "q", ""),
                    project=first_query(query, "project", ""),
                    source_types=sources,
                    limit=limit,
                    include_hidden=include_hidden,
                    session_id=first_query(query, "session", ""),
                )
            except Exception as exc:
                self.send_json({"error": f"search failed: {exc}"}, HTTPStatus.BAD_REQUEST)
                return
            self.send_json({"results": results, "count": len(results)})
            return
        if path.startswith("/api/items/"):
            item_id = unquote(path.removeprefix("/api/items/"))
            item = self.server.service.store.get_item(item_id)
            if item is None:
                self.send_json({"error": "item not found"}, HTTPStatus.NOT_FOUND)
            else:
                self.send_json(item)
            return
        self.serve_static(path)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path not in {
            "/api/bundles",
            "/api/index",
            "/api/items/hide",
            "/api/items/restore",
            "/api/sessions/rebuild",
        }:
            self.send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        if not self.has_trusted_origin():
            self.send_json({"error": "cross-origin requests are not allowed"}, HTTPStatus.FORBIDDEN)
            return
        try:
            payload = self.read_json_body()
            if path == "/api/index":
                result = self.server.service.refresh()
            elif path == "/api/items/hide":
                result = self.server.service.hide_items(payload)
            elif path == "/api/items/restore":
                result = self.server.service.restore_items(payload)
            elif path == "/api/sessions/rebuild":
                result = self.server.service.rebuild_codex_session(payload)
            else:
                result = self.server.service.create_bundle(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        except OSError as exc:
            self.send_json({"error": f"operation failed: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self.send_json(result, HTTPStatus.CREATED)

    def read_json_body(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ValueError("content type must be application/json")
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("invalid content length") from exc
        if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
            raise ValueError("request body is empty or too large")
        payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("request must be a JSON object")
        return payload

    def serve_static(self, request_path: str) -> None:
        relative = "index.html" if request_path in {"", "/"} else unquote(request_path.lstrip("/"))
        if relative not in STATIC_ASSETS:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        asset = resources.files("ai_context_hub").joinpath("web", relative)
        try:
            body = asset.read_bytes()
        except (FileNotFoundError, OSError):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(relative)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; script-src 'self'; "
            "style-src 'self'; img-src 'self' data:; connect-src 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def has_trusted_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_port
        allowed = {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }
        return origin.rstrip("/") in allowed

    def log_message(self, format: str, *args: object) -> None:
        return


def first_query(query: dict[str, list[str]], key: str, default: str) -> str:
    values = query.get(key)
    return values[0] if values else default


def create_server(
    service: ContextHubService,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ContextHubServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("AI Context Hub can only listen on a loopback host")
    if port < 0 or port > 65535:
        raise ValueError("port must be between 0 and 65535")
    return ContextHubServer((host, port), service)


def serve(service: ContextHubService, host: str, port: int, open_browser: bool) -> None:
    server = create_server(service, host, port)
    bound_host, bound_port = server.server_address[:2]
    display_host = "127.0.0.1" if bound_host in {"0.0.0.0", "::"} else bound_host
    url = f"http://{display_host}:{bound_port}/"
    print(f"AI Context Hub: {url}", flush=True)
    print(f"Index: {service.store.path}", flush=True)
    if open_browser:
        threading.Timer(0.35, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("Stopping AI Context Hub", flush=True)
    finally:
        server.server_close()
