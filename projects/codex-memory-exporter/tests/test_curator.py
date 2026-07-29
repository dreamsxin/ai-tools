from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from codex_memory_exporter.curator import (
    CuratorCatalog,
    Turn,
    clean_context_envelopes,
    compact_turn,
    export_curated_bundle,
    group_messages_into_turns,
    is_context_only_turn,
)
from codex_memory_exporter.curator_server import create_curator_server
from codex_memory_exporter.exporter import Message, SessionRecord


def sample_catalog(root: Path) -> CuratorCatalog:
    messages = [
        Message("user", "first request", id="message-10"),
        Message("assistant", "progress update", id="message-11"),
        Message("assistant", "final answer", id="message-12"),
        Message("user", "second request", id="message-20"),
        Message("assistant", "second answer", id="message-21"),
    ]
    record = SessionRecord(
        id="session/with space",
        title="Selector test",
        source_path=str(root / "rollout.jsonl"),
        source_kind="active",
        updated_at="2026-07-29T08:00:00+00:00",
        cwd="D:/work/example",
        message_count=len(messages),
        messages=messages,
    )
    turns = group_messages_into_turns(messages)
    return CuratorCatalog(root, [record], {record.id: turns})


class CuratorTests(unittest.TestCase):
    def test_group_messages_uses_user_boundaries_and_stable_ids(self) -> None:
        messages = [
            Message("user", "one", id="message-7"),
            Message("assistant", "reply", id="message-8"),
            Message("user", "two", id="message-14"),
        ]
        turns = group_messages_into_turns(messages)
        self.assertEqual([turn.id for turn in turns], ["turn-7", "turn-14"])
        self.assertEqual([len(turn.messages) for turn in turns], [2, 1])

    def test_compact_turn_removes_context_and_keeps_final_assistant_message(self) -> None:
        turn = Turn(
            "turn-1",
            [
                Message("user", "keep\n<environment_context>remove me</environment_context>\nthis", id="message-1"),
                Message("assistant", "intermediate", id="message-2"),
                Message("assistant", "abcdefghij", id="message-3"),
            ],
        )
        messages = compact_turn(turn, max_assistant_chars=6)
        self.assertEqual([message.role for message in messages], ["user", "assistant"])
        self.assertEqual(messages[0].text, "keep\n\nthis")
        self.assertNotIn("intermediate", messages[1].text)
        self.assertIn("abcdef", messages[1].text)
        self.assertIn("omitted 4 characters", messages[1].text)
        self.assertEqual(clean_context_envelopes("a\n\n\n\nb"), "a\n\nb")
        ambient = (
            '<in-app-browser-context source="ambient-ui-state">hidden</in-app-browser-context>\n\n'
            "## My request for Codex:\nkeep this"
        )
        self.assertEqual(clean_context_envelopes(ambient), "keep this")
        self.assertTrue(
            is_context_only_turn(
                Turn("turn-context", [Message("user", "<environment_context>hidden</environment_context>")])
            )
        )

    def test_export_writes_only_selected_turns_and_auditable_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = sample_catalog(root)
            result = export_curated_bundle(
                catalog,
                {
                    "mode": "compact",
                    "max_assistant_chars": 8000,
                    "sessions": [{"id": "session/with space", "turn_ids": ["turn-10"]}],
                },
                root / "exports",
            )
            output = Path(result["output_dir"])
            self.assertTrue((output / "curated_bundle.md").is_file())
            self.assertTrue((output / "selection.json").is_file())
            self.assertTrue((output / "manifest.json").is_file())

            bundle = (output / "curated_bundle.md").read_text(encoding="utf-8")
            self.assertIn("first request", bundle)
            self.assertIn("final answer", bundle)
            self.assertNotIn("progress update", bundle)
            self.assertNotIn("second request", bundle)

            selection = json.loads((output / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(selection["schema_version"], 1)
            self.assertEqual(selection["sessions"][0]["turn_ids"], ["turn-10"])
            self.assertEqual(result["turn_count"], 1)

    def test_export_rejects_unknown_turn_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "unknown turn id"):
                export_curated_bundle(
                    sample_catalog(root),
                    {
                        "mode": "verbatim",
                        "sessions": [{"id": "session/with space", "turn_ids": ["turn-missing"]}],
                    },
                    root / "exports",
                )

    def test_http_api_serves_catalog_detail_static_assets_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server = create_curator_server(sample_catalog(root), root / "exports")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urlopen(f"{base}/api/sessions", timeout=5) as response:
                    payload = json.load(response)
                self.assertEqual(payload["sessions"][0]["turn_count"], 2)

                with urlopen(f"{base}/api/sessions/session%2Fwith%20space", timeout=5) as response:
                    detail = json.load(response)
                self.assertEqual(detail["turns"][0]["id"], "turn-10")

                with urlopen(f"{base}/", timeout=5) as response:
                    html = response.read().decode("utf-8")
                    csp = response.headers["Content-Security-Policy"]
                self.assertIn("Codex Session Curator", html)
                self.assertIn("default-src 'self'", csp)

                body = json.dumps(
                    {
                        "mode": "verbatim",
                        "sessions": [{"id": "session/with space", "turn_ids": ["turn-20"]}],
                    }
                ).encode("utf-8")
                request = Request(
                    f"{base}/api/export",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(request, timeout=5) as response:
                    exported = json.load(response)
                self.assertEqual(exported["turn_count"], 1)

                cross_origin = Request(
                    f"{base}/api/export",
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
