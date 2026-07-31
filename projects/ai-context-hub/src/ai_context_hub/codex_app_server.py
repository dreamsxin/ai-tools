from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


class CodexAppServerError(RuntimeError):
    pass


def resolve_codex_launch() -> list[str] | None:
    if os.name == "nt":
        shim = shutil.which("codex.cmd")
        node = shutil.which("node.exe") or shutil.which("node")
        if shim and node:
            script = Path(shim).parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            if script.is_file():
                return [node, str(script)]
        executable = shutil.which("codex.exe")
        if executable:
            return [executable]
        if shim:
            return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", shim]
        return None
    command = shutil.which("codex")
    if command:
        return [command]
    return None


def codex_app_server_status() -> dict[str, Any]:
    command = resolve_codex_launch()
    return {
        "available": bool(command),
        "strategy": "rebuild_then_archive",
        "message": "清理后创建新任务，验证成功后归档旧任务。" if command else "未找到 Codex 可执行程序。",
    }


class CodexAppServerClient:
    def __init__(self, codex_home: Path, timeout: float = 20.0) -> None:
        self.codex_home = codex_home.expanduser().resolve()
        self.timeout = timeout
        self._process: subprocess.Popen[str] | None = None
        self._messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self._stderr: list[str] = []
        self._next_id = 1
        self._request_lock = threading.Lock()

    def __enter__(self) -> CodexAppServerClient:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def start(self) -> None:
        if self._process is not None:
            return
        command = resolve_codex_launch()
        if not command:
            raise CodexAppServerError("未找到 Codex 可执行程序，无法重建任务")
        env = os.environ.copy()
        env["CODEX_HOME"] = str(self.codex_home)
        self.codex_home.mkdir(parents=True, exist_ok=True)
        try:
            self._process = subprocess.Popen(
                [*command, "app-server", "--listen", "stdio://"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
        except OSError as exc:
            raise CodexAppServerError(f"Codex app-server 启动失败: {exc}") from exc
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self.request(
            "initialize",
            {
                "clientInfo": {"name": "ai-context-hub", "version": "0.1.0"},
                "capabilities": {"experimentalApi": True},
            },
        )
        self.notify("initialized")

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._request_lock:
            request_id = self._next_id
            self._next_id += 1
            self._send({"id": request_id, "method": method, "params": params or {}})
            deadline = time.monotonic() + self.timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CodexAppServerError(f"Codex app-server 请求超时: {method}")
                try:
                    message = self._messages.get(timeout=min(remaining, 0.25))
                except queue.Empty:
                    process = self._process
                    if process is not None and process.poll() is not None:
                        raise CodexAppServerError(self._process_error(method))
                    continue
                if message.get("id") != request_id:
                    continue
                if message.get("error") is not None:
                    error = message["error"]
                    detail = error.get("message") if isinstance(error, dict) else str(error)
                    raise CodexAppServerError(f"Codex app-server {method} 失败: {detail}")
                result = message.get("result")
                return result if isinstance(result, dict) else {}

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)

    def _send(self, message: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None or process.poll() is not None:
            raise CodexAppServerError("Codex app-server 未运行")
        try:
            process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            process.stdin.flush()
        except OSError as exc:
            raise CodexAppServerError(f"Codex app-server 写入失败: {exc}") from exc

    def _read_stdout(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        for line in process.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict):
                self._messages.put(message)

    def _read_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        for line in process.stderr:
            text = line.strip()
            if text:
                self._stderr.append(text)
                del self._stderr[:-20]

    def _process_error(self, method: str) -> str:
        process = self._process
        code = process.returncode if process is not None else "unknown"
        detail = self._stderr[-1] if self._stderr else "没有错误输出"
        return f"Codex app-server 在 {method} 时退出（{code}）: {detail}"
