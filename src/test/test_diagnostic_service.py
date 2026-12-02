"""Basic diagnostics are bounded, read-only and explicit about unknown state."""

import asyncio
import unittest
from datetime import datetime, timezone

from src.api_view.services.diagnostic_service import DiagnosticService, create_basic_diagnostics


class DiagnosticServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_erp_and_mcp_checks_use_their_own_configured_endpoints(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        paths = []
        async def erp(reader, writer):
            paths.append(("erp", (await reader.readline()).decode()))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
        async def mcp(reader, writer):
            paths.append(("mcp", (await reader.readline()).decode()))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n")
            await writer.drain()
            writer.close()
        erp_server = await asyncio.start_server(erp, "127.0.0.1", 0)
        mcp_server = await asyncio.start_server(mcp, "127.0.0.1", 0)
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        try:
            service = create_basic_diagnostics(mongo, registry_enabled=False,
                erp_base_url=f"http://127.0.0.1:{erp_server.sockets[0].getsockname()[1]}",
                mcp_url=f"http://127.0.0.1:{mcp_server.sockets[0].getsockname()[1]}")
            snapshot = await service.get_diagnostics()
            self.assertEqual(next(i.status for i in snapshot.items if i.component == "erp"), "healthy")
            self.assertTrue(any(name == "erp" and line.startswith("GET /health ") for name, line in paths))
            self.assertTrue(any(name == "mcp" and line.startswith("GET /sse ") for name, line in paths))
        finally:
            erp_server.close()
            mcp_server.close()
            await erp_server.wait_closed()
            await mcp_server.wait_closed()

    async def test_snapshot_reports_process_local_audit_writer_health(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        class Writer:
            queue_depth = 4
            dropped = 2
            last_write_status = "failed"
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        snapshot = await create_basic_diagnostics(mongo, registry_enabled=False, audit_writer=Writer()).get_diagnostics()
        self.assertEqual(snapshot.audit_writer, {"queue_depth": 4, "dropped": 2, "last_write_status": "failed"})

    async def test_connection_refused_reports_unavailable_without_leaking_address(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        import httpx
        async def refused():
            raise httpx.ConnectError("private address")
        snapshot = await DiagnosticService(checkers={"erp": refused}).get_diagnostics()
        item = next(item for item in snapshot.items if item.component == "erp")
        self.assertEqual(item.status, "unavailable")
        self.assertNotIn("private", str(item))

    async def test_mcp_check_reads_local_sse_headers_only(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        requests = []
        async def serve(reader, writer):
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n")
            await writer.drain()
            await asyncio.sleep(0.2)
            writer.close()
            await writer.wait_closed()
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        try:
            service = create_basic_diagnostics(mongo, registry_enabled=False, mcp_url=f"http://127.0.0.1:{port}")
            item = next(item for item in (await service.get_diagnostics()).items if item.component == "mcp")
            self.assertEqual(item.status, "unknown")
            self.assertEqual(item.connectivity, "connected")
            self.assertTrue(requests[0].startswith(b"GET /sse "))
        finally:
            server.close()
            await server.wait_closed()

    async def test_skill_diagnostic_checks_registered_active_file_integrity(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from src.agent.skills.local_skill_loader import hash_skill_directory
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "active"
            skill = root / "guide" / "1.0"
            skill.mkdir(parents=True)
            manifest = skill / "SKILL.md"
            manifest.write_text("# guide", encoding="utf-8")
            record = {"skill_id": "guide", "version": "1.0", "status": "active", "storage_path": str(manifest), "content_hash": hash_skill_directory(skill)}
            collection = SimpleNamespace(find_one=AsyncMock(return_value=record))
            service = create_basic_diagnostics(mongo, registry_enabled=True, registry_collection=collection, active_root=root)
            self.assertEqual((await service.get_skill_diagnostics("guide"))["status"], "healthy")
            manifest.write_text("changed", encoding="utf-8")
            self.assertEqual((await service.get_skill_diagnostics("guide"))["status"], "unavailable")
            manifest.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
            self.assertEqual((await service.get_skill_diagnostics("guide"))["status"], "unknown")
            record["storage_path"] = str(Path(directory) / "outside" / "SKILL.md")
            self.assertEqual((await service.get_skill_diagnostics("guide"))["status"], "unknown")

    async def test_read_only_docker_image_and_registry_checks(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        collection = SimpleNamespace(find_one=AsyncMock(return_value=None))
        client = SimpleNamespace(ping=Mock(return_value=True), images=SimpleNamespace(get=Mock()), close=Mock())
        service = create_basic_diagnostics(mongo, registry_enabled=True, registry_collection=collection,
                                           docker_client_factory=lambda: client, runtime_image="sha256:" + "a" * 64)
        items = {item.component: item for item in (await service.get_diagnostics()).items}
        self.assertEqual(items["registry"].status, "healthy")
        self.assertEqual(items["docker"].status, "healthy")
        self.assertEqual(items["runtime_image"].status, "healthy")
        collection.find_one.assert_awaited_once()
        client.images.get.assert_called_once_with("sha256:" + "a" * 64)
        self.assertEqual(client.close.call_count, 2)
        self.assertEqual(items["proxy"].connectivity, "unknown")

    async def test_erp_health_checks_only_loopback_without_following_redirects(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        requests = []

        async def serve(reader, writer):
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        mongo = SimpleNamespace(admin=SimpleNamespace(command=AsyncMock(return_value={"ok": 1})))
        try:
            service = create_basic_diagnostics(mongo, registry_enabled=False, erp_base_url=f"http://127.0.0.1:{port}")
            snapshot = await service.get_diagnostics()
            self.assertEqual(next(item for item in snapshot.items if item.component == "erp").status, "healthy")
            self.assertTrue(requests[0].startswith(b"GET /health "))
            remote = create_basic_diagnostics(mongo, registry_enabled=False, erp_base_url="https://example.com/secret?token=secret")
            remote_item = next(item for item in (await remote.get_diagnostics()).items if item.component == "erp")
            self.assertEqual(remote_item.status, "unknown")
            self.assertNotIn("secret", str(remote_item))
            self.assertEqual(len(requests), 1)
        finally:
            server.close()
            await server.wait_closed()

    async def test_basic_mongodb_checker_uses_read_only_ping_and_hides_failure(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        admin = SimpleNamespace(command=AsyncMock(return_value={"ok": 1}))
        service = create_basic_diagnostics(SimpleNamespace(admin=admin), registry_enabled=False)
        snapshot = await service.get_diagnostics()
        admin.command.assert_awaited_once_with("ping")
        items = {item.component: item for item in snapshot.items}
        self.assertEqual(items["mongodb"].status, "healthy")
        self.assertEqual(items["registry"].status, "disabled")
        admin.command.side_effect = RuntimeError("mongodb://secret")
        result = await service.get_diagnostics()
        self.assertNotIn("secret", str(result))
    async def test_unconfigured_checkers_are_unknown_not_disabled(self):
        snapshot = await DiagnosticService().get_diagnostics()
        items = {item.component: item for item in snapshot.items}
        self.assertEqual(items["mongodb"].status, "unknown")
        self.assertNotEqual(items["mongodb"].summary, "MongoDB 已响应。")
        self.assertNotEqual(snapshot.status, "healthy")

    async def test_skill_diagnostic_uses_server_owned_checker(self):
        async def skill_checker(skill_id):
            if skill_id == "missing":
                return None
            self.assertEqual(skill_id, "guide")
            return {"status": "healthy", "skill_id": skill_id, "profile": "instruction_only_v1"}
        service = DiagnosticService(skill_checker=skill_checker)
        result = await service.get_skill_diagnostics("guide")
        self.assertEqual(result["status"], "healthy")
        self.assertIsNone(await service.get_skill_diagnostics("missing"))

    async def test_optional_disabled_and_unverifiable_components_are_not_healthy(self):
        async def healthy(): return True
        async def unknown(): raise TimeoutError()
        service = DiagnosticService(checkers={"mongodb": healthy, "docker": unknown}, optional={"mcp": False})
        snapshot = await service.get_diagnostics()
        statuses = {item.component: item.status for item in snapshot.items}
        self.assertEqual(statuses["mongodb"], "healthy")
        self.assertEqual(statuses["docker"], "unknown")
        self.assertEqual(statuses["mcp"], "disabled")
        self.assertIn(snapshot.status, {"degraded", "unknown"})

    async def test_timeout_is_bounded_and_does_not_create_probe(self):
        calls = []
        async def blocked():
            calls.append("called")
            await asyncio.sleep(10)
        service = DiagnosticService(checkers={"docker": blocked}, timeout_seconds=0.01)
        result = await service.get_skill_diagnostics("missing")
        self.assertIsNone(result)
        snapshot = await service.get_diagnostics()
        docker = next(item for item in snapshot.items if item.component == "docker")
        self.assertEqual(docker.status, "unknown")
        self.assertEqual(docker.check_mode, "basic")
        self.assertEqual(calls, ["called"])


if __name__ == "__main__":
    unittest.main()
