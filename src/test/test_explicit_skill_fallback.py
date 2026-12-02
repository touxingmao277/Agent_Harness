"""An explicit remote Skill failure must block same-turn web fallback."""

import unittest
from unittest.mock import patch

from src.agent.skills.skill_request_context import begin_request_scope, end_request_scope
from src.agent.skills.skillhub_service import SkillHubRunResult
from src.agent.tools.skillhub import run_skillhub_skill
from src.agent.tools.web_search import web_search


class TestExplicitSkillFallback(unittest.TestCase):
    def test_failed_skillhub_run_blocks_web_search_in_same_request_scope(self):
        scope = begin_request_scope()
        try:
            with patch(
                "src.agent.tools.skillhub.SkillHubServiceAdapter.run",
                return_value=SkillHubRunResult(
                    status="authentication_required",
                    summary="需要凭据",
                    error_code="skillhub_credentials_missing",
                    next_action="configure_credentials",
                ),
            ), patch(
                "src.agent.tools.web_search.httpx.post",
                side_effect=AssertionError("web search must not run"),
            ):
                run_skillhub_skill.invoke({"skill_ref": "@zcwl/multi-search-engine", "input_text": "调查"})
                response = web_search.invoke({"query": "调查"})

            self.assertIn("不得自动改用网页搜索", response)
        finally:
            end_request_scope(scope)
