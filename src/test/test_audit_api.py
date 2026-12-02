import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_view.api.audit import router
from src.agent.audit_contracts import OperationContext, build_audit_event


class AuditApiTest(unittest.TestCase):
    def test_unknown_operation_is_404_and_limit_is_bounded(self):
        app = FastAPI()
        repository = SimpleNamespace(list_operation=AsyncMock(return_value=[]))
        app.state.audit_repository = repository
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get("/api/audit/not-an-id")
            self.assertEqual(response.status_code, 404)
            response = client.get("/api/audit/00000000-0000-0000-0000-000000000000?limit=101")
            self.assertEqual(response.status_code, 422)

    def test_storage_failure_is_safe_503(self):
        app = FastAPI()
        repository = SimpleNamespace(list_operation=AsyncMock(side_effect=RuntimeError("mongodb://secret")))
        app.state.audit_repository = repository
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get("/api/audit/00000000-0000-0000-0000-000000000000")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.text)

    def test_error_route_returns_only_safe_event_fields(self):
        event = build_audit_event(OperationContext.create("thread-1", None), "run_failed", "failed", fields={"error_id": "error-123", "error_code": "skill_execution_failed"})
        app = FastAPI()
        app.state.audit_repository = SimpleNamespace(find_error=AsyncMock(return_value=event))
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get("/api/audit/errors/00000000-0000-0000-0000-000000000123")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("thread-1", response.text)
        self.assertIn("skill_execution_failed", response.text)

    def test_error_id_hex_is_not_reformatted_before_repository_lookup(self):
        app = FastAPI()
        repository = SimpleNamespace(find_error=AsyncMock(return_value=None))
        app.state.audit_repository = repository
        app.include_router(router)
        error_id = "12345678123456781234567812345678"
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/audit/errors/" + error_id).status_code, 404)
        self.assertEqual(repository.find_error.await_args.args[0], error_id)


if __name__ == "__main__": unittest.main()
