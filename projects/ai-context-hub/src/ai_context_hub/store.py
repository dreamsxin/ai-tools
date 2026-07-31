from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import ContextItem


TOKEN_RE = re.compile(r"[^\s]+")


def default_database_path() -> Path:
    return (Path.home() / ".ai-tools" / "context-hub" / "index.sqlite3").resolve()


class ContextStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = (path or default_database_path()).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=20)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def connection(self):
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    project_key TEXT NOT NULL,
                    project_name TEXT NOT NULL,
                    project_root TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    token_estimate INTEGER NOT NULL,
                    content_hash TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_items_project ON items(project_key);
                CREATE INDEX IF NOT EXISTS idx_items_source ON items(source_type);
                CREATE INDEX IF NOT EXISTS idx_items_updated ON items(updated_at DESC);
                CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                    id UNINDEXED,
                    title,
                    body,
                    project_name,
                    metadata,
                    tokenize='unicode61'
                );
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hidden_items (
                    item_id TEXT PRIMARY KEY,
                    hidden_at TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_hidden_items_hidden_at ON hidden_items(hidden_at DESC);
                """
            )

    def sync(self, items: Iterable[ContextItem], errors: list[str] | None = None) -> dict[str, Any]:
        incoming = {item.id: item for item in items}
        added = updated = unchanged = 0
        with self.connection() as connection:
            existing = {
                row["id"]: row["content_hash"]
                for row in connection.execute("SELECT id, content_hash FROM items")
            }
            stale_ids = set(existing) - set(incoming)
            for item in incoming.values():
                if existing.get(item.id) == item.content_hash:
                    unchanged += 1
                    continue
                if item.id in existing:
                    updated += 1
                    connection.execute("DELETE FROM items_fts WHERE id = ?", (item.id,))
                else:
                    added += 1
                metadata_json = json.dumps(item.metadata, ensure_ascii=False, sort_keys=True)
                connection.execute(
                    """
                    INSERT INTO items (
                        id, source_type, source_ref, source_path, project_key, project_name,
                        project_root, title, body, updated_at, metadata_json, char_count,
                        token_estimate, content_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        source_type=excluded.source_type,
                        source_ref=excluded.source_ref,
                        source_path=excluded.source_path,
                        project_key=excluded.project_key,
                        project_name=excluded.project_name,
                        project_root=excluded.project_root,
                        title=excluded.title,
                        body=excluded.body,
                        updated_at=excluded.updated_at,
                        metadata_json=excluded.metadata_json,
                        char_count=excluded.char_count,
                        token_estimate=excluded.token_estimate,
                        content_hash=excluded.content_hash
                    """,
                    (
                        item.id,
                        item.source_type,
                        item.source_ref,
                        item.source_path,
                        item.project_key,
                        item.project_name,
                        item.project_root,
                        item.title,
                        item.body,
                        item.updated_at,
                        metadata_json,
                        item.char_count,
                        item.token_estimate,
                        item.content_hash,
                    ),
                )
                connection.execute(
                    "INSERT INTO items_fts(id, title, body, project_name, metadata) VALUES (?, ?, ?, ?, ?)",
                    (item.id, item.title, item.body, item.project_name, metadata_json),
                )
            if stale_ids:
                connection.executemany("DELETE FROM items_fts WHERE id = ?", ((item_id,) for item_id in stale_ids))
                connection.executemany("DELETE FROM items WHERE id = ?", ((item_id,) for item_id in stale_ids))
            indexed_at = datetime.now(timezone.utc).isoformat()
            metadata = {
                "indexed_at": indexed_at,
                "errors": errors or [],
            }
            for key, value in metadata.items():
                connection.execute(
                    "INSERT INTO metadata(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, json.dumps(value, ensure_ascii=False)),
                )
        return {
            "item_count": len(incoming),
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "removed": len(stale_ids),
            "errors": errors or [],
            "indexed_at": indexed_at,
            "database": str(self.path),
        }

    def search(
        self,
        query: str = "",
        project: str = "",
        source_types: list[str] | None = None,
        limit: int = 100,
        include_hidden: bool = False,
        session_id: str = "",
    ) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 500))
        params: list[Any] = []
        filters: list[str] = []
        if not include_hidden:
            filters.append("h.item_id IS NULL")
        if project:
            filters.append("i.project_key = ?")
            params.append(project)
        if session_id:
            filters.append("i.source_type = 'codex'")
            filters.append("json_extract(i.metadata_json, '$.session_id') = ?")
            params.append(session_id)
        clean_sources = [value for value in source_types or [] if value in {"codex", "qoder", "document"}]
        if clean_sources:
            placeholders = ",".join("?" for _ in clean_sources)
            filters.append(f"i.source_type IN ({placeholders})")
            params.extend(clean_sources)
        where = f" AND {' AND '.join(filters)}" if filters else ""

        with self.connection() as connection:
            if query.strip():
                expression = fts_expression(query)
                sql = f"""
                    SELECT i.*, snippet(items_fts, 2, '<mark>', '</mark>', ' ... ', 24) AS snippet,
                           bm25(items_fts, 2.0, 1.0, 0.5, 0.25) AS rank,
                           h.hidden_at AS hidden_at, h.reason AS hidden_reason
                    FROM items_fts
                    JOIN items i ON i.id = items_fts.id
                    LEFT JOIN hidden_items h ON h.item_id = i.id
                    WHERE items_fts MATCH ?{where}
                    ORDER BY rank, i.updated_at DESC
                    LIMIT ?
                """
                rows = connection.execute(sql, [expression, *params, limit]).fetchall()
            else:
                sql = f"""
                    SELECT i.*, substr(i.body, 1, 280) AS snippet, 0 AS rank,
                           h.hidden_at AS hidden_at, h.reason AS hidden_reason
                    FROM items i
                    LEFT JOIN hidden_items h ON h.item_id = i.id
                    WHERE 1=1{where}
                    ORDER BY i.updated_at DESC
                    LIMIT ?
                """
                rows = connection.execute(sql, [*params, limit]).fetchall()
        return [row_to_dict(row, include_body=False) for row in rows]

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT i.*, h.hidden_at AS hidden_at, h.reason AS hidden_reason
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
        return row_to_dict(row, include_body=True) if row else None

    def get_items(self, item_ids: list[str]) -> list[dict[str, Any]]:
        if not item_ids:
            return []
        placeholders = ",".join("?" for _ in item_ids)
        with self.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT i.*, h.hidden_at AS hidden_at, h.reason AS hidden_reason
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE i.id IN ({placeholders})
                """,
                item_ids,
            ).fetchall()
        by_id = {row["id"]: row_to_dict(row, include_body=True) for row in rows}
        return [by_id[item_id] for item_id in item_ids if item_id in by_id]

    def hide_items(self, item_ids: list[str], reason: str = "manual") -> dict[str, Any]:
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            raise ValueError("select at least one context item")
        placeholders = ",".join("?" for _ in ids)
        hidden_at = datetime.now(timezone.utc).isoformat()
        with self.connection() as connection:
            rows = connection.execute(f"SELECT id FROM items WHERE id IN ({placeholders})", ids).fetchall()
            found = {row["id"] for row in rows}
            missing = sorted(set(ids) - found)
            if missing:
                raise ValueError(f"unknown item IDs: {', '.join(missing[:5])}")
            connection.executemany(
                """
                INSERT INTO hidden_items(item_id, hidden_at, reason)
                VALUES (?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    hidden_at=excluded.hidden_at,
                    reason=excluded.reason
                """,
                ((item_id, hidden_at, reason[:200]) for item_id in ids),
            )
        return {"hidden_count": len(ids), "hidden_at": hidden_at}

    def restore_items(self, item_ids: list[str]) -> dict[str, Any]:
        ids = list(dict.fromkeys(item_ids))
        if not ids:
            raise ValueError("select at least one context item")
        placeholders = ",".join("?" for _ in ids)
        with self.connection() as connection:
            rows = connection.execute(f"SELECT item_id FROM hidden_items WHERE item_id IN ({placeholders})", ids).fetchall()
            restored_ids = [row["item_id"] for row in rows]
            if restored_ids:
                connection.executemany("DELETE FROM hidden_items WHERE item_id = ?", ((item_id,) for item_id in restored_ids))
        return {"restored_count": len(restored_ids)}

    def projects(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT project_key, project_name, project_root, source_type,
                       COUNT(*) AS item_count, SUM(token_estimate) AS token_estimate,
                       MAX(updated_at) AS updated_at
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE h.item_id IS NULL
                GROUP BY project_key, project_name, project_root, source_type
                ORDER BY project_name COLLATE NOCASE
                """
            ).fetchall()
        projects: dict[str, dict[str, Any]] = {}
        for row in rows:
            project = projects.setdefault(
                row["project_key"],
                {
                    "key": row["project_key"],
                    "name": row["project_name"],
                    "root": row["project_root"],
                    "item_count": 0,
                    "token_estimate": 0,
                    "updated_at": row["updated_at"],
                    "sources": {"codex": 0, "qoder": 0, "document": 0},
                },
            )
            project["item_count"] += row["item_count"]
            project["token_estimate"] += row["token_estimate"] or 0
            project["sources"][row["source_type"]] = row["item_count"]
            if row["updated_at"] > project["updated_at"]:
                project["updated_at"] = row["updated_at"]
        return sorted(projects.values(), key=lambda item: (-item["item_count"], item["name"].lower()))

    def sessions(self, project: str = "", include_hidden: bool = False) -> list[dict[str, Any]]:
        params: list[Any] = []
        project_filter = ""
        if project:
            project_filter = " AND i.project_key = ?"
            params.append(project)
        with self.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT i.project_key, i.project_name, i.project_root, i.title, i.updated_at,
                       i.metadata_json, i.token_estimate, h.hidden_at AS hidden_at
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE i.source_type = 'codex'{project_filter}
                ORDER BY i.project_name COLLATE NOCASE, i.updated_at DESC
                """,
                params,
            ).fetchall()

        sessions: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            metadata = json.loads(row["metadata_json"])
            session_id = str(metadata.get("session_id") or "").strip()
            if not session_id:
                continue
            key = (row["project_key"], session_id)
            try:
                turn_index = int(metadata.get("turn_index") or 0)
            except (TypeError, ValueError):
                turn_index = 0
            session = sessions.setdefault(
                key,
                {
                    "id": session_id,
                    "project_key": row["project_key"],
                    "project_name": row["project_name"],
                    "project_root": row["project_root"],
                    "title": row["title"],
                    "scope": str(metadata.get("scope") or "active"),
                    "cwd": str(metadata.get("cwd") or row["project_root"]),
                    "turn_count": 0,
                    "total_turn_count": 0,
                    "hidden_count": 0,
                    "token_estimate": 0,
                    "total_token_estimate": 0,
                    "started_at": row["updated_at"],
                    "updated_at": row["updated_at"],
                    "_first_turn_index": turn_index or 1_000_000,
                },
            )
            hidden = bool(row["hidden_at"])
            session["total_turn_count"] += 1
            session["total_token_estimate"] += row["token_estimate"] or 0
            if hidden:
                session["hidden_count"] += 1
            else:
                session["turn_count"] += 1
                session["token_estimate"] += row["token_estimate"] or 0
            if turn_index and turn_index < session["_first_turn_index"]:
                session["_first_turn_index"] = turn_index
                session["title"] = row["title"]
            if row["updated_at"] < session["started_at"]:
                session["started_at"] = row["updated_at"]
            if row["updated_at"] > session["updated_at"]:
                session["updated_at"] = row["updated_at"]

        result = []
        for session in sessions.values():
            session.pop("_first_turn_index", None)
            if include_hidden or session["turn_count"]:
                result.append(session)
        return sorted(result, key=lambda item: item["updated_at"], reverse=True)

    def session_items(
        self,
        session_id: str,
        project: str = "",
        include_hidden: bool = True,
    ) -> list[dict[str, Any]]:
        session_id = session_id.strip()
        if not session_id:
            raise ValueError("session_id is required")
        params: list[Any] = [session_id]
        filters = ["i.source_type = 'codex'", "json_extract(i.metadata_json, '$.session_id') = ?"]
        if project:
            filters.append("i.project_key = ?")
            params.append(project)
        if not include_hidden:
            filters.append("h.item_id IS NULL")
        with self.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT i.*, h.hidden_at AS hidden_at, h.reason AS hidden_reason
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE {' AND '.join(filters)}
                ORDER BY CAST(json_extract(i.metadata_json, '$.turn_index') AS INTEGER), i.updated_at
                """,
                params,
            ).fetchall()
        return [row_to_dict(row, include_body=True) for row in rows]

    def status(self) -> dict[str, Any]:
        with self.connection() as connection:
            totals = connection.execute(
                """
                SELECT COUNT(*) AS item_count, COALESCE(SUM(token_estimate), 0) AS token_estimate
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE h.item_id IS NULL
                """
            ).fetchone()
            source_rows = connection.execute(
                """
                SELECT source_type, COUNT(*) AS count
                FROM items i
                LEFT JOIN hidden_items h ON h.item_id = i.id
                WHERE h.item_id IS NULL
                GROUP BY source_type
                """
            ).fetchall()
            hidden_total = connection.execute("SELECT COUNT(*) AS count FROM hidden_items").fetchone()
            metadata_rows = connection.execute("SELECT key, value FROM metadata").fetchall()
        metadata = {row["key"]: json.loads(row["value"]) for row in metadata_rows}
        return {
            "database": str(self.path),
            "item_count": totals["item_count"],
            "token_estimate": totals["token_estimate"],
            "project_count": len(self.projects()),
            "session_count": len(self.sessions()),
            "hidden_count": hidden_total["count"],
            "sources": {row["source_type"]: row["count"] for row in source_rows},
            **metadata,
        }


def fts_expression(query: str) -> str:
    terms = [match.group(0).replace('"', '""') for match in TOKEN_RE.finditer(query.strip())]
    if not terms:
        return '""'
    return " AND ".join(f'"{term}"' for term in terms[:20])


def row_to_dict(row: sqlite3.Row, include_body: bool) -> dict[str, Any]:
    result = {
        "id": row["id"],
        "source_type": row["source_type"],
        "source_ref": row["source_ref"],
        "source_path": row["source_path"],
        "project_key": row["project_key"],
        "project_name": row["project_name"],
        "project_root": row["project_root"],
        "title": row["title"],
        "updated_at": row["updated_at"],
        "metadata": json.loads(row["metadata_json"]),
        "char_count": row["char_count"],
        "token_estimate": row["token_estimate"],
    }
    if "snippet" in row.keys():
        result["snippet"] = row["snippet"]
    if "hidden_at" in row.keys():
        result["hidden"] = bool(row["hidden_at"])
        result["hidden_at"] = row["hidden_at"]
        result["hidden_reason"] = row["hidden_reason"] or ""
    else:
        result["hidden"] = False
    if include_body:
        result["body"] = row["body"]
    return result
