from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from .bundle import export_bundle
from .sources import collect_context_items
from .store import ContextStore


class ContextHubService:
    def __init__(
        self,
        store: ContextStore,
        codex_home: Path | None = None,
        qoder_home: Path | None = None,
        repo_roots: list[Path] | None = None,
        output_root: Path | None = None,
        redact: bool = True,
    ) -> None:
        self.store = store
        self.codex_home = codex_home
        self.qoder_home = qoder_home
        self.repo_roots = repo_roots or []
        self.output_root = output_root
        self.redact = redact
        self._refresh_lock = threading.Lock()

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
        try:
            token_budget = int(payload.get("token_budget", 20000))
        except (TypeError, ValueError) as exc:
            raise ValueError("token_budget must be an integer") from exc
        project_name = str(payload.get("project_name") or infer_project_name(items))[:120]
        return export_bundle(
            items,
            output_root=self.output_root,
            token_budget=token_budget,
            project_name=project_name,
        )


def infer_project_name(items: list[dict[str, Any]]) -> str:
    names = list(dict.fromkeys(item["project_name"] for item in items if item.get("project_name")))
    if len(names) == 1:
        return names[0]
    if names:
        return "Mixed projects"
    return "Selected context"
