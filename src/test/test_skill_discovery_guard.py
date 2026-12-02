"""Runtime boundary for discovering or executing Skills through shared filesystems."""

import asyncio
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from src.agent.middlewares.skill_discovery_guard import SkillDiscoveryGuardMiddleware


class TestSkillDiscoveryGuard(unittest.IsolatedAsyncioTestCase):
    async def _call(self, name, args):
        middleware = SkillDiscoveryGuardMiddleware()
        request = ToolCallRequest(
            tool_call={"name": name, "args": args, "id": "call-1"},
            tool=None,
            state={},
            runtime=None,
        )
        handler = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="call-1"))
        result = await middleware.awrap_tool_call(request, handler)
        return result, handler

    async def test_blocks_skill_glob_ls_read_and_script_execution(self):
        cases = [
            ("glob", {"pattern": "**/SKILL.md"}),
            ("ls", {"path": "/"}),
            ("ls", {"path": "/skills"}),
            ("ls", {"path": "/persisted-skills"}),
            ("read_file", {"file_path": "/skills/demo/SKILL.md"}),
            ("execute", {"command": "python /persisted-skills/demo/main.py"}),
            ("execute", {"command": "python /workspace/src/skills/demo/run.py"}),
            ("execute", {"command": "find / -name SKILL.md"}),
        ]

        for name, args in cases:
            with self.subTest(name=name, args=args):
                result, handler = await self._call(name, args)
                self.assertIsInstance(result, ToolMessage)
                self.assertEqual(result.status, "error")
                handler.assert_not_awaited()

    async def test_allows_normal_report_and_chart_file_workflows(self):
        for name, args in (
            ("read_file", {"file_path": "/workspace/output/report.md"}),
            ("write_file", {"file_path": "/workspace/output/report.md", "content": "report"}),
            ("execute", {"command": "python /workspace/output/build_chart.py"}),
        ):
            with self.subTest(name=name, args=args):
                result, handler = await self._call(name, args)
                self.assertEqual(result.content, "ok")
                handler.assert_awaited_once()
