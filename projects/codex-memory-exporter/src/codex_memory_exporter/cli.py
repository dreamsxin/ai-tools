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

    curate_parser = subcommands.add_parser(
        "curate",
        help="Open a local workbench for selecting turns and exporting a compact context bundle.",
    )
    curate_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Parent directory for curated exports. Defaults to ./exports.",
    )
    curate_parser.add_argument(
        "--scope",
        choices=["all", "active", "archived"],
        default="all",
        help="Which rollout directories to show.",
    )
    curate_parser.add_argument(
        "--host",
        choices=["127.0.0.1", "localhost"],
        default="127.0.0.1",
        help="Loopback host for the local workbench.",
    )
    curate_parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local port. Zero selects an available port automatically.",
    )
    curate_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Print the workbench URL without opening a browser.",
    )
    curate_parser.add_argument(
        "--no-redact",
        action="store_true",
        help="Disable default secret redaction for the workbench and its exports.",
    )
    curate_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Load at most N most recently updated unique sessions.",
    )

    clean_parser = subcommands.add_parser(
        "clean",
        help="Open a local workbench for reviewing and deleting Codex sessions.",
    )
    clean_parser.add_argument(
        "--host",
        choices=["127.0.0.1", "localhost"],
        default="127.0.0.1",
        help="Loopback host for the local cleaner.",
    )
    clean_parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local port. Zero selects an available port automatically.",
    )
    clean_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Print the cleaner URL without opening a browser.",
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

    if args.command == "curate":
        from .curator import default_curator_output_root, load_curator_catalog
        from .curator_server import serve_curator

        print("Loading Codex sessions...", flush=True)
        catalog = load_curator_catalog(
            codex_home=args.codex_home,
            scope=args.scope,
            limit=args.limit,
            redact=not args.no_redact,
        )
        print(f"Loaded {len(catalog.records)} sessions", flush=True)
        serve_curator(
            catalog,
            output_root=args.output or default_curator_output_root(),
            host=args.host,
            port=args.port,
            open_browser=not args.no_open,
        )
        return 0

    if args.command == "clean":
        from .cleaner import load_cleaner_catalog
        from .cleaner_server import serve_cleaner

        print("Loading Codex sessions...", flush=True)
        catalog = load_cleaner_catalog(codex_home=args.codex_home)
        print(f"Loaded {len(catalog.sessions)} sessions", flush=True)
        print("Deleted sessions are moved to a recoverable backup under CODEX_HOME.", flush=True)
        serve_cleaner(
            catalog,
            host=args.host,
            port=args.port,
            open_browser=not args.no_open,
        )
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

