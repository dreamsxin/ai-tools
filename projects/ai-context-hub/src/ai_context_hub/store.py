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
    ) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 500))
        params: list[Any] = []
        filters: list[str] = []
        if project:
            filters.append("i.project_key = ?")
            params.append(project)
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
                           bm25(items_fts, 2.0, 1.0, 0.5, 0.25) AS rank
                    FROM items_fts
                    JOIN items i ON i.id = items_fts.id
                    WHERE items_fts MATCH ?{where}
                    ORDER BY rank, i.updated_at DESC
                    LIMIT ?
                """
                rows = connection.execute(sql, [expression, *params, limit]).fetchall()
            else:
                sql = f"""
                    SELECT i.*, substr(i.body, 1, 280) AS snippet, 0 AS rank
                    FROM items i
                    WHERE 1=1{where}
                    ORDER BY i.updated_at DESC
                    LIMIT ?
                """
                rows = connection.execute(sql, [*params, limit]).fetchall()
        return [row_to_dict(row, include_body=False) for row in rows]

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return row_to_dict(row, include_body=True) if row else None

    def get_items(self, item_ids: list[str]) -> list[dict[str, Any]]:
        if not item_ids:
            return []
        placeholders = ",".join("?" for _ in item_ids)
        with self.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM items WHERE id IN ({placeholders})",
                item_ids,
            ).fetchall()
        by_id = {row["id"]: row_to_dict(row, include_body=True) for row in rows}
        return [by_id[item_id] for item_id in item_ids if item_id in by_id]

    def projects(self) -> list[dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT project_key, project_name, project_root, source_type,
                       COUNT(*) AS item_count, SUM(token_estimate) AS token_estimate,
                       MAX(updated_at) AS updated_at
                FROM items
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

    def status(self) -> dict[str, Any]:
        with self.connection() as connection:
            totals = connection.execute(
                "SELECT COUNT(*) AS item_count, COALESCE(SUM(token_estimate), 0) AS token_estimate FROM items"
            ).fetchone()
            source_rows = connection.execute(
                "SELECT source_type, COUNT(*) AS count FROM items GROUP BY source_type"
            ).fetchall()
            metadata_rows = connection.execute("SELECT key, value FROM metadata").fetchall()
        metadata = {row["key"]: json.loads(row["value"]) for row in metadata_rows}
        return {
            "database": str(self.path),
            "item_count": totals["item_count"],
            "token_estimate": totals["token_estimate"],
            "project_count": len(self.projects()),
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
    if include_body:
        result["body"] = row["body"]
    return result
