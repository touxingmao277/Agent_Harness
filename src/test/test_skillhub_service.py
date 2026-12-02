"""Tests for controlled SkillHub service invocation."""

import os
import unittest
from unittest.mock import patch

from src.agent.skills.skillhub_service import SkillHubServiceAdapter


class TestSkillHubServiceAdapter(unittest.TestCase):
    def test_missing_api_key_returns_authentication_required_without_running_cli(self):
        adapter = SkillHubServiceAdapter()

        with patch.dict(os.environ, {}, clear=True), patch(
            "src.agent.skills.skillhub_service.subprocess.run",
            side_effect=AssertionError("CLI must not run without credentials"),
        ):
            result = adapter.run("@zcwl/multi-search-engine", "调查最新模型")

        self.assertEqual(result.status, "authentication_required")
        self.assertEqual(result.next_action, "configure_credentials")
        self.assertIn("凭据", result.summary)

    def test_run_uses_fixed_argument_vector_and_never_accepts_extra_cli_flags(self):
        adapter = SkillHubServiceAdapter()

        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "structured answer", "stderr": ""},
        )()
        with patch.dict(os.environ, {"SKILLHUB_API_KEY": "skh_test"}, clear=True), patch(
            "src.agent.skills.skillhub_service.subprocess.run",
            return_value=completed,
        ) as run:
            result = adapter.run("@zcwl/multi-search-engine", "只允许这一段输入")

        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.output, "structured answer")
        args, kwargs = run.call_args
        self.assertEqual(args[0], [
            "skillhub", "run", "--skill", "@zcwl/multi-search-engine", "--token", "skh_test", "只允许这一段输入",
        ])
        self.assertFalse(kwargs["shell"])

    def test_invalid_skill_reference_is_rejected_before_cli_execution(self):
        adapter = SkillHubServiceAdapter()

        with patch.dict(os.environ, {"SKILLHUB_API_KEY": "skh_test"}, clear=True), patch(
            "src.agent.skills.skillhub_service.subprocess.run",
            side_effect=AssertionError("CLI must not run for an invalid reference"),
        ):
            result = adapter.run("multi-search-engine --host evil.test", "调查")

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "invalid_skill_reference")
