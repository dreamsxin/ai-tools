from __future__ import annotations

import argparse
from pathlib import Path

from .exporter import ExportOptions, export_qoder, inspect_qoder


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qoder-memory-exporter",
        description="Export local Qoder memories into portable Markdown bundles.",
    )
    parser.add_argument(
        "--qoder-home",
        type=Path,
        default=None,
        help="Qoder data directory. Defaults to QODER_HOME or ~/.qoder.",
    )

    subcommands = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subcommands.add_parser(
        "inspect",
        help="Show Qoder memory counts without exporting content.",
    )
    inspect_parser.add_argument("--project", default=None, help="Filter by Qoder project slug.")
    inspect_parser.add_argument("--category", default=None, help="Filter by memory category.")

    export_parser = subcommands.add_parser(
        "export",
        help="Export Qoder memories into Markdown and JSON manifest files.",
    )
    export_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output directory. Defaults to ./exports/qoder-memory-<timestamp>.",
    )
    export_parser.add_argument("--project", default=None, help="Filter by Qoder project slug.")
    export_parser.add_argument("--category", default=None, help="Filter by memory category.")
    export_parser.add_argument(
        "--no-redact",
        action="store_true",
        help="Disable default secret redaction.",
    )
    export_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Export at most N memories. Useful for testing.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inspect":
        report = inspect_qoder(
            qoder_home=args.qoder_home,
            project=args.project,
            category=args.category,
        )
        print(f"Qoder home: {report['qoder_home']}")
        print(f"Memory files: {report['memory_count']}")
        print(f"Projects: {report['project_count']}")
        print(f"Categories: {report['category_count']}")
        print(f"Transcript JSONL files: {report['transcript_count']}")
        return 0

    options = ExportOptions(
        qoder_home=args.qoder_home,
        output_dir=args.output,
        project=args.project,
        category=args.category,
        redact=not args.no_redact,
        limit=args.limit,
    )
    result = export_qoder(options)
    print(f"Exported {result['memory_count']} memories")
    print(f"Output: {result['output_dir']}")
    print(f"Bundle: {result['copy_paste_bundle']}")
    return 0
