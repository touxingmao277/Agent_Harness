"""Audit storage and writer behavior without external services."""

import asyncio
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from bson import BSON, ObjectId
from pymongo.errors import DuplicateKeyError

from src.agent.audit_contracts import OperationContext, build_audit_event
from src.api_view.services.audit_service import AuditRepository, AuditWriter, validate_retention_days, audit_retention_days_from_env


def event():
    return build_audit_event(OperationContext.create(None, None), "stage_started", "started", fields={})


class AuditWriterTest(unittest.IsolatedAsyncioTestCase):
    async def test_writer_does_not_insert_until_indexes_are_ready(self):
        class Repository:
            def __init__(self):
                self.calls = []

            async def ensure_indexes(self):
                self.calls.append("indexes")
                raise RuntimeError("unavailable")

            async def insert(self, item):
                self.calls.append("insert")

        repository = Repository()
        writer = AuditWriter(repository, require_indexes=True)
        writer.start()
        writer.submit(event())
        await writer.stop()
        self.assertEqual(repository.calls, ["indexes", "indexes"])
        self.assertEqual(writer.dropped, 1)

    async def test_lifespan_does_not_wait_for_unreachable_index_creation(self):
        from types import SimpleNamespace
        from src.api_view import web_main

        class SlowRepository:
            def __init__(self, collection, retention_days=30):
                pass

            async def ensure_indexes(self):
                await asyncio.sleep(10)

        app = SimpleNamespace(state=SimpleNamespace())
        with patch.object(web_main, "AuditRepository", SlowRepository), \
             patch.object(web_main, "get_db", return_value=SimpleNamespace(skill_audit_events=None, skill_registry=None)), \
             patch.object(web_main, "close_mongo_client", new=unittest.mock.AsyncMock()), \
             patch.object(web_main, "get_local_skill_runtime_diagnostics", return_value={"execution_enabled": False}):
            async def run():
                async with web_main.lifespan(app):
                    self.assertIsNotNone(app.state.audit_writer)
            await asyncio.wait_for(run(), timeout=2)

    async def test_retry_uses_same_event_and_never_blocks_submit(self):
        class Repository:
            def __init__(self):
                self.ids = []

            async def insert(self, item):
                self.ids.append(item.audit_id)
                if len(self.ids) == 1:
                    raise RuntimeError("secret exception")

        repository = Repository()
        writer = AuditWriter(repository)
        writer.start()
        item = event()
        self.assertTrue(writer.submit(item))
        await writer.stop()
        self.assertEqual(repository.ids, [item.audit_id, item.audit_id])

    async def test_full_queue_drops_and_shutdown_is_bounded(self):
        class Repository:
            async def insert(self, item):
                await asyncio.sleep(60)

        writer = AuditWriter(Repository(), capacity=1, write_timeout=0.05)
        self.assertTrue(writer.submit(event()))
        self.assertFalse(writer.submit(event()))
        self.assertEqual(writer.dropped, 1)
        writer.start()
        await asyncio.wait_for(writer.stop(timeout=0.1), timeout=0.5)

    async def test_retention_bounds(self):
        for value in (1, 30, 90):
            self.assertEqual(validate_retention_days(value), value)
        for value in (0, 91, True):
            with self.assertRaises(ValueError):
                validate_retention_days(value)

    async def test_retention_configuration_is_bounded_and_invalid_values_are_rejected(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(audit_retention_days_from_env(), 30)
        for value in ("0", "91", "invalid"):
            with patch.dict("os.environ", {"AUDIT_RETENTION_DAYS": value}), self.assertRaises(ValueError):
                audit_retention_days_from_env()
        with patch.dict("os.environ", {"AUDIT_RETENTION_DAYS": "90"}):
            self.assertEqual(audit_retention_days_from_env(), 90)

    async def test_mongo_naive_utc_dates_are_converted_on_read(self):
        item = event()
        document = item.model_dump(mode="python")
        document["created_at"] = document["created_at"].replace(tzinfo=None)
        document["retention_until"] = document["retention_until"].replace(tzinfo=None)

        class Cursor:
            def sort(self, *_): return self
            def limit(self, *_): return self
            def __aiter__(self):
                async def rows():
                    yield document
                return rows()

        class Collection:
            def find(self, query, projection):
                self.query = query
                return Cursor()

        collection = Collection()
        records = await AuditRepository(collection).list_operation(item.operation_id, None, 10, datetime.now(timezone.utc))
        self.assertEqual(records[0].created_at.utcoffset().total_seconds(), 0)
        self.assertIn("$gt", collection.query["retention_until"])

    async def test_retry_is_idempotent_when_driver_adds_id(self):
        class Collection:
            stored = None

            async def insert_one(self, document):
                document["_id"] = ObjectId()
                if self.stored is not None:
                    raise DuplicateKeyError("duplicate")
                self.stored = BSON(BSON.encode(document)).decode()

            async def find_one(self, query, projection):
                return {key: value for key, value in self.stored.items() if key != "_id"}

        repository = AuditRepository(Collection())
        item = event()
        await repository.insert(item)
        await repository.insert(item)

    async def test_shutdown_before_start_accounts_for_dropped_events(self):
        writer = AuditWriter(object())
        self.assertTrue(writer.submit(event()))
        await writer.stop()
        self.assertEqual(writer.dropped, 1)
        self.assertEqual(writer.queue_depth, 0)
        self.assertFalse(writer.submit(event()))

    async def test_shutdown_does_not_count_nonexistent_inflight_event(self):
        class Repository:
            async def insert(self, item):
                return None

        writer = AuditWriter(Repository())
        writer.start()
        await writer.stop(timeout=0)
        self.assertEqual(writer.dropped, 0)

    async def test_purge_expired_only_deletes_past_retention_deadlines(self):
        class Result:
            deleted_count = 2
        class Cursor:
            def sort(self, *_): return self
            def limit(self, count): self.count = count; return self
            def __aiter__(self):
                async def rows():
                    yield {"_id": "expired-1"}
                    yield {"_id": "expired-2"}
                return rows()
        class Collection:
            def find(self, query, projection):
                self.query = query
                return Cursor()
            async def delete_many(self, query):
                self.delete_query = query
                return Result()
        collection = Collection()
        now = datetime.now(timezone.utc)
        self.assertEqual(await AuditRepository(collection).purge_expired(now), 2)
        self.assertEqual(collection.query, {"retention_until": {"$lte": now}})
        self.assertEqual(collection.delete_query, {"_id": {"$in": ["expired-1", "expired-2"]}, "retention_until": {"$lte": now}})


if __name__ == "__main__":
    unittest.main()
