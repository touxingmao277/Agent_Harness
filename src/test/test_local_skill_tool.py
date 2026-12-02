"""Structured tool results for local Skill lifecycle actions."""

import io
import asyncio
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import ToolMessage

from src.agent.config import LocalSkillRuntimeConfig
from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
from src.agent.skills.registry import SkillRegistry
from src.agent.tools import local_skill
from src.agent.tools.local_skill import activate_local_skill, load_local_skill, load_local_skill_resource, stage_local_skill
from src.agent.skills.docker_runtime import DockerIsolatedSkillRuntime
from src.agent.skills.execution_contracts import LocalWebSearchResults
from src.agent.skills.local_skill_loader import hash_skill_directory
from src.agent.skills.local_executor import LocalSkillExecutionResult, _hash_directory
from src.agent.skills.runtime_health import RuntimeHealth
from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.web.fetch_policy import WebFetchBlockedError


class TestLocalSkillTools(unittest.TestCase):
    @staticmethod
    def _settings(*, enabled: bool) -> SimpleNamespace:
        runtime_config = LocalSkillRuntimeConfig(
            runtime="docker",
            image=f"python@sha256:{'a' * 64}",
            egress_proxy_image=f"erp-skill-egress-proxy@sha256:{'b' * 64}",
            egress_network="erp-skill-private",
            egress_uplink_network="erp-skill-uplink",
            egress_proxy_url="http://skill-egress-proxy:3128",
            proxy_health_url="http://skill-egress-proxy:3128/healthz",
        )
        return SimpleNamespace(
            skill_registry_enabled=True,
            local_skill_execution_enabled=enabled,
            local_skill_runtime_image=runtime_config.image,
            local_skill_timeout_seconds=30,
            local_skill_max_output_bytes=200_000,
            local_skill_runtime_config=runtime_config,
            local_skill_runtime_configured=enabled and runtime_config.configured,
        )

    @staticmethod
    def _ready_record() -> SkillRecord:
        return SkillRecord(
            skill_id="multi-search",
            version="1.0.0",
            source_url="https://example.test/multi-search.zip",
            content_hash="test-hash",
            status=SkillStatus.ACTIVE,
            storage_path="/unreachable/in-tool-test/SKILL.md",
            execution_ready=True,
            execution_manifest={
                "kind": "local_executable",
                "protocol": "json_v1",
                "runtime": "python_stdlib",
                "entrypoint": "scripts/multi_search.py",
                "input_schema": "local_web_search_request_v1",
                "output_schema": "local_web_search_results_v1",
                "timeout_seconds": 30,
                "max_output_bytes": 200_000,
                "network_policy": "public_web_v1",
                "dependencies": [],
            },
        )

    def test_run_local_skill_is_disabled_by_default_without_registry_lookup(self):
        from src.agent.tools.local_skill import run_local_skill

        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=False)), patch.object(
            local_skill, "_skill_registry", side_effect=AssertionError("registry should not be queried")
        ):
            result = run_local_skill.invoke({
                "id": "call-run-disabled",
                "type": "tool_call",
                "args": {"skill_id": "multi-search", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "failed")
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "local_skill_execution_disabled")
        self.assertNotIn("web_evidence", result.artifact)

    def test_load_local_skill_returns_authorized_instruction_without_executing_code(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skills_root = Path(temp_dir)
            skill_root = skills_root / "active" / "writing-guide" / "1.0.0"
            skill_root.mkdir(parents=True)
            manifest = skill_root / "SKILL.md"
            manifest.write_text(
                "---\nname: writing-guide\n---\n# Writing Guide\nUse short paragraphs.",
                encoding="utf-8",
            )
            record = SkillRecord(
                skill_id="writing-guide",
                version="1.0.0",
                source_url="https://example.test/writing-guide.zip",
                content_hash=hash_skill_directory(skill_root),
                status=SkillStatus.ACTIVE,
                storage_path=str(manifest),
                capability_profile="instruction_only_v1",
                load_ready=True,
            )

            class LoadableRegistry:
                async def get_active_loadable(self, skill_id: str):
                    if skill_id != "writing-guide":
                        raise AssertionError("unexpected Skill ID")
                    return record

            with patch.object(local_skill, "SKILLS_DIR", skills_root), patch.object(
                local_skill, "get_web_capability_settings", return_value=self._settings(enabled=False)
            ), patch.object(local_skill, "_skill_registry", return_value=LoadableRegistry()):
                result = load_local_skill.invoke({
                    "id": "load-instruction-skill",
                    "type": "tool_call",
                    "args": {"skill_id": "writing-guide"},
                })

        self.assertEqual(result.artifact["skill_operation"]["status"], "loaded")
        self.assertEqual(result.artifact["skill_operation"]["type"], "local_instruction_skill")
        self.assertIn("<skill_content", result.content)
        self.assertIn("Use short paragraphs.", result.content)

    def test_load_local_skill_resource_rejects_path_escape_and_returns_structured_success(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            skills_root = Path(temp_dir)
            skill_root = skills_root / "active" / "writing-guide" / "1.0.0"
            (skill_root / "references").mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: writing-guide\n---\n# Guide", encoding="utf-8")
            (skill_root / "references" / "style.md").write_text("Use plain language.", encoding="utf-8")
            record = SkillRecord(
                skill_id="writing-guide",
                version="1.0.0",
                source_url="https://example.test/writing-guide.zip",
                content_hash=hash_skill_directory(skill_root),
                status=SkillStatus.ACTIVE,
                storage_path=str(skill_root / "SKILL.md"),
                capability_profile="instruction_only_v1",
                load_ready=True,
            )

            class LoadableRegistry:
                async def get_active_loadable(self, skill_id: str):
                    return record

            with patch.object(local_skill, "SKILLS_DIR", skills_root), patch.object(
                local_skill, "get_web_capability_settings", return_value=self._settings(enabled=False)
            ), patch.object(local_skill, "_skill_registry", return_value=LoadableRegistry()):
                success = load_local_skill_resource.invoke({
                    "id": "load-resource",
                    "type": "tool_call",
                    "args": {"skill_id": "writing-guide", "relative_path": "references/style.md"},
                })
                escaped = load_local_skill_resource.invoke({
                    "id": "load-resource-escape",
                    "type": "tool_call",
                    "args": {"skill_id": "writing-guide", "relative_path": "../SKILL.md"},
                })

        self.assertEqual(success.artifact["skill_operation"]["status"], "loaded")
        self.assertIn("Use plain language.", success.content)
        self.assertEqual(escaped.artifact["skill_operation"]["error_code"], "skill_resource_path_invalid")

    def test_configured_docker_runtime_is_selected_lazily_without_health_probe(self):
        settings = self._settings(enabled=True)
        with patch.object(local_skill, "get_web_capability_settings", return_value=settings), patch.object(
            local_skill, "LocalSkillRuntimeHealth", create=True
        ) as health_type:
            executor = local_skill._local_skill_executor()

        health_type.assert_not_called()
        self.assertIsInstance(executor._runtime, DockerIsolatedSkillRuntime)

    def test_unhealthy_proxy_returns_structured_failure_without_web_fallback(self):
        from src.agent.tools.local_skill import run_local_skill

        settings = self._settings(enabled=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_root = active_root / "multi-search" / "1.0.0"
            (skill_root / "scripts").mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("# Multi Search\n", encoding="utf-8")
            (skill_root / "scripts" / "multi_search.py").write_text("pass\n", encoding="utf-8")
            record = self._ready_record()
            record.storage_path = str(skill_root / "SKILL.md")
            record.content_hash = _hash_directory(skill_root)

            class ReadyRegistry:
                async def get_active_executable(self, skill_id: str):
                    if skill_id != "multi-search":
                        raise AssertionError("unexpected Skill ID")
                    return record

            with patch.object(local_skill, "SKILLS_DIR", Path(temp_dir)), patch.object(
                local_skill, "get_web_capability_settings", return_value=settings
            ), patch.object(local_skill, "_skill_registry", return_value=ReadyRegistry()), patch.object(
                local_skill,
                "DockerIsolatedSkillRuntime",
                create=True,
            ) as docker_runtime_type, patch("src.agent.tools.web_search.web_search") as web_search_mock:
                runtime = docker_runtime_type.return_value
                runtime.check_health = AsyncMock(return_value=RuntimeHealth(
                    False, "network_policy_unavailable", "unknown_private_peer"
                ))
                runtime.supported_network_policies = set()
                runtime.run = AsyncMock(side_effect=AssertionError("Skill container must not run after a failed health gate"))

                result = run_local_skill.invoke({
                    "id": "call-run-unhealthy",
                    "type": "tool_call",
                    "args": {"skill_id": "multi-search", "input_json": '{"query":"轴承"}'},
                })

        self.assertEqual(
            result.artifact["skill_operation"]["error_code"],
            "network_policy_unavailable",
        )
        self.assertEqual(result.artifact["skill_operation"]["next_action"], "configure_runtime")
        self.assertNotIn("unknown_private_peer", result.artifact["skill_operation"].values())
        self.assertNotIn("unknown_private_peer", result.content)
        self.assertNotIn("web_evidence", result.artifact)
        docker_runtime_type.assert_called_once_with(config=settings.local_skill_runtime_config)
        runtime.check_health.assert_awaited_once_with()
        runtime.run.assert_not_awaited()
        web_search_mock.assert_not_called()

    def test_run_local_skill_returns_no_evidence_for_empty_valid_result(self):
        from src.agent.tools.local_skill import run_local_skill

        record = self._ready_record()
        class ReadyRegistry:
            async def get_active_executable(self, skill_id: str):
                if skill_id != "multi-search":
                    raise AssertionError("unexpected Skill ID")
                return record

        registry = ReadyRegistry()

        class EmptyExecutor:
            async def run(self, **_kwargs):
                return LocalSkillExecutionResult(
                    status="succeeded",
                    output=LocalWebSearchResults(results=[], warnings=[]),
                    execution_status="succeeded", cleanup_status="failed",
                )

        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)), patch.object(
            local_skill, "_skill_registry", return_value=registry
        ), patch.object(local_skill, "_local_skill_executor", return_value=EmptyExecutor()):
            result = run_local_skill.invoke({
                "id": "call-run-empty",
                "type": "tool_call",
                "args": {"skill_id": "multi-search", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
        self.assertEqual(result.artifact["skill_operation"]["execution_status"], "succeeded")
        self.assertEqual(result.artifact["skill_operation"]["cleanup_status"], "failed")
        self.assertIn("未取得可验证来源", result.artifact["skill_operation"]["summary"])
        self.assertNotIn("web_evidence", result.artifact)

    def test_run_local_skill_parses_locked_profile_and_selects_only_recorded_image(self):
        from src.agent.tools.local_skill import run_local_skill

        record = self._ready_record()
        record.skill_id = "locked-search"
        record.capability_profile = "python_locked_deps_json_v1"
        record.runtime_image_digest = "sha256:" + "d" * 64
        record.lockfile_hash = "e" * 64
        record.execution_manifest = {
            "kind": "local_executable", "protocol": "json_v1", "runtime": "python_locked_deps",
            "entrypoint": "skill_entry.py", "input_schema": "local_web_search_request_v1",
            "output_schema": "local_web_search_results_v1", "timeout_seconds": 30,
            "max_output_bytes": 200_000, "network_policy": "public_web_v1",
            "dependencies": ["idna==3.10"],
        }

        class ReadyRegistry:
            async def get_active_executable(self, skill_id: str):
                if skill_id != "locked-search":
                    raise AssertionError("unexpected Skill ID")
                return record

        class ResultExecutor:
            async def run(self, **_kwargs):
                return LocalSkillExecutionResult(
                    status="succeeded", output=LocalWebSearchResults(results=[], warnings=[])
                )

        factory = Mock(return_value=ResultExecutor())
        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)), patch.object(
            local_skill, "_skill_registry", return_value=ReadyRegistry()
        ), patch.object(local_skill, "_local_skill_executor", factory):
            result = run_local_skill.invoke({
                "id": "call-run-locked", "type": "tool_call",
                "args": {"skill_id": "locked-search", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
        factory.assert_called_once_with(runtime_image="sha256:" + "d" * 64)

    def test_run_local_skill_rejects_skillhub_reference_without_fallback(self):
        from src.agent.tools.local_skill import run_local_skill

        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)), patch.object(
            local_skill, "_skill_registry", side_effect=AssertionError("SkillHub name must not query local registry")
        ):
            result = run_local_skill.invoke({
                "id": "call-run-skillhub",
                "type": "tool_call",
                "args": {"skill_id": "@zcwl/multi-search-engine", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["error_code"], "invalid_skill_id")

    def test_run_local_skill_maps_valid_sources_to_web_evidence(self):
        from src.agent.tools.local_skill import run_local_skill

        record = self._ready_record()

        class ReadyRegistry:
            async def get_active_executable(self, skill_id: str):
                if skill_id != "multi-search":
                    raise AssertionError("unexpected Skill ID")
                return record

        class ResultExecutor:
            async def run(self, **_kwargs):
                return LocalSkillExecutionResult(
                    status="succeeded",
                    output=LocalWebSearchResults.model_validate({
                        "results": [{
                            "title": "Official result",
                            "url": "https://example.com/search",
                            "snippet": "Verified result",
                        }],
                        "warnings": [],
                    }),
                )

        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)), patch.object(
            local_skill, "_skill_registry", return_value=ReadyRegistry()
        ), patch.object(local_skill, "_local_skill_executor", return_value=ResultExecutor()), patch.object(
            local_skill.FetchPolicy, "validate_url", return_value=object()
        ):
            result = run_local_skill.invoke({
                "id": "call-run-evidence",
                "type": "tool_call",
                "args": {"skill_id": "multi-search", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
        self.assertEqual(result.artifact["web_evidence"]["query"], "轴承")
        self.assertEqual(result.artifact["web_evidence"]["provider"], "local_skill:multi-search")
        self.assertEqual(result.artifact["web_evidence"]["intent"], "general")
        self.assertEqual(result.artifact["web_evidence"]["status"], "success")
        self.assertEqual(result.artifact["web_evidence"]["sources"][0]["url"], "https://example.com/search")
        self.assertIn("Official result", result.content)
        self.assertIn("https://example.com/search", result.content)
        self.assertIn("Verified result", result.content)

    def test_run_local_skill_returns_success_without_evidence_when_policy_filters_all_sources(self):
        from src.agent.tools.local_skill import run_local_skill

        record = self._ready_record()

        class ReadyRegistry:
            async def get_active_executable(self, skill_id: str):
                if skill_id != "multi-search":
                    raise AssertionError("unexpected Skill ID")
                return record

        class ResultExecutor:
            async def run(self, **_kwargs):
                return LocalSkillExecutionResult(
                    status="succeeded",
                    output=LocalWebSearchResults.model_validate({
                        "results": [{
                            "title": "Blocked result",
                            "url": "https://example.com/blocked",
                            "snippet": "This URL must not be exposed.",
                        }],
                        "warnings": [],
                    }),
                )

        with patch.object(local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)), patch.object(
            local_skill, "_skill_registry", return_value=ReadyRegistry()
        ), patch.object(local_skill, "_local_skill_executor", return_value=ResultExecutor()), patch.object(
            local_skill.FetchPolicy, "validate_url", side_effect=WebFetchBlockedError("blocked")
        ):
            result = run_local_skill.invoke({
                "id": "call-run-filtered-evidence",
                "type": "tool_call",
                "args": {"skill_id": "multi-search", "input_json": '{"query":"轴承"}'},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "succeeded")
        self.assertIn("未取得可验证来源", result.artifact["skill_operation"]["summary"])
        self.assertNotIn("web_evidence", result.artifact)
        self.assertNotIn("https://example.com/blocked", result.content)

    def test_invalid_url_returns_structured_failure_without_network(self):
        result = stage_local_skill.invoke({
            "id": "call-stage-local",
            "type": "tool_call",
            "args": {"url": "file:///tmp/skill.zip"},
        })

        self.assertIsInstance(result, ToolMessage)
        self.assertEqual(result.artifact["skill_operation"]["status"], "failed")
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "invalid_url")

    def test_cli_bootstrap_source_is_rejected_before_network_access(self):
        with patch.object(local_skill.httpx, "get", side_effect=AssertionError("network called")):
            result = stage_local_skill.invoke({
                "id": "call-stage-bootstrap",
                "type": "tool_call",
                "args": {"url": "https://skillhub.cn/install/skillhub.md"},
            })

        self.assertEqual(result.artifact["skill_operation"]["status"], "failed")
        self.assertEqual(result.artifact["skill_operation"]["error_code"], "non_package_source")

    def test_standard_zip_is_staged_disabled_with_normalized_manifest_path(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr(
                "multi-search/SKILL.md",
                "---\nname: multi-search\nversion: 1.0.0\n---\n# Multi Search\n",
            )
            package.writestr("multi-search/requirements.txt", "requests>=2.0\n")

        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            response = SimpleNamespace(
                status_code=200,
                content=archive.getvalue(),
                headers={"content-type": "application/zip"},
            )
            with patch.object(local_skill.httpx, "get", return_value=response), patch.object(
                local_skill, "_lifecycle_service", return_value=service
            ):
                result = stage_local_skill.invoke({
                    "id": "call-stage-zip",
                    "type": "tool_call",
                    "args": {"url": "https://example.test/multi-search.zip"},
                })

            self.assertEqual(result.artifact["skill_operation"]["status"], "installed_disabled")
            self.assertTrue((Path(temp_dir) / "staging" / "multi-search" / "1.0.0" / "SKILL.md").is_file())
            self.assertEqual(
                (Path(temp_dir) / "staging" / "multi-search" / "1.0.0" / "requirements.txt").read_text(),
                "requests>=2.0\n",
            )

    def test_activation_reports_confirmation_then_marks_agent_for_next_session_refresh(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            asyncio.run(service.stage(
                skill_id="multi-search",
                version="1.0.0",
                source_url="https://example.test/multi-search.zip",
                package_bytes=b"package",
                files={"SKILL.md": b"---\nname: multi-search\n---\n# Multi Search\n"},
            ))
            with patch.object(local_skill, "_lifecycle_service", return_value=service), patch(
                "src.api_view.agent_loader.agent_loader.mark_skill_registry_changed"
            ) as mark_registry_changed:
                needs_confirmation = activate_local_skill.invoke({
                    "id": "call-activate-skill",
                    "type": "tool_call",
                    "args": {"skill_id": "multi-search", "version": "1.0.0", "confirmed": False},
                })
                active = activate_local_skill.invoke({
                    "id": "call-activate-skill-confirmed",
                    "type": "tool_call",
                    "args": {"skill_id": "multi-search", "version": "1.0.0", "confirmed": True},
                })

        self.assertEqual(needs_confirmation.artifact["skill_operation"]["status"], "preflight_failed")
        self.assertEqual(needs_confirmation.artifact["skill_operation"]["next_action"], "confirm_preflight")
        self.assertEqual(active.artifact["skill_operation"]["status"], "active")
        mark_registry_changed.assert_called_once_with()

    def test_stage_then_activate_uses_loop_isolated_registry_sessions(self):
        """Lifecycle tool calls must not reuse Motor state across asyncio.run loops."""

        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr(
                "accepted-web-search/SKILL.md",
                """---
name: accepted-web-search
version: 1.0.0
erp_agent:
  kind: local_executable
  protocol: json_v1
  runtime: python_stdlib
  entrypoint: scripts/search.py
  input_schema: local_web_search_request_v1
  output_schema: local_web_search_results_v1
  timeout_seconds: 30
  max_output_bytes: 200000
  network_policy: public_web_v1
  dependencies: []
---
# Acceptance fixture
""",
            )
            package.writestr("accepted-web-search/scripts/search.py", "print('{}')\n")

        records: dict[tuple[str, str], dict] = {}

        class LoopBoundCollection:
            def __init__(self) -> None:
                self._loop = None

            def _check_loop(self) -> None:
                loop = asyncio.get_running_loop()
                if self._loop is None:
                    self._loop = loop
                elif self._loop is not loop:
                    raise RuntimeError("Future attached to a different loop")

            async def update_one(self, selector, update, upsert=False):
                self._check_loop()
                key = selector["skill_id"], selector["version"]
                records[key] = dict(update["$set"])

            async def find_one(self, selector):
                self._check_loop()
                item = records.get((selector["skill_id"], selector["version"]))
                return None if item is None else dict(item)

        shared_collection = LoopBoundCollection()

        def isolated_registry() -> SkillRegistry:
            # Each new registry collection observes the same persisted
            # records, just as separate Mongo clients observe one database.
            return SkillRegistry(LoopBoundCollection())

        response = SimpleNamespace(
            status_code=200,
            content=archive.getvalue(),
            headers={"content-type": "application/zip"},
        )
        database = SimpleNamespace(skill_registry=shared_collection)

        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            local_skill, "SKILLS_DIR", Path(temp_dir)
        ), patch.object(
            local_skill.httpx, "get", return_value=response
        ), patch.object(
            local_skill, "get_web_capability_settings", return_value=self._settings(enabled=True)
        ), patch.object(
            local_skill, "_skill_registry", side_effect=isolated_registry
        ) as registry_factory, patch(
            "src.api_view.web_config.get_db", return_value=database
        ), patch(
            "src.api_view.agent_loader.agent_loader.mark_skill_registry_changed"
        ):
            staged = stage_local_skill.invoke({
                "id": "stage-loop-isolated",
                "type": "tool_call",
                "args": {
                    "url": "https://example.test/accepted-web-search.zip",
                    "skill_name": "accepted-web-search",
                },
            })
            activated = activate_local_skill.invoke({
                "id": "activate-loop-isolated",
                "type": "tool_call",
                "args": {
                    "skill_id": "accepted-web-search",
                    "version": "1.0.0",
                    "confirmed": True,
                },
            })

        self.assertEqual(staged.artifact["skill_operation"]["status"], "installed_disabled")
        self.assertEqual(activated.artifact["skill_operation"]["status"], "active")
        self.assertGreaterEqual(registry_factory.call_count, 2)
