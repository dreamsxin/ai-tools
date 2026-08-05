from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from codex_memory_exporter.cleaner import CleanupError, delete_sessions, load_cleaner_catalog
from codex_memory_exporter.cleaner_server import create_cleaner_server


SESSION_ID = "019fab91-7726-7580-90f1-29e2f0af49f8"
OTHER_ID = "019fab91-7726-7580-90f1-29e2f0af49f9"


def make_home(root: Path) -> Path:
    home = root / "codex"
    rollout_dir = home / "sessions" / "2026" / "07" / "29"
    rollout_dir.mkdir(parents=True)
    (home / "archived_sessions").mkdir()
    first = rollout_dir / f"rollout-2026-07-29T01-02-03-{SESSION_ID}.jsonl"
    second = rollout_dir / f"rollout-2026-07-29T02-02-03-{OTHER_ID}.jsonl"
    for path, session_id, title, cwd in (
        (first, SESSION_ID, "Keep this", "D:/work/alpha"),
        (second, OTHER_ID, "Remove this", "D:/work/beta"),
    ):
        path.write_text(
            json.dumps(
                {
                    "type": "session_meta",
                    "payload": {"id": session_id, "timestamp": "2026-07-29T01:02:03Z", "cwd": cwd},
                }
            )
            + "\n",
            encoding="utf-8",
        )
    db = home / "state_5.sqlite"
    con = sqlite3.connect(db)
    con.executescript(
        """
        create table threads (
          id text primary key, rollout_path text not null, created_at integer not null,
          updated_at integer not null, source text not null, model_provider text not null,
          cwd text not null, title text not null, sandbox_policy text not null,
          approval_mode text not null, tokens_used integer not null default 0,
          has_user_event integer not null default 0, archived integer not null default 0,
          archived_at integer, git_sha text, git_branch text, git_origin_url text,
          cli_version text not null default '', first_user_message text not null default '',
          model text, created_at_ms integer, updated_at_ms integer, is_pinned integer not null default 0
        );
        create table thread_spawn_edges (
          parent_thread_id text not null, child_thread_id text not null primary key, status text not null
        );
        create table thread_dynamic_tools (
          thread_id text not null, position integer not null, name text not null,
          description text not null, input_schema text not null, primary key(thread_id, position)
        );
        """
    )
    con.executemany(
        "insert into threads (id, rollout_path, created_at, updated_at, source, model_provider, cwd, title, sandbox_policy, approval_mode, is_pinned) values (?, ?, ?, ?, 'cli', 'OpenAI', ?, ?, '{}', 'on-request', 0)",
        [
            (SESSION_ID, f"\\\\?\\{first}" if os.name == "nt" else str(first), 1, 2, "D:/work/alpha", "Keep this"),
            (OTHER_ID, f"\\\\?\\{second}" if os.name == "nt" else str(second), 1, 3, "D:/work/beta", "Remove this"),
        ],
    )
    con.execute("insert into thread_spawn_edges values (?, ?, 'completed')", (SESSION_ID, OTHER_ID))
    con.execute("insert into thread_dynamic_tools values (?, 0, 'sample', 'sample tool', '{}')", (OTHER_ID,))
    con.commit()
    con.close()
    (home / "session_index.jsonl").write_text(
        "\n".join(
            json.dumps({"id": session_id, "thread_name": title, "updated_at": "2026-07-29T01:02:03Z"})
            for session_id, title in ((SESSION_ID, "Keep this"), (OTHER_ID, "Remove this"))
        )
        + "\n",
        encoding="utf-8",
    )
    return home


class CleanerTests(unittest.TestCase):
    def test_catalog_groups_sessions_by_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = make_home(Path(tmp))
            catalog = load_cleaner_catalog(home)
            self.assertEqual({session.id for session in catalog.sessions}, {SESSION_ID, OTHER_ID})
            self.assertEqual({project["name"] for project in catalog.projects()}, {"alpha", "beta"})
            self.assertEqual(catalog.sessions_by_id[SESSION_ID].size_bytes > 0, True)
            self.assertEqual([len(session.rollout_paths) for session in catalog.sessions], [1, 1])

    def test_delete_moves_rollout_and_cleans_db_edges_and_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = make_home(root)
            result = delete_sessions(home, [OTHER_ID], backup_root=root / "trash")
            self.assertEqual(result["deleted_session_count"], 1)
            self.assertEqual(result["deleted_file_count"], 1)
            self.assertEqual(result["deleted_db_thread_count"], 1)
            self.assertFalse(any(home.glob(f"sessions/**/*{OTHER_ID}.jsonl")))
            self.assertTrue((Path(result["backup_dir"]) / "manifest.json").is_file())

            con = sqlite3.connect(home / "state_5.sqlite")
            self.assertEqual(con.execute("select count(*) from threads where id = ?", (OTHER_ID,)).fetchone()[0], 0)
            self.assertEqual(con.execute("select count(*) from thread_spawn_edges").fetchone()[0], 0)
            self.assertEqual(con.execute("select count(*) from thread_dynamic_tools").fetchone()[0], 0)
            con.close()
            index = (home / "session_index.jsonl").read_text(encoding="utf-8")
            self.assertIn(SESSION_ID, index)
            self.assertNotIn(OTHER_ID, index)

    def test_current_session_cannot_be_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = make_home(Path(tmp))
            with self.assertRaisesRegex(CleanupError, "当前正在运行"):
                delete_sessions(home, [SESSION_ID], current_thread_id=SESSION_ID)

    def test_http_catalog_and_origin_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = make_home(Path(tmp))
            server = create_cleaner_server(load_cleaner_catalog(home), host="127.0.0.1")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urlopen(f"{base}/api/catalog", timeout=5) as response:
                    catalog = json.load(response)
                self.assertEqual(len(catalog["sessions"]), 2)
                missing_confirmation = Request(
                    f"{base}/api/delete",
                    data=json.dumps({"session_ids": [OTHER_ID]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as raised:
                    urlopen(missing_confirmation, timeout=5)
                self.assertEqual(raised.exception.code, 400)
                raised.exception.close()
                body = json.dumps({"session_ids": [OTHER_ID], "confirmation": "DELETE"}).encode("utf-8")
                request = Request(f"{base}/api/delete", data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urlopen(request, timeout=5) as response:
                    self.assertEqual(json.load(response)["deleted_session_count"], 1)
                cross_origin = Request(
                    f"{base}/api/delete",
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
