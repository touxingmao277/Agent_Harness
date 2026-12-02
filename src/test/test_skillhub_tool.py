"""Contract tests for the Agent-facing SkillHub tool."""

import unittest
from unittest.mock import patch

from langchain_core.messages import ToolMessage

from src.agent.skills.skillhub_service import SkillHubRunResult
from src.agent.tools.skillhub import run_skillhub_skill


class TestRunSkillHubSkill(unittest.TestCase):
    def test_missing_credentials_is_emitted_as_structured_operation(self):
        with patch(
            "src.agent.tools.skillhub.SkillHubServiceAdapter.run",
            return_value=SkillHubRunResult(
                status="authentication_required",
                summary="该 SkillHub 服务型 Skill 需要配置服务端访问凭据后才能运行。",
                error_code="skillhub_credentials_missing",
                next_action="configure_credentials",
            ),
        ):
            result = run_skillhub_skill.invoke({
                "id": "call-skillhub",
                "type": "tool_call",
                "args": {
                    "skill_ref": "@zcwl/multi-search-engine",
                    "input_text": "调查最新模型",
                },
            })

        self.assertIsInstance(result, ToolMessage)
        self.assertIn("凭据", result.content)
        operation = result.artifact["skill_operation"]
        self.assertEqual(operation["status"], "authentication_required")
        self.assertEqual(operation["type"], "skillhub_service")
        self.assertEqual(operation["next_action"], "configure_credentials")
        self.assertNotIn("skh_", str(result))
