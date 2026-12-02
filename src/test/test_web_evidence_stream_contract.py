"""SSE and persistence contracts for structured Web evidence."""

import json
import unittest
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from src.api_view.api.chat import stream_chat_response


def decode_sse(event: str) -> dict:
    lines = event.strip().splitlines()
    return {
        "event": lines[0].split(":", 1)[1].strip(),
        "data": json.loads(lines[1].split(":", 1)[1].strip()),
    }


class EvidenceAgent:
    async def astream(self, **_kwargs):
        yield (), "messages", (
            ToolMessage(
                content="structured web result",
                tool_call_id="call-web",
                name="web_search",
                artifact={
                    "web_evidence": {
                        "query": "SkillHub",
                        "searched_at": "2026-01-01T00:00:00+00:00",
                        "provider": "fake_search",
                        "intent": "latest",
                        "status": "success",
                        "sources": [
                            {
                                "id": "s1",
                                "title": "SkillHub",
                                "url": "https://example.test/skillhub",
                                "official_domain_match": True,
                                "fetch_status": "success",
                                "fetched_at": "2026-01-01T00:00:01+00:00",
                                "last_crawled_at": "2026-01-01T00:00:00+00:00",
                                "excerpt": "Official current content.",
                            }
                        ],
                        "limitations": [],
                    }
                },
            ),
            {},
        )
        yield (), "messages", (
            ToolMessage(
                content="structured skill operation",
                tool_call_id="call-skill",
                name="install_skill",
                artifact={
                    "skill_operation": {
                        "operation_id": "skill-op-1",
                        "type": "preview",
                        "status": "authentication_required",
                        "summary": "SkillHub credentials are required.",
                        "skill_ref": "@zcwl/multi-search-engine",
                        "provider": "skillhub",
                        "error_code": "skillhub_credentials_missing",
                        "next_action": "configure_credentials",
                    }
                },
            ),
            {},
        )
        yield (), "values", {"final_answer": "已完成受控检索。"}


class EvidenceLoader:
    def __init__(self):
        self.agent = EvidenceAgent()
        self.saved_messages = []

    def create_config(self, thread_id):
        return {"configurable": {"thread_id": thread_id}}

    async def get_display_messages(self, _thread_id):
        return []

    async def save_display_messages(self, _thread_id, messages):
        self.saved_messages = messages

    async def save_harness_trace(self, *_args):
        return None

    async def save_conversation(self, *_args, **_kwargs):
        return None


class TestWebEvidenceStreamContract(unittest.IsolatedAsyncioTestCase):
    async def test_stream_emits_evidence_and_skill_operation_before_final_message(self):
        loader = EvidenceLoader()

        with patch("src.api_view.api.chat.agent_loader", loader):
            events = [decode_sse(event) async for event in stream_chat_response("检索", "thread-web-1")]

        event_names = [event["event"] for event in events]
        self.assertLess(event_names.index("web_evidence"), event_names.index("final_message"))
        self.assertLess(event_names.index("skill_operation"), event_names.index("final_message"))
        final_message = next(event for event in events if event["event"] == "final_message")
        self.assertEqual(final_message["data"]["web_evidence"][0]["provider"], "fake_search")
        self.assertEqual(final_message["data"]["web_evidence"][0]["intent"], "latest")
        self.assertTrue(final_message["data"]["web_evidence"][0]["sources"][0]["official_domain_match"])
        self.assertEqual(final_message["data"]["web_evidence"][0]["sources"][0]["fetch_status"], "success")
        self.assertEqual(final_message["data"]["skill_operations"][0]["operation_id"], "skill-op-1")
        saved = loader.saved_messages[-1]
        self.assertEqual(saved["schema_version"], 3)
        self.assertEqual(saved["web_evidence"][0]["query"], "SkillHub")
        self.assertEqual(saved["web_evidence"][0]["status"], "success")
        self.assertEqual(saved["skill_operations"][0]["status"], "authentication_required")
        self.assertEqual(saved["skill_operations"][0]["skill_ref"], "@zcwl/multi-search-engine")
        self.assertEqual(saved["skill_operations"][0]["next_action"], "configure_credentials")
