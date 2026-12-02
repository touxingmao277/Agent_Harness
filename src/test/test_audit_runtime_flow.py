"""Runtime request carries the operation identity across the worker boundary."""

import unittest
from pathlib import Path

from src.agent.audit_contracts import OperationContext
from src.agent.skills.local_executor import IsolatedRuntimeRequest


class RuntimeAuditFlowTest(unittest.TestCase):
    def test_completed_execution_and_failed_cleanup_have_independent_audit_status(self):
        from unittest.mock import patch
        from src.agent.audit_contracts import derive_operation_status
        from src.agent.skills.local_executor import LocalSkillExecutionResult
        from src.agent.tools.local_skill import _audit_run

        class Writer:
            def __init__(self): self.events = []
            def submit(self, event): self.events.append(event); return True

        @_audit_run
        def operation(*, _audit_context=None):
            _audit_context._runtime_requested = True
            _audit_context._execution_result = LocalSkillExecutionResult(status="failed", error_code="sandbox_unavailable", execution_status="succeeded", cleanup_status="failed")
            return "failed", {"skill_operation": {"status": "failed", "error_code": "sandbox_unavailable", "error_id": "a" * 32, "next_action": "configure_runtime"}}

        writer = Writer()
        with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
            _, artifact = operation()
        self.assertEqual(artifact["skill_operation"]["execution_status"], "succeeded")
        self.assertEqual(writer.events[-1].event_type, "run_failed")
        self.assertEqual(artifact["skill_operation"]["cleanup_status"], "failed")

    def test_failed_operation_has_server_owned_error_id_and_audit_safe_fields(self):
        from src.agent.tools.local_skill import _operation
        operation = _operation(operation_type="local_executable_skill", status="failed", summary="安全摘要", error_code="skill_timeout", next_action="retry")
        self.assertRegex(operation["error_id"], r"^[a-f0-9]{32}$")
        self.assertNotIn("secret", str(operation))

    def test_runtime_request_preserves_explicit_context(self):
        context = OperationContext.create("thread-1", None)
        request = IsolatedRuntimeRequest(
            image="image", argv=("python", "-I", "-B", "/skill/main.py"),
            skill_root=Path("."), input_json=b"{}", timeout_seconds=1,
            max_output_bytes=1024, network_policy="public_web_v1",
            egress_network="network", egress_proxy_url="http://proxy", audit_context=context,
        )
        self.assertIs(request.audit_context, context)
        self.assertEqual(request.audit_context.operation_id, context.operation_id)


if __name__ == "__main__":
    unittest.main()
