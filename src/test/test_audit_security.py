"""Regression checks for audit and log redaction boundaries."""

import json
import logging
import unittest
from io import StringIO

from src.agent.audit_contracts import OperationContext, build_audit_event
from src.agent.log_utils import JSONFormatter
from src.agent.tools.local_skill import _operation


class AuditSecurityTest(unittest.TestCase):
    def test_controlled_secrets_do_not_enter_structured_logs(self):
        stream = StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JSONFormatter())
        logger = logging.getLogger("audit-security-test")
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.info("request url=https://user:password@example.test/x?token=top-secret Authorization: Bearer abc123 path=C:/private/report.txt")
        record = json.loads(stream.getvalue())
        self.assertNotIn("top-secret", record["message"])
        self.assertNotIn("password", record["message"])
        self.assertNotIn("C:/private", record["message"])
        self.assertIn("[URL]", record["message"])

    def test_untrusted_audit_inputs_are_rejected_and_summary_is_fixed(self):
        context = OperationContext.create(None, None)
        with self.assertRaises(ValueError):
            build_audit_event(context, "run_failed", "failed", fields={"metadata": {"secret": "top-secret"}})
        event = build_audit_event(context, "run_failed", "failed", fields={"error_code": "skill_timeout", "next_action": "retry"})
        self.assertEqual(event.summary, "Skill 运行失败。")
        self.assertNotIn("top-secret", event.model_dump_json())

    def test_failed_operation_error_id_is_server_owned_and_bounded(self):
        operation = _operation(operation_type="local_executable_skill", status="failed", summary="失败", error_code="skill_timeout")
        self.assertRegex(operation["error_id"], r"^[a-f0-9]{32}$")
        self.assertNotIn("secret", str(operation))


if __name__ == "__main__":
    unittest.main()
