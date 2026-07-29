from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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
    qoder_home: Path | None = None
    output_dir: Path | None = None
    project: str | None = None
    category: str | None = None
    redact: bool = True
    limit: int | None = None


@dataclass(slots=True)
class MemoryRecord:
    account_id: str
    scope: str
    project: str
    category: str
    title: str
    keywords: list[str]
    usage_scenario: str
    source_path: str
    relative_path: str
    updated_at: str
    size_bytes: int
    body: str
    frontmatter: dict[str, str]
    markdown_filename: str = ""


def resolve_qoder_home(qoder_home: Path | None = None) -> Path:
    if qoder_home is not None:
        return qoder_home.expanduser().resolve()
    configured = os.environ.get("QODER_HOME")
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.home() / ".qoder").resolve()


def default_output_dir() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return (Path.cwd() / "exports" / f"qoder-memory-{stamp}").resolve()


def inspect_qoder(
    qoder_home: Path | None = None,
    project: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    home = resolve_qoder_home(qoder_home)
    records = discover_memories(home, project=project, category=category, redact=False)
    projects = {record.project for record in records}
    categories = {record.category for record in records}
    return {
        "qoder_home": str(home),
        "memory_count": len(records),
        "project_count": len(projects),
        "category_count": len(categories),
        "transcript_count": count_transcripts(home),
    }


def export_qoder(options: ExportOptions) -> dict[str, Any]:
    home = resolve_qoder_home(options.qoder_home)
    out = (options.output_dir or default_output_dir()).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    memories_out = out / "memories"
    memories_out.mkdir(exist_ok=True)

    records = discover_memories(
        home,
        project=options.project,
        category=options.category,
        redact=options.redact,
    )
    if options.limit is not None:
        records = records[: options.limit]

    used: set[str] = set()
    for record in records:
        record.markdown_filename = unique_memory_filename(record, used)
        target = memories_out / record.markdown_filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_memory_markdown(record), encoding="utf-8", newline="\n")

    (out / "index.md").write_text(render_index(records, options, home), encoding="utf-8", newline="\n")
    (out / "copy_paste_bundle.md").write_text(render_bundle(records, options, home), encoding="utf-8", newline="\n")
    (out / "manifest.json").write_text(
        json.dumps(render_manifest(records, options, home), ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )

    return {
        "output_dir": str(out),
        "memory_count": len(records),
        "copy_paste_bundle": str(out / "copy_paste_bundle.md"),
    }


def discover_memories(
    home: Path,
    project: str | None,
    category: str | None,
    redact: bool,
) -> list[MemoryRecord]:
    root = home / "memories"
    if not root.exists():
        return []

    records: list[MemoryRecord] = []
    for path in sorted(root.rglob("*.md")):
        record = parse_memory_file(root, path, redact=redact)
        if project and record.project != project:
            continue
        if category and record.category != category:
            continue
        records.append(record)
    return sorted(records, key=lambda item: (item.project, item.category, item.title.lower(), item.relative_path))


def parse_memory_file(root: Path, path: Path, redact: bool) -> MemoryRecord:
    text = path.read_text(encoding="utf-8", errors="replace")
    frontmatter, body = split_frontmatter(text)
    if redact:
        body = redact_text(body)
        frontmatter = {key: redact_text(value) for key, value in frontmatter.items()}

    rel = path.relative_to(root)
    parts = rel.parts
    account_id = parts[0] if len(parts) > 0 else "unknown"
    scope = parts[1] if len(parts) > 1 else "unknown"
    if scope == "projects":
        project = parts[2] if len(parts) > 2 else "unknown-project"
        category = parts[3] if len(parts) > 3 else "uncategorized"
    elif scope == "global":
        project = "global"
        category = parts[2] if len(parts) > 2 else "uncategorized"
    else:
        project = scope or "unknown-project"
        category = parts[2] if len(parts) > 2 else "uncategorized"

    title = frontmatter.get("title") or humanize_stem(path.stem)
    keywords = parse_keywords(frontmatter.get("keywords", ""))
    usage_scenario = frontmatter.get("usage_scenario", "")

    return MemoryRecord(
        account_id=account_id,
        scope=scope,
        project=project,
        category=category,
        title=title,
        keywords=keywords,
        usage_scenario=usage_scenario,
        source_path=str(path),
        relative_path=str(rel),
        updated_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
        size_bytes=path.stat().st_size,
        body=body.strip(),
        frontmatter=frontmatter,
    )


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    raw = parts[1]
    body = parts[2].lstrip()
    data: dict[str, str] = {}
    current_key: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_key, current_lines
        if current_key is not None:
            data[current_key] = "\n".join(current_lines).strip()
        current_key = None
        current_lines = []

    for line in raw.splitlines():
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
    return data, body


def parse_keywords(raw: str) -> list[str]:
    raw = raw.strip()
    if not raw:
        return []
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    keywords: list[str] = []
    for part in re.split(r"[,;\n]", raw):
        item = part.strip().strip("- ").strip("'\"")
        if item:
            keywords.append(item)
    return keywords


def render_memory_markdown(record: MemoryRecord) -> str:
    lines = [
        f"# {record.title}",
        "",
        f"- Account: `{record.account_id}`",
        f"- Scope: `{record.scope}`",
        f"- Project: `{record.project}`",
        f"- Category: `{record.category}`",
        f"- Updated: `{record.updated_at}`",
        f"- Source: `{record.relative_path}`",
    ]
    if record.keywords:
        lines.append(f"- Keywords: `{', '.join(record.keywords)}`")
    if record.usage_scenario:
        lines.append(f"- Usage scenario: {record.usage_scenario}")
    lines.extend(["", "## Memory", "", record.body, ""])
    return "\n".join(lines)


def render_index(records: list[MemoryRecord], options: ExportOptions, home: Path) -> str:
    projects = Counter(record.project for record in records)
    categories = Counter(record.category for record in records)
    lines = [
        "# Qoder Memory Export Index",
        "",
        f"- Generated: `{datetime.now(timezone.utc).isoformat()}`",
        f"- Qoder home: `{home}`",
        f"- Memories: `{len(records)}`",
        f"- Projects: `{len(projects)}`",
        f"- Categories: `{len(categories)}`",
        f"- Redaction: `{'on' if options.redact else 'off'}`",
        "",
        "## Projects",
        "",
    ]
    for project, count in sorted(projects.items()):
        lines.append(f"- `{project}`: {count}")
    lines.extend(["", "## Categories", ""])
    for category, count in sorted(categories.items()):
        lines.append(f"- `{category}`: {count}")

    lines.extend(
        [
            "",
            "## Memories",
            "",
            "| Project | Category | Title |",
            "| --- | --- | --- |",
        ]
    )
    for record in records:
        title = record.title.replace("|", "\\|")
        lines.append(f"| `{record.project}` | `{record.category}` | [{title}](memories/{record.markdown_filename}) |")
    lines.append("")
    return "\n".join(lines)


def render_bundle(records: list[MemoryRecord], options: ExportOptions, home: Path) -> str:
    lines = [
        "# Qoder Memory Copy-Paste Bundle",
        "",
        "## Import Prompt",
        "",
        "You are receiving exported Qoder memories. Treat them as durable project context and prior task knowledge. Preserve concrete project facts, commands, constraints, decisions, file references, build instructions, and unresolved risks. Do not assume the original Qoder account or machine is available.",
        "",
        "## Export Metadata",
        "",
        f"- Generated: `{datetime.now(timezone.utc).isoformat()}`",
        f"- Qoder home: `{home}`",
        f"- Memories: `{len(records)}`",
        f"- Redaction: `{'on' if options.redact else 'off'}`",
        "",
    ]

    current_project: str | None = None
    current_category: str | None = None
    for record in records:
        if record.project != current_project:
            current_project = record.project
            current_category = None
            lines.extend([f"## Project: {record.project}", ""])
        if record.category != current_category:
            current_category = record.category
            lines.extend([f"### Category: {record.category}", ""])
        lines.extend(
            [
                f"#### {record.title}",
                "",
                f"- Source: `{record.relative_path}`",
                f"- Updated: `{record.updated_at}`",
            ]
        )
        if record.keywords:
            lines.append(f"- Keywords: `{', '.join(record.keywords)}`")
        if record.usage_scenario:
            lines.append(f"- Usage scenario: {record.usage_scenario}")
        lines.extend(["", record.body, ""])
    return "\n".join(lines)


def render_manifest(records: list[MemoryRecord], options: ExportOptions, home: Path) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "qoder_home": str(home),
        "options": {
            "project": options.project,
            "category": options.category,
            "redact": options.redact,
            "limit": options.limit,
        },
        "memory_count": len(records),
        "project_count": len({record.project for record in records}),
        "category_count": len({record.category for record in records}),
        "memories": [
            {
                "account_id": record.account_id,
                "scope": record.scope,
                "project": record.project,
                "category": record.category,
                "title": record.title,
                "keywords": record.keywords,
                "usage_scenario": record.usage_scenario,
                "source_path": record.source_path,
                "relative_path": record.relative_path,
                "updated_at": record.updated_at,
                "size_bytes": record.size_bytes,
                "markdown": f"memories/{record.markdown_filename}",
            }
            for record in records
        ],
    }


def count_transcripts(home: Path) -> int:
    roots = [home / "projects", home / "cache" / "projects"]
    count = 0
    for root in roots:
        if root.exists():
            count += sum(1 for _ in root.rglob("*.jsonl"))
    return count


def redact_text(text: str) -> str:
    result = text
    for pattern, replacement in SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def humanize_stem(stem: str) -> str:
    return stem.replace("_", " ").replace("-", " ").strip().title()


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-._")
    return slug or "untitled"


def memory_filename(record: MemoryRecord) -> str:
    project = safe_slug(record.project)
    category = safe_slug(record.category)
    title = safe_slug(Path(record.relative_path).stem)[:120]
    return f"{project}/{category}/{title}.md"


def unique_memory_filename(record: MemoryRecord, used: set[str]) -> str:
    candidate = memory_filename(record)
    if candidate not in used:
        used.add(candidate)
        return candidate
    path = Path(candidate)
    counter = 2
    while True:
        numbered = str(path.with_name(f"{path.stem}-{counter}{path.suffix}")).replace("\\", "/")
        if numbered not in used:
            used.add(numbered)
            return numbered
        counter += 1
