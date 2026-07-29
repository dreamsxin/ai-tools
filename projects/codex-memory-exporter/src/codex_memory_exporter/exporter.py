from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VISIBLE_ROLES = {"user", "assistant"}

SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}"), "sk-<REDACTED>"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}"), "gh<REDACTED>"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA<REDACTED>"),
    (re.compile(r"(?i)(api[_-]?key|access[_-]?token|auth[_-]?token|password|secret)\s*[:=]\s*['\"]?[^'\"\s`]+"), r"\1=<REDACTED>"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "jwt.<REDACTED>"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL), "<REDACTED PRIVATE KEY>"),
]


@dataclass(slots=True)
class ExportOptions:
    codex_home: Path | None = None
    output_dir: Path | None = None
    scope: str = "all"
    include_tools: bool = False
    include_internals: bool = False
    include_raw: bool = False
    redact: bool = True
    max_tool_chars: int = 12000
    limit: int | None = None


@dataclass(slots=True)
class Message:
    role: str
    text: str
    timestamp: str | None = None
    id: str = ""


@dataclass(slots=True)
class SessionRecord:
    id: str
    title: str
    source_path: str
    source_kind: str
    created_at: str | None = None
    updated_at: str | None = None
    cwd: str | None = None
    model: str | None = None
    cli_version: str | None = None
    message_count: int = 0
    markdown_filename: str = ""
    event_counts: dict[str, int] = field(default_factory=dict)
    parse_errors: int = 0
    messages: list[Message] = field(default_factory=list)


def resolve_codex_home(codex_home: Path | None = None) -> Path:
    if codex_home is not None:
        return codex_home.expanduser().resolve()
    configured = os.environ.get("CODEX_HOME")
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.home() / ".codex").resolve()


def default_output_dir() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return (Path.cwd() / "exports" / f"codex-memory-{stamp}").resolve()


def inspect_codex(codex_home: Path | None = None, scope: str = "all") -> dict[str, Any]:
    home = resolve_codex_home(codex_home)
    state_index = load_state_index(home)
    memory_rows = load_memory_rows(home, redact=False)
    files = discover_rollout_files(home, state_index, scope=scope)
    active_count = sum(1 for item in files if item[1] == "active")
    archived_count = sum(1 for item in files if item[1] == "archived")
    return {
        "codex_home": str(home),
        "scope": scope,
        "session_count": len(files),
        "active_count": active_count,
        "archived_count": archived_count,
        "state_thread_count": len(state_index["by_id"]),
        "memory_row_count": len(memory_rows),
    }


def export_codex(options: ExportOptions) -> dict[str, Any]:
    home = resolve_codex_home(options.codex_home)
    out = (options.output_dir or default_output_dir()).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    sessions_dir = out / "sessions"
    sessions_dir.mkdir(exist_ok=True)

    state_index = load_state_index(home)
    session_index = load_session_index(home)
    files = discover_rollout_files(home, state_index, scope=options.scope)
    if options.limit is not None:
        files = files[: options.limit]

    records: list[SessionRecord] = []
    used_filenames: set[str] = set()
    for path, source_kind in files:
        meta = state_index["by_path"].get(str(path.resolve()), {})
        record = parse_rollout(path, source_kind, meta, session_index, options)
        record.markdown_filename = unique_session_filename(record, used_filenames)
        records.append(record)
        write_text(sessions_dir / record.markdown_filename, render_session_markdown(record))

    memories = load_memory_rows(home, redact=options.redact)
    write_text(out / "memories.md", render_memories_markdown(memories))
    write_text(out / "index.md", render_index_markdown(records, memories, options, home))
    write_text(out / "copy_paste_bundle.md", render_copy_paste_bundle(records, memories, options, home))

    manifest = render_manifest(records, memories, options, home)
    write_text(out / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    if options.include_raw:
        copy_raw_files(out / "raw", records)

    return {
        "output_dir": str(out),
        "session_count": len(records),
        "copy_paste_bundle": str(out / "copy_paste_bundle.md"),
    }


def load_state_index(home: Path) -> dict[str, dict[str, dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_path: dict[str, dict[str, Any]] = {}
    db = home / "state_5.sqlite"
    if not db.exists():
        return {"by_id": by_id, "by_path": by_path}
    try:
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            """
            select id, rollout_path, created_at, updated_at, created_at_ms,
                   updated_at_ms, cwd, title, first_user_message, model,
                   cli_version, source, archived
            from threads
            order by coalesce(updated_at_ms, updated_at * 1000, created_at_ms, created_at * 1000, 0)
            """
        ).fetchall()
    except sqlite3.Error:
        return {"by_id": by_id, "by_path": by_path}
    finally:
        try:
            con.close()
        except Exception:
            pass

    for row in rows:
        item = dict(row)
        item["created_at_iso"] = epoch_to_iso(item.get("created_at_ms") or item.get("created_at"))
        item["updated_at_iso"] = epoch_to_iso(item.get("updated_at_ms") or item.get("updated_at"))
        by_id[item["id"]] = item
        rollout_path = item.get("rollout_path")
        if rollout_path:
            by_path[str(Path(rollout_path).resolve())] = item
    return {"by_id": by_id, "by_path": by_path}


def load_session_index(home: Path) -> dict[str, dict[str, Any]]:
    path = home / "session_index.jsonl"
    index: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return index
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            thread_id = row.get("id")
            if thread_id:
                index[thread_id] = row
    return index


def load_memory_rows(home: Path, redact: bool) -> list[dict[str, Any]]:
    db = home / "memories_1.sqlite"
    if not db.exists():
        return []
    try:
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            """
            select thread_id, source_updated_at, raw_memory, rollout_summary,
                   rollout_slug, generated_at, usage_count, last_usage
            from stage1_outputs
            order by coalesce(generated_at, source_updated_at, 0)
            """
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        try:
            con.close()
        except Exception:
            pass

    memories: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for key in ("raw_memory", "rollout_summary"):
            if item.get(key) and redact:
                item[key] = redact_text(str(item[key]))
        item["generated_at_iso"] = epoch_to_iso(item.get("generated_at"))
        item["source_updated_at_iso"] = epoch_to_iso(item.get("source_updated_at"))
        memories.append(item)
    return memories


def discover_rollout_files(
    home: Path,
    state_index: dict[str, dict[str, dict[str, Any]]],
    scope: str,
) -> list[tuple[Path, str]]:
    found: dict[str, tuple[Path, str]] = {}

    def add(path: Path, source_kind: str) -> None:
        if not path.exists() or path.suffix.lower() != ".jsonl":
            return
        if scope == "active" and source_kind != "active":
            return
        if scope == "archived" and source_kind != "archived":
            return
        resolved = path.resolve()
        found[str(resolved)] = (resolved, source_kind)

    for meta in state_index["by_id"].values():
        rollout = meta.get("rollout_path")
        if rollout:
            path = Path(rollout)
            source_kind = "archived" if "archived_sessions" in path.parts else "active"
            add(path, source_kind)

    active_root = home / "sessions"
    if active_root.exists():
        for path in active_root.rglob("*.jsonl"):
            add(path, "active")

    archived_root = home / "archived_sessions"
    if archived_root.exists():
        for path in archived_root.glob("*.jsonl"):
            add(path, "archived")

    return sorted(found.values(), key=lambda item: item[0].stat().st_mtime)


def parse_rollout(
    path: Path,
    source_kind: str,
    meta: dict[str, Any],
    session_index: dict[str, dict[str, Any]],
    options: ExportOptions,
) -> SessionRecord:
    session_id = meta.get("id") or id_from_filename(path) or path.stem
    title = first_non_empty(meta.get("title"), meta.get("first_user_message"), session_id)
    created_at = meta.get("created_at_iso")
    updated_at = meta.get("updated_at_iso")
    cwd = meta.get("cwd")
    model = meta.get("model")
    cli_version = meta.get("cli_version")
    messages: list[Message] = []
    event_counts: Counter[str] = Counter()
    parse_errors = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                parse_errors += 1
                continue

            event_type = str(event.get("type", "unknown"))
            payload = event.get("payload") or {}
            payload_type = payload.get("type") if isinstance(payload, dict) else None
            event_counts[f"{event_type}:{payload_type or ''}"] += 1

            if event_type == "session_meta" and isinstance(payload, dict):
                session_id = payload.get("id") or session_id
                created_at = normalize_timestamp(payload.get("timestamp")) or created_at
                cwd = payload.get("cwd") or cwd
                cli_version = payload.get("cli_version") or cli_version
                model = payload.get("model") or model
                continue

            if event_type != "response_item" or not isinstance(payload, dict):
                continue

            item_type = payload.get("type")
            if item_type == "message":
                role = str(payload.get("role") or "unknown")
                if role not in VISIBLE_ROLES and not options.include_internals:
                    continue
                text = extract_text(payload.get("content"))
                text = finalize_text(text, options.redact)
                if text:
                    messages.append(
                        Message(
                            role=role,
                            text=text,
                            timestamp=normalize_timestamp(event.get("timestamp")),
                            id=f"message-{line_number}",
                        )
                    )
            elif options.include_tools and item_type in {"function_call", "function_call_output"}:
                text = render_tool_payload(payload, options.max_tool_chars)
                text = finalize_text(text, options.redact)
                if text:
                    messages.append(
                        Message(
                            role="tool",
                            text=text,
                            timestamp=normalize_timestamp(event.get("timestamp")),
                            id=f"message-{line_number}",
                        )
                    )

    indexed = session_index.get(session_id, {})
    title = first_non_empty(indexed.get("thread_name"), title, session_id)
    title = finalize_text(str(title), options.redact)
    updated_at = normalize_timestamp(indexed.get("updated_at")) or updated_at
    if not created_at:
        created_at = normalize_timestamp_from_filename(path) or epoch_to_iso(path.stat().st_mtime)
    if not updated_at:
        updated_at = epoch_to_iso(path.stat().st_mtime)

    return SessionRecord(
        id=session_id,
        title=title,
        source_path=str(path),
        source_kind=source_kind,
        created_at=created_at,
        updated_at=updated_at,
        cwd=cwd,
        model=model,
        cli_version=cli_version,
        message_count=len(messages),
        event_counts=dict(event_counts),
        parse_errors=parse_errors,
        messages=messages,
    )


def extract_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return json.dumps(content, ensure_ascii=False, default=str)

    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
            continue
        if not isinstance(item, dict):
            parts.append(str(item))
            continue
        for key in ("text", "input_text", "output_text"):
            value = item.get(key)
            if isinstance(value, str):
                parts.append(value)
                break
        else:
            image = item.get("image_url") or item.get("path")
            if image:
                parts.append(f"[non-text attachment: {image}]")
    return "\n\n".join(part for part in parts if part.strip())


def render_tool_payload(payload: dict[str, Any], max_chars: int) -> str:
    item_type = payload.get("type")
    if item_type == "function_call":
        compact = {
            "kind": "function_call",
            "name": payload.get("name"),
            "call_id": payload.get("call_id"),
            "arguments": payload.get("arguments"),
        }
    else:
        compact = {
            "kind": "function_call_output",
            "call_id": payload.get("call_id"),
            "output": payload.get("output"),
        }
    text = json.dumps(compact, ensure_ascii=False, indent=2, default=str)
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars] + f"\n\n[truncated to {max_chars} characters]"
    return text


def finalize_text(text: str, redact: bool) -> str:
    text = text.strip()
    if not text:
        return ""
    return redact_text(text) if redact else text


def redact_text(text: str) -> str:
    result = text
    for pattern, replacement in SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def render_session_markdown(record: SessionRecord) -> str:
    lines = [
        f"# {record.title}",
        "",
        f"- ID: `{record.id}`",
        f"- Source: `{record.source_kind}`",
        f"- Created: `{record.created_at or 'unknown'}`",
        f"- Updated: `{record.updated_at or 'unknown'}`",
        f"- Messages: `{record.message_count}`",
    ]
    if record.cwd:
        lines.append(f"- CWD: `{record.cwd}`")
    if record.model:
        lines.append(f"- Model: `{record.model}`")
    if record.cli_version:
        lines.append(f"- Codex CLI: `{record.cli_version}`")
    lines.extend(["", "## Transcript", ""])

    if not record.messages:
        lines.append("_No visible user/assistant messages were found in this session._")
        lines.append("")
        return "\n".join(lines)

    for index, message in enumerate(record.messages, start=1):
        role = message.role.title()
        timestamp = f" `{message.timestamp}`" if message.timestamp else ""
        lines.extend([f"### {index}. {role}{timestamp}", "", fenced(message.text), ""])
    return "\n".join(lines)


def render_memories_markdown(memories: list[dict[str, Any]]) -> str:
    lines = ["# Codex Explicit Memories", ""]
    if not memories:
        lines.append("_No rows found in `memories_1.sqlite.stage1_outputs`._")
        lines.append("")
        return "\n".join(lines)

    for index, memory in enumerate(memories, start=1):
        lines.extend(
            [
                f"## Memory {index}",
                "",
                f"- Thread ID: `{memory.get('thread_id')}`",
                f"- Generated: `{memory.get('generated_at_iso') or 'unknown'}`",
                f"- Rollout: `{memory.get('rollout_slug') or ''}`",
                "",
            ]
        )
        if memory.get("raw_memory"):
            lines.extend(["### Raw Memory", "", fenced(str(memory["raw_memory"])), ""])
        if memory.get("rollout_summary"):
            lines.extend(["### Rollout Summary", "", fenced(str(memory["rollout_summary"])), ""])
    return "\n".join(lines)


def render_index_markdown(
    records: list[SessionRecord],
    memories: list[dict[str, Any]],
    options: ExportOptions,
    home: Path,
) -> str:
    lines = [
        "# Codex Memory Export Index",
        "",
        f"- Generated: `{datetime.now(timezone.utc).isoformat()}`",
        f"- Codex home: `{home}`",
        f"- Sessions: `{len(records)}`",
        f"- Explicit memory rows: `{len(memories)}`",
        f"- Redaction: `{'on' if options.redact else 'off'}`",
        f"- Include tools: `{'yes' if options.include_tools else 'no'}`",
        f"- Include internals: `{'yes' if options.include_internals else 'no'}`",
        "",
        "## Sessions",
        "",
        "| Updated | Source | Messages | Session |",
        "| --- | --- | ---: | --- |",
    ]
    for record in records:
        filename = record.markdown_filename or session_filename(record)
        title = record.title.replace("|", "\\|")
        lines.append(f"| {record.updated_at or ''} | {record.source_kind} | {record.message_count} | [{title}](sessions/{filename}) |")
    lines.append("")
    return "\n".join(lines)


def render_copy_paste_bundle(
    records: list[SessionRecord],
    memories: list[dict[str, Any]],
    options: ExportOptions,
    home: Path,
) -> str:
    lines = [
        "# Codex Memory Copy-Paste Bundle",
        "",
        "## Import Prompt",
        "",
        "You are receiving an exported Codex session memory bundle. Treat it as historical context from prior work. Preserve concrete project facts, decisions, file paths, commands, constraints, and unresolved tasks. Do not assume the original Codex account or local environment is still available. Ask for missing files only when the exported transcript is insufficient.",
        "",
        "## Export Metadata",
        "",
        f"- Generated: `{datetime.now(timezone.utc).isoformat()}`",
        f"- Codex home: `{home}`",
        f"- Sessions: `{len(records)}`",
        f"- Explicit memory rows: `{len(memories)}`",
        f"- Redaction: `{'on' if options.redact else 'off'}`",
        f"- Include tools: `{'yes' if options.include_tools else 'no'}`",
        f"- Include internals: `{'yes' if options.include_internals else 'no'}`",
        "",
        "## Explicit Memories",
        "",
    ]
    if memories:
        for memory in memories:
            lines.append(f"### Thread `{memory.get('thread_id')}`")
            if memory.get("raw_memory"):
                lines.extend(["", fenced(str(memory["raw_memory"])), ""])
            if memory.get("rollout_summary"):
                lines.extend(["", fenced(str(memory["rollout_summary"])), ""])
    else:
        lines.append("_No explicit memory rows were found._")
        lines.append("")

    lines.extend(["## Sessions", ""])
    for record in records:
        lines.extend([f"## Session: {record.title}", "", render_session_markdown(record), ""])
    return "\n".join(lines)


def render_manifest(
    records: list[SessionRecord],
    memories: list[dict[str, Any]],
    options: ExportOptions,
    home: Path,
) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "codex_home": str(home),
        "options": {
            "scope": options.scope,
            "include_tools": options.include_tools,
            "include_internals": options.include_internals,
            "include_raw": options.include_raw,
            "redact": options.redact,
            "max_tool_chars": options.max_tool_chars,
            "limit": options.limit,
        },
        "session_count": len(records),
        "memory_row_count": len(memories),
        "sessions": [
            {
                "id": record.id,
                "title": record.title,
                "source_path": record.source_path,
                "source_kind": record.source_kind,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
                "cwd": record.cwd,
                "model": record.model,
                "cli_version": record.cli_version,
                "message_count": record.message_count,
                "parse_errors": record.parse_errors,
                "markdown": f"sessions/{record.markdown_filename or session_filename(record)}",
            }
            for record in records
        ],
    }


def copy_raw_files(raw_dir: Path, records: list[SessionRecord]) -> None:
    raw_dir.mkdir(exist_ok=True)
    for record in records:
        src = Path(record.source_path)
        dst = raw_dir / f"{record.id}.jsonl"
        if src.exists():
            shutil.copy2(src, dst)


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def session_filename(record: SessionRecord) -> str:
    date = "unknown-date"
    timestamp = record.created_at or record.updated_at
    if timestamp and len(timestamp) >= 10:
        date = timestamp[:10]
    session_id = safe_slug(record.id)[:80] or "session"
    source = safe_slug(record.source_kind) or "source"
    return f"{date}_{source}_{session_id}.md"


def unique_session_filename(record: SessionRecord, used: set[str]) -> str:
    candidate = session_filename(record)
    if candidate not in used:
        used.add(candidate)
        return candidate

    stem = candidate[:-3] if candidate.endswith(".md") else candidate
    counter = 2
    while True:
        numbered = f"{stem}-{counter}.md"
        if numbered not in used:
            used.add(numbered)
            return numbered
        counter += 1


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-._")
    return slug or "untitled"


def fenced(text: str, language: str = "text") -> str:
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=2)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def first_non_empty(*values: Any) -> Any:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if value:
            return value
    return ""


def id_from_filename(path: Path) -> str | None:
    match = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", path.name, re.I)
    return match.group(1) if match else None


def normalize_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return epoch_to_iso(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).isoformat()
    except ValueError:
        return value.strip()


def normalize_timestamp_from_filename(path: Path) -> str | None:
    match = re.search(r"rollout-(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})", path.name)
    if not match:
        return None
    stamp = f"{match.group(1)}T{match.group(2)}:{match.group(3)}:{match.group(4)}+00:00"
    return normalize_timestamp(stamp)


def epoch_to_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number > 10_000_000_000:
        number /= 1000
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc).isoformat()
    except (OSError, OverflowError, ValueError):
        return None
