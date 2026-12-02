"""Regression coverage for the custom LangGraph MongoDB Store contract."""

import asyncio
import re
import unittest
from datetime import datetime, timezone

from langgraph.store.base import BaseStore, SearchOp

from src.api_view.mongodb_store import MongoDBStore


class _Cursor:
    def __init__(self, documents):
        self._documents = list(documents)

    def sort(self, field, direction):
        self._documents.sort(key=lambda document: document.get(field, ""), reverse=direction < 0)
        return self

    def skip(self, offset):
        self._documents = self._documents[offset:]
        return self

    def limit(self, limit):
        self._documents = self._documents[:limit]
        return self

    def __iter__(self):
        return iter(self._documents)


class _Collection:
    def __init__(self, documents):
        self._documents = list(documents)

    def find(self, query, projection=None):
        matched = []
        for document in self._documents:
            if not self._matches(document, query):
                continue
            matched.append(document)
        return _Cursor(matched)

    @classmethod
    def _matches(cls, document, query):
        if "$and" in query:
            return all(cls._matches(document, condition) for condition in query["$and"])
        for key, value in query.items():
            if key.startswith("namespace."):
                index = int(key.removeprefix("namespace."))
                namespace = document.get("namespace", [])
                if len(namespace) <= index or namespace[index] != value:
                    return False
            elif key.startswith("value."):
                if document.get("value", {}).get(key.removeprefix("value.")) != value:
                    return False
        return True

    def find_one(self, query):
        for document in self._documents:
            if document.get("_id") == query.get("_id"):
                return dict(document)
        return None

    def update_one(self, query, update, upsert=False):
        existing = self.find_one(query)
        if existing is None:
            if not upsert:
                return
            existing = {"_id": query["_id"]}
            existing.update(update.get("$setOnInsert", {}))
            self._documents.append(existing)
        existing.update(update.get("$set", {}))

    def delete_one(self, query):
        self._documents[:] = [
            document for document in self._documents if document.get("_id") != query.get("_id")
        ]


def _store_with_documents(*documents):
    store = object.__new__(MongoDBStore)
    store._collection = _Collection(documents)
    return store


class TestMongoDBStoreSearchContract(unittest.TestCase):
    def setUp(self):
        self.store = _store_with_documents(
            {
                "namespace": ["user", "001"],
                "key": "older",
                "value": {"kind": "preference", "answer": "first"},
                "created_at": "2026-11-10T01:00:00+00:00",
                "updated_at": "2026-11-10T01:00:00+00:00",
            },
            {
                "namespace": ["user", "001"],
                "key": "newer",
                "value": {"kind": "preference", "answer": "second"},
                "created_at": "2026-11-10T02:00:00+00:00",
                "updated_at": "2026-11-10T02:00:00+00:00",
            },
            {
                "namespace": ["user", "002"],
                "key": "other",
                "value": {"kind": "other", "answer": "hidden"},
                "created_at": "2026-11-10T03:00:00+00:00",
                "updated_at": "2026-11-10T03:00:00+00:00",
            },
        )

    def test_search_accepts_base_store_keyword_contract_without_expanding_scope(self):
        results = self.store.search(
            ("user", "001"),
            query="preference notes",
            filter={"kind": "preference"},
            limit=1,
            offset=0,
            refresh_ttl=False,
        )

        self.assertEqual([item.key for item in results], ["newer"])
        self.assertEqual(results[0].namespace, ("user", "001"))
        self.assertEqual(results[0].value["answer"], "second")
        expected_timestamp = datetime(2026, 11, 10, 2, 0, tzinfo=timezone.utc)
        self.assertEqual(results[0].created_at, expected_timestamp)
        self.assertEqual(results[0].updated_at, expected_timestamp)
        self.assertIsNone(results[0].score)

    def test_namespace_prefix_matches_array_components_not_string_prefixes(self):
        results = self.store.search(("user",), query="anything", limit=10)

        self.assertEqual({item.namespace for item in results}, {("user", "001"), ("user", "002")})

    def test_asearch_and_batch_forward_the_same_search_options(self):
        async_results = asyncio.run(
            self.store.asearch(
                ("user", "001"),
                query="preference notes",
                filter={"kind": "preference"},
                limit=1,
                offset=1,
                refresh_ttl=False,
            )
        )
        batch_results = asyncio.run(self.store.abatch(
            [
                SearchOp(
                    namespace_prefix=("user", "001"),
                    filter={"kind": "preference"},
                    limit=1,
                    offset=1,
                    query="preference notes",
                    refresh_ttl=False,
                )
            ]
        ))

        self.assertEqual([item.key for item in async_results], ["older"])
        self.assertEqual([item.key for item in batch_results[0]], ["older"])

    def test_put_and_get_return_items_with_persisted_timestamps(self):
        result = self.store.put(
            ("user", "001"),
            "preference",
            {"kind": "preference", "answer": "new"},
            index=False,
            ttl=None,
        )
        loaded = self.store.get(("user", "001"), "preference", refresh_ttl=False)

        self.assertIsNone(result)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.key, "preference")
        self.assertEqual(loaded.namespace, ("user", "001"))
        self.assertEqual(loaded.value, {"kind": "preference", "answer": "new"})
        self.assertTrue(loaded.created_at)
        self.assertTrue(loaded.updated_at)

    def test_batch_accepts_current_langgraph_search_operation(self):
        results = self.store.batch(
            [
                SearchOp(
                    namespace_prefix=("user", "001"),
                    filter={"kind": "preference"},
                    limit=1,
                    offset=0,
                    query="preference notes",
                    refresh_ttl=False,
                )
            ]
        )

        self.assertEqual([item.key for item in results[0]], ["newer"])

    def test_base_store_default_methods_use_current_operation_objects(self):
        BaseStore.put(
            self.store,
            ("user", "001"),
            "via-base-store",
            {"kind": "preference", "answer": "stored"},
            index=False,
            ttl=None,
        )

        loaded = BaseStore.get(self.store, ("user", "001"), "via-base-store", refresh_ttl=False)
        namespaces = BaseStore.list_namespaces(
            self.store,
            prefix=("user",),
            suffix=("001",),
            max_depth=2,
        )

        self.assertEqual(loaded.value, {"kind": "preference", "answer": "stored"})
        self.assertIn(("user", "001"), namespaces)
