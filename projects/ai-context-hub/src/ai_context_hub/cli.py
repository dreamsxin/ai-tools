from __future__ import annotations

import argparse
import json
from pathlib import Path

from .service import ContextHubService
from .store import ContextStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-context-hub",
        description="Search and curate project context across Codex, Qoder, and repository docs.",
    )
    parser.add_argument("--db", type=Path, default=None, help="SQLite index path.")
    parser.add_argument("--codex-home", type=Path, default=None, help="Codex data directory.")
    parser.add_argument("--qoder-home", type=Path, default=None, help="Qoder data directory.")
    parser.add_argument(
        "--repo",
        type=Path,
        action="append",
        default=[],
        help="Repository root whose README/AGENTS/docs should be indexed. Repeatable.",
    )
    parser.add_argument("--no-redact", action="store_true", help="Disable default secret redaction.")
    subcommands = parser.add_subparsers(dest="command", required=True)

    subcommands.add_parser("index", help="Refresh the local context index.")
    subcommands.add_parser("status", help="Show index counts without reading item bodies.")
    subcommands.add_parser("projects", help="List associated projects and source counts.")

    search_parser = subcommands.add_parser("search", help="Search indexed context.")
    search_parser.add_argument("query", nargs="?", default="")
    search_parser.add_argument("--project", default="", help="Filter by project key.")
    search_parser.add_argument("--session", default="", help="Filter Codex turns by session ID.")
    search_parser.add_argument(
        "--source",
        action="append",
        choices=["codex", "qoder", "document"],
        default=[],
    )
    search_parser.add_argument("--limit", type=int, default=30)
    search_parser.add_argument("--include-hidden", action="store_true", help="Include locally hidden context items.")
    search_parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")

    hide_parser = subcommands.add_parser("hide", help="Hide context item IDs from search and bundles.")
    hide_parser.add_argument("--id", action="append", required=True, help="Context item ID. Repeatable.")
    hide_parser.add_argument("--reason", default="manual prune")

    restore_parser = subcommands.add_parser("restore", help="Restore previously hidden context item IDs.")
    restore_parser.add_argument("--id", action="append", required=True, help="Context item ID. Repeatable.")

    bundle_parser = subcommands.add_parser("bundle", help="Build a bundle from item IDs or a search.")
    bundle_parser.add_argument("--id", action="append", default=[], help="Context item ID. Repeatable.")
    bundle_parser.add_argument("--query", default="", help="Search query used when --id is omitted.")
    bundle_parser.add_argument("--project", default="", help="Project key filter.")
    bundle_parser.add_argument(
        "--source",
        action="append",
        choices=["codex", "qoder", "document"],
        default=[],
    )
    bundle_parser.add_argument("--limit", type=int, default=100)
    bundle_parser.add_argument("--token-budget", type=int, default=20000)
    bundle_parser.add_argument("--name", default="", help="Bundle project name.")
    bundle_parser.add_argument("--output", type=Path, default=None, help="Parent export directory.")
    bundle_parser.add_argument("--mode", choices=["verbatim", "compact"], default="verbatim")
    bundle_parser.add_argument("--max-item-tokens", type=int, default=3000)

    serve_parser = subcommands.add_parser("serve", help="Start the local Context Hub workbench.")
    serve_parser.add_argument("--host", choices=["127.0.0.1", "localhost"], default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=0)
    serve_parser.add_argument("--output", type=Path, default=None, help="Parent export directory.")
    serve_parser.add_argument("--no-open", action="store_true")
    serve_parser.add_argument("--no-index", action="store_true", help="Use the current index without refreshing.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = ContextStore(args.db)
    service = ContextHubService(
        store,
        codex_home=args.codex_home,
        qoder_home=args.qoder_home,
        repo_roots=args.repo,
        output_root=getattr(args, "output", None),
        redact=not args.no_redact,
    )

    if args.command == "index":
        print_index_report(service.refresh())
        return 0
    if args.command == "status":
        print(json.dumps(store.status(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "projects":
        for project in store.projects():
            sources = ", ".join(f"{key}={value}" for key, value in project["sources"].items() if value)
            print(f"{project['key']}\t{project['item_count']} items\t{sources}")
        return 0
    if args.command == "search":
        results = store.search(
            args.query,
            args.project,
            args.source,
            args.limit,
            include_hidden=args.include_hidden,
            session_id=args.session,
        )
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            for item in results:
                hidden = "\thidden" if item.get("hidden") else ""
                print(
                    f"{item['id']}\t{item['source_type']}\t{item['project_key']}\t"
                    f"{item['token_estimate']} tokens{hidden}\t{item['title']}"
                )
        return 0
    if args.command == "hide":
        result = service.hide_items({"ids": args.id, "reason": args.reason})
        print(f"Hidden: {result['hidden_count']}")
        return 0
    if args.command == "restore":
        result = service.restore_items({"ids": args.id})
        print(f"Restored: {result['restored_count']}")
        return 0
    if args.command == "bundle":
        ids = args.id
        if not ids:
            ids = [
                item["id"]
                for item in store.search(args.query, args.project, args.source, args.limit)
            ]
        result = service.create_bundle(
            {
                "ids": ids,
                "token_budget": args.token_budget,
                "project_name": args.name or None,
                "mode": args.mode,
                "max_item_tokens": args.max_item_tokens,
            }
        )
        print(f"Included: {result['included_count']} / {result['selected_count']}")
        print(f"Estimated tokens: {result['token_estimate']} / {result['token_budget']}")
        print(f"Bundle: {result['bundle']}")
        return 0
    if args.command == "serve":
        from .server import serve

        if not args.no_index:
            print("Refreshing local context index...", flush=True)
            print_index_report(service.refresh())
        serve(service, args.host, args.port, not args.no_open)
        return 0
    parser.error("unknown command")
    return 2


def print_index_report(report: dict[str, object]) -> None:
    print(
        f"Indexed {report['item_count']} items "
        f"(added {report['added']}, updated {report['updated']}, removed {report['removed']})"
    )
    print(f"Projects: {report.get('project_count', 0)}")
    print(f"Database: {report['database']}")
    errors = report.get("errors") or []
    if errors:
        print(f"Skipped sources: {len(errors)}")
