from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from qoder_memory_exporter.exporter import (
    ExportOptions,
    export_qoder,
    inspect_qoder,
    parse_keywords,
    parse_memory_file,
    split_frontmatter,
)


class QoderExporterTests(unittest.TestCase):
    def test_split_frontmatter_extracts_simple_fields(self) -> None:
        data, body = split_frontmatter("---\ntitle: Demo\nkeywords: [a, b]\n---\nBody")
        self.assertEqual(data["title"], "Demo")
        self.assertEqual(data["keywords"], "[a, b]")
        self.assertEqual(body, "Body")

    def test_parse_keywords_supports_inline_lists(self) -> None:
        self.assertEqual(parse_keywords("[alpha, beta]"), ["alpha", "beta"])

    def test_parse_memory_path_derives_project_and_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "memories"
            path = root / "acct" / "projects" / "proj-a" / "task_summary_experience" / "Demo.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\ntitle: Demo Memory\nkeywords: [x]\n---\nSecret sk-123456789012345678901234567890", encoding="utf-8")
            record = parse_memory_file(root, path, redact=True)
            self.assertEqual(record.project, "proj-a")
            self.assertEqual(record.category, "task_summary_experience")
            self.assertEqual(record.title, "Demo Memory")
            self.assertIn("sk-<REDACTED>", record.body)

    def test_export_writes_manifest_and_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / ".qoder"
            path = home / "memories" / "acct" / "projects" / "proj-a" / "project_introduction" / "Intro.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\ntitle: Intro\nkeywords: [project]\n---\nProject body", encoding="utf-8")
            out = Path(tmp) / "out"
            report = inspect_qoder(home)
            self.assertEqual(report["memory_count"], 1)
            result = export_qoder(ExportOptions(qoder_home=home, output_dir=out))
            self.assertEqual(result["memory_count"], 1)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["memory_count"], 1)
            self.assertTrue((out / "copy_paste_bundle.md").exists())


if __name__ == "__main__":
    unittest.main()
