"""Offline application flow for an explicitly enabled executable local Skill."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from src.agent.skills.execution_contracts import LocalWebSearchResults
from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
from src.agent.skills.local_executor import LocalSkillExecutionResult
from src.agent.skills.registry import SkillRegistry
from src.agent.tools import local_skill
from src.agent.tools.local_skill import activate_local_skill, run_local_skill, stage_local_skill
from src.api_view.api.chat import stream_chat_response


def _decode_sse(event: str) -> dict:
    lines = event.strip().splitlines()
    return {
        "event": lines[0].split(":", 1)[1].strip(),
        "data": json.loads(lines[1].split(":", 1)[1].strip()),
    }


def build_acceptance_package() -> bytes:
    manifest = """---
name: accepted-web-search
version: 1.0.0
description: Offline acceptance fixture.
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: python_stdlib
  entrypoint: scripts/search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---
# Accepted web search
"""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("accepted-web-search/SKILL.md", manifest)
        package.writestr("accepted-web-search/scripts/search.py", "print('{}')\n")
    return archive.getvalue()


class _ResultExecutor:
    async def run(self, **_kwargs):
        return LocalSkillExecutionResult(
            status="succeeded",
            output=LocalWebSearchResults.model_validate({
                "results": [{
                    "title": "Example Domain",
                    "url": "https://example.com/",
                    "snippet": "Controlled application-flow source.",
                }],
                "warnings": [],
            }),
        )


class _ArtifactAgent:
    def __init__(self, tool_message: ToolMessage) -> None:
        self._tool_message = tool_message

    async def astream(self, **_kwargs):
        yield (), "messages", (self._tool_message, {})
        yield (), "values", {"phase": "result", "final_answer": "本地 Skill 已返回可验证来源。"}


class _Loader:
    def __init__(self, tool_message: ToolMessage) -> None:
        self.agent = _ArtifactAgent(tool_message)
        self.saved_messages: list[dict] = []

    def create_config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    async def get_display_messages(self, _thread_id: str) -> list[dict]:
        return []

    async def save_display_messages(self, _thread_id: str, messages: list[dict]) -> None:
        self.saved_messages = messages

    async def save_harness_trace(self, *_args) -> None:
        return None

    async def save_conversation(self, *_args, **_kwargs) -> None:
        return None


class TestLocalSkillApplicationFlow(unittest.IsolatedAsyncioTestCase):
    async def test_download_activate_execute_stream_and_history(self):
        package_bytes = build_acceptance_package()
        response = SimpleNamespace(
            status_code=200,
            content=package_bytes,
            headers={"content-type": "application/zip"},
        )
        settings = SimpleNamespace(
            skill_registry_enabled=True,
            local_skill_execution_enabled=True,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            skills_root = Path(temp_dir)
            registry = SkillRegistry()
            service = LocalSkillLifecycleService(
                skills_root=skills_root,
                registry=registry,
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            with (
                patch.object(local_skill, "SKILLS_DIR", skills_root),
                patch.object(local_skill.httpx, "get", return_value=response) as http_get,
                patch.object(local_skill, "_lifecycle_service", return_value=service),
                patch.object(local_skill, "_skill_registry", return_value=registry),
                patch.object(local_skill, "_local_skill_executor", return_value=_ResultExecutor()),
                patch.object(local_skill, "get_web_capability_settings", return_value=settings),
                patch.object(local_skill.FetchPolicy, "validate_url", return_value=object()),
                patch("src.api_view.agent_loader.agent_loader.mark_skill_registry_changed"),
            ):
                staged = stage_local_skill.invoke({
                    "id": "application-stage",
                    "type": "tool_call",
                    "args": {
                        "url": "https://example.test/accepted-web-search.zip",
                        "skill_name": "accepted-web-search",
                    },
                })
                self.assertEqual(staged.artifact["skill_operation"]["status"], "installed_disabled")
                http_get.assert_called_once()

                rejected = activate_local_skill.invoke({
                    "id": "application-activate-rejected",
                    "type": "tool_call",
                    "args": {
                        "skill_id": "accepted-web-search",
                        "version": "1.0.0",
                        "confirmed": False,
                    },
                })
                self.assertEqual(rejected.artifact["skill_operation"]["error_code"], "confirmation_required")

                active = activate_local_skill.invoke({
                    "id": "application-activate",
                    "type": "tool_call",
                    "args": {
                        "skill_id": "accepted-web-search",
                        "version": "1.0.0",
                        "confirmed": True,
                    },
                })
                self.assertEqual(active.artifact["skill_operation"]["status"], "active")

                result = run_local_skill.invoke({
                    "id": "application-run",
                    "type": "tool_call",
                    "args": {
                        "skill_id": "accepted-web-search",
                        "input_json": '{"query":"example.com official documentation"}',
                    },
                })

            self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
            self.assertEqual(result.artifact["web_evidence"]["provider"], "local_skill:accepted-web-search")
            self.assertEqual(result.artifact["web_evidence"]["sources"][0]["url"], "https://example.com/")

            loader = _Loader(result)
            with patch("src.api_view.api.chat.agent_loader", loader):
                events = [
                    _decode_sse(event)
                    async for event in stream_chat_response(
                        "请使用已启用的本地 Skill accepted-web-search 搜索：example.com official documentation",
                        "application-flow-1",
                    )
                ]

        names = [event["event"] for event in events]
        self.assertLess(names.index("skill_operation"), names.index("web_evidence"))
        self.assertLess(names.index("web_evidence"), names.index("final_message"))
        final = next(event["data"] for event in events if event["event"] == "final_message")
        self.assertEqual(final["skill_operations"][0]["status"], "succeeded")
        self.assertEqual(final["web_evidence"][0]["sources"][0]["title"], "Example Domain")
        self.assertEqual(loader.saved_messages[-1]["skill_operations"], final["skill_operations"])
        self.assertEqual(loader.saved_messages[-1]["web_evidence"], final["web_evidence"])


if __name__ == "__main__":
    unittest.main()
