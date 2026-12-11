"""诊断接口测试：验证组件状态摘要和不存在 Skill 的 404 行为。"""

import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.api_view.api.diagnostics import router
from src.api_view.web_main import readiness
from src.agent.backends.sandbox_holder import set_sandbox_state


class DiagnosticsApiTest(unittest.TestCase):
    def readiness_client(self, statuses, backend):
        from types import SimpleNamespace
        app = FastAPI()
        app.state.diagnostic_service = SimpleNamespace(
            get_diagnostics=lambda: self._snapshot(statuses),
        )
        app.state.agent_loader = SimpleNamespace(agent=object())
        app.add_api_route("/health/ready", readiness)
        set_sandbox_state(backend)
        return app

    async def _snapshot(self, statuses):
        from datetime import datetime, timezone
        from src.api_view.services.diagnostic_service import DiagnosticItem, DiagnosticSnapshot
        items = tuple(DiagnosticItem(
            component=name, status=status, configured=True, process_running="unknown",
            connectivity="unknown", checked_at=datetime.now(timezone.utc), check_mode="basic",
            error_code=None, summary="", next_action="", duration_ms=0,
        ) for name, status in statuses.items())
        return DiagnosticSnapshot("unknown", datetime.now(timezone.utc), items)

    def test_read_only_diagnostics_endpoint_exists_without_deep_check(self):
        app = FastAPI()
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get("/api/diagnostics")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["agent_backend"], "unavailable")
            self.assertEqual(client.post("/api/diagnostics/deep-check").status_code, 404)

    def test_diagnostics_reports_only_fixed_backend_state(self):
        app = FastAPI()
        app.include_router(router)
        set_sandbox_state("local_shell_unisolated")
        try:
            with TestClient(app) as client:
                response = client.get("/api/diagnostics")
            self.assertEqual(response.json()["agent_backend"], "local_shell_unisolated")
            self.assertNotIn("path", response.text.lower())
        finally:
            set_sandbox_state("unavailable")

    def test_liveness_and_readiness_keep_separate_semantics(self):
        from src.api_view.web_main import health
        app = FastAPI()
        app.add_api_route("/health", health)
        app.add_api_route("/health/live", health)
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            self.assertEqual(client.get("/health/live").json(), {"status": "ok"})

    def test_readiness_requires_mongodb_erp_and_agent_backend(self):
        from unittest.mock import patch
        app = self.readiness_client({"mongodb": "unavailable", "erp": "healthy", "mcp": "unknown"}, "docker_sandbox")
        try:
            with TestClient(app) as client:
                response = client.get("/health/ready")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["status"], "unavailable")
            self.assertNotIn("exception", response.text.lower())
        finally:
            set_sandbox_state("unavailable")

    def test_readiness_reports_local_shell_as_degraded(self):
        app = self.readiness_client({"mongodb": "healthy", "erp": "healthy", "mcp": "unknown"}, "local_shell_unisolated")
        try:
            with TestClient(app) as client:
                response = client.get("/health/ready")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "degraded")
            self.assertTrue(response.json()["checked_at"])
            self.assertEqual(set(response.json()["components"]), {"mongodb", "erp", "mcp", "agent_backend"})
            self.assertEqual(response.json()["error_codes"], {})
        finally:
            set_sandbox_state("unavailable")

    def test_readiness_initializes_lazy_agent_and_hides_initialization_error(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        app = FastAPI()
        app.state.diagnostic_service = SimpleNamespace(get_diagnostics=lambda: self._snapshot({
            "mongodb": "healthy", "erp": "healthy", "mcp": "healthy",
        }))
        loader = SimpleNamespace(agent=None, initialize=AsyncMock(side_effect=RuntimeError("private path")))
        app.state.agent_loader = loader
        app.add_api_route("/health/ready", readiness)
        try:
            with TestClient(app) as client:
                response = client.get("/health/ready")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error_codes"], {"agent_backend": "agent_initialization_failed"})
            self.assertNotIn("private path", response.text)
            loader.initialize.assert_awaited_once()
        finally:
            set_sandbox_state("unavailable")

    def test_readiness_checks_selected_docker_backend(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        app = self.readiness_client({"mongodb": "healthy", "erp": "healthy", "mcp": "healthy"}, "docker_sandbox")
        with patch("src.agent.backends.sandbox_holder.get_sandbox", return_value=SimpleNamespace(ping=lambda: False)):
            try:
                with TestClient(app) as client:
                    response = client.get("/health/ready")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["components"]["agent_backend"], "unavailable")
                self.assertEqual(response.json()["error_codes"]["agent_backend"], "docker_unavailable")
            finally:
                set_sandbox_state("unavailable")


if __name__ == "__main__": unittest.main()
