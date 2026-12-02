"""Local-only listener and browser-origin boundary tests."""

import unittest
from pathlib import Path
import os
import subprocess
import sys

from fastapi.testclient import TestClient

from src.api_view.web_main import app


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class LocalNetworkBoundaryTest(unittest.TestCase):
    def test_local_frontend_origin_is_allowed_without_credentials(self):
        with TestClient(app) as client:
            response = client.get("/", headers={"Origin": "http://localhost:3000"})

        self.assertEqual(response.headers.get("access-control-allow-origin"), "http://localhost:3000")
        self.assertNotIn("access-control-allow-credentials", response.headers)

    def test_untrusted_origin_is_not_allowed(self):
        with TestClient(app) as client:
            response = client.get("/", headers={"Origin": "https://untrusted.example"})

        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_direct_api_entrypoint_binds_loopback(self):
        source = (PROJECT_ROOT / "src" / "api_view" / "web_main.py").read_text(encoding="utf-8")

        self.assertIn('uvicorn.run(app, host="127.0.0.1", port=8000)', source)
        self.assertNotIn('uvicorn.run(app, host="0.0.0.0", port=8000)', source)

    def test_mcp_default_host_is_loopback(self):
        source = (PROJECT_ROOT / "src" / "mcp_server" / "server_config.py").read_text(encoding="utf-8")

        self.assertIn('os.getenv("MCP_HOST") or "127.0.0.1"', source)

    def test_blank_mcp_port_uses_default_in_api_import_context(self):
        env = os.environ.copy()
        env["MCP_PORT"] = ""
        result = subprocess.run(
            [sys.executable, "-c", "from src.mcp_server.server_config import MCP_PORT; print(MCP_PORT)"],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "9000")


if __name__ == "__main__":
    unittest.main()
