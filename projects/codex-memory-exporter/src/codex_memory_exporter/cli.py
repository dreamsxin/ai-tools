from __future__ import annotations

import argparse
from pathlib import Path

from .exporter import ExportOptions, export_codex, inspect_codex


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex-memory-exporter",
        description="Export local Codex sessions into portable Markdown bundles.",
    )
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=None,
        help="Codex data directory. Defaults to CODEX_HOME or ~/.codex.",
    )

    subcommands = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subcommands.add_parser(
        "inspect",
        help="Show session counts and data sources without exporting content.",
    )
    inspect_parser.add_argument(
        "--scope",
        choices=["all", "active", "archived"],
        default="all",
        help="Which rollout directories to inspect.",
    )

    export_parser = subcommands.add_parser(
        "export",
        help="Export sessions into Markdown, JSON manifest, and optional raw files.",
    )
    export_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output directory. Defaults to ./exports/codex-memory-<timestamp>.",
    )
    export_parser.add_argument(
        "--scope",
        choices=["all", "active", "archived"],
        default="all",
        help="Which rollout directories to export.",
    )
    export_parser.add_argument(
        "--include-tools",
        action="store_true",
        help="Include function call and function output summaries.",
    )
    export_parser.add_argument(
        "--include-internals",
        action="store_true",
        help="Include non-user/assistant message roles such as developer.",
    )
    export_parser.add_argument(
        "--include-raw",
        action="store_true",
        help="Copy original JSONL files into raw/. They may contain sensitive data.",
    )
    export_parser.add_argument(
        "--no-redact",
        action="store_true",
        help="Disable default secret redaction.",
    )
    export_parser.add_argument(
        "--max-tool-chars",
        type=int,
        default=12000,
        help="Maximum characters kept per tool event when --include-tools is enabled.",
    )
    export_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Export at most N sessions. Useful for testing the pipeline.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inspect":
        report = inspect_codex(codex_home=args.codex_home, scope=args.scope)
        print(f"Codex home: {report['codex_home']}")
        print(f"Scope: {report['scope']}")
        print(f"Sessions: {report['session_count']}")
        print(f"Active JSONL files: {report['active_count']}")
        print(f"Archived JSONL files: {report['archived_count']}")
        print(f"State DB threads: {report['state_thread_count']}")
        print(f"Memory rows: {report['memory_row_count']}")
        return 0

    options = ExportOptions(
        codex_home=args.codex_home,
        output_dir=args.output,
        scope=args.scope,
        include_tools=args.include_tools,
        include_internals=args.include_internals,
        include_raw=args.include_raw,
        redact=not args.no_redact,
        max_tool_chars=args.max_tool_chars,
        limit=args.limit,
    )
    result = export_codex(options)
    print(f"Exported {result['session_count']} sessions")
    print(f"Output: {result['output_dir']}")
    print(f"Bundle: {result['copy_paste_bundle']}")
    return 0

