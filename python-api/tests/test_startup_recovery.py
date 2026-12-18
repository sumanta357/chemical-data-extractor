"""Searches left mid-run by a previous process must not stay "running".

The engine keeps a row per search in SQLite. A process that is killed — an OOM
on a small container, a redeploy, a free-tier recycle — leaves those rows at
`queued` or `running` with no worker behind them. Nothing used to change them,
so the History tab showed a search "Running" for good, and opening the page
tried to resume a job that no longer existed.
"""

import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as engine_app  # noqa: E402


class StartupReconciliation(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.db = Path(self.tmp.name) / "searches.db"
        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _insert(self, search_id: str, status: str):
        with engine_app.research.transaction(self.db) as conn:
            conn.execute(
                "INSERT INTO searches (search_id, query, status, created_at) "
                "VALUES (?, ?, ?, ?)",
                (search_id, "aspirin", status, "2026-01-01T00:00:00"),
            )

    def _row(self, search_id: str):
        with engine_app.research.transaction(self.db) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(
                "SELECT status, error, progress FROM searches WHERE search_id = ?",
                (search_id,),
            ).fetchone()

    def test_queued_and_running_rows_become_failed(self):
        self._insert("run1", "running")
        self._insert("queued1", "queued")

        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()

        for search_id in ("run1", "queued1"):
            row = self._row(search_id)
            self.assertEqual(row["status"], "failed",
                             f"{search_id} was left mid-run after a restart")
            self.assertIn("restarted", row["error"] or "")
            self.assertIn("Interrupted", row["progress"] or "")

    def test_finished_rows_are_untouched(self):
        self._insert("done1", "completed")
        self._insert("bad1", "failed")

        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()

        self.assertEqual(self._row("done1")["status"], "completed")
        self.assertEqual(self._row("bad1")["status"], "failed")
        self.assertIsNone(self._row("bad1")["error"])

    def test_a_second_boot_changes_nothing(self):
        self._insert("run1", "running")

        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()
            engine_app._init_db()

        self.assertEqual(self._row("run1")["status"], "failed")


class RestoreCompletedSearches(unittest.TestCase):
    """A restart must bring finished searches back into History."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.db = Path(self.tmp.name) / "searches.db"
        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()
        engine_app.searches.clear()

    def tearDown(self):
        engine_app.searches.clear()
        self.tmp.cleanup()

    def test_plain_text_truncated_log_does_not_hide_the_search(self):
        import json
        with engine_app.research.transaction(self.db) as conn:
            conn.execute(
                "INSERT INTO searches (search_id, query, status, log, export_files, "
                "export_dir, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "done1", "aspirin", "completed",
                    # What _truncate_completed_logs used to write: not JSON.
                    "[Log truncated for storage optimization]",
                    json.dumps([{"name": "nodes.csv", "size_bytes": 1, "size_display": "1 B", "url": "/x"}]),
                    "/tmp/does-not-matter", "2026-01-01T00:00:00",
                ),
            )
        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._restore_searches_from_db()
        self.assertIn("done1", engine_app.searches)
        self.assertEqual(engine_app.searches["done1"]["query"], "aspirin")
        self.assertEqual(len(engine_app.searches["done1"]["export_files"]), 1)
        self.assertEqual(
            engine_app.searches["done1"]["log"],
            ["[Log truncated for storage optimization]"],
        )


class MarkInterruptedInMemory(unittest.TestCase):
    """The shutdown path still has to fail the jobs it knows about."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.db = Path(self.tmp.name) / "searches.db"
        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._init_db()

    def tearDown(self):
        engine_app.searches.clear()
        self.tmp.cleanup()

    def test_running_state_is_failed_and_saved(self):
        engine_app.searches["live1"] = {
            "search_id": "live1", "query": "aspirin", "query_type": "auto",
            "hops": 1, "status": "running", "progress": "step 2",
            "log": [], "export_files": [], "export_dir": "",
            "created_at": "2026-01-01T00:00:00", "elapsed_seconds": None,
            "error": None,
        }
        with mock.patch.object(engine_app, "SEARCH_DB", self.db):
            engine_app._mark_interrupted("server is shutting down")

        self.assertEqual(engine_app.searches["live1"]["status"], "failed")
        with engine_app.research.transaction(self.db) as conn:
            status = conn.execute(
                "SELECT status FROM searches WHERE search_id = 'live1'"
            ).fetchone()
        self.assertEqual(status, ("failed",), "the failed state was not persisted")


if __name__ == "__main__":
    unittest.main()
