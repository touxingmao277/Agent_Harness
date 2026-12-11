"""附件服务单元测试：验证元数据、文件路径和不可用附件处理。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from pydantic import ValidationError

from src.agent.schema import Attachment
from src.api_view.agent_loader import AgentLoader
from src.api_view.services.artifact_service import ArtifactService, ArtifactValidationError


def attachment_payload(**overrides):
    artifact_id = str(uuid4())
    payload = {
        "id": artifact_id,
        "kind": "image",
        "title": "库存价值对比",
        "url": f"/api/artifacts/{artifact_id}",
        "download_url": f"/api/artifacts/{artifact_id}?download=1",
        "mime_type": "image/png",
        "size": 1,
    }
    payload.update(overrides)
    return payload


class TestArtifactModelContract(unittest.TestCase):
    def test_attachment_accepts_a_valid_artifact_reference(self):
        attachment = Attachment(**attachment_payload())

        self.assertEqual(attachment.kind, "image")
        self.assertEqual(attachment.mime_type, "image/png")

    def test_attachment_accepts_a_document_reference(self):
        attachment = Attachment(**attachment_payload(
            kind="document", title="供应商清单", file_name="供应商清单.md", mime_type="text/markdown",
        ))
        self.assertEqual(attachment.kind, "document")
        self.assertEqual(attachment.to_api_dict()["fileName"], "供应商清单.md")

    def test_attachment_rejects_invalid_public_fields(self):
        invalid_payloads = [
            attachment_payload(id="not-a-uuid"),
            attachment_payload(kind="document", mime_type="image/png"),
            attachment_payload(title=""),
            attachment_payload(url="/workspace/charts/stock.png"),
            attachment_payload(download_url="/api/artifacts/not-the-id?download=1"),
            attachment_payload(mime_type="application/octet-stream"),
            attachment_payload(size=-1),
        ]

        for payload in invalid_payloads:
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                Attachment(**payload)


class _AsyncCursor:
    def __init__(self, documents):
        self._documents = list(documents)

    def __aiter__(self):
        async def iterate():
            for document in self._documents:
                yield document

        return iterate()


class _ArtifactCollection:
    def __init__(self, documents=()):
        self.documents = list(documents)
        self.update_one = AsyncMock()
        self.delete_many = AsyncMock()
        self.find_filter = None
        self.delete_filter = None

    def find(self, query):
        self.find_filter = query
        if "_id" in query:
            selected = [
                document
                for document in self.documents
                if document["_id"] in query["_id"]["$in"]
            ]
        else:
            selected = [
                document
                for document in self.documents
                if document["thread_id"] == query["thread_id"]
            ]
        return _AsyncCursor(selected)


class _FakeDatabase:
    def __init__(self, documents=()):
        self.artifacts = _ArtifactCollection(documents)


class TestArtifactMetadataRepository(unittest.IsolatedAsyncioTestCase):
    async def test_save_metadata_writes_required_fields(self):
        database = _FakeDatabase()
        metadata = {
            "_id": str(uuid4()),
            "thread_id": "thread-1",
            "message_id": str(uuid4()),
            "kind": "image",
            "title": "库存图",
            "storage_name": "chart.png",
            "mime_type": "image/png",
            "size": 42,
            "sha256": "abc",
        }

        with patch("src.api_view.agent_loader.get_db", return_value=database):
            await AgentLoader().save_artifact_metadata(metadata)

        query, update = database.artifacts.update_one.await_args.args
        self.assertEqual(query, {"_id": metadata["_id"]})
        self.assertTrue(update["$setOnInsert"]["created_at"])
        self.assertNotIn("created_at", update["$set"])
        for field in ("_id", "thread_id", "storage_name", "mime_type"):
            self.assertEqual(update["$set"][field], metadata[field])

    async def test_get_artifacts_by_ids_uses_one_batch_query(self):
        first_id, second_id = str(uuid4()), str(uuid4())
        database = _FakeDatabase([
            {"_id": second_id, "thread_id": "thread-1"},
            {"_id": first_id, "thread_id": "thread-1"},
        ])

        with patch("src.api_view.agent_loader.get_db", return_value=database):
            artifacts = await AgentLoader().get_artifacts_by_ids([first_id, second_id])

        self.assertEqual(database.artifacts.find_filter, {"_id": {"$in": [first_id, second_id]}})
        self.assertEqual(set(artifacts), {first_id, second_id})

    async def test_delete_artifacts_for_thread_returns_metadata_before_deleting(self):
        artifact_id = str(uuid4())
        database = _FakeDatabase([{"_id": artifact_id, "thread_id": "thread-1"}])

        with patch("src.api_view.agent_loader.get_db", return_value=database):
            deleted = await AgentLoader().delete_artifacts_for_thread("thread-1")

        self.assertEqual(deleted, [{"_id": artifact_id, "thread_id": "thread-1"}])
        database.artifacts.delete_many.assert_awaited_once_with({"thread_id": "thread-1"})


class _FakeSandbox:
    def __init__(self, files):
        self.files = files
        self.read_paths = []

    def read_file_bytes(self, path):
        self.read_paths.append(path)
        return self.files[path]


class _MemoryArtifactRepository:
    def __init__(self, fail_save=False):
        self.fail_save = fail_save
        self.saved = []

    async def save_artifact_metadata(self, metadata):
        if self.fail_save:
            raise RuntimeError("database unavailable")
        self.saved.append(metadata)


class _ThreadArtifactRepository:
    def __init__(self, metadata):
        self.metadata = list(metadata)

    async def delete_artifacts_for_thread(self, thread_id):
        deleted = [item for item in self.metadata if item["thread_id"] == thread_id]
        self.metadata = [item for item in self.metadata if item["thread_id"] != thread_id]
        return deleted


class TestArtifactPublishing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.repository = _MemoryArtifactRepository()
        self.service = ArtifactService(
            storage_dir=Path(self.temp_dir.name),
            metadata_repository=self.repository,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    async def test_publish_valid_png_creates_metadata_and_a_public_reference(self):
        payload = b"\x89PNG\r\n\x1a\nchart-bytes"
        attachment = await self.service.publish_sandbox_file(
            sandbox=_FakeSandbox({"/workspace/charts/chart.png": payload}),
            sandbox_path="/workspace/charts/chart.png",
            thread_id="thread-1",
            message_id=str(uuid4()),
            title="供应商库存价值对比",
        )

        self.assertEqual(attachment.kind, "image")
        self.assertEqual(attachment.mime_type, "image/png")
        self.assertEqual(len(self.repository.saved), 1)
        metadata = self.repository.saved[0]
        self.assertEqual(metadata["thread_id"], "thread-1")
        self.assertEqual(metadata["mime_type"], "image/png")
        self.assertEqual(metadata["size"], len(payload))
        self.assertTrue((Path(self.temp_dir.name) / metadata["storage_name"]).is_file())

    async def test_publish_markdown_document_creates_a_downloadable_reference(self):
        payload = "# 供应商清单\n".encode("utf-8")
        attachment = await self.service.publish_sandbox_file(
            sandbox=_FakeSandbox({"/workspace/output/suppliers.md": payload}),
            sandbox_path="/workspace/output/suppliers.md",
            thread_id="thread-1",
            message_id=str(uuid4()),
            title="供应商清单",
            declared_kind="document",
        )

        self.assertEqual(attachment.kind, "document")
        self.assertEqual(attachment.mime_type, "text/markdown")
        self.assertEqual(attachment.file_name, "suppliers.md")
        self.assertTrue((Path(self.temp_dir.name) / self.repository.saved[0]["storage_name"]).is_file())

    async def test_publish_local_document_is_limited_to_the_download_directory(self):
        with TemporaryDirectory() as source_dir:
            source = Path(source_dir) / "report.md"
            source.write_text("# report", encoding="utf-8")
            with patch.object(self.service, "ALLOWED_LOCAL_ROOT", Path(source_dir)):
                attachment = await self.service.publish_local_file(
                    local_path=str(source), thread_id="thread-1", message_id=str(uuid4()), title="Report",
                )
                self.assertEqual(attachment.kind, "document")
                with self.assertRaises(ArtifactValidationError):
                    await self.service.publish_local_file(
                        local_path=str(Path(source_dir).parent / "outside.md"),
                        thread_id="thread-1", message_id=str(uuid4()), title="Outside",
                    )

    async def test_publish_rejects_unsafe_paths_before_reading_the_sandbox(self):
        sandbox = _FakeSandbox({"/etc/passwd": b"root:x"})
        for path in ("/workspace/charts/../secret.png", "/etc/passwd", "/workspace/charts/chart.svg"):
            with self.subTest(path=path), self.assertRaises(ArtifactValidationError):
                await self.service.publish_sandbox_file(
                    sandbox=sandbox,
                    sandbox_path=path,
                    thread_id="thread-1",
                    message_id=str(uuid4()),
                    title="x",
                )
        self.assertEqual(sandbox.read_paths, [])

    async def test_publish_rejects_invalid_or_oversized_image_bytes(self):
        bad_sandbox = _FakeSandbox({"/workspace/charts/chart.png": b"not an image"})
        with self.assertRaises(ArtifactValidationError):
            await self.service.publish_sandbox_file(
                sandbox=bad_sandbox,
                sandbox_path="/workspace/charts/chart.png",
                thread_id="thread-1",
                message_id=str(uuid4()),
                title="x",
            )

        limited_service = ArtifactService(
            storage_dir=Path(self.temp_dir.name),
            metadata_repository=self.repository,
            max_bytes=8,
        )
        with self.assertRaises(ArtifactValidationError):
            await limited_service.publish_sandbox_file(
                sandbox=_FakeSandbox({"/workspace/charts/chart.png": b"\x89PNG\r\n\x1a\nmore"}),
                sandbox_path="/workspace/charts/chart.png",
                thread_id="thread-1",
                message_id=str(uuid4()),
                title="x",
            )

    async def test_publish_removes_new_file_when_metadata_write_fails(self):
        failing_service = ArtifactService(
            storage_dir=Path(self.temp_dir.name),
            metadata_repository=_MemoryArtifactRepository(fail_save=True),
        )

        with self.assertRaises(RuntimeError):
            await failing_service.publish_sandbox_file(
                sandbox=_FakeSandbox({"/workspace/charts/chart.png": b"\x89PNG\r\n\x1a\nchart"}),
                sandbox_path="/workspace/charts/chart.png",
                thread_id="thread-1",
                message_id=str(uuid4()),
                title="x",
            )

        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    async def test_remove_thread_artifacts_only_removes_that_threads_files(self):
        first_id, second_id = str(uuid4()), str(uuid4())
        root = Path(self.temp_dir.name)
        first_file = f"{first_id}.png"
        second_file = f"{second_id}.png"
        (root / first_file).write_bytes(b"first")
        (root / second_file).write_bytes(b"second")
        repository = _ThreadArtifactRepository([
            {"thread_id": "thread-1", "storage_name": first_file},
            {"thread_id": "thread-2", "storage_name": second_file},
        ])
        service = ArtifactService(storage_dir=root, metadata_repository=repository)

        await service.remove_thread_artifacts("thread-1")

        self.assertFalse((root / first_file).exists())
        self.assertTrue((root / second_file).exists())
        self.assertEqual(repository.metadata, [{"thread_id": "thread-2", "storage_name": second_file}])

