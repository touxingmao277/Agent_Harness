"""Retention filtering and cleanup contracts."""

import unittest
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.agent.audit_contracts import OperationContext, build_audit_event
from src.api_view.services.audit_service import AuditRepository


class AuditRetentionTest(unittest.IsolatedAsyncioTestCase):
    async def test_queries_exclude_expired_records_before_ttl_worker_runs(self):
        event = build_audit_event(OperationContext.create(None, None), "stage_started", "started", fields={})
        event_data = event.model_dump(mode="python")
        event_data["retention_until"] = datetime.now(timezone.utc) - timedelta(seconds=1)

        class Cursor:
            def sort(self, *_): return self
            def limit(self, *_): return self
            def __aiter__(self):
                async def rows():
                    return
                    yield
                return rows()
        class Collection:
            def find(self, query, projection):
                self.query = query
                return Cursor()
        collection = Collection()
        result = await AuditRepository(collection).list_operation(event.operation_id, None, 10, datetime.now(timezone.utc))
        self.assertEqual(result, [])
        self.assertIn("$gt", collection.query["retention_until"])

    async def test_error_lookup_filters_expired_records(self):
        collection = SimpleNamespace(find_one=AsyncMock(return_value=None))
        repository = AuditRepository(collection)
        self.assertIsNone(await repository.find_error("a" * 32, datetime.now(timezone.utc)))
        query = collection.find_one.await_args.args[0]
        self.assertEqual(query["retention_until"]["$gt"].tzinfo, timezone.utc)


@unittest.skipUnless(os.getenv("AUDIT_MONGO_DOCKER_E2E") == "true", "requires isolated MongoDB Docker acceptance")
class RealMongoRetentionTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_indexes_filter_and_expired_cleanup(self):
        from uuid import uuid4
        from motor.motor_asyncio import AsyncIOMotorClient
        name = "erp-audit-e2e-" + uuid4().hex[:12]
        created = False
        client = None
        try:
            subprocess.run(["docker", "run", "-d", "--name", name, "-p", "127.0.0.1::27017", "mongo:6.0"], check=True, capture_output=True, text=True)
            created = True
            port_output = subprocess.run(["docker", "port", name, "27017/tcp"], check=True, capture_output=True, text=True).stdout.strip()
            port = int(port_output.rsplit(":", 1)[1])
            client = AsyncIOMotorClient("127.0.0.1", port, serverSelectionTimeoutMS=500, tz_aware=True)
            ready = False
            for _ in range(30):
                try:
                    await client.admin.command("ping")
                    ready = True
                    break
                except Exception:
                    import asyncio
                    await asyncio.sleep(0.3)
            self.assertTrue(ready, "temporary MongoDB did not start")
            collection = client["audit_acceptance"].events
            repository = AuditRepository(collection)
            await repository.ensure_indexes()
            context = OperationContext.create(None, None)
            event = build_audit_event(context, "stage_started", "started", fields={})
            await repository.insert(event)
            await repository.insert(event)
            self.assertEqual(await collection.count_documents({}), 1)
            self.assertEqual(len(await repository.list_operation(context.operation_id, None, 10, datetime.now(timezone.utc))), 1)
            indexes = await collection.index_information()
            self.assertEqual(indexes["retention_until_1"]["expireAfterSeconds"], 0)
            now = datetime.now(timezone.utc)
            await collection.insert_one({"audit_id": "expired-test", "retention_until": now - timedelta(seconds=1)})
            self.assertEqual(await repository.purge_expired(now), 1)
            self.assertEqual(await repository.purge_expired(now), 0)
            self.assertEqual(await collection.count_documents({"audit_id": event.audit_id}), 1)
        finally:
            if client is not None:
                client.close()
            if created:
                subprocess.run(["docker", "rm", "-f", name], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
