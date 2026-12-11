"""附件接口契约测试：验证生成、读取和历史恢复时的附件边界。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from src.api_view.services.artifact_service import ArtifactService
from src.api_view.web_main import app


class TestArtifactMediaRoute(unittest.TestCase):
    def test_png_is_inline_and_download_uses_attachment(self):
        artifact_id = str(uuid4())
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            file_name = f"{artifact_id}.png"
            (root / file_name).write_bytes(b"\x89PNG\r\n\x1a\nchart")
            repository = AsyncMock()
            repository.get_artifacts_by_ids = AsyncMock(return_value={
                artifact_id: {
                    "_id": artifact_id,
                    "storage_name": file_name,
                    "mime_type": "image/png",
                    "title": "库存图",
                }
            })
            service = ArtifactService(storage_dir=root, metadata_repository=repository)
            with patch("src.api_view.web_main.artifact_service", service):
                client = TestClient(app)
                inline = client.get(f"/api/artifacts/{artifact_id}")
                download = client.get(f"/api/artifacts/{artifact_id}?download=1")

        self.assertEqual(inline.status_code, 200)
        self.assertEqual(inline.headers["content-type"], "image/png")
        self.assertIn("inline", inline.headers["content-disposition"])
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment", download.headers["content-disposition"])

    def test_invalid_or_missing_artifacts_return_not_found(self):
        repository = AsyncMock()
        repository.get_artifacts_by_ids = AsyncMock(return_value={})
        with TemporaryDirectory() as temp_dir:
            service = ArtifactService(storage_dir=Path(temp_dir), metadata_repository=repository)
            with patch("src.api_view.web_main.artifact_service", service):
                client = TestClient(app)
                invalid = client.get("/api/artifacts/not-a-uuid")
                missing = client.get(f"/api/artifacts/{uuid4()}")

        self.assertEqual(invalid.status_code, 404)
        self.assertEqual(missing.status_code, 404)


class TestLegacyDisplayMessageCompatibility(unittest.IsolatedAsyncioTestCase):
    async def test_local_skill_history_preserves_terminal_operation_and_evidence(self):
        from src.api_view.agent_loader import AgentLoader

        database = type("Database", (), {})()
        database.display_messages = type("Collection", (), {})()
        database.display_messages.find_one = AsyncMock(return_value={
            "messages": [{
                "role": "assistant",
                "content": "本地 Skill 已返回可验证来源。",
                "web_evidence": [{
                    "query": "example.com",
                    "searched_at": "2026-11-13T00:00:00+00:00",
                    "provider": "local_skill:accepted-web-search",
                    "intent": "general",
                    "status": "success",
                    "sources": [{
                        "id": "source-1",
                        "title": "Example Domain",
                        "url": "https://example.com/",
                    }],
                    "limitations": [],
                }],
                "skill_operations": [{
                    "operation_id": "local-skill-accepted-1",
                    "type": "local_executable_skill",
                    "status": "succeeded",
                    "summary": "完成",
                    "skill_ref": "accepted-web-search@1.0.0",
                    "provider": "local_skill",
                    "next_action": "none",
                }],
            }]
        })
        with patch("src.api_view.agent_loader.get_db", return_value=database):
            messages = await AgentLoader().get_display_messages("thread-local-skill")

        self.assertEqual(messages[0]["web_evidence"][0]["provider"], "local_skill:accepted-web-search")
        self.assertEqual(messages[0]["web_evidence"][0]["sources"][0]["url"], "https://example.com/")
        self.assertEqual(messages[0]["skill_operations"][0]["skill_ref"], "accepted-web-search@1.0.0")
        self.assertEqual(messages[0]["skill_operations"][0]["status"], "succeeded")

    async def test_old_evidence_normalizes_optional_fields_without_losing_sources(self):
        from src.api_view.agent_loader import AgentLoader

        database = type("Database", (), {})()
        database.display_messages = type("Collection", (), {})()
        database.display_messages.find_one = AsyncMock(return_value={
            "messages": [{
                "role": "assistant",
                "content": "旧网页检索",
                "webEvidence": [{
                    "query": "old",
                    "searchedAt": "2026-01-01T00:00:00+00:00",
                    "provider": "legacy_dashscope",
                    "sources": [{"title": "Old source", "url": "https://example.test/old"}],
                    "limitations": [],
                }],
            }]
        })
        with patch("src.api_view.agent_loader.get_db", return_value=database):
            messages = await AgentLoader().get_display_messages("thread-old-evidence")

        evidence = messages[0]["web_evidence"][0]
        self.assertEqual(evidence["intent"], "general")
        self.assertEqual(evidence["status"], "success")
        self.assertEqual(evidence["searched_at"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(evidence["sources"][0]["fetch_status"], None)
        self.assertFalse(evidence["sources"][0]["official_domain_match"])

    async def test_old_messages_are_filled_with_safe_defaults(self):
        from src.api_view.agent_loader import AgentLoader

        database = type("Database", (), {})()
        database.display_messages = type("Collection", (), {})()
        database.display_messages.find_one = AsyncMock(return_value={
            "messages": [{"role": "assistant", "content": "旧消息"}]
        })
        with patch("src.api_view.agent_loader.get_db", return_value=database):
            messages = await AgentLoader().get_display_messages("thread-1")

        self.assertEqual(messages[0]["tool_calls"], [])
        self.assertEqual(messages[0]["attachments"], [])
        self.assertIsNone(messages[0]["review"])
        self.assertEqual(messages[0]["web_evidence"], [])
        self.assertEqual(messages[0]["skill_operations"], [])
        self.assertEqual(messages[0]["schema_version"], 3)


class TestHistoryArtifactRecovery(unittest.TestCase):
    def test_missing_artifact_files_are_not_returned_to_the_browser(self):
        artifact_id = str(uuid4())
        loader = AsyncMock()
        loader.get_display_messages = AsyncMock(return_value=[{
            "role": "assistant",
            "content": "带图表的旧报告",
            "attachments": [artifact_id],
        }])
        loader.get_artifacts_by_ids = AsyncMock(return_value={
            artifact_id: {
                "_id": artifact_id,
                "kind": "image",
                "title": "已丢失图表",
                "storage_name": f"{artifact_id}.png",
                "mime_type": "image/png",
                "size": 8,
            }
        })

        with patch("src.api_view.api.history.agent_loader", loader):
            response = TestClient(app).get("/api/history/thread-1/messages")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["messages"][0]["attachments"], [])
        self.assertEqual(payload["attachmentUnavailableCount"], 1)

    def test_history_batch_resolves_available_attachments_in_message_order(self):
        first_id, second_id = str(uuid4()), str(uuid4())
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for artifact_id in (first_id, second_id):
                (root / f"{artifact_id}.png").write_bytes(b"\x89PNG\r\n\x1a\nchart")
            loader = AsyncMock()
            loader.get_display_messages = AsyncMock(return_value=[{
                "role": "assistant",
                "content": "报告",
                "attachments": [second_id, first_id, second_id],
            }])
            loader.get_artifacts_by_ids = AsyncMock(return_value={
                artifact_id: {
                    "_id": artifact_id,
                    "kind": "image",
                    "title": f"图表-{index}",
                    "storage_name": f"{artifact_id}.png",
                    "mime_type": "image/png",
                    "size": 13,
                }
                for index, artifact_id in enumerate((first_id, second_id), start=1)
            })
            service = ArtifactService(storage_dir=root, metadata_repository=loader)
            with (
                patch("src.api_view.api.history.agent_loader", loader),
                patch("src.api_view.api.history.artifact_service", service),
            ):
                response = TestClient(app).get("/api/history/thread-1/messages")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            [item["id"] for item in payload["messages"][0]["attachments"]],
            [second_id, first_id, second_id],
        )
        loader.get_artifacts_by_ids.assert_awaited_once_with([second_id, first_id])
