from __future__ import annotations

import json
import os
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

from .exporter import (
    discover_rollout_files,
    first_non_empty,
    id_from_filename,
    load_session_index,
    load_state_index,
    normalize_timestamp,
    redact_text,
    resolve_codex_home,
)


class CleanupError(RuntimeError):
    """Raised when a cleanup cannot be completed safely."""


@dataclass(slots=True)
class CleanerSession:
    id: str
    title: str
    cwd: str
    project: str
    project_key: str
    source_kind: str
    created_at: str | None
    updated_at: str | None
    rollout_paths: list[str] = field(default_factory=list)
    size_bytes: int = 0
    archived: bool = False
    pinned: bool = False
    state_present: bool = False
    current: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "cwd": self.cwd,
            "project": self.project,
            "project_key": self.project_key,
            "source_kind": self.source_kind,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "file_count": len(self.rollout_paths),
            "size_bytes": self.size_bytes,
            "archived": self.archived,
            "pinned": self.pinned,
            "state_present": self.state_present,
            "current": self.current,
        }


@dataclass(slots=True)
class CleanerCatalog:
    codex_home: Path
    sessions: list[CleanerSession]

    @property
    def sessions_by_id(self) -> dict[str, CleanerSession]:
        return {session.id: session for session in self.sessions}

    def projects(self) -> list[dict[str, Any]]:
        grouped: dict[str, dict[str, Any]] = {}
        for session in self.sessions:
            item = grouped.setdefault(
                session.project_key,
                {
                    "key": session.project_key,
                    "name": session.project,
                    "cwd": session.cwd,
                    "session_count": 0,
                    "size_bytes": 0,
                },
            )
            item["session_count"] += 1
            item["size_bytes"] += session.size_bytes
        return sorted(grouped.values(), key=lambda item: (str(item["name"]).lower(), str(item["cwd"]).lower()))


def load_cleaner_catalog(codex_home: Path | None = None) -> CleanerCatalog:
    home = resolve_codex_home(codex_home)
    state_index = load_state_index(home)
    session_index = load_session_index(home)
    paths = discover_rollout_files(home, state_index, scope="all")
    path_by_id: dict[str, list[Path]] = {}
    for path, _ in paths:
        session_id = id_from_filename(path)
        if not session_id:
            session_id = _read_rollout_session_id(path)
        if session_id:
            path_by_id.setdefault(session_id, []).append(_normalized_path(path))

    ids = set(state_index["by_id"]) | set(path_by_id) | set(session_index)
    current_id = os.environ.get("CODEX_THREAD_ID")
    optional_flags = _load_thread_flags(home)
    sessions: list[CleanerSession] = []
    for session_id in ids:
        meta = state_index["by_id"].get(session_id, {})
        indexed = session_index.get(session_id, {})
        rollout_paths = sorted({str(path) for path in path_by_id.get(session_id, [])})
        if not rollout_paths and meta.get("rollout_path"):
            candidate = _normalized_path(str(meta["rollout_path"]))
            if candidate.exists():
                rollout_paths = [str(candidate)]
        source_kind = _source_kind(meta, rollout_paths)
        cwd = str(first_non_empty(meta.get("cwd"), "未指定项目"))
        title = str(
            first_non_empty(
                indexed.get("thread_name"),
                meta.get("title"),
                meta.get("first_user_message"),
                session_id,
            )
        )
        # Titles come from local conversation metadata and can contain secrets.
        title = redact_text(title).replace("\x00", "").strip() or session_id
        project = project_name(cwd)
        project_key = _project_key(cwd)
        size_bytes = sum(_safe_size(Path(path)) for path in rollout_paths)
        flags = optional_flags.get(session_id, {})
        sessions.append(
            CleanerSession(
                id=session_id,
                title=title,
                cwd=cwd,
                project=project,
                project_key=project_key,
                source_kind=source_kind,
                created_at=meta.get("created_at_iso"),
                updated_at=normalize_timestamp(first_non_empty(indexed.get("updated_at"), meta.get("updated_at_iso"))),
                rollout_paths=rollout_paths,
                size_bytes=size_bytes,
                archived=bool(meta.get("archived") or source_kind == "archived"),
                pinned=bool(flags.get("is_pinned")),
                state_present=session_id in state_index["by_id"],
                current=session_id == current_id,
            )
        )
    sessions.sort(key=lambda item: (item.updated_at or item.created_at or "", item.id), reverse=True)
    return CleanerCatalog(home, sessions)


def project_name(cwd: str) -> str:
    value = cwd.strip().rstrip("\\/")
    if not value or value == "未指定项目":
        return "未指定项目"
    name = PureWindowsPath(value).name or Path(value).name
    return name or value


def _project_key(cwd: str) -> str:
    value = cwd.strip()
    if not value or value == "未指定项目":
        return "unknown"
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return "cwd:" + value.replace("\\", "/").rstrip("/").casefold()


def _source_kind(meta: dict[str, Any], paths: list[str]) -> str:
    if bool(meta.get("archived")):
        return "archived"
    return "archived" if any("archived_sessions" in Path(path).parts for path in paths) else "active"


def _safe_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _read_rollout_session_id(path: Path) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for _ in range(20):
                line = handle.readline()
                if not line:
                    break
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload")
                if event.get("type") == "session_meta" and isinstance(payload, dict):
                    value = payload.get("id")
                    if value:
                        return str(value)
    except OSError:
        return None
    return None


def _load_thread_flags(home: Path) -> dict[str, dict[str, Any]]:
    db = home / "state_5.sqlite"
    if not db.exists():
        return {}
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        columns = {row[1] for row in con.execute("pragma table_info(threads)")}
        if "is_pinned" not in columns:
            return {}
        rows = con.execute("select id, is_pinned from threads").fetchall()
        return {str(row["id"]): {"is_pinned": bool(row["is_pinned"])} for row in rows}
    except sqlite3.Error:
        return {}
    finally:
        try:
            con.close()
        except (UnboundLocalError, AttributeError):
            pass


def default_trash_root(codex_home: Path) -> Path:
    return codex_home / "session-cleaner-trash"


def delete_sessions(
    codex_home: Path | None,
    session_ids: list[str],
    backup_root: Path | None = None,
    current_thread_id: str | None = None,
) -> dict[str, Any]:
    """Move selected rollouts to a backup and remove their local indexes.

    The backup is created before any source file or database row is changed. A
    manifest and a full SQLite/session-index snapshot make the operation
    recoverable even though this tool intentionally has no automatic restore UI.
    """
    catalog = load_cleaner_catalog(codex_home)
    requested = _validate_ids(session_ids)
    if not requested:
        raise CleanupError("至少选择一个会话")
    current_id = current_thread_id or os.environ.get("CODEX_THREAD_ID")
    if current_id and current_id in requested:
        raise CleanupError("不能删除当前正在运行的会话")
    records = catalog.sessions_by_id
    unknown = sorted(requested - set(records))
    if unknown:
        raise CleanupError(f"找不到会话: {unknown[0]}")

    selected = [records[session_id] for session_id in requested]
    home = catalog.codex_home
    selected_paths = _validated_paths(selected, home)
    trash_root = (backup_root or default_trash_root(home)).expanduser().resolve()
    backup_dir = trash_root / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    while backup_dir.exists():
        backup_dir = trash_root / f"{backup_dir.name}-{uuid.uuid4().hex[:6]}"
    state_db = home / "state_5.sqlite"
    session_index = home / "session_index.jsonl"
    state_backup = backup_dir / "state_5.sqlite"
    index_backup = backup_dir / "session_index.jsonl"
    backup_dir.mkdir(parents=True, exist_ok=False)
    rollouts_dir = backup_dir / "rollouts"
    rollouts_dir.mkdir()
    try:
        original_index = session_index.read_bytes() if session_index.exists() else None
        if original_index is not None:
            index_backup.write_bytes(original_index)
        if state_db.exists():
            _backup_sqlite(state_db, state_backup)
    except Exception:
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "status": "prepared",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "codex_home": str(home),
        "sessions": [
            {
                **record.to_dict(),
                "rollout_paths": record.rollout_paths,
                "backup_paths": [],
            }
            for record in selected
        ],
    }
    _write_json(backup_dir / "manifest.json", manifest)

    moved_paths: list[tuple[Path, Path]] = []
    deleted_db_thread_count = 0
    con: sqlite3.Connection | None = None
    committed = False
    try:
        for record in selected:
            row = next(item for item in manifest["sessions"] if item["id"] == record.id)
            for original in selected_paths.get(record.id, []):
                relative = _relative_rollout_path(original, home)
                target = rollouts_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(original, target)
                moved_paths.append((original, target))
                row["backup_paths"].append(str(target.relative_to(backup_dir)))

        if state_db.exists():
            con = sqlite3.connect(state_db, timeout=8)
            con.execute("pragma busy_timeout=8000")
            con.execute("pragma foreign_keys=on")
            con.execute("begin immediate")
            placeholders = ",".join("?" for _ in requested)
            values = tuple(sorted(requested))
            tables = {row[0] for row in con.execute("select name from sqlite_master where type='table'")}
            if "thread_spawn_edges" in tables:
                con.execute(
                    f"delete from thread_spawn_edges where parent_thread_id in ({placeholders}) or child_thread_id in ({placeholders})",
                    values + values,
                )
            if "thread_dynamic_tools" in tables:
                con.execute(f"delete from thread_dynamic_tools where thread_id in ({placeholders})", values)
            if "threads" in tables:
                deleted_db_thread_count = con.execute(
                    f"select count(*) from threads where id in ({placeholders})", values
                ).fetchone()[0]
                con.execute(f"delete from threads where id in ({placeholders})", values)
        if session_index.exists():
            _rewrite_session_index(session_index, requested)
        if con is not None:
            con.commit()
        committed = True
    except Exception as exc:
        if con is not None:
            con.rollback()
        if original_index is None:
            try:
                session_index.unlink(missing_ok=True)
            except OSError:
                pass
        else:
            _atomic_write_bytes(session_index, original_index)
        for original, target in reversed(moved_paths):
            if target.exists() and not original.exists():
                original.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, original)
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise CleanupError(f"清理失败，已恢复原文件: {exc}") from exc
    finally:
        if con is not None:
            con.close()

    if not committed:
        raise CleanupError("清理未提交")
    manifest["status"] = "completed"
    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    manifest["deleted_session_count"] = len(selected)
    manifest["deleted_file_count"] = len(moved_paths)
    manifest["deleted_db_thread_count"] = deleted_db_thread_count
    _write_json(backup_dir / "manifest.json", manifest)
    return {
        "deleted_session_count": len(selected),
        "deleted_file_count": len(moved_paths),
        "deleted_db_thread_count": deleted_db_thread_count,
        "backup_dir": str(backup_dir),
        "sessions": [record.to_dict() for record in selected],
    }


def _validate_ids(session_ids: list[str]) -> set[str]:
    if not isinstance(session_ids, list):
        raise CleanupError("session_ids 必须是数组")
    values: set[str] = set()
    for value in session_ids:
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise CleanupError("会话 ID 无效")
        values.add(value.strip())
    return values


def _validated_paths(records: list[CleanerSession], home: Path) -> dict[str, list[Path]]:
    allowed_roots = [(home / "sessions").resolve(), (home / "archived_sessions").resolve()]
    result: dict[str, list[Path]] = {}
    for record in records:
        paths: list[Path] = []
        for value in record.rollout_paths:
            path = _normalized_path(value)
            if path.suffix.lower() != ".jsonl" or not path.exists():
                continue
            if not any(_is_relative_to(path, root) for root in allowed_roots):
                raise CleanupError(f"拒绝处理 Codex 目录之外的文件: {path}")
            paths.append(path)
        result[record.id] = paths
    return result


def _normalized_path(value: str | os.PathLike[str]) -> Path:
    text = os.fspath(value)
    if os.name == "nt":
        if text.startswith("\\\\?\\UNC\\"):
            text = "\\\\" + text[8:]
        elif text.startswith("\\\\?\\"):
            text = text[4:]
    return Path(text).expanduser().resolve()


def _relative_rollout_path(path: Path, home: Path) -> Path:
    try:
        relative = path.relative_to(home)
    except ValueError as exc:
        raise CleanupError(f"rollout 路径不在 Codex home 内: {path}") from exc
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise CleanupError(f"rollout 路径无效: {path}")
    return relative


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _backup_sqlite(source: Path, target: Path) -> None:
    source_con = sqlite3.connect(source, timeout=8)
    target_con = sqlite3.connect(target)
    try:
        source_con.execute("pragma busy_timeout=8000")
        source_con.backup(target_con)
        target_con.commit()
    except sqlite3.Error as exc:
        raise CleanupError(f"无法备份 Codex 数据库: {exc}") from exc
    finally:
        source_con.close()
        target_con.close()


def _rewrite_session_index(path: Path, ids: set[str]) -> None:
    kept: list[str] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                kept.append(line)
                continue
            if row.get("id") not in ids:
                kept.append(line)
    _atomic_write_text(path, "".join(kept))


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
