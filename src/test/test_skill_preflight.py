"""Preflight must require confirmation and use an isolated sandbox policy."""

import unittest

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.preflight import SkillPreflight


class FakeSandbox:
    def __init__(self):
        self.commands: list[str] = []

    def execute(self, command: str, **_kwargs):
        self.commands.append(command)
        return type("Result", (), {"exit_code": 0, "output": "OK"})()


class TestSkillPreflight(unittest.IsolatedAsyncioTestCase):
    async def test_preflight_requires_confirmation_before_creating_sandbox(self):
        created = []
        preflight = SkillPreflight(sandbox_factory=lambda _record: created.append(True))
        record = SkillRecord(
            skill_id="demo",
            version="1.0.0",
            source_url="https://example.test/demo.zip",
            content_hash="hash",
            status=SkillStatus.APPROVAL_PENDING,
        )

        result = await preflight.run(record, confirmed=False)

        self.assertFalse(result.passed)
        self.assertEqual(result.error_code, "confirmation_required")
        self.assertEqual(created, [])

    async def test_preflight_factory_receives_isolated_policy(self):
        captured = {}
        sandbox = FakeSandbox()

        def factory(_record, policy):
            captured["policy"] = policy
            return sandbox

        preflight = SkillPreflight(sandbox_factory=factory)
        record = SkillRecord(
            skill_id="demo",
            version="1.0.0",
            source_url="https://example.test/demo.zip",
            content_hash="hash",
            status=SkillStatus.APPROVAL_PENDING,
        )

        result = await preflight.run(record, confirmed=True)

        self.assertTrue(result.passed)
        self.assertEqual(captured["policy"].network_mode, "none")
        self.assertEqual(captured["policy"].mount_existing_skills, False)
