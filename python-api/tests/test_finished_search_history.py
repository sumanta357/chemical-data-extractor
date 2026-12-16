"""A finished search must stay in History and stay openable.

A completed or failed search that produced no export files was popped from the
in-memory `searches` map the first time its status was polled. The poll that
removed it still answered 200, so the page looked fine — but the History list
(which reads `searches`) lost the row, and opening that row from History got a
404 and showed "Search unavailable".

These tests pin that a finished search with no export files survives repeated
polls, stays in memory, and is listed for its owner.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_TEST_DIR = tempfile.mkdtemp(prefix="scigraph_history_test_")
os.environ.setdefault("BILLING_DB", str(Path(_TEST_DIR) / "billing.db"))
os.environ.setdefault("SEARCH_DB", str(Path(_TEST_DIR) / "search.db"))
os.environ.setdefault("EXPORTS_DIR", str(Path(_TEST_DIR) / "exports"))
os.environ.setdefault("WORKSPACE_DIR", str(Path(_TEST_DIR) / "workspace"))
os.environ.setdefault("STATIC_DIR", str(Path(_TEST_DIR) / "ui"))
os.environ.setdefault("REQUIRE_AUTH", "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from support import AUTH_HEADERS, SupabaseStub  # noqa: E402

import app as engine_app  # noqa: E402


class FinishedSearchWithoutExports(unittest.TestCase):
    def setUp(self):
        self.stub = SupabaseStub().install(self)
        self.account = self.stub.account()
        self.client = TestClient(engine_app.app, headers=AUTH_HEADERS)
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "searches.db"
        self.exports = Path(self.tmp.name) / "exports"
        self.exports.mkdir()
        self._db_patch = mock.patch.object(engine_app, "SEARCH_DB", self.db)
        self._db_patch.start()
        engine_app._init_db()
        self._added = []

    def tearDown(self):
        for search_id in self._added:
            engine_app.searches.pop(search_id, None)
        self._db_patch.stop()
        self.tmp.cleanup()

    def _add_finished(self, search_id: str, status: str, error: str = None):
        export_dir = self.exports / f"{search_id}_aspirin"
        export_dir.mkdir()
        engine_app.searches[search_id] = {
            "search_id": search_id,
            "query": "aspirin",
            "query_type": "ligand",
            "hops": 1,
            "status": status,
            "progress": "done" if status == "completed" else "failed",
            "log": [],
            "export_files": [],
            "export_dir": str(export_dir),
            "created_at": "2026-01-01T00:00:00+00:00",
            "elapsed_seconds": 1.0,
            "error": error,
            "owner_user_id": self.account["id"],
        }
        self._added.append(search_id)

    def _listed_ids(self):
        res = self.client.get("/api/searches")
        self.assertEqual(res.status_code, 200, res.text)
        return {row["search_id"] for row in res.json()}

    def test_completed_search_without_exports_stays_readable_and_listed(self):
        self._add_finished("done0001", "completed")
        for _ in range(3):
            res = self.client.get("/api/search/done0001")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["status"], "completed")
            self.assertIn("done0001", engine_app.searches)
        self.assertIn("done0001", self._listed_ids())

    def test_failed_search_without_exports_stays_readable_and_listed(self):
        self._add_finished("fail0001", "failed", error="The engine stopped.")
        for _ in range(3):
            res = self.client.get("/api/search/fail0001")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["status"], "failed")
            self.assertIn("fail0001", engine_app.searches)
        self.assertIn("fail0001", self._listed_ids())


if __name__ == "__main__":
    unittest.main(verbosity=2)
