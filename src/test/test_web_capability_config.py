"""网页与 Skill 能力配置测试：验证模式、提供方和边界值解析。"""

import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from src.agent import config


class TestWebCapabilityConfig(unittest.TestCase):
    def test_defaults_keep_new_capabilities_disabled(self):
        with patch.dict(config.os.environ, {}, clear=True):
            settings = config.get_web_capability_settings()

        self.assertEqual(settings.mode, "legacy")
        self.assertEqual(settings.search_provider, "legacy_dashscope")
        self.assertEqual(settings.fetch_provider, "guarded_http")
        self.assertFalse(settings.skill_registry_enabled)
        self.assertTrue(settings.preview_requires_confirmation)
        self.assertFalse(settings.local_skill_execution_enabled)
        self.assertEqual(settings.local_skill_runtime_image, "")
        self.assertEqual(settings.local_skill_timeout_seconds, 30)
        self.assertEqual(settings.local_skill_max_output_bytes, 200_000)
        self.assertEqual(settings.bocha_api_key, "")
        self.assertEqual(settings.search_timeout_seconds, 15)
        self.assertEqual(settings.search_max_results, 5)
        self.assertEqual(settings.official_domains, ())

    def test_invalid_mode_falls_back_to_legacy(self):
        with patch.dict(config.os.environ, {"WEB_CAPABILITY_MODE": "invalid"}, clear=True):
            settings = config.get_web_capability_settings()

        self.assertEqual(settings.mode, "legacy")

    def test_explicit_values_are_parsed(self):
        env = {
            "WEB_CAPABILITY_MODE": "v2",
            "WEB_SEARCH_PROVIDER": "fake_search",
            "WEB_FETCH_PROVIDER": "guarded_http",
            "SKILL_REGISTRY_ENABLED": "true",
            "SKILL_PREVIEW_REQUIRES_CONFIRMATION": "false",
            "WEB_FETCH_MAX_BYTES": "2048",
            "WEB_FETCH_MAX_REDIRECTS": "4",
            "LOCAL_SKILL_EXECUTION_ENABLED": "true",
            "LOCAL_SKILL_RUNTIME_IMAGE": "python:3.11-slim@sha256:test",
            "LOCAL_SKILL_TIMEOUT_SECONDS": "61",
            "LOCAL_SKILL_MAX_OUTPUT_BYTES": "500000",
            "BOCHA_API_KEY": "test-bocha-key",
            "WEB_SEARCH_TIMEOUT_SECONDS": "60",
            "WEB_SEARCH_MAX_RESULTS": "12",
            "WEB_OFFICIAL_DOMAINS": "deepseek.com, api-docs.deepseek.com.,deepseek.com",
        }
        with patch.dict(config.os.environ, env, clear=True):
            settings = config.get_web_capability_settings()

        self.assertEqual(settings.mode, "v2")
        self.assertEqual(settings.search_provider, "fake_search")
        self.assertEqual(settings.fetch_provider, "guarded_http")
        self.assertTrue(settings.skill_registry_enabled)
        self.assertFalse(settings.preview_requires_confirmation)
        self.assertEqual(settings.fetch_max_bytes, 2048)
        self.assertEqual(settings.fetch_max_redirects, 4)
        self.assertTrue(settings.local_skill_execution_enabled)
        self.assertEqual(settings.local_skill_runtime_image, "python:3.11-slim@sha256:test")
        self.assertEqual(settings.local_skill_timeout_seconds, 60)
        self.assertEqual(settings.local_skill_max_output_bytes, 200_000)
        self.assertEqual(settings.bocha_api_key, "test-bocha-key")
        self.assertEqual(settings.search_timeout_seconds, 60)
        self.assertEqual(settings.search_max_results, 10)
        self.assertEqual(settings.official_domains, ("deepseek.com", "api-docs.deepseek.com"))

class TestDockerRuntimeConfig(unittest.TestCase):
    VALID = {
        "LOCAL_SKILL_EXECUTION_ENABLED": "true",
        "LOCAL_SKILL_RUNTIME": "docker",
        "LOCAL_SKILL_RUNTIME_IMAGE": "python@sha256:" + "a" * 64,
        "LOCAL_SKILL_EGRESS_PROXY_IMAGE": "erp-skill-egress-proxy@sha256:" + "b" * 64,
        "LOCAL_SKILL_EGRESS_NETWORK": "erp-skill-private",
        "LOCAL_SKILL_EGRESS_UPLINK_NETWORK": "erp-skill-uplink",
        "LOCAL_SKILL_EGRESS_PROXY_URL": "http://skill-egress-proxy:3128",
        "LOCAL_SKILL_PROXY_HEALTH_URL": "http://skill-egress-proxy:3128/healthz",
    }

    def test_runtime_is_unavailable_by_default(self):
        with patch.dict(config.os.environ, {}, clear=True):
            settings = config.get_web_capability_settings()
        self.assertEqual(settings.local_skill_runtime, "unavailable")
        self.assertFalse(settings.local_skill_runtime_configured)

    def test_complete_immutable_configuration_is_ready(self):
        with patch.dict(config.os.environ, self.VALID, clear=True):
            settings = config.get_web_capability_settings()
        self.assertTrue(settings.local_skill_runtime_configured)
        self.assertEqual(settings.local_skill_runtime_config.image, self.VALID["LOCAL_SKILL_RUNTIME_IMAGE"])
        self.assertEqual(settings.local_skill_runtime_config.runtime, "docker")

    def test_invalid_or_incomplete_configuration_fails_closed(self):
        invalid = {
            "LOCAL_SKILL_EXECUTION_ENABLED": ["false"],
            "LOCAL_SKILL_RUNTIME": ["shell", "unavailable", ""],
            "LOCAL_SKILL_RUNTIME_IMAGE": ["python:3.13-slim", "python@sha256:bad", ""],
            "LOCAL_SKILL_EGRESS_PROXY_IMAGE": ["erp-skill-egress-proxy:latest", "proxy@sha256:bad", ""],
            "LOCAL_SKILL_EGRESS_NETWORK": ["", "bridge/unsafe", "x" * 129, "erp-skill-uplink"],
            "LOCAL_SKILL_EGRESS_UPLINK_NETWORK": ["", "bad name", "erp-skill-private"],
            "LOCAL_SKILL_EGRESS_PROXY_URL": ["", "https://skill-egress-proxy:3128", "http://user:pass@skill-egress-proxy:3128", "http://localhost:3128", "http://skill-egress-proxy:bad", "http://skill-egress-proxy:0", "http://skill-egress-proxy:3128/#fragment"],
            "LOCAL_SKILL_PROXY_HEALTH_URL": ["", "http://other/healthz", "http://user@skill-egress-proxy/healthz"],
        }
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    with patch.dict(config.os.environ, {**self.VALID, key: value}, clear=True):
                        self.assertFalse(config.get_web_capability_settings().local_skill_runtime_configured)


class TestLockedDependencyBuilderConfig(unittest.TestCase):
    def test_env_example_documents_disabled_locked_dependency_builder(self):
        project_root = Path(__file__).resolve().parents[2]
        template = (project_root / ".env.example").read_text(encoding="utf-8")

        self.assertIn("LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED=false", template)
        self.assertIn("LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE=", template)
        self.assertIn("LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE=", template)

    def test_builder_is_disabled_until_an_immutable_base_and_absolute_wheelhouse_are_set(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            wheelhouse = Path(temp_dir) / "wheelhouse"
            wheelhouse.mkdir()
            valid = {
                "LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED": "true",
                "LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE": "python@sha256:" + "a" * 64,
                "LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE": str(wheelhouse),
            }
            with patch.dict(config.os.environ, valid, clear=True):
                self.assertTrue(config.get_web_capability_settings().local_skill_locked_deps_builder_configured)
            for key, value in {
                "LOCAL_SKILL_LOCKED_DEPS_BUILDER_ENABLED": "false",
                "LOCAL_SKILL_LOCKED_DEPS_BASE_IMAGE": "python:3.13-slim",
                "LOCAL_SKILL_LOCKED_DEPS_WHEELHOUSE": "relative-wheelhouse",
            }.items():
                with self.subTest(key=key), patch.dict(config.os.environ, {**valid, key: value}, clear=True):
                    self.assertFalse(config.get_web_capability_settings().local_skill_locked_deps_builder_configured)


class TestLocalSkillTopologyConfig(unittest.TestCase):
    VALID = {
        "LOCAL_SKILL_TOPOLOGY_ENABLED": "true",
        "LOCAL_SKILL_TOPOLOGY_PROJECT": "erp-agent",
        "LOCAL_SKILL_TOPOLOGY_ID": "local-dev",
        "LOCAL_SKILL_EGRESS_PROXY_CONTAINER": "erp-skill-proxy",
        "LOCAL_SKILL_RUNTIME_IMAGE": "python@sha256:" + "a" * 64,
        "LOCAL_SKILL_EGRESS_PROXY_IMAGE": "erp-skill-egress-proxy@sha256:" + "b" * 64,
        "LOCAL_SKILL_EGRESS_NETWORK": "erp-skill-private",
        "LOCAL_SKILL_EGRESS_UPLINK_NETWORK": "erp-skill-egress-uplink",
        "LOCAL_SKILL_EGRESS_PROXY_URL": "http://skill-egress-proxy:3128",
        "LOCAL_SKILL_PROXY_HEALTH_URL": "http://skill-egress-proxy:3128/healthz",
    }

    def test_valid_enabled_topology_is_available(self):
        with patch.dict(config.os.environ, self.VALID, clear=True):
            settings = config.get_web_capability_settings()

        self.assertTrue(settings.local_skill_topology_configured)
        topology = settings.local_skill_topology_config
        self.assertEqual(topology.project, "erp-agent")
        self.assertEqual(topology.topology_id, "local-dev")
        self.assertEqual(topology.proxy_container, "erp-skill-proxy")
        self.assertEqual(topology.runtime_image, self.VALID["LOCAL_SKILL_RUNTIME_IMAGE"])

    def test_topology_is_disabled_by_default(self):
        with patch.dict(config.os.environ, {}, clear=True):
            topology = config.get_web_capability_settings().local_skill_topology_config

        self.assertFalse(topology.enabled)
        self.assertFalse(topology.configured)

    def test_topology_rejects_invalid_values(self):
        invalid = {
            "LOCAL_SKILL_RUNTIME_IMAGE": "python:3.13-slim",
            "LOCAL_SKILL_EGRESS_PROXY_IMAGE": "proxy@sha256:" + "z" * 64,
            "LOCAL_SKILL_TOPOLOGY_PROJECT": "Not A Slug",
            "LOCAL_SKILL_TOPOLOGY_ID": "contains whitespace",
            "LOCAL_SKILL_EGRESS_PROXY_CONTAINER": "proxy/unsafe",
            "LOCAL_SKILL_EGRESS_UPLINK_NETWORK": "erp-skill-private",
            "LOCAL_SKILL_EGRESS_PROXY_URL": "http://localhost:3128",
        }
        for key, value in invalid.items():
            with self.subTest(key=key):
                with patch.dict(config.os.environ, {**self.VALID, key: value}, clear=True):
                    self.assertFalse(config.get_web_capability_settings().local_skill_topology_configured)


if __name__ == "__main__":
    unittest.main()
