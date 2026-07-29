from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from codex_memory_exporter.exporter import (
    ExportOptions,
    extract_text,
    fenced,
    parse_rollout,
    redact_text,
)


class ExporterTests(unittest.TestCase):
    def test_extract_text_from_codex_content_parts(self) -> None:
        content = [
            {"type": "input_text", "text": "hello"},
            {"type": "output_text", "text": "world"},
        ]
        self.assertEqual(extract_text(content), "hello\n\nworld")

    def test_redact_common_secret_shapes(self) -> None:
        text = "api_key=sk-abc123456789012345678901234567890 and token: ghp_abcdefghijklmnopqrstuvwxyz123456"
        redacted = redact_text(text)
        self.assertIn("api_key=<REDACTED>", redacted)
        self.assertIn("gh<REDACTED>", redacted)

    def test_fence_grows_past_inner_backticks(self) -> None:
        text = "```python\nprint('x')\n```"
        rendered = fenced(text)
        self.assertTrue(rendered.startswith("````text"))

    def test_parse_rollout_keeps_visible_messages_only_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout-2026-07-29T01-02-03-019fab91-7726-7580-90f1-29e2f0af49f8.jsonl"
            rows = [
                {"type": "session_meta", "payload": {"id": "019fab91-7726-7580-90f1-29e2f0af49f8", "timestamp": "2026-07-29T01:02:03Z", "cwd": "D:/work"}},
                {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "hidden"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "build it"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": "{}"}},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            record = parse_rollout(
                path,
                "active",
                {"title": "Secret sk-abc123456789012345678901234567890"},
                {},
                ExportOptions(),
            )
            self.assertEqual(record.id, "019fab91-7726-7580-90f1-29e2f0af49f8")
            self.assertEqual(record.title, "Secret sk-<REDACTED>")
            self.assertEqual([msg.role for msg in record.messages], ["user", "assistant"])
            self.assertEqual([msg.id for msg in record.messages], ["message-3", "message-4"])
            self.assertEqual(record.message_count, 2)


if __name__ == "__main__":
    unittest.main()

