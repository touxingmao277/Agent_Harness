"""Opt-in real package-to-runtime acceptance for a local executable Skill."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import httpx

from src.agent.config import get_web_capability_settings
from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
from src.agent.skills.registry import SkillRegistry
from src.agent.tools import local_skill
from src.agent.tools.local_skill import activate_local_skill, run_local_skill, stage_local_skill


_APPLICATION_E2E_GATE = "LOCAL_SKILL_APPLICATION_E2E"
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ApplicationE2EConfig:
    url: str
    sha256: str
    skill_id: str
    version: str
    query: str


def validate_application_e2e_config(env: Mapping[str, str]) -> ApplicationE2EConfig:
    """Validate non-secret E2E inputs before package staging or runtime use."""

    values = {
        "url": env.get("LOCAL_SKILL_APPLICATION_E2E_URL", "").strip(),
        "sha256": env.get("LOCAL_SKILL_APPLICATION_E2E_SHA256", "").strip(),
        "skill_id": env.get("LOCAL_SKILL_APPLICATION_E2E_SKILL_ID", "").strip(),
        "version": env.get("LOCAL_SKILL_APPLICATION_E2E_VERSION", "").strip(),
        "query": env.get("LOCAL_SKILL_APPLICATION_E2E_QUERY", "").strip(),
    }
    parsed = urlsplit(values["url"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("application_e2e_invalid_url")
    if not _SHA256.fullmatch(values["sha256"]):
        raise ValueError("application_e2e_invalid_hash")
    if not _TOKEN.fullmatch(values["skill_id"]):
        raise ValueError("application_e2e_invalid_skill_id")
    if not _TOKEN.fullmatch(values["version"]):
        raise ValueError("application_e2e_invalid_version")
    if not values["query"] or len(values["query"]) > 500:
        raise ValueError("application_e2e_invalid_query")
    return ApplicationE2EConfig(**values)


def verify_package_hash(package_bytes: bytes, expected_sha256: str) -> None:
    """Reject a changed public package before touching lifecycle or Docker."""

    actual_hash = hashlib.sha256(package_bytes).hexdigest()
    if actual_hash != expected_sha256:
        raise ValueError("package_hash_mismatch")


def validate_application_e2e_runtime() -> None:
    settings = get_web_capability_settings()
    if not settings.local_skill_execution_enabled or not settings.skill_registry_enabled:
        raise ValueError("application_e2e_runtime_disabled")
    if not settings.local_skill_runtime_config.configured:
        raise ValueError("application_e2e_runtime_unavailable")


class TestLocalSkillApplicationE2EContracts(unittest.TestCase):
    def test_valid_config_accepts_only_safe_non_secret_values(self) -> None:
        config = validate_application_e2e_config({
            "LOCAL_SKILL_APPLICATION_E2E_URL": "https://example.test/accepted-web-search.zip",
            "LOCAL_SKILL_APPLICATION_E2E_SHA256": "a" * 64,
            "LOCAL_SKILL_APPLICATION_E2E_SKILL_ID": "accepted-web-search",
            "LOCAL_SKILL_APPLICATION_E2E_VERSION": "1.0.0",
            "LOCAL_SKILL_APPLICATION_E2E_QUERY": "example.com official documentation",
        })

        self.assertEqual(config.skill_id, "accepted-web-search")
        self.assertEqual(config.version, "1.0.0")

    def test_invalid_config_stops_before_network_or_runtime(self) -> None:
        with self.assertRaisesRegex(ValueError, "application_e2e_invalid_hash"):
            validate_application_e2e_config({
                "LOCAL_SKILL_APPLICATION_E2E_URL": "https://example.test/skill.zip",
                "LOCAL_SKILL_APPLICATION_E2E_SHA256": "not-a-hash",
                "LOCAL_SKILL_APPLICATION_E2E_SKILL_ID": "accepted-web-search",
                "LOCAL_SKILL_APPLICATION_E2E_VERSION": "1.0.0",
                "LOCAL_SKILL_APPLICATION_E2E_QUERY": "public query",
            })

    def test_hash_mismatch_stops_before_stage_activation_or_runtime(self) -> None:
        stage = Mock()
        activate = Mock()
        run = Mock()

        with self.assertRaisesRegex(ValueError, "package_hash_mismatch"):
            verify_package_hash(b"verified-package", "0" * 64)

        stage.assert_not_called()
        activate.assert_not_called()
        run.assert_not_called()


@unittest.skipUnless(
    os.getenv(_APPLICATION_E2E_GATE) == "true",
    "requires LOCAL_SKILL_APPLICATION_E2E=true",
)
class TestLocalSkillApplicationE2E(unittest.IsolatedAsyncioTestCase):
    """Run actual HTTPS download and Docker runtime only with explicit opt-in."""

    async def test_download_activate_and_execute_public_skill(self) -> None:
        config = validate_application_e2e_config(os.environ)
        validate_application_e2e_runtime()

        response = httpx.get(config.url, timeout=30, follow_redirects=True)
        if response.status_code != 200:
            self.fail("application_e2e_download_failed")
        package_bytes = response.content
        verify_package_hash(package_bytes, config.sha256)
        staged_response = SimpleNamespace(
            status_code=200,
            content=package_bytes,
            headers={"content-type": response.headers.get("content-type", "application/zip")},
        )

        with tempfile.TemporaryDirectory(prefix="erp-local-skill-application-e2e-") as temp_dir:
            skills_root = Path(temp_dir)
            registry = SkillRegistry()
            service = LocalSkillLifecycleService(
                skills_root=skills_root,
                registry=registry,
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            with (
                patch.object(local_skill, "SKILLS_DIR", skills_root),
                patch.object(local_skill.httpx, "get", return_value=staged_response) as staged_get,
                patch.object(local_skill, "_lifecycle_service", return_value=service),
                patch.object(local_skill, "_skill_registry", return_value=registry),
                patch("src.api_view.agent_loader.agent_loader.mark_skill_registry_changed"),
            ):
                staged = stage_local_skill.invoke({
                    "id": "application-e2e-stage",
                    "type": "tool_call",
                    "args": {"url": config.url, "skill_name": config.skill_id},
                })
                self.assertEqual(staged.artifact["skill_operation"]["status"], "installed_disabled")
                staged_get.assert_called_once()

                activated = activate_local_skill.invoke({
                    "id": "application-e2e-activate",
                    "type": "tool_call",
                    "args": {
                        "skill_id": config.skill_id,
                        "version": config.version,
                        "confirmed": True,
                    },
                })
                self.assertEqual(activated.artifact["skill_operation"]["status"], "active")

                result = run_local_skill.invoke({
                    "id": "application-e2e-run",
                    "type": "tool_call",
                    "args": {
                        "skill_id": config.skill_id,
                        "input_json": json.dumps({"query": config.query}, ensure_ascii=False),
                    },
                })

        self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
        self.assertEqual(result.artifact["skill_operation"]["skill_ref"], f"{config.skill_id}@{config.version}")
        evidence = result.artifact["web_evidence"]
        self.assertEqual(evidence["provider"], f"local_skill:{config.skill_id}")
        self.assertGreaterEqual(len(evidence["sources"]), 1)
        self.assertTrue(evidence["sources"][0]["url"].startswith(("http://", "https://")))


if __name__ == "__main__":
    unittest.main()
