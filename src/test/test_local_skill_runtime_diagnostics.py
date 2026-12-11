"""本地 Skill 运行时诊断测试：验证配置摘要不泄露敏感信息。"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.agent.config import LocalSkillRuntimeConfig


class TestLocalSkillRuntimeDiagnostics(unittest.TestCase):
    def test_diagnostic_summary_exposes_only_safe_configuration_status(self):
        from src.agent.config import get_local_skill_runtime_diagnostics

        config = LocalSkillRuntimeConfig(
            runtime="docker",
            image="python@sha256:" + "a" * 64,
            egress_proxy_image="erp-skill-egress-proxy@sha256:" + "b" * 64,
            egress_network="private-secret-name",
            egress_uplink_network="uplink-secret-name",
            egress_proxy_url="http://skill-egress-proxy:3128",
            proxy_health_url="http://skill-egress-proxy:3128/healthz",
        )
        settings = SimpleNamespace(
            local_skill_execution_enabled=True,
            skill_registry_enabled=True,
            local_skill_runtime_config=config,
        )

        with patch("src.agent.config.get_web_capability_settings", return_value=settings):
            summary = get_local_skill_runtime_diagnostics()

        self.assertTrue(summary["execution_enabled"])
        self.assertTrue(summary["registry_enabled"])
        self.assertTrue(summary["runtime_configured"])
        self.assertTrue(summary["runtime_image_pinned"])
        self.assertTrue(summary["proxy_image_pinned"])
        self.assertNotIn("private-secret-name", repr(summary))
        self.assertNotIn("uplink-secret-name", repr(summary))
        self.assertNotIn("python@sha256", repr(summary))


if __name__ == "__main__":
    unittest.main()
