from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import ContextItem, stable_id
from .projects import ProjectResolver
from .redaction import redact_text


CONTEXT_BLOCK_RE = re.compile(
    r"<(environment_context|app-context|in-app-browser-context)(?:\s[^>]*)?>.*?</\1>",
    flags=re.IGNORECASE | re.DOTALL,
)
REQUEST_HEADING_RE = re.compile(r"^\s*##\s+My request for Codex:\s*", re.IGNORECASE)
DOC_NAMES = {"README.md", "AGENTS.md", "PROJECT_CONTEXT.md", "DECISIONS.md", "TODO.md", "COMMANDS.md"}
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024


@dataclass(slots=True)
class CollectionResult:
    items: list[ContextItem]
    errors: list[str]
    projects: list[dict[str, Any]]


def resolve_codex_home(value: Path | None = None) -> Path:
    if value is not None:
        return value.expanduser().resolve()
    configured = os.environ.get("CODEX_HOME")
    return Path(configured).expanduser().resolve() if configured else (Path.home() / ".codex").resolve()


def resolve_qoder_home(value: Path | None = None) -> Path:
    if value is not None:
        return value.expanduser().resolve()
    configured = os.environ.get("QODER_HOME")
    return Path(configured).expanduser().resolve() if configured else (Path.home() / ".qoder").resolve()


def collect_context_items(
    codex_home: Path | None = None,
    qoder_home: Path | None = None,
    repo_roots: list[Path] | None = None,
    redact: bool = True,
) -> CollectionResult:
    roots = [root.expanduser().resolve() for root in repo_roots or []]
    resolver = ProjectResolver(roots)
    items: list[ContextItem] = []
    errors: list[str] = []

    for root in roots:
        items.extend(_guarded_collect(lambda root=root: collect_repository_docs(root, resolver, redact), errors, root))
    items.extend(_guarded_collect(lambda: collect_codex(resolve_codex_home(codex_home), resolver, redact), errors, "Codex"))
    items.extend(_guarded_collect(lambda: collect_qoder(resolve_qoder_home(qoder_home), resolver, redact), errors, "Qoder"))

    projects = [
        {
            "key": project.key,
            "name": project.name,
            "root": project.root,
            "remote": project.remote,
            "aliases": sorted(project.aliases),
        }
        for project in resolver.projects
    ]
    return CollectionResult(items=items, errors=errors, projects=projects)


def _guarded_collect(callback: Any, errors: list[str], label: object) -> list[ContextItem]:
    try:
        return callback()
    except OSError as exc:
        errors.append(f"{label}: {exc}")
        return []


def collect_codex(home: Path, resolver: ProjectResolver, redact: bool) -> list[ContextItem]:
    paths: dict[str, tuple[Path, str]] = {}
    for root, scope in ((home / "sessions", "active"), (home / "archived_sessions", "archived")):
        if not root.exists():
            continue
        iterator = root.rglob("*.jsonl") if scope == "active" else root.glob("*.jsonl")
        for path in iterator:
            try:
                paths[str(path.resolve()).lower()] = (path.resolve(), scope)
            except OSError:
                continue

    items: list[ContextItem] = []
    for path, scope in sorted(paths.values(), key=lambda pair: str(pair[0]).lower()):
        try:
            items.extend(parse_codex_rollout(path, scope, resolver, redact))
        except OSError:
            continue
    return items


def parse_codex_rollout(
    path: Path,
    scope: str,
    resolver: ProjectResolver,
    redact: bool,
) -> list[ContextItem]:
    session_id = path.stem
    cwd = ""
    messages: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue
            if event.get("type") == "session_meta":
                session_id = str(payload.get("id") or session_id)
                cwd = str(payload.get("cwd") or cwd)
                continue
            if event.get("type") != "response_item" or payload.get("type") != "message":
                continue
            role = str(payload.get("role") or "")
            if role not in {"user", "assistant"}:
                continue
            text = extract_text(payload.get("content"))
            if role == "user":
                text = clean_codex_context(text)
            text = text.strip()
            if redact:
                text = redact_text(text)
            if text:
                messages.append(
                    {
                        "role": role,
                        "text": text,
                        "timestamp": str(event.get("timestamp") or ""),
                        "line": str(line_number),
                    }
                )

    project = resolver.resolve_path(cwd) if cwd else resolver.resolve_slug("unassigned-codex")
    turns = group_codex_turns(messages)
    items: list[ContextItem] = []
    file_updated = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    for turn_index, turn in enumerate(turns, start=1):
        user_messages = [message["text"] for message in turn if message["role"] == "user"]
        assistant_messages = [message["text"] for message in turn if message["role"] == "assistant"]
        if not user_messages or not assistant_messages:
            continue
        body_parts: list[str] = []
        for message in turn:
            body_parts.extend([f"**{message['role'].title()}**", "", message["text"], ""])
        first_line = next((line.strip() for line in user_messages[0].splitlines() if line.strip()), "Codex turn")
        title = first_line[:140]
        line_ref = turn[0]["line"]
        source_ref = f"{session_id}#turn-{line_ref}"
        updated = next((message["timestamp"] for message in reversed(turn) if message["timestamp"]), file_updated)
        items.append(
            ContextItem(
                id=stable_id("codex", str(path), source_ref),
                source_type="codex",
                source_ref=source_ref,
                source_path=str(path),
                project_key=project.key,
                project_name=project.name,
                project_root=project.root or cwd,
                title=title,
                body="\n".join(body_parts).strip(),
                updated_at=updated,
                metadata={
                    "session_id": session_id,
                    "turn_index": turn_index,
                    "scope": scope,
                    "cwd": cwd,
                    "message_count": len(turn),
                },
            )
        )
    return items


def group_codex_turns(messages: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    turns: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    for message in messages:
        if message["role"] == "user" and current:
            turns.append(current)
            current = []
        current.append(message)
    if current:
        turns.append(current)
    return turns


def clean_codex_context(text: str) -> str:
    cleaned = CONTEXT_BLOCK_RE.sub("", text)
    cleaned = REQUEST_HEADING_RE.sub("", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            value = item.get("text") or item.get("input_text") or item.get("output_text")
            if isinstance(value, str):
                parts.append(value)
    return "\n\n".join(parts)


def collect_qoder(home: Path, resolver: ProjectResolver, redact: bool) -> list[ContextItem]:
    root = home / "memories"
    if not root.exists():
        return []
    items: list[ContextItem] = []
    for path in sorted(root.rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            frontmatter, body = split_frontmatter(text)
            rel = path.relative_to(root)
            parts = rel.parts
            scope = parts[1] if len(parts) > 1 else "unknown"
            if scope == "projects":
                project_slug = parts[2] if len(parts) > 2 else "unknown-project"
                category = parts[3] if len(parts) > 3 else "uncategorized"
            elif scope == "global":
                project_slug = "global"
                category = parts[2] if len(parts) > 2 else "uncategorized"
            else:
                project_slug = scope or "unknown-project"
                category = parts[2] if len(parts) > 2 else "uncategorized"
            project = resolver.resolve_slug(project_slug)
            title = frontmatter.get("title") or humanize_stem(path.stem)
            if redact:
                title = redact_text(title)
                body = redact_text(body)
                frontmatter = {key: redact_text(value) for key, value in frontmatter.items()}
            source_ref = str(rel).replace("\\", "/")
            items.append(
                ContextItem(
                    id=stable_id("qoder", str(path), source_ref),
                    source_type="qoder",
                    source_ref=source_ref,
                    source_path=str(path),
                    project_key=project.key,
                    project_name=project.name,
                    project_root=project.root,
                    title=title,
                    body=body.strip(),
                    updated_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
                    metadata={
                        "category": category,
                        "scope": scope,
                        "keywords": parse_keywords(frontmatter.get("keywords", "")),
                        "usage_scenario": frontmatter.get("usage_scenario", ""),
                        "qoder_project": project_slug,
                    },
                )
            )
        except OSError:
            continue
    return items


def collect_repository_docs(root: Path, resolver: ProjectResolver, redact: bool) -> list[ContextItem]:
    if not root.exists():
        return []
    project = resolver.register_root(root)
    candidates: set[Path] = set()
    for name in DOC_NAMES:
        path = root / name
        if path.is_file():
            candidates.add(path)
    docs_root = root / "docs"
    if docs_root.exists():
        candidates.update(path for path in docs_root.rglob("*.md") if path.is_file())

    items: list[ContextItem] = []
    for path in sorted(candidates, key=lambda value: str(value).lower()):
        try:
            if path.stat().st_size > MAX_DOCUMENT_BYTES:
                continue
            body = path.read_text(encoding="utf-8", errors="replace").strip()
            if redact:
                body = redact_text(body)
            rel = str(path.relative_to(root)).replace("\\", "/")
            title = markdown_title(body) or path.stem.replace("_", " ")
            items.append(
                ContextItem(
                    id=stable_id("document", str(path), rel),
                    source_type="document",
                    source_ref=rel,
                    source_path=str(path),
                    project_key=project.key,
                    project_name=project.name,
                    project_root=project.root,
                    title=title[:140],
                    body=body,
                    updated_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
                    metadata={"relative_path": rel},
                )
            )
        except OSError:
            continue
    return items


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    data: dict[str, str] = {}
    current_key: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_key, current_lines
        if current_key is not None:
            data[current_key] = "\n".join(current_lines).strip()
        current_key = None
        current_lines = []

    for line in parts[1].splitlines():
        if not line.strip():
            continue
        if ":" in line and not line.startswith((" ", "\t", "- ")):
            flush()
            key, value = line.split(":", 1)
            current_key = key.strip()
            current_lines = [value.strip().strip("'\"")]
        elif current_key is not None:
            current_lines.append(line.strip())
    flush()
    return data, parts[2].lstrip()


def parse_keywords(raw: str) -> list[str]:
    value = raw.strip().removeprefix("[").removesuffix("]")
    return [item.strip().strip("- '\"") for item in re.split(r"[,;\n]", value) if item.strip()]


def humanize_stem(stem: str) -> str:
    return stem.replace("_", " ").replace("-", " ").strip().title()


def markdown_title(body: str) -> str:
    return next((line.removeprefix("#").strip() for line in body.splitlines() if line.startswith("# ")), "")
