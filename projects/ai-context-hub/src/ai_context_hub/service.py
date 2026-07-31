from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from .bundle import export_bundle, split_role_sections
from .codex_app_server import CodexAppServerClient, codex_app_server_status
from .models import estimate_tokens
from .sources import collect_context_items, resolve_codex_home
from .store import ContextStore


MAX_REPAIR_TURNS = 400
MAX_REPAIR_TOKENS = 200_000


class ContextHubService:
    def __init__(
        self,
        store: ContextStore,
        codex_home: Path | None = None,
        qoder_home: Path | None = None,
        repo_roots: list[Path] | None = None,
        output_root: Path | None = None,
        redact: bool = True,
        app_server_factory: Callable[[Path], Any] | None = None,
    ) -> None:
        self.store = store
        self.codex_home = resolve_codex_home(codex_home)
        self.qoder_home = qoder_home
        self.repo_roots = repo_roots or []
        self.output_root = output_root
        self.redact = redact
        self._refresh_lock = threading.Lock()
        self._repair_lock = threading.Lock()
        self._custom_app_server = app_server_factory is not None
        self._app_server_factory = app_server_factory or CodexAppServerClient

    def refresh(self) -> dict[str, Any]:
        if not self._refresh_lock.acquire(blocking=False):
            raise RuntimeError("an index refresh is already running")
        try:
            collected = collect_context_items(
                codex_home=self.codex_home,
                qoder_home=self.qoder_home,
                repo_roots=self.repo_roots,
                redact=self.redact,
            )
            result = self.store.sync(collected.items, collected.errors)
            result["project_count"] = len(self.store.projects())
            result["sources"] = self.store.status()["sources"]
            return result
        finally:
            self._refresh_lock.release()

    def create_bundle(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_ids = payload.get("ids")
        if not isinstance(raw_ids, list) or not all(isinstance(value, str) for value in raw_ids):
            raise ValueError("ids must be an array of Context Hub item IDs")
        ids = list(dict.fromkeys(raw_ids))
        items = self.store.get_items(ids)
        if len(items) != len(ids):
            missing = sorted(set(ids) - {item["id"] for item in items})
            raise ValueError(f"unknown item IDs: {', '.join(missing[:5])}")
        hidden = [item["id"] for item in items if item.get("hidden")]
        if hidden:
            raise ValueError(f"hidden item IDs cannot be bundled: {', '.join(hidden[:5])}")
        try:
            token_budget = int(payload.get("token_budget", 20000))
        except (TypeError, ValueError) as exc:
            raise ValueError("token_budget must be an integer") from exc
        mode = str(payload.get("mode") or "verbatim")
        try:
            max_item_tokens = int(payload.get("max_item_tokens", 3000))
        except (TypeError, ValueError) as exc:
            raise ValueError("max_item_tokens must be an integer") from exc
        project_name = str(payload.get("project_name") or infer_project_name(items))[:120]
        return export_bundle(
            items,
            output_root=self.output_root,
            token_budget=token_budget,
            project_name=project_name,
            mode=mode,
            max_item_tokens=max_item_tokens,
        )

    def hide_items(self, payload: dict[str, Any]) -> dict[str, Any]:
        ids = validated_ids(payload)
        reason = str(payload.get("reason") or "manual prune")[:200]
        return self.store.hide_items(ids, reason)

    def restore_items(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.store.restore_items(validated_ids(payload))

    def repair_status(self) -> dict[str, Any]:
        status = codex_app_server_status()
        if self._custom_app_server:
            status = {
                "available": True,
                "strategy": "rebuild_then_archive",
                "message": "清理后创建新任务，验证成功后归档旧任务。",
            }
        return {**status, "codex_home": str(self.codex_home)}

    def rebuild_codex_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._repair_lock.acquire(blocking=False):
            raise RuntimeError("另一个任务修复正在进行，请稍后再试")
        try:
            return self._rebuild_codex_session(payload)
        finally:
            self._repair_lock.release()

    def _rebuild_codex_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = str(payload.get("session_id") or "").strip()
        project = str(payload.get("project") or "").strip()
        if not session_id:
            raise ValueError("session_id is required")
        selected_ids = validated_ids(payload)
        if not selected_ids:
            raise ValueError("至少保留一轮上下文")

        all_items = self.store.session_items(session_id, project=project, include_hidden=True)
        if not all_items:
            raise ValueError("未找到该 Codex 任务，先刷新索引后再试")
        if all(str(item.get("metadata", {}).get("scope") or "active") == "archived" for item in all_items):
            raise ValueError("已归档的 Codex 任务不能再次清理重建")
        by_id = {item["id"]: item for item in all_items}
        missing = [item_id for item_id in selected_ids if item_id not in by_id]
        if missing:
            raise ValueError(f"所选上下文不属于该任务: {', '.join(missing[:5])}")
        selected_items = [by_id[item_id] for item_id in selected_ids]
        hidden = [item["id"] for item in selected_items if item.get("hidden")]
        if hidden:
            raise ValueError(f"已隐藏的上下文不能写入新任务: {', '.join(hidden[:5])}")
        selected_items.sort(key=turn_sort_key)
        if len(selected_items) > MAX_REPAIR_TURNS:
            raise ValueError(f"一次最多保留 {MAX_REPAIR_TURNS} 轮上下文")
        token_estimate = sum(estimate_tokens(str(item.get("body") or "")) for item in selected_items)
        if token_estimate > MAX_REPAIR_TOKENS:
            raise ValueError(f"所选上下文约 {token_estimate} tokens，超过 {MAX_REPAIR_TOKENS} 的安全上限")

        title = str(payload.get("title") or "").strip()[:120]
        if not title:
            title = f"清理后 · {str(all_items[0].get('title') or session_id)[:110]}"
        cwd = str(all_items[0].get("metadata", {}).get("cwd") or all_items[0].get("project_root") or "").strip()
        if not cwd:
            raise ValueError("旧任务缺少工作目录，无法安全重建")
        response_items = build_response_history(selected_items)

        new_session_id = ""
        old_archive_attempted = False
        try:
            with self._app_server_factory(self.codex_home) as client:
                old_thread = response_thread(
                    client.request("thread/read", {"threadId": session_id, "includeTurns": False})
                )
                if thread_status(old_thread) == "active":
                    raise RuntimeError("该 Codex 任务仍在运行，请等待当前操作结束后再清理")

                started = client.request(
                    "thread/start",
                    {
                        "cwd": cwd,
                        "ephemeral": False,
                        "persistExtendedHistory": True,
                        "sessionStartSource": "clear",
                        "serviceName": "AI Context Hub",
                    },
                )
                new_thread = response_thread(started)
                new_session_id = str(new_thread.get("id") or "").strip()
                if not new_session_id or new_session_id == session_id:
                    raise RuntimeError("Codex 未返回有效的新任务 ID")
                client.request("thread/inject_items", {"threadId": new_session_id, "items": response_items})
                client.request("thread/name/set", {"threadId": new_session_id, "name": title})
                verified = response_thread(
                    client.request("thread/read", {"threadId": new_session_id, "includeTurns": True})
                )
                if str(verified.get("id") or "") != new_session_id:
                    raise RuntimeError("新任务验证失败，旧任务未归档")
                old_archive_attempted = True
                client.request("thread/archive", {"threadId": session_id})
        except Exception as exc:
            rollback_errors = self._rollback_repair(session_id, new_session_id, old_archive_attempted)
            suffix = f"；回滚提示: {'；'.join(rollback_errors)}" if rollback_errors else ""
            raise RuntimeError(f"任务修复失败: {exc}{suffix}") from exc

        refresh_error = ""
        try:
            self.refresh()
        except Exception as exc:
            refresh_error = str(exc)
        return {
            "old_session_id": session_id,
            "new_session_id": new_session_id,
            "title": title,
            "kept_turn_count": len(selected_items),
            "removed_turn_count": len(all_items) - len(selected_items),
            "token_estimate": token_estimate,
            "archived_original": True,
            "resume_command": f"codex resume {new_session_id}",
            "refresh_error": refresh_error,
        }

    def _rollback_repair(self, old_session_id: str, new_session_id: str, old_archive_attempted: bool) -> list[str]:
        if not new_session_id and not old_archive_attempted:
            return []
        errors: list[str] = []
        try:
            with self._app_server_factory(self.codex_home) as client:
                if old_archive_attempted:
                    try:
                        client.request("thread/unarchive", {"threadId": old_session_id})
                    except Exception as exc:
                        errors.append(f"旧任务取消归档失败: {exc}")
                if new_session_id:
                    try:
                        client.request("thread/archive", {"threadId": new_session_id})
                    except Exception as exc:
                        errors.append(f"不完整的新任务归档失败: {exc}")
        except Exception as exc:
            errors.append(f"无法连接 Codex 执行回滚: {exc}")
        return errors


def infer_project_name(items: list[dict[str, Any]]) -> str:
    names = list(dict.fromkeys(item["project_name"] for item in items if item.get("project_name")))
    if len(names) == 1:
        return names[0]
    if names:
        return "Mixed projects"
    return "Selected context"


def validated_ids(payload: dict[str, Any]) -> list[str]:
    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list) or not all(isinstance(value, str) for value in raw_ids):
        raise ValueError("ids must be an array of Context Hub item IDs")
    return list(dict.fromkeys(raw_ids))


def turn_sort_key(item: dict[str, Any]) -> tuple[int, str]:
    try:
        index = int(item.get("metadata", {}).get("turn_index") or 0)
    except (TypeError, ValueError):
        index = 0
    return index, str(item.get("updated_at") or "")


def build_response_history(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for item in items:
        sections = split_role_sections(str(item.get("body") or ""))
        if not sections:
            raise ValueError(f"无法解析上下文轮次: {item.get('title') or item.get('id')}")
        for role, text in sections:
            content_type = "input_text" if role == "User" else "output_text"
            response_role = "user" if role == "User" else "assistant"
            history.append(
                {
                    "type": "message",
                    "role": response_role,
                    "content": [{"type": content_type, "text": text}],
                }
            )
    return history


def response_thread(response: dict[str, Any]) -> dict[str, Any]:
    thread = response.get("thread")
    return thread if isinstance(thread, dict) else response


def thread_status(thread: dict[str, Any]) -> str:
    status = thread.get("status")
    return str(status.get("type") or "") if isinstance(status, dict) else str(status or "")
