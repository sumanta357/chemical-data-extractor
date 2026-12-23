#!/usr/bin/env python3
"""
Static-export route resolution.

The UI is built with `output: 'export'`, so every route becomes
<route>/index.html on disk. The SPA handler must serve those directories
(Admin directory, reset password, verify email) instead of falling through to
the application shell. Unrecognized paths return a real 404.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TEST_DIR = tempfile.mkdtemp(prefix="scigraph_static_test_")
os.environ.setdefault("BILLING_DB", str(Path(_TEST_DIR) / "billing.db"))
os.environ.setdefault("SEARCH_DB", str(Path(_TEST_DIR) / "search.db"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# A miniature static export with the same <route>/index.html layout.
STATIC = Path(_TEST_DIR) / "ui-out"
(STATIC / "admin" / "academics").mkdir(parents=True)
(STATIC / "reset-password").mkdir(parents=True)
(STATIC / "_next").mkdir(parents=True)
(STATIC / "index.html").write_text("<html>APP_SHELL</html>", encoding="utf-8")
(STATIC / "admin" / "academics" / "index.html").write_text(
    "<html>ACADEMIC_DIRECTORY</html>", encoding="utf-8")
(STATIC / "reset-password" / "index.html").write_text(
    "<html>RESET_PASSWORD</html>", encoding="utf-8")
(STATIC / "404.html").write_text("MISSING_PAGE", encoding="utf-8")
(STATIC / "robots.txt").write_text("User-agent: *", encoding="utf-8")
(STATIC / "sitemap.xml").write_text("<urlset/>", encoding="utf-8")
os.environ["STATIC_DIR"] = str(STATIC)

from fastapi.testclient import TestClient  # noqa: E402

import app as engine_app  # noqa: E402

# app.py reads STATIC_DIR at import time and another test module may already
# have imported it, so point the handler at our miniature export explicitly.
engine_app.STATIC_DIR = STATIC


class StaticRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(engine_app.app)

    def test_directory_route_is_served_not_the_shell(self):
        res = self.client.get("/admin/academics")
        self.assertEqual(res.status_code, 200)
        self.assertIn("ACADEMIC_DIRECTORY", res.text)
        self.assertNotIn("APP_SHELL", res.text)

    def test_directory_route_works_with_a_trailing_slash(self):
        res = self.client.get("/admin/academics/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("ACADEMIC_DIRECTORY", res.text)

    def test_reset_password_route_is_served(self):
        res = self.client.get("/reset-password?token=abc")
        self.assertEqual(res.status_code, 200)
        self.assertIn("RESET_PASSWORD", res.text)

    def test_missing_page_and_ads_txt_are_not_the_homepage(self):
        for path in ("/some/client/route", "/ads.txt", "/missing.pdf"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 404)
            self.assertIn("MISSING_PAGE", res.text)
        self.assertIn("APP_SHELL", self.client.get("/?target=test").text)

    def test_crawler_files_and_account_headers(self):
        for path, text in (("/robots.txt", "User-agent:"), ("/sitemap.xml", "<urlset")):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200)
            self.assertIn(text, res.text)
            self.assertNotIn("text/html", res.headers["content-type"])
            self.assertEqual(self.client.head(path).status_code, 200)
        for path in ("/admin/academics/", "/reset-password", "/api/account/me"):
            self.assertIn("noindex", self.client.get(path).headers["x-robots-tag"])
        self.assertNotIn("x-robots-tag", self.client.get("/").headers)

    def test_sensitive_documents_block_third_party_scripts(self):
        for path in ("/admin/academics/", "/reset-password?token=test", "/?code=test",
                     "/?token_hash=test", "/?confirmed=1", "/missing-page/"):
            headers = self.client.get(path).headers
            self.assertEqual(headers["content-security-policy"], "script-src 'self' 'unsafe-inline'")
            self.assertEqual(headers["referrer-policy"], "no-referrer")
            self.assertIn("no-store", headers["cache-control"])
        self.assertNotIn("content-security-policy", self.client.get("/").headers)

    def test_api_routes_are_not_swallowed_by_the_static_handler(self):
        body = self.client.get("/api/billing/config").json()
        self.assertIn("key_id", body)
        self.assertEqual(self.client.get("/api/account/me").status_code, 200)

    def test_path_traversal_is_refused(self):
        res = self.client.get("/../../etc/passwd")
        self.assertNotIn("root:", res.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
