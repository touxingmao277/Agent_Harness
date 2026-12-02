"""Path-boundary tests for the legacy generated-file download endpoint."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api_view import web_main


class LegacyDownloadApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="erp-download-boundary-")
        self.root = Path(self.temp.name) / "download"
        self.root.mkdir()
        self.outside = Path(self.temp.name) / "secret.txt"
        self.outside.write_text("outside-secret", encoding="utf-8")
        self.client_context = patch.object(web_main, "DOWNLOAD_DIR", self.root)
        self.client_context.start()
        self.client = TestClient(web_main.app)

    def tearDown(self):
        self.client.close()
        self.client_context.stop()
        self.temp.cleanup()

    def test_downloads_regular_file_inside_root(self):
        report = self.root / "report.csv"
        report.write_bytes(b"a,b\r\n1,2\r\n")

        response = self.client.get("/api/download/report.csv")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, report.read_bytes())

    def test_rejects_parent_and_windows_path_forms_without_reading_outside(self):
        candidates = (
            "../secret.txt",
            "..%5Csecret.txt",
            "%2e%2e%5csecret.txt",
            "C%3A%5Csecret.txt",
            "%5C%5Cserver%5Cshare%5Csecret.txt",
            "%00secret.txt",
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate):
                response = self.client.get(f"/api/download/{candidate}")
                self.assertNotEqual(response.status_code, 200)
                self.assertNotIn("outside-secret", response.text)
                self.assertNotIn(str(self.outside), response.text)

    def test_rejects_symlink_that_points_outside_root(self):
        link = self.root / "outside.txt"
        try:
            link.symlink_to(self.outside)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")

        response = self.client.get("/api/download/outside.txt")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("outside-secret", response.text)
        self.assertNotIn(str(self.outside), response.text)

    def test_missing_file_returns_path_safe_not_found(self):
        response = self.client.get("/api/download/missing.txt")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn(str(self.root), response.text)


if __name__ == "__main__":
    unittest.main()
