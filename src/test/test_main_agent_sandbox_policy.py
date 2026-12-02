"""Tests for the explicit shared-Agent sandbox fallback policy."""

import os
import unittest
from unittest.mock import patch

from src.agent.backends.sandbox_holder import get_sandbox, get_sandbox_state, set_sandbox, set_sandbox_state
from src.agent.config import allow_unsandboxed_fallback
from src.agent.main_agent import _create_unsandboxed_fallback


class MainAgentSandboxPolicyTest(unittest.TestCase):
    def tearDown(self):
        set_sandbox_state("unavailable")

    def test_fallback_is_disabled_by_default(self):
        stale_backend = object()
        set_sandbox(stale_backend)
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "sandbox_unavailable"):
                _create_unsandboxed_fallback(RuntimeError("docker down"))

        self.assertEqual(get_sandbox_state(), "unavailable")
        self.assertIsNone(get_sandbox())

    def test_explicit_fallback_selects_local_shell_and_marks_state(self):
        with patch.dict(os.environ, {"ALLOW_UNSANDBOXED_FALLBACK": "true"}, clear=True):
            with patch("src.agent.main_agent.LocalShellBackend") as local_shell:
                backend = _create_unsandboxed_fallback(RuntimeError("docker down"))

        local_shell.assert_called_once_with(virtual_mode=True)
        self.assertIs(backend, local_shell.return_value)
        self.assertEqual(get_sandbox_state(), "local_shell_unisolated")

    def test_invalid_fallback_configuration_fails_closed(self):
        with patch.dict(os.environ, {"ALLOW_UNSANDBOXED_FALLBACK": "maybe"}, clear=True):
            with self.assertRaises(ValueError):
                allow_unsandboxed_fallback()


if __name__ == "__main__":
    unittest.main()
