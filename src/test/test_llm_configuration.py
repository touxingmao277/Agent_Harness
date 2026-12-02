"""Regression coverage for model-specific DashScope request parameters."""
import unittest
from unittest.mock import patch

from src.agent import config


class CapturedChatOpenAI:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class TestKimiConfiguration(unittest.TestCase):
    def test_kimi_chat_request_omits_unsupported_temperature(self):
        with patch.object(config, "ChatOpenAI", CapturedChatOpenAI), patch.object(
            config, "LLM_MODEL", "kimi-k3"
        ):
            llm = config.get_llm()

        self.assertNotIn("temperature", llm.kwargs)
        self.assertEqual(llm.kwargs["model"], "kimi-k3")

    def test_kimi_grader_request_omits_unsupported_temperature(self):
        with patch.object(config, "ChatOpenAI", CapturedChatOpenAI), patch.object(
            config, "GRADER_MODEL", "kimi-k3"
        ):
            grader = config.get_grader_llm()

        self.assertNotIn("temperature", grader.kwargs)
        self.assertEqual(grader.kwargs["extra_body"], {"enable_thinking": False})


class TestGlmConfiguration(unittest.TestCase):
    def test_glm_grader_enables_thinking_required_by_dashscope(self):
        with patch.object(config, "ChatOpenAI", CapturedChatOpenAI), patch.object(
            config, "GRADER_MODEL", "glm-5.3"
        ):
            grader = config.get_grader_llm()

        self.assertEqual(grader.kwargs["extra_body"], {"enable_thinking": True})


class TestTranslationModelGuard(unittest.TestCase):
    def test_agent_defaults_to_a_general_purpose_chat_model(self):
        self.assertEqual(config.DEFAULT_AGENT_MODEL, "qwen3.8-flash")
        self.assertEqual(config.DEFAULT_GRADER_MODEL, "qwen-plus")

    def test_translation_model_is_replaced_for_main_agent_requests(self):
        with patch.object(config, "ChatOpenAI", CapturedChatOpenAI), patch.object(
            config, "LLM_MODEL", "qwen-mt-uni"
        ):
            llm = config.get_llm()

        self.assertEqual(llm.kwargs["model"], "qwen3.8-flash")

    def test_translation_model_is_replaced_for_rubric_requests(self):
        with patch.object(config, "ChatOpenAI", CapturedChatOpenAI), patch.object(
            config, "GRADER_MODEL", "qwen-mt-uni"
        ):
            grader = config.get_grader_llm()

        self.assertEqual(grader.kwargs["model"], "qwen-plus")
        self.assertEqual(grader.kwargs["extra_body"], {"enable_thinking": False})


if __name__ == "__main__":
    unittest.main()
