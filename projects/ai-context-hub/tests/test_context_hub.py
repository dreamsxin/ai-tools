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
from ai_context_hub.service import ContextHubService, build_response_history
from ai_context_hub.sources import collect_context_items
from ai_context_hub.store import ContextStore


def write_codex_fixture(
    home: Path,
    repo: Path,
    *,
    file_name: str = "rollout-demo.jsonl",
    session_id: str = "session-demo",
    user_text: str = "Implement the context search",
    assistant_text: str = "Added the FTS index and tests.",
) -> None:
    path = home / "sessions" / "2026" / "07" / "29" / file_name
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "timestamp": "2026-07-29T01:00:00Z",
            "type": "session_meta",
            "payload": {"id": session_id, "cwd": str(repo)},
        },
        {
            "timestamp": "2026-07-29T01:01:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": user_text}],
            },
        },
        {
            "timestamp": "2026-07-29T01:02:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": assistant_text}],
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


class FakeAppServerState:
    def __init__(self, fail_old_archive: bool = False) -> None:
        self.requests: list[tuple[str, dict]] = []
        self.fail_old_archive = fail_old_archive
        self.new_session_id = "session-clean"

    def factory(self, codex_home: Path):
        return FakeAppServerClient(self)


class FakeAppServerClient:
    def __init__(self, state: FakeAppServerState) -> None:
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        return None

    def request(self, method: str, params: dict) -> dict:
        self.state.requests.append((method, params))
        if method == "thread/read":
            return {
                "thread": {
                    "id": params["threadId"],
                    "path": f"rollout-{params['threadId']}.jsonl",
                    "status": {"type": "idle"},
                    "turns": [],
                }
            }
        if method == "thread/start":
            return {
                "thread": {
                    "id": self.state.new_session_id,
                    "path": f"rollout-{self.state.new_session_id}.jsonl",
                    "status": {"type": "idle"},
                }
            }
        if method == "thread/archive" and params["threadId"] == "session-demo" and self.state.fail_old_archive:
            raise RuntimeError("archive failed")
        return {}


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

    def test_lists_and_filters_codex_sessions(self) -> None:
        write_codex_fixture(
            self.codex_home,
            self.repo,
            file_name="rollout-other.jsonl",
            session_id="session-other",
            user_text="Review the release checklist",
            assistant_text="The checklist is ready.",
        )
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)

        sessions = store.sessions(project="sample-repo")
        self.assertEqual({session["id"] for session in sessions}, {"session-demo", "session-other"})
        self.assertTrue(all(session["turn_count"] == 1 for session in sessions))
        results = store.search(project="sample-repo", session_id="session-other")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["metadata"]["session_id"], "session-other")
        self.assertIn("release checklist", results[0]["title"])
        self.assertEqual(store.status()["session_count"], 2)

    def test_rebuilds_codex_session_then_archives_original(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)
        codex_item = store.session_items("session-demo")[0]
        fake = FakeAppServerState()
        service = ContextHubService(
            store,
            codex_home=self.codex_home,
            qoder_home=self.qoder_home,
            repo_roots=[self.repo],
            app_server_factory=fake.factory,
        )

        result = service.rebuild_codex_session(
            {
                "session_id": "session-demo",
                "project": "sample-repo",
                "ids": [codex_item["id"]],
                "title": "Clean session",
            }
        )

        self.assertEqual(result["new_session_id"], "session-clean")
        self.assertTrue(result["archived_original"])
        self.assertEqual(result["kept_turn_count"], 1)
        methods = [method for method, _ in fake.requests]
        self.assertEqual(
            methods[:6],
            ["thread/read", "thread/start", "thread/inject_items", "thread/name/set", "thread/read", "thread/archive"],
        )
        injected = next(params for method, params in fake.requests if method == "thread/inject_items")
        self.assertEqual([item["role"] for item in injected["items"]], ["user", "assistant"])
        self.assertEqual(injected["items"][0]["content"][0]["type"], "input_text")
        self.assertEqual(injected["items"][1]["content"][0]["type"], "output_text")

    def test_rebuild_rolls_back_when_original_archive_fails(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)
        codex_item = store.session_items("session-demo")[0]
        fake = FakeAppServerState(fail_old_archive=True)
        service = ContextHubService(store, codex_home=self.codex_home, app_server_factory=fake.factory)

        with self.assertRaisesRegex(RuntimeError, "任务修复失败"):
            service.rebuild_codex_session(
                {
                    "session_id": "session-demo",
                    "project": "sample-repo",
                    "ids": [codex_item["id"]],
                    "title": "Clean session",
                }
            )

        self.assertIn(("thread/unarchive", {"threadId": "session-demo"}), fake.requests)
        self.assertIn(("thread/archive", {"threadId": "session-clean"}), fake.requests)

    def test_build_response_history_rejects_unparseable_turn(self) -> None:
        with self.assertRaisesRegex(ValueError, "无法解析"):
            build_response_history([{"id": "broken", "title": "Broken", "body": "plain text"}])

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

    def test_hidden_items_are_excluded_and_restorable(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)
        item_id = store.search("remembered-command", project="sample-repo")[0]["id"]

        hidden = store.hide_items([item_id], "not useful for this handoff")
        self.assertEqual(hidden["hidden_count"], 1)
        self.assertEqual(store.search("remembered-command", project="sample-repo"), [])
        hidden_results = store.search("remembered-command", project="sample-repo", include_hidden=True)
        self.assertEqual(len(hidden_results), 1)
        self.assertTrue(hidden_results[0]["hidden"])
        self.assertEqual(store.status()["hidden_count"], 1)

        service = ContextHubService(store, output_root=self.root / "exports")
        with self.assertRaises(ValueError):
            service.create_bundle({"ids": [item_id], "token_budget": 20000})

        restored = store.restore_items([item_id])
        self.assertEqual(restored["restored_count"], 1)
        self.assertEqual(len(store.search("remembered-command", project="sample-repo")), 1)

    def test_compact_bundle_trims_long_codex_turns(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        store.sync(self.collect().items)
        codex_item = next(item for item in store.get_items([item["id"] for item in store.search(limit=10)]) if item["source_type"] == "codex")
        codex_item["body"] = "**User**\n\nKeep the release command.\n\n**Assistant**\n\n" + ("Detailed implementation note. " * 400)

        result = export_bundle(
            [codex_item],
            self.root / "exports",
            token_budget=5000,
            project_name="Sample Repository",
            mode="compact",
            max_item_tokens=300,
        )
        output = Path(result["output_dir"])
        bundle = (output / "context_bundle.md").read_text(encoding="utf-8")
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("Keep the release command.", bundle)
        self.assertIn("Compacted by AI Context Hub", bundle)
        self.assertEqual(manifest["mode"], "compact")
        self.assertTrue(manifest["items"][0]["compacted"])

    def test_http_api_search_detail_and_bundle(self) -> None:
        store = ContextStore(self.root / "index.sqlite3")
        fake = FakeAppServerState()
        service = ContextHubService(
            store,
            codex_home=self.codex_home,
            qoder_home=self.qoder_home,
            repo_roots=[self.repo],
            output_root=self.root / "exports",
            app_server_factory=fake.factory,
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

            with urlopen(f"{base}/api/sessions?project=sample-repo", timeout=5) as response:
                sessions = json.load(response)
            self.assertEqual(sessions["count"], 1)
            self.assertEqual(sessions["sessions"][0]["id"], "session-demo")

            with urlopen(f"{base}/api/repair/status", timeout=5) as response:
                repair_status = json.load(response)
            self.assertTrue(repair_status["available"])

            with urlopen(f"{base}/api/sessions/session-demo/items?project=sample-repo", timeout=5) as response:
                session_items = json.load(response)
            self.assertEqual(session_items["count"], 1)
            session_item_id = session_items["items"][0]["id"]

            with urlopen(f"{base}/api/search?project=sample-repo&session=session-demo", timeout=5) as response:
                session_results = json.load(response)
            self.assertEqual(session_results["count"], 1)
            self.assertEqual(session_results["results"][0]["metadata"]["session_id"], "session-demo")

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

            hide_request = Request(
                f"{base}/api/items/hide",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(hide_request, timeout=5) as response:
                hidden = json.load(response)
            self.assertEqual(hidden["hidden_count"], 1)

            with urlopen(f"{base}/api/search?q=remembered-command", timeout=5) as response:
                payload = json.load(response)
            self.assertEqual(payload["count"], 0)

            with urlopen(f"{base}/api/search?q=remembered-command&include_hidden=1", timeout=5) as response:
                payload = json.load(response)
            self.assertEqual(payload["count"], 1)
            self.assertTrue(payload["results"][0]["hidden"])

            restore_request = Request(
                f"{base}/api/items/restore",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(restore_request, timeout=5) as response:
                restored = json.load(response)
            self.assertEqual(restored["restored_count"], 1)

            repair_body = json.dumps(
                {
                    "session_id": "session-demo",
                    "project": "sample-repo",
                    "ids": [session_item_id],
                    "title": "Clean session",
                }
            ).encode("utf-8")
            repair_request = Request(
                f"{base}/api/sessions/rebuild",
                data=repair_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(repair_request, timeout=5) as response:
                repaired = json.load(response)
            self.assertEqual(repaired["new_session_id"], "session-clean")
            self.assertTrue(repaired["archived_original"])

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
