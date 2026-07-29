from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ai_context_hub.bundle import export_bundle
from ai_context_hub.projects import normalize_alias
from ai_context_hub.server import create_server
from ai_context_hub.service import ContextHubService
from ai_context_hub.sources import collect_context_items
from ai_context_hub.store import ContextStore


def write_codex_fixture(home: Path, repo: Path) -> None:
    path = home / "sessions" / "2026" / "07" / "29" / "rollout-demo.jsonl"
    path.parent.mkdir(parents=True)
    events = [
        {
            "timestamp": "2026-07-29T01:00:00Z",
            "type": "session_meta",
            "payload": {"id": "session-demo", "cwd": str(repo)},
        },
        {
            "timestamp": "2026-07-29T01:01:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "Implement the context search"}],
            },
        },
        {
            "timestamp": "2026-07-29T01:02:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Added the FTS index and tests."}],
            },
        },
    ]
    path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")


def write_qoder_fixture(home: Path, repo: Path) -> None:
    slug = normalize_alias(str(repo))
    path = home / "memories" / "account" / "projects" / slug / "project_build_configuration" / "Build.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\ntitle: Build commands\nkeywords: [build, test]\n---\nRun remembered-command before release.",
        encoding="utf-8",
    )


class ContextHubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = self.root / "sample-repo"
        self.repo.mkdir()
        (self.repo / "README.md").write_text("# Sample Repository\n\nRepository context document.", encoding="utf-8")
        self.codex_home = self.root / ".codex"
        self.qoder_home = self.root / ".qoder"
        write_codex_fixture(self.codex_home, self.repo)
        write_qoder_fixture(self.qoder_home, self.repo)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def collect(self):
        return collect_context_items(
            codex_home=self.codex_home,
            qoder_home=self.qoder_home,
            repo_roots=[self.repo],
        )

    def test_collects_three_sources_into_one_project(self) -> None:
        result = self.collect()
        self.assertEqual(len(result.items), 3)
        self.assertEqual({item.source_type for item in result.items}, {"codex", "qoder", "document"})
        self.assertEqual({item.project_key for item in result.items}, {"sample-repo"})
        self.assertFalse(result.errors)
        codex_item = next(item for item in result.items if item.source_type == "codex")
        self.assertIn("Added the FTS index", codex_item.body)
        self.assertEqual(codex_item.metadata["session_id"], "session-demo")

    def test_fts_index_search_and_incremental_sync(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        collected = self.collect()
        first = store.sync(collected.items)
        second = store.sync(collected.items)
        self.assertEqual(first["added"], 3)
        self.assertEqual(second["unchanged"], 3)

        results = store.search("remembered-command", project="sample-repo")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source_type"], "qoder")
        self.assertIn("Build commands", results[0]["title"])
        self.assertEqual(store.status()["project_count"], 1)

    def test_bundle_is_budgeted_and_preserves_provenance(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)
        items = store.get_items([item["id"] for item in store.search(limit=10)])
        result = export_bundle(items, self.root / "exports", 20000, "Sample Repository")
        output = Path(result["output_dir"])
        bundle = (output / "context_bundle.md").read_text(encoding="utf-8")
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("Context ID", bundle)
        self.assertLess(bundle.index("Build commands"), bundle.index("Implement the context search"))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["included_count"], 3)
        self.assertLessEqual(manifest["token_estimate"], manifest["token_budget"])
        self.assertTrue((output / "PROJECT_CONTEXT.md").is_file())

    def test_http_api_search_detail_and_bundle(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        service = ContextHubService(
            store,
            codex_home=self.codex_home,
            qoder_home=self.qoder_home,
            repo_roots=[self.repo],
            output_root=self.root / "exports",
        )
        service.refresh()
        server = create_server(service)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(f"{base}/api/search?q=remembered-command", timeout=5) as response:
                payload = json.load(response)
            self.assertEqual(payload["count"], 1)
            item_id = payload["results"][0]["id"]

            with urlopen(f"{base}/api/items/{item_id}", timeout=5) as response:
                detail = json.load(response)
            self.assertIn("remembered-command", detail["body"])

            body = json.dumps({"ids": [item_id], "token_budget": 20000}).encode("utf-8")
            request = Request(
                f"{base}/api/bundles",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                exported = json.load(response)
            self.assertEqual(exported["included_count"], 1)

            cross_origin = Request(
                f"{base}/api/bundles",
                data=body,
                headers={"Content-Type": "application/json", "Origin": "https://example.invalid"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as raised:
                urlopen(cross_origin, timeout=5)
            self.assertEqual(raised.exception.code, 403)
            raised.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
