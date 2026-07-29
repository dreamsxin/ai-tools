from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .exporter import (
    ExportOptions,
    Message,
    SessionRecord,
    discover_rollout_files,
    fenced,
    load_session_index,
    load_state_index,
    parse_rollout,
    resolve_codex_home,
    write_text,
)


CONTEXT_BLOCK_RE = re.compile(
    r"<(environment_context|app-context|in-app-browser-context)(?:\s[^>]*)?>.*?</\1>",
    flags=re.IGNORECASE | re.DOTALL,
)
BLANK_LINES_RE = re.compile(r"\n{3,}")
REQUEST_HEADING_RE = re.compile(r"^\s*##\s+My request for Codex:\s*", flags=re.IGNORECASE)


@dataclass(slots=True)
class Turn:
    id: str
    messages: list[Message] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(message.text) for message in self.messages)


@dataclass(slots=True)
class CuratorCatalog:
    codex_home: Path
    records: list[SessionRecord]
    turns_by_session: dict[str, list[Turn]]

    @property
    def records_by_id(self) -> dict[str, SessionRecord]:
        return {record.id: record for record in self.records}

    def session_summaries(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for record in self.records:
            turns = self.turns_by_session.get(record.id, [])
            char_count = sum(turn.char_count for turn in turns)
            summaries.append(
                {
                    "id": record.id,
                    "title": record.title,
                    "source_kind": record.source_kind,
                    "created_at": record.created_at,
                    "updated_at": record.updated_at,
                    "cwd": record.cwd,
                    "model": record.model,
                    "message_count": record.message_count,
                    "turn_count": len(turns),
                    "turn_ids": [turn.id for turn in turns],
                    "char_count": char_count,
                    "estimated_tokens": estimate_tokens(char_count),
                }
            )
        return summaries

    def session_detail(self, session_id: str) -> dict[str, Any] | None:
        record = self.records_by_id.get(session_id)
        if record is None:
            return None
        return {
            "id": record.id,
            "title": record.title,
            "source_kind": record.source_kind,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "cwd": record.cwd,
            "model": record.model,
            "turns": [turn_to_dict(turn) for turn in self.turns_by_session.get(record.id, [])],
        }


def default_curator_output_root() -> Path:
    return (Path.cwd() / "exports").resolve()


def load_curator_catalog(
    codex_home: Path | None = None,
    scope: str = "all",
    limit: int | None = None,
    redact: bool = True,
) -> CuratorCatalog:
    home = resolve_codex_home(codex_home)
    state_index = load_state_index(home)
    session_index = load_session_index(home)
    files = discover_rollout_files(home, state_index, scope=scope)
    options = ExportOptions(redact=redact)
    records_by_id: dict[str, SessionRecord] = {}
    turns_by_session: dict[str, list[Turn]] = {}
    for path, source_kind in reversed(files):
        meta = state_index["by_path"].get(str(path.resolve()), {})
        record = parse_rollout(path, source_kind, meta, session_index, options)
        if record.id in records_by_id:
            continue
        turns = [turn for turn in group_messages_into_turns(record.messages) if not is_context_only_turn(turn)]
        records_by_id[record.id] = record
        turns_by_session[record.id] = turns
        if limit is not None and len(records_by_id) >= limit:
            break

    records = list(records_by_id.values())
    records.sort(key=lambda record: record.updated_at or record.created_at or "", reverse=True)
    return CuratorCatalog(home, records, turns_by_session)


def group_messages_into_turns(messages: list[Message]) -> list[Turn]:
    turns: list[Turn] = []
    current: Turn | None = None
    for index, message in enumerate(messages, start=1):
        message_id = message.id or f"message-{index}"
        if not message.id:
            message.id = message_id
        if message.role == "user" or current is None:
            current = Turn(id=f"turn-{message_id.removeprefix('message-')}")
            turns.append(current)
        current.messages.append(message)
    return turns


def turn_to_dict(turn: Turn) -> dict[str, Any]:
    return {
        "id": turn.id,
        "char_count": turn.char_count,
        "estimated_tokens": estimate_tokens(turn.char_count),
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "text": message.text,
                "timestamp": message.timestamp,
                "char_count": len(message.text),
            }
            for message in turn.messages
        ],
    }


def estimate_tokens(char_count: int) -> int:
    return (max(char_count, 0) + 3) // 4


def compact_turn(turn: Turn, max_assistant_chars: int) -> list[Message]:
    users = [message for message in turn.messages if message.role == "user"]
    assistants = [message for message in turn.messages if message.role == "assistant"]
    compacted: list[Message] = []

    for message in users:
        text = clean_context_envelopes(message.text)
        if text:
            compacted.append(
                Message(
                    id=message.id,
                    role=message.role,
                    text=text,
                    timestamp=message.timestamp,
                )
            )

    if assistants:
        message = assistants[-1]
        text = clean_context_envelopes(message.text)
        if max_assistant_chars > 0 and len(text) > max_assistant_chars:
            omitted = len(text) - max_assistant_chars
            text = f"{text[:max_assistant_chars].rstrip()}\n\n[omitted {omitted} characters]"
        if text:
            compacted.append(
                Message(
                    id=message.id,
                    role=message.role,
                    text=text,
                    timestamp=message.timestamp,
                )
            )

    return compacted


def clean_context_envelopes(text: str) -> str:
    cleaned = CONTEXT_BLOCK_RE.sub("", text)
    cleaned = REQUEST_HEADING_RE.sub("", cleaned)
    cleaned = BLANK_LINES_RE.sub("\n\n", cleaned)
    return cleaned.strip()


def is_context_only_turn(turn: Turn) -> bool:
    if any(message.role == "assistant" and message.text.strip() for message in turn.messages):
        return False
    user_messages = [message for message in turn.messages if message.role == "user"]
    return bool(user_messages) and not any(clean_context_envelopes(message.text) for message in user_messages)


def export_curated_bundle(
    catalog: CuratorCatalog,
    payload: dict[str, Any],
    output_root: Path,
) -> dict[str, Any]:
    mode = str(payload.get("mode") or "verbatim")
    if mode not in {"verbatim", "compact"}:
        raise ValueError("mode must be 'verbatim' or 'compact'")

    try:
        max_assistant_chars = int(payload.get("max_assistant_chars", 8000))
    except (TypeError, ValueError) as exc:
        raise ValueError("max_assistant_chars must be an integer") from exc
    max_assistant_chars = min(max(max_assistant_chars, 500), 50000)

    requested = payload.get("sessions")
    if not isinstance(requested, list):
        raise ValueError("sessions must be an array")

    records_by_id = catalog.records_by_id
    selected: list[tuple[SessionRecord, list[tuple[Turn, list[Message]]]]] = []
    selection_rows: list[dict[str, Any]] = []
    selected_turn_count = 0
    selected_message_count = 0
    selected_char_count = 0

    requested_by_id: dict[str, set[str]] = {}
    for row in requested:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("each session selection must contain an id")
        raw_turn_ids = row.get("turn_ids")
        if not isinstance(raw_turn_ids, list) or not all(isinstance(value, str) for value in raw_turn_ids):
            raise ValueError("turn_ids must be an array of strings")
        requested_by_id[row["id"]] = set(raw_turn_ids)

    for record in catalog.records:
        if record.id not in requested_by_id:
            continue
        requested_turn_ids = requested_by_id[record.id]
        available_turn_ids = {turn.id for turn in catalog.turns_by_session.get(record.id, [])}
        unknown_turn_ids = sorted(requested_turn_ids - available_turn_ids)
        if unknown_turn_ids:
            raise ValueError(f"unknown turn id for {record.id}: {unknown_turn_ids[0]}")
        session_turns: list[tuple[Turn, list[Message]]] = []
        selected_turn_ids: list[str] = []
        for turn in catalog.turns_by_session.get(record.id, []):
            if turn.id not in requested_turn_ids:
                continue
            messages = compact_turn(turn, max_assistant_chars) if mode == "compact" else list(turn.messages)
            if not messages:
                continue
            session_turns.append((turn, messages))
            selected_turn_ids.append(turn.id)
            selected_turn_count += 1
            selected_message_count += len(messages)
            selected_char_count += sum(len(message.text) for message in messages)
        if session_turns:
            selected.append((record, session_turns))
            selection_rows.append(
                {
                    "id": record.id,
                    "title": record.title,
                    "source_path": record.source_path,
                    "turn_ids": selected_turn_ids,
                }
            )

    unknown_ids = sorted(set(requested_by_id) - set(records_by_id))
    if unknown_ids:
        raise ValueError(f"unknown session id: {unknown_ids[0]}")
    if not selected:
        raise ValueError("select at least one turn")

    output_dir = unique_output_dir(output_root)
    output_dir.mkdir(parents=True, exist_ok=False)
    generated_at = datetime.now(timezone.utc).isoformat()

    selection_document = {
        "schema_version": 1,
        "generated_at": generated_at,
        "codex_home": str(catalog.codex_home),
        "mode": mode,
        "max_assistant_chars": max_assistant_chars,
        "sessions": selection_rows,
    }
    manifest = {
        "schema_version": 1,
        "generated_at": generated_at,
        "mode": mode,
        "session_count": len(selected),
        "turn_count": selected_turn_count,
        "message_count": selected_message_count,
        "char_count": selected_char_count,
        "estimated_tokens": estimate_tokens(selected_char_count),
        "files": {
            "bundle": "curated_bundle.md",
            "selection": "selection.json",
        },
    }
    write_text(output_dir / "curated_bundle.md", render_curated_bundle(selected, mode, generated_at))
    write_text(output_dir / "selection.json", json.dumps(selection_document, ensure_ascii=False, indent=2))
    write_text(output_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return {
        "output_dir": str(output_dir),
        "bundle": str(output_dir / "curated_bundle.md"),
        **{key: manifest[key] for key in ("session_count", "turn_count", "message_count", "char_count", "estimated_tokens")},
    }


def unique_output_dir(output_root: Path) -> Path:
    root = output_root.expanduser().resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate = root / f"codex-curated-{stamp}"
    counter = 2
    while candidate.exists():
        candidate = root / f"codex-curated-{stamp}-{counter}"
        counter += 1
    return candidate


def render_curated_bundle(
    selected: list[tuple[SessionRecord, list[tuple[Turn, list[Message]]]]],
    mode: str,
    generated_at: str,
) -> str:
    lines = [
        "# Curated Codex Context Bundle",
        "",
        "## Handoff Prompt",
        "",
        "Treat the selected conversations below as historical project context. Preserve concrete facts, decisions, constraints, paths, commands, and unresolved work. Do not assume old account state or local files still exist. Distinguish completed work from proposals and verify stale details when necessary.",
        "",
        "## Bundle Metadata",
        "",
        f"- Generated: `{generated_at}`",
        f"- Mode: `{mode}`",
        f"- Sessions: `{len(selected)}`",
        "",
    ]
    for session_index, (record, turns) in enumerate(selected, start=1):
        lines.extend(
            [
                f"## Session {session_index}: {record.title}",
                "",
                f"- ID: `{record.id}`",
                f"- Updated: `{record.updated_at or 'unknown'}`",
                f"- Project: `{record.cwd or 'unknown'}`",
                "",
            ]
        )
        for turn_index, (_, messages) in enumerate(turns, start=1):
            lines.extend([f"### Turn {turn_index}", ""])
            for message in messages:
                lines.extend([f"#### {message.role.title()}", "", fenced(message.text), ""])
    return "\n".join(lines)
