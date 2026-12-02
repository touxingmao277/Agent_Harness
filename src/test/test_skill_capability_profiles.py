"""Contracts for server-owned local Skill capability profiles."""

import unittest

from src.agent.skills.capability_profiles import (
    CapabilityProfile,
    resolve_capability_profile,
)


_INSTRUCTION_ONLY = """---
name: writing-guide
description: A safe writing guide.
---
# Writing Guide
"""

_STDLIB_EXECUTABLE = """---
name: accepted-web-search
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
# Search
"""


class TestSkillCapabilityProfiles(unittest.TestCase):
    def test_description_only_skill_is_loadable_but_not_executable(self):
        profile = resolve_capability_profile(_INSTRUCTION_ONLY, dependencies=[])

        self.assertEqual(profile.profile, CapabilityProfile.INSTRUCTION_ONLY_V1)
        self.assertTrue(profile.load_ready)
        self.assertFalse(profile.execution_ready)
        self.assertEqual(profile.error_code, "instruction_only")

    def test_existing_stdlib_execution_manifest_keeps_execution_capability(self):
        profile = resolve_capability_profile(_STDLIB_EXECUTABLE, dependencies=[])

        self.assertEqual(profile.profile, CapabilityProfile.PYTHON_STDLIB_JSON_V1)
        self.assertTrue(profile.load_ready)
        self.assertTrue(profile.execution_ready)
        self.assertIsNone(profile.error_code)

    def test_unknown_erp_agent_profile_is_rejected_instead_of_downgraded(self):
        unknown = _STDLIB_EXECUTABLE.replace("runtime: python_stdlib", "runtime: node")

        profile = resolve_capability_profile(unknown, dependencies=[])

        self.assertIsNone(profile.profile)
        self.assertFalse(profile.load_ready)
        self.assertFalse(profile.execution_ready)
        self.assertEqual(profile.error_code, "profile_unknown")


if __name__ == "__main__":
    unittest.main()
