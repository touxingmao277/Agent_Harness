"""诊断与审计本机访问边界测试。"""

import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api_view.services.local_access import LocalReadOnlyAccessMiddleware


class LocalAccessTest(unittest.TestCase):
    def make_app(self):
        app = FastAPI()
        app.add_middleware(LocalReadOnlyAccessMiddleware, allowed_hosts={"localhost", "127.0.0.1"}, allowed_origins={"http://localhost:3000"})
        @app.get("/api/diagnostics")
        async def diagnostics(): return {"status": "unknown"}
        @app.get("/api/chat")
        async def chat(): return {"ok": True}
        return app

    def test_non_loopback_and_untrusted_host_origin_are_rejected(self):
        with TestClient(self.make_app(), client=("192.168.1.9", 1234)) as client:
            self.assertEqual(client.get("/api/diagnostics", headers={"host": "localhost"}).status_code, 403)
        with TestClient(self.make_app(), client=("127.0.0.1", 54321)) as client:
            self.assertEqual(client.get("/api/diagnostics", headers={"host": "attacker.test"}).status_code, 403)
            self.assertEqual(client.get("/api/diagnostics", headers={"host": "localhost", "origin": "http://attacker.test"}).status_code, 403)
            self.assertEqual(client.get("/api/diagnostics", headers={"host": "localhost", "x-forwarded-for": "192.168.1.1"}).status_code, 200)

    def test_non_audit_local_routes_are_not_changed(self):
        with TestClient(self.make_app(), client=("127.0.0.1", 54321)) as client:
            self.assertEqual(client.get("/api/chat", headers={"host": "attacker.test"}).status_code, 200)

    def test_ipv6_loopback_host_is_accepted(self):
        app = FastAPI()
        app.add_middleware(LocalReadOnlyAccessMiddleware, allowed_hosts={"::1"}, allowed_origins=set())
        @app.get("/api/diagnostics")
        async def diagnostics(): return {"status": "unknown"}
        with TestClient(app, client=("::1", 1234)) as client:
            self.assertEqual(client.get("/api/diagnostics", headers={"host": "[::1]:8000"}).status_code, 200)


if __name__ == "__main__": unittest.main()
