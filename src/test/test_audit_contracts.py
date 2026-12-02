"""Behavioral contracts for safe, correlated audit events."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError

from src.agent.audit_contracts import AuditEvent, OperationContext, build_audit_event, derive_operation_status
from src.agent.schema import SkillOperation


class AuditContractsTest(unittest.TestCase):
    def test_sequences_are_unique_across_threads_and_contexts_are_distinct(self):
        context = OperationContext.create(None, None)
        with ThreadPoolExecutor(max_workers=12) as pool:
            sequences = list(pool.map(lambda _: context.next_sequence(), range(500)))
        self.assertEqual(sorted(sequences), list(range(1, 501)))
        self.assertNotEqual(context.operation_id, OperationContext.create(None, None).operation_id)

    def test_event_is_generated_immutable_and_uses_fixed_summary(self):
        context = OperationContext.create(None, None)
        event = build_audit_event(context, "stage_started", "started", fields={})
        self.assertEqual(event.operation_id, context.operation_id)
        self.assertEqual(event.sequence, 1)
        self.assertEqual(event.summary, "开始暂存 Skill。")
        with self.assertRaises((FrozenInstanceError, ValueError)):
            event.summary = "changed"

    def test_unknown_values_and_untrusted_fields_are_rejected(self):
        context = OperationContext.create(None, None)
        for event_type, status, fields in [
            ("unknown", "started", {}), ("stage_started", "succeeded", {}),
            ("stage_started", "started", {"audit_id": "injected"}),
            ("stage_started", "started", {"summary": "secret"}),
            ("stage_started", "started", {"path": "C:/secret"}),
            ("stage_started", "started", {"metadata": {"url": "https://x/?token=secret"}}),
            ("stage_started", "started", {"skill_id": "x" * 9000}),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                build_audit_event(context, event_type, status, fields=fields)

    def test_incomplete_and_cleanup_failure_are_independent(self):
        context = OperationContext.create(None, None)
        start = build_audit_event(context, "run_requested", "started", fields={})
        self.assertEqual(derive_operation_status([start]), ("incomplete", "unknown"))
        done = build_audit_event(context, "run_succeeded", "succeeded", fields={})
        cleanup = build_audit_event(context, "cleanup_failed", "failed", fields={})
        self.assertEqual(derive_operation_status([start, done, cleanup]), ("succeeded", "failed"))

    def test_failed_operation_preserves_successful_execution_if_cleanup_failed(self):
        context = OperationContext.create(None, None)
        start = build_audit_event(context, "run_requested", "started", fields={})
        cleanup = build_audit_event(context, "cleanup_failed", "failed", fields={})
        result = build_audit_event(context, "run_failed", "failed", fields={"execution_status": "succeeded"})
        self.assertEqual(derive_operation_status([start, cleanup, result]), ("succeeded", "failed"))

    def test_old_skill_operation_remains_valid(self):
        old = {"operation_id": "old", "type": "local_package", "status": "failed", "summary": "失败"}
        self.assertEqual(SkillOperation.model_validate(old).operation_id, "old")

    def test_model_rejects_forged_summary_or_status(self):
        item = build_audit_event(OperationContext.create(None, None), "stage_started", "started", fields={})
        for field, value in (("summary", "secret free text"), ("status", "succeeded"), ("event_type", "unknown")):
            data = item.model_dump()
            data[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                AuditEvent.model_validate(data)

    def test_skill_reference_is_derived_from_validated_id_and_version(self):
        item = build_audit_event(OperationContext.create(None, None), "stage_succeeded", "succeeded", fields={"skill_id": "guide", "skill_version": "1.0"})
        self.assertEqual(item.skill_ref, "guide@1.0")
        self.assertEqual(item.model_dump()["skill_ref"], "guide@1.0")
        with self.assertRaises(ValueError):
            build_audit_event(OperationContext.create(None, None), "stage_succeeded", "succeeded", fields={"skill_ref": "secret"})

    def test_error_fields_are_bounded_codes_and_context_is_immutable(self):
        context = OperationContext.create("thread-1", None)
        event = build_audit_event(context, "run_failed", "failed", fields={
            "error_id": "error-123", "error_code": "skill_timeout", "diagnostic_code": "runtime_timeout",
            "next_action": "retry",
        })
        self.assertEqual(event.error_code, "skill_timeout")
        self.assertEqual(event.error_id, "error-123")
        self.assertIsNotNone(event.created_at.utcoffset())
        with self.assertRaises(AttributeError):
            context.thread_id = "other"
        for fields in ({"error_code": "SECRET"}, {"diagnostic_code": "mongodb://secret"},
                       {"next_action": "send_secret"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                build_audit_event(context, "run_failed", "failed", fields=fields)


if __name__ == "__main__":
    unittest.main()
