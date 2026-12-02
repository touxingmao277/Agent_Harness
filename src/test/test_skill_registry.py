"""Lifecycle tests for the trusted Skill registry."""

import unittest

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.preflight import PreflightResult
from src.agent.skills.registry import SkillRegistry


def record(skill_id: str, version: str, status: SkillStatus) -> SkillRecord:
    return SkillRecord(
        skill_id=skill_id,
        version=version,
        source_url=f"https://example.test/{skill_id}-{version}.zip",
        content_hash=f"hash-{version}",
        status=status,
    )


class TestSkillRegistry(unittest.IsolatedAsyncioTestCase):
    async def test_active_description_only_record_is_not_authorized_for_execution(self):
        registry = SkillRegistry()
        await registry.stage(record("web-search", "1.0.0", SkillStatus.VALIDATED))
        await registry.activate("web-search", "1.0.0")

        with self.assertRaises(KeyError):
            await registry.get_active_executable("web-search")

    async def test_only_active_execution_ready_record_is_authorized(self):
        registry = SkillRegistry()
        ready = record("web-search", "1.0.0", SkillStatus.VALIDATED).model_copy(
            update={
                "execution_ready": True,
                "execution_manifest": {"runtime": "python_stdlib"},
            }
        )
        await registry.stage(ready)
        await registry.activate("web-search", "1.0.0")

        executable = await registry.get_active_executable("web-search")

        self.assertEqual((executable.skill_id, executable.version), ("web-search", "1.0.0"))

    async def test_only_active_load_ready_record_is_authorized_for_instruction_loading(self):
        registry = SkillRegistry()
        loadable = record("writing-guide", "1.0.0", SkillStatus.VALIDATED).model_copy(
            update={"load_ready": True, "capability_profile": "instruction_only_v1"}
        )
        await registry.stage(loadable)
        await registry.activate("writing-guide", "1.0.0")

        authorized = await registry.get_active_loadable("writing-guide")

        self.assertEqual((authorized.skill_id, authorized.version), ("writing-guide", "1.0.0"))

    async def test_unloadable_active_skill_is_not_authorized_for_instruction_loading(self):
        registry = SkillRegistry()
        await registry.stage(record("writing-guide", "1.0.0", SkillStatus.VALIDATED))
        await registry.activate("writing-guide", "1.0.0")

        with self.assertRaises(KeyError):
            await registry.get_active_loadable("writing-guide")

    async def test_unapproved_skill_is_not_active(self):
        registry = SkillRegistry()
        await registry.stage(record("web-search", "1.0.0", SkillStatus.APPROVAL_PENDING))

        self.assertEqual(await registry.list_active(), [])

    async def test_failed_new_version_does_not_replace_old_active(self):
        registry = SkillRegistry()
        await registry.stage(record("web-search", "1.0.0", SkillStatus.VALIDATED))
        await registry.activate("web-search", "1.0.0")
        await registry.stage(record("web-search", "2.0.0", SkillStatus.APPROVAL_PENDING))
        await registry.mark_preflight(
            "web-search", "2.0.0", PreflightResult.failed("network denied")
        )

        active = await registry.list_active()

        self.assertEqual([(item.skill_id, item.version) for item in active], [("web-search", "1.0.0")])
