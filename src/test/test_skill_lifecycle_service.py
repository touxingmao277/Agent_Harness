"""Lifecycle tests for staged local Skill packages."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
from src.agent.skills.preflight import PreflightResult
from src.agent.skills.registry import SkillRegistry


class PassingPreflight:
    async def run(self, _record, *, confirmed):
        if not confirmed:
            return PreflightResult.failed("确认后才能预检", error_code="confirmation_required")
        return PreflightResult(passed=True, summary="预检通过")


class TestLocalSkillLifecycleService(unittest.IsolatedAsyncioTestCase):
    async def test_supported_local_execution_manifest_becomes_execution_ready(self):
        skill_markdown = b'''---
name: multi-search
version: "1.0.0"
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: python_stdlib
  entrypoint: scripts/multi_search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---
# Multi Search
'''
        with tempfile.TemporaryDirectory() as temp_dir:
            registry = SkillRegistry()
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=registry,
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="multi-search",
                version="1.0.0",
                source_url="https://example.test/multi-search.zip",
                package_bytes=b"standard-library-package",
                files={
                    "SKILL.md": skill_markdown,
                    "scripts/multi_search.py": b"print('{}')\n",
                },
            )

            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertTrue(operation.record.execution_ready)
        self.assertEqual(operation.record.execution_manifest["entrypoint"], "scripts/multi_search.py")

    async def test_description_only_skill_is_active_but_not_execution_ready(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry = SkillRegistry()
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=registry,
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="description-only",
                version="1.0.0",
                source_url="https://example.test/description-only.zip",
                package_bytes=b"description-only-package",
                files={"SKILL.md": b"---\nname: description-only\n---\n# Description only\n"},
            )

            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertFalse(operation.record.execution_ready)
        self.assertTrue(operation.record.load_ready)
        self.assertEqual(operation.record.capability_profile, "instruction_only_v1")
        self.assertEqual(operation.record.execution_error_code, "instruction_only")

    async def test_unknown_execution_profile_is_not_activated(self):
        skill_markdown = b'''---
name: unsupported-runtime
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: node
  entrypoint: scripts/search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---
# Unsupported Runtime
'''
        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="unsupported-runtime",
                version="1.0.0",
                source_url="https://example.test/unsupported-runtime.zip",
                package_bytes=b"unsupported-runtime-package",
                files={"SKILL.md": skill_markdown, "scripts/search.py": b"print('{}')\n"},
            )

            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "preflight_failed")
        self.assertEqual(operation.error_code, "profile_unknown")
        self.assertFalse(operation.record.load_ready)

    async def test_stage_keeps_package_disabled_and_outside_active_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=PassingPreflight(),
                registry_enabled=True,
            )

            record = await service.stage(
                skill_id="multi-search",
                version="1.0.0",
                source_url="https://example.test/multi-search.zip",
                package_bytes=b"package",
                files={"SKILL.md": b"---\nname: multi-search\n---\n# Multi Search\n"},
            )

            self.assertEqual(record.status.value, "installed_disabled")
            self.assertTrue((Path(temp_dir) / "staging" / "multi-search" / "1.0.0" / "SKILL.md").is_file())
            self.assertFalse((Path(temp_dir) / "active" / "multi-search" / "1.0.0" / "SKILL.md").exists())
            self.assertEqual(record.content_hash, hashlib.sha256(b"package").hexdigest())
            self.assertEqual(record.source_package_hash, hashlib.sha256(b"package").hexdigest())

    async def test_stage_persists_license_metadata_without_treating_it_as_authorization(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir), registry=SkillRegistry(),
                preflight=PassingPreflight(), registry_enabled=True,
            )
            record = await service.stage(
                skill_id="licensed-skill", version="1.0.0",
                source_url="https://example.test/licensed-skill.zip", package_bytes=b"package",
                files={"SKILL.md": b"---\nname: licensed-skill\n---\n"}, license="MIT",
            )

        self.assertEqual(record.license, "MIT")
        self.assertFalse(record.execution_ready)

    async def test_activate_requires_enabled_registry_and_confirmed_preflight(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            disabled_service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=PassingPreflight(),
                registry_enabled=False,
            )
            record = await disabled_service.stage(
                skill_id="multi-search",
                version="1.0.0",
                source_url="https://example.test/multi-search.zip",
                package_bytes=b"package",
                files={"SKILL.md": b"---\nname: multi-search\n---\n# Multi Search\n"},
            )
            disabled = await disabled_service.activate(record.skill_id, record.version, confirmed=True)
            self.assertEqual(disabled.status, "registry_disabled")

            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=PassingPreflight(),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="price-search",
                version="1.0.0",
                source_url="https://example.test/price-search.zip",
                package_bytes=b"package-2",
                files={"SKILL.md": b"---\nname: price-search\n---\n# Price Search\n"},
            )
            operation = await service.activate(record.skill_id, record.version, confirmed=True)

            self.assertEqual(operation.status, "active")
            self.assertTrue((Path(temp_dir) / "active" / "price-search" / "1.0.0" / "SKILL.md").is_file())
            self.assertEqual(
                [(item.skill_id, item.version) for item in await service.registry.list_active()],
                [("price-search", "1.0.0")],
            )
