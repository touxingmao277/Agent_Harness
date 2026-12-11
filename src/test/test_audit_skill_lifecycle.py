"""操作关联逻辑不得改变 Skill 授权结果。"""

import unittest
import asyncio
import tempfile
import io
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.agent.tools import local_skill


class LifecycleAuditTest(unittest.TestCase):
    def test_shared_audit_submission_preserves_allowed_fields_and_thread(self):
        from src.agent.audit_contracts import OperationContext

        class Writer:
            def __init__(self):
                self.events = []

            def submit(self, item):
                self.events.append(item)
                return True

        writer = Writer()
        context = OperationContext.create("thread-audit", None)
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            local_skill._submit_audit_event(
                context,
                "run_failed",
                "failed",
                {"error_code": "agent_internal_error"},
            )

        self.assertEqual(len(writer.events), 1)
        self.assertEqual(writer.events[0].thread_id, "thread-audit")
        self.assertEqual(writer.events[0].error_code, "agent_internal_error")

    def test_successful_stage_records_verified_package_identity(self):
        from types import SimpleNamespace
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("guide/SKILL.md", "---\nname: guide\nversion: 1.0.0\n---\n# Guide\n")
        response = SimpleNamespace(status_code=200, content=package.getvalue(), headers={"content-type": "application/zip"})
        with tempfile.TemporaryDirectory() as directory:
            service = LocalSkillLifecycleService(skills_root=Path(directory), registry=SkillRegistry(), preflight=StaticSkillPreflight(), registry_enabled=True)
            with patch.object(local_skill, "_lifecycle_service", return_value=service), patch.object(local_skill.httpx, "get", return_value=response), patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
                result = local_skill.stage_local_skill.invoke({"id": "stage", "type": "tool_call", "args": {"url": "https://example.test/guide.zip"}})
        self.assertEqual(writer.events[-1].skill_ref, "guide@1.0.0")
        self.assertIsNotNone(writer.events[-1].source_package_hash)
        self.assertEqual(writer.events[-1].operation_id, result.artifact["skill_operation"]["operation_id"])

    def test_activation_missing_skill_has_failure_event(self):
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        with tempfile.TemporaryDirectory() as directory:
            service = LocalSkillLifecycleService(skills_root=Path(directory), registry=SkillRegistry(), preflight=StaticSkillPreflight(), registry_enabled=True)
            with patch.object(local_skill, "_lifecycle_service", return_value=service), patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
                result = local_skill.activate_local_skill.invoke({"id": "missing", "type": "tool_call", "args": {"skill_id": "missing", "version": "1", "confirmed": True}})
        self.assertEqual([e.event_type for e in writer.events], ["activation_started", "activation_failed"])
        self.assertEqual(writer.events[-1].operation_id, result.artifact["skill_operation"]["operation_id"])
        self.assertEqual(writer.events[-1].error_id, result.artifact["skill_operation"]["error_id"])

    def test_activation_preflight_events_share_operation_id(self):
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        with tempfile.TemporaryDirectory() as directory:
            service = LocalSkillLifecycleService(skills_root=Path(directory), registry=SkillRegistry(), preflight=StaticSkillPreflight(), registry_enabled=True)
            asyncio.run(service.stage(skill_id="guide", version="1", source_url="https://example.test/guide", package_bytes=b"package", files={"SKILL.md": b"---\nname: guide\n---\n# Guide\n"}))
            with patch.object(local_skill, "_lifecycle_service", return_value=service), patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
                result = local_skill.activate_local_skill.invoke({"id": "activation", "type": "tool_call", "args": {"skill_id": "guide", "version": "1", "confirmed": False}})
        self.assertEqual([e.event_type for e in writer.events], ["activation_started", "preflight_started", "preflight_failed", "activation_failed"])
        self.assertEqual({e.operation_id for e in writer.events}, {result.artifact["skill_operation"]["operation_id"]})
        self.assertEqual(writer.events[1].skill_ref, "guide@1")
        self.assertIsNotNone(writer.events[1].source_package_hash)

    def test_rejected_stage_correlates_events_and_result_without_leaking_url(self):
        class Writer:
            def __init__(self):
                self.events = []

            def submit(self, item):
                self.events.append(item)
                return True

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            result = local_skill.stage_local_skill.invoke({
                "id": "audit-stage", "type": "tool_call",
                "args": {"url": "file:///secret/token"},
            })
        self.assertEqual([item.event_type for item in writer.events], ["stage_started", "stage_failed"])
        self.assertEqual({item.operation_id for item in writer.events}, {result.artifact["skill_operation"]["operation_id"]})
        self.assertNotIn("secret", str(writer.events))
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "invalid_url")
        self.assertEqual(writer.events[-1].error_id, result.artifact["skill_operation"]["error_id"])

    def test_audit_failure_does_not_change_stage_result(self):
        class Writer:
            def submit(self, item):
                raise RuntimeError("unavailable")
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=Writer()):
            result = local_skill.stage_local_skill.invoke({
                "id": "audit-stage-failure", "type": "tool_call",
                "args": {"url": "file:///secret"},
            })
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "invalid_url")

    def test_invalid_load_and_resource_requests_are_correlated(self):
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            load = local_skill.load_local_skill.invoke({"id": "l", "type": "tool_call", "args": {"skill_id": "../bad"}})
            resource = local_skill.load_local_skill_resource.invoke({"id": "r", "type": "tool_call", "args": {"skill_id": "../bad", "relative_path": "secret"}})
        self.assertEqual([e.event_type for e in writer.events], ["instruction_load_started", "instruction_load_failed", "resource_read_started", "resource_read_failed"])
        self.assertEqual(writer.events[0].operation_id, load.artifact["skill_operation"]["operation_id"])
        self.assertEqual(writer.events[1].error_id, load.artifact["skill_operation"]["error_id"])
        self.assertEqual(writer.events[2].operation_id, resource.artifact["skill_operation"]["operation_id"])
        self.assertNotEqual(writer.events[0].operation_id, writer.events[2].operation_id)

    def test_chat_config_propagates_thread_and_failure_fields(self):
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            result = local_skill.load_local_skill.invoke(
                {"id": "l", "type": "tool_call", "args": {"skill_id": "not-enabled"}},
                {"configurable": {"thread_id": "thread-audit-1"}},
            )

        failure = writer.events[-1]
        self.assertEqual(failure.thread_id, "thread-audit-1")
        self.assertEqual(failure.error_code, "skill_registry_disabled")
        self.assertEqual(failure.next_action, "enable_skill_registry")
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "skill_registry_disabled")

    def test_tool_config_carries_thread_id_across_manual_thread(self):
        from concurrent.futures import ThreadPoolExecutor
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(local_skill.load_local_skill.invoke,
                    {"id": "l", "type": "tool_call", "args": {"skill_id": "not-enabled"}},
                    {"configurable": {"thread_id": "thread-explicit"}}).result()
        self.assertEqual({event.thread_id for event in writer.events}, {"thread-explicit"})
        self.assertEqual(writer.events[-1].operation_id, result.artifact["skill_operation"]["operation_id"])

    def test_unrecognized_failure_fields_do_not_discard_audit_event(self):
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True

        @local_skill._audit_lifecycle("instruction_load_started", {"loaded"})
        def operation():
            return "failed", {"skill_operation": {"status": "failed", "error_id": "a" * 32,
                "error_code": "skill_content_hash_mismatch", "next_action": "restage_skill"}}

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            operation()
        self.assertEqual([event.event_type for event in writer.events], ["instruction_load_started", "instruction_load_failed"])
        self.assertEqual(writer.events[-1].error_id, "a" * 32)
        self.assertEqual(writer.events[-1].error_code, "skill_content_hash_mismatch")
        self.assertEqual(writer.events[-1].next_action, "restage_skill")

    def test_unknown_failure_code_keeps_safe_audit_identifiers(self):
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True

        @local_skill._audit_lifecycle("instruction_load_started", {"loaded"})
        def operation():
            return "failed", {"skill_operation": {"status": "failed", "error_id": "b" * 32,
                "error_code": "unapproved-user-controlled-value", "next_action": "none"}}

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            operation()
        self.assertEqual([event.event_type for event in writer.events], ["instruction_load_started", "instruction_load_failed"])
        self.assertEqual(writer.events[-1].error_id, "b" * 32)
        self.assertIsNone(writer.events[-1].error_code)

    def test_invalid_run_is_rejected_with_matching_operation_id(self):
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer), patch.object(local_skill, "_local_skill_executor", side_effect=AssertionError("must not create runtime")):
            result = local_skill.run_local_skill.invoke({"id": "run", "type": "tool_call", "args": {"skill_id": "../bad", "input_json": "{}"}})
        self.assertEqual([e.event_type for e in writer.events], ["run_requested", "run_rejected"])
        self.assertEqual({e.operation_id for e in writer.events}, {result.artifact["skill_operation"]["operation_id"]})
        self.assertEqual(writer.events[-1].error_id, result.artifact["skill_operation"]["error_id"])
        self.assertEqual(writer.events[-1].error_code, "invalid_skill_id")


if __name__ == "__main__":
    unittest.main()
