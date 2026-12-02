"""The main Agent must expose the controlled SkillHub tool."""

import unittest

from src.agent.main_agent import get_custom_tools
from src.agent.subagents.loader import resolve_subagent_tools


class TestMainAgentCustomTools(unittest.TestCase):
    def test_custom_tool_inventory_is_unique_and_complete(self):
        names = [tool.name for tool in get_custom_tools()]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), 15)
        self.assertTrue({"generate_chart", "generate_document", "run_local_skill"}.issubset(names))

    def test_includes_controlled_skillhub_runner(self):
        names = {tool.name for tool in get_custom_tools()}

        self.assertIn("run_skillhub_skill", names)
        self.assertIn("stage_local_skill", names)
        self.assertIn("activate_local_skill", names)
        self.assertIn("load_local_skill", names)
        self.assertIn("load_local_skill_resource", names)
        self.assertIn("run_local_skill", names)
        self.assertNotIn("execute_skillhub_command", names)

    def test_subagents_include_the_skill_discovery_guard(self):
        subagents = resolve_subagent_tools(
            [{"name": "test", "description": "test", "system_prompt": "test", "tools": []}],
            [],
        )

        self.assertTrue(any(item.name == "SkillDiscoveryGuardMiddleware" for item in subagents[0]["middleware"]))
