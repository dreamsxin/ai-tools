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
from urllib.parse import unquote, urlsplit

from .curator import CuratorCatalog, default_curator_output_root, export_curated_bundle


MAX_REQUEST_BYTES = 2 * 1024 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class CuratorServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        catalog: CuratorCatalog,
        output_root: Path,
    ) -> None:
        self.catalog = catalog
        self.output_root = output_root.expanduser().resolve()
        super().__init__(server_address, CuratorRequestHandler)


class CuratorRequestHandler(BaseHTTPRequestHandler):
    server: CuratorServer

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/health":
            self.send_json({"ok": True})
            return
        if path == "/api/sessions":
            self.send_json(
                {
                    "sessions": self.server.catalog.session_summaries(),
                    "output_root": str(self.server.output_root),
                }
            )
            return
        if path.startswith("/api/sessions/"):
            session_id = unquote(path.removeprefix("/api/sessions/"))
            detail = self.server.catalog.session_detail(session_id)
            if detail is None:
                self.send_json({"error": "session not found"}, status=HTTPStatus.NOT_FOUND)
            else:
                self.send_json(detail)
            return
        self.serve_static(path)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path != "/api/export":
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
                raise ValueError("request must be a JSON object")
            result = export_curated_bundle(self.server.catalog, payload, self.server.output_root)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            self.send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        except OSError as exc:
            self.send_json({"error": f"unable to write export: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self.send_json(result, status=HTTPStatus.CREATED)

    def serve_static(self, request_path: str) -> None:
        relative = "index.html" if request_path in {"", "/"} else unquote(request_path.lstrip("/"))
        if relative not in {"index.html", "styles.css", "app.js"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        asset = resources.files("codex_memory_exporter").joinpath("web", relative)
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


def create_curator_server(
    catalog: CuratorCatalog,
    output_root: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
) -> CuratorServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("the curator can only listen on a loopback host")
    if port < 0 or port > 65535:
        raise ValueError("port must be between 0 and 65535")
    return CuratorServer((host, port), catalog, output_root or default_curator_output_root())


def serve_curator(
    catalog: CuratorCatalog,
    output_root: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
) -> None:
    server = create_curator_server(catalog, output_root, host, port)
    bound_host, bound_port = server.server_address[:2]
    display_host = "127.0.0.1" if bound_host in {"0.0.0.0", "::"} else bound_host
    url = f"http://{display_host}:{bound_port}/"
    print(f"Curator: {url}", flush=True)
    print(f"Output root: {server.output_root}", flush=True)
    if open_browser:
        threading.Timer(0.35, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("Stopping curator", flush=True)
    finally:
        server.server_close()
