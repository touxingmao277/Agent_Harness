"""Best-effort, bounded audit persistence; never executes business operations."""

import asyncio
import logging
import os
import queue
from threading import Lock
from datetime import datetime, timedelta, timezone

from bson import BSON
from pymongo.errors import DuplicateKeyError

from ...agent.audit_contracts import AuditEvent

_active_writer: "AuditWriter | None" = None


def set_active_writer(writer: "AuditWriter | None") -> None:
    global _active_writer
    _active_writer = writer


def get_active_writer() -> "AuditWriter | None":
    return _active_writer


def validate_retention_days(value: int) -> int:
    if type(value) is not int or not 1 <= value <= 90:
        raise ValueError("audit retention must be between 1 and 90 days")
    return value


def audit_retention_days_from_env() -> int:
    try:
        value = int(os.environ.get("AUDIT_RETENTION_DAYS", "30"))
    except ValueError:
        raise ValueError("invalid audit retention") from None
    return validate_retention_days(value)


class AuditRepository:
    def __init__(self, collection, retention_days: int = 30):
        self.collection = collection
        self.retention_days = validate_retention_days(retention_days)

    async def ensure_indexes(self) -> None:
        await self.collection.create_index("audit_id", unique=True)
        await self.collection.create_index([("operation_id", 1), ("sequence", 1)], unique=True)
        await self.collection.create_index("error_id")
        await self.collection.create_index([("thread_id", 1), ("created_at", 1)])
        await self.collection.create_index([("skill_ref", 1), ("created_at", 1)])
        await self.collection.create_index("retention_until", expireAfterSeconds=0)

    async def insert(self, event: AuditEvent) -> None:
        document = event.model_dump(mode="python")
        document["retention_until"] = event.created_at + timedelta(days=self.retention_days)
        try:
            # PyMongo adds _id to its argument, including on failed inserts.
            await self.collection.insert_one(document.copy())
        except DuplicateKeyError:
            existing = await self.collection.find_one({"audit_id": event.audit_id}, {"_id": 0})
            if existing is None or BSON.encode(existing) != BSON.encode(document):
                raise

    async def list_operation(self, operation_id: str, after_sequence: int | None,
                             limit: int, now: datetime) -> list[AuditEvent]:
        if not 1 <= limit <= 100 or (after_sequence is not None and after_sequence < 0):
            raise ValueError("invalid audit pagination")
        query = {"operation_id": operation_id, "retention_until": {"$gt": now}}
        if after_sequence is not None:
            query["sequence"] = {"$gt": after_sequence}
        cursor = self.collection.find(query, {"_id": 0}).sort("sequence", 1).limit(limit)
        results = []
        async for doc in cursor:
            # PyMongo defaults to returning timezone-naive UTC BSON dates.
            for field in ("created_at", "retention_until"):
                value = doc.get(field)
                if isinstance(value, datetime) and value.tzinfo is None:
                    doc[field] = value.replace(tzinfo=timezone.utc)
            results.append(AuditEvent.model_validate(doc))
        return results

    async def find_error(self, error_id: str, now: datetime) -> AuditEvent | None:
        doc = await self.collection.find_one({"error_id": error_id, "retention_until": {"$gt": now}}, {"_id": 0})
        if doc is None:
            return None
        for field in ("created_at", "retention_until"):
            value = doc.get(field)
            if isinstance(value, datetime) and value.tzinfo is None:
                doc[field] = value.replace(tzinfo=timezone.utc)
        return AuditEvent.model_validate(doc)

    async def purge_expired(self, now: datetime, limit: int = 1000) -> int:
        """Delete only records whose server retention deadline has passed."""
        if limit < 1 or limit > 10_000:
            raise ValueError("invalid purge limit")
        query = {"retention_until": {"$lte": now}}
        cursor = self.collection.find(query, {"_id": 1}).sort("retention_until", 1).limit(limit)
        identifiers = [doc["_id"] async for doc in cursor if "_id" in doc]
        if not identifiers:
            return 0
        result = await self.collection.delete_many({"_id": {"$in": identifiers}, **query})
        return int(getattr(result, "deleted_count", 0))


class AuditWriter:
    """Submit from any thread; persist only on the owning asyncio loop."""

    def __init__(self, repository, *, capacity: int = 1000, write_timeout: float = 1.0, require_indexes: bool = False):
        if not 1 <= capacity <= 1000 or not 0 < write_timeout <= 1:
            raise ValueError("invalid audit writer limits")
        self.repository = repository
        self._indexes_ready = not require_indexes
        self._queue = queue.Queue(maxsize=capacity)
        self._timeout = write_timeout
        self._loop = None
        self._wake = None
        self._task = None
        self._stopping = False
        self._state_lock = Lock()
        self.dropped = 0
        self.last_write_status = "unknown"
        self._logger = logging.getLogger("audit")

    @property
    def queue_depth(self) -> int:
        return self._queue.qsize()

    def submit(self, event: AuditEvent) -> bool:
        with self._state_lock:
            if self._stopping or not isinstance(event, AuditEvent):
                return False
            try:
                self._queue.put_nowait(event)
            except queue.Full:
                self.dropped += 1
                full = True
            else:
                full = False
        if full:
            self._log_failure()
            return False
        if self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake.set)
            except RuntimeError:
                pass
        return True

    def start(self) -> None:
        if self._task is not None:
            raise RuntimeError("audit writer already started")
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self._task = self._loop.create_task(self._run())
        self._wake.set()

    def _log_failure(self) -> None:
        try:
            self._logger.warning("audit_persist_failed")
        except Exception:
            pass

    async def _run(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                if self._stopping:
                    return
                self._wake.clear()
                if not self._queue.empty():
                    continue
                await self._wake.wait()
                continue
            try:
                for attempt in range(2):
                    try:
                        if not self._indexes_ready:
                            await asyncio.wait_for(self.repository.ensure_indexes(), timeout=self._timeout)
                            self._indexes_ready = True
                        await asyncio.wait_for(self.repository.insert(item), timeout=self._timeout)
                        self.last_write_status = "succeeded"
                        break
                    except Exception:
                        self.last_write_status = "failed"
                        if attempt == 1:
                            with self._state_lock:
                                self.dropped += 1
                            self._log_failure()
            except asyncio.CancelledError:
                with self._state_lock:
                    self.dropped += 1
                raise
            finally:
                self._queue.task_done()

    async def stop(self, timeout: float = 2.0) -> None:
        if not 0 <= timeout <= 2:
            raise ValueError("invalid shutdown timeout")
        with self._state_lock:
            self._stopping = True
        if self._task is None:
            self._discard_pending()
            return
        self._wake.set()
        try:
            await asyncio.wait_for(self._task, timeout=timeout)
        except asyncio.TimeoutError:
            self._discard_pending()

    def _discard_pending(self) -> None:
        count = 0
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
            self._queue.task_done()
            count += 1
        if count:
            with self._state_lock:
                self.dropped += count
            self._log_failure()
