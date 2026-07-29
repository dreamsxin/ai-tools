from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def find_repo_root() -> Path:
    candidates: list[Path] = []
    configured = os.environ.get("AI_TOOLS_HOME")
    if configured:
        candidates.append(Path(configured))
    candidates.extend([Path.cwd(), *Path.cwd().parents])
    plugin_source = Path(__file__).resolve()
    candidates.extend(plugin_source.parents)

    for candidate in candidates:
        exporter = candidate / "projects" / "codex-memory-exporter" / "src" / "codex_memory_exporter"
        if exporter.is_dir():
            return candidate.resolve()
    raise SystemExit(
        "Unable to locate ai-tools. Set AI_TOOLS_HOME to the repository root "
        "that contains projects/codex-memory-exporter."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Launch the local Codex Session Curator.")
    parser.add_argument("--codex-home", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--scope", choices=["all", "active", "archived"], default="all")
    parser.add_argument("--host", choices=["127.0.0.1", "localhost"], default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--no-redact", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = find_repo_root()
    source_root = repo_root / "projects" / "codex-memory-exporter" / "src"
    sys.path.insert(0, str(source_root))

    from codex_memory_exporter.cli import main as exporter_main

    cli_args: list[str] = []
    if args.codex_home:
        cli_args.extend(["--codex-home", str(args.codex_home)])
    cli_args.extend(["curate", "--scope", args.scope, "--host", args.host, "--port", str(args.port)])
    cli_args.extend(["--output", str(args.output or repo_root / "exports")])
    if args.limit is not None:
        cli_args.extend(["--limit", str(args.limit)])
    if args.no_open:
        cli_args.append("--no-open")
    if args.no_redact:
        cli_args.append("--no-redact")
    return exporter_main(cli_args)


if __name__ == "__main__":
    raise SystemExit(main())
