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
from urllib.parse import urlsplit

from .cleaner import CleanupError, CleanerCatalog, default_trash_root, delete_sessions, load_cleaner_catalog


MAX_REQUEST_BYTES = 256 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class CleanerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], catalog: CleanerCatalog) -> None:
        self.catalog = catalog
        super().__init__(server_address, CleanerRequestHandler)


class CleanerRequestHandler(BaseHTTPRequestHandler):
    server: CleanerServer

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/health":
            self.send_json({"ok": True})
            return
        if path == "/api/catalog":
            catalog = self.server.catalog
            self.send_json(
                {
                    "codex_home": str(catalog.codex_home),
                    "trash_root": str(default_trash_root(catalog.codex_home)),
                    "projects": catalog.projects(),
                    "sessions": [session.to_dict() for session in catalog.sessions],
                }
            )
            return
        self.serve_static(path)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path != "/api/delete":
            self.send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)
            return
        if not self.has_trusted_origin():
            self.send_json({"error": "cross-origin requests are not allowed"}, status=HTTPStatus.FORBIDDEN)
            return
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self.send_json({"error": "content type must be application/json"}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json({"error": "invalid content length"}, status=HTTPStatus.BAD_REQUEST)
            return
        if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
            self.send_json({"error": "request body is empty or too large"}, status=HTTPStatus.BAD_REQUEST)
            return
        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise CleanupError("请求必须是 JSON 对象")
            session_ids = payload.get("session_ids")
            if not isinstance(session_ids, list):
                raise CleanupError("session_ids 必须是数组")
            if payload.get("confirmation") != "DELETE":
                raise CleanupError("必须输入 DELETE 确认清理")
            result = delete_sessions(self.server.catalog.codex_home, session_ids)
            self.server.catalog = load_cleaner_catalog(self.server.catalog.codex_home)
        except (UnicodeDecodeError, json.JSONDecodeError, CleanupError, ValueError) as exc:
            self.send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        except OSError as exc:
            self.send_json({"error": f"无法清理会话: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self.send_json(result, status=HTTPStatus.OK)

    def serve_static(self, request_path: str) -> None:
        relative = "index.html" if request_path in {"", "/"} else request_path.lstrip("/")
        if relative not in {"index.html", "styles.css", "app.js"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        asset = resources.files("codex_memory_exporter").joinpath("cleaner_web", relative)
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


def create_cleaner_server(
    catalog: CleanerCatalog,
    host: str = "127.0.0.1",
    port: int = 0,
) -> CleanerServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("清理器只能监听 loopback 地址")
    if port < 0 or port > 65535:
        raise ValueError("端口必须在 0 到 65535 之间")
    return CleanerServer((host, port), catalog)


def serve_cleaner(
    catalog: CleanerCatalog,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
) -> None:
    server = create_cleaner_server(catalog, host, port)
    bound_host, bound_port = server.server_address[:2]
    display_host = "127.0.0.1" if bound_host in {"0.0.0.0", "::"} else bound_host
    url = f"http://{display_host}:{bound_port}/"
    print(f"Cleaner: {url}", flush=True)
    print(f"Codex home: {server.catalog.codex_home}", flush=True)
    if open_browser:
        threading.Timer(0.35, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("Stopping cleaner", flush=True)
    finally:
        server.server_close()
