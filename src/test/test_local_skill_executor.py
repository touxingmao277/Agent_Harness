"""Unit tests for the dedicated, non-shell local Skill executor."""

import hashlib
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.execution_contracts import (
    LocalSkillExecutionManifest,
    LocalWebSearchRequest,
)


_PINNED_TEST_IMAGE = "python:3.11-slim@sha256:" + "a" * 64


def _hash_directory(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            relative = path.relative_to(root).as_posix().encode("utf-8")
            content = path.read_bytes()
            digest.update(len(relative).to_bytes(4, "big"))
            digest.update(relative)
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
    return digest.hexdigest()


class RecordingRuntime:
    supported_network_policies = {"public_web_v1"}

    def __init__(self, stdout: bytes = b'{"results":[],"warnings":[]}'):
        self.stdout = stdout
        self.requests = []
        self.health_checks = 0
        self.health_error = None

    async def check_health(self):
        from src.agent.skills.runtime_health import RuntimeHealth

        self.health_checks += 1
        return RuntimeHealth(self.health_error is None, self.health_error)

    async def run(self, request):
        self.requests.append(request)
        from src.agent.skills.local_executor import IsolatedRuntimeResult

        return IsolatedRuntimeResult(exit_code=0, stdout=self.stdout, stderr=b"")


class TestLocalSkillExecutor(unittest.IsolatedAsyncioTestCase):
    async def test_execution_result_exposes_separate_execution_and_cleanup_status(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            result = await LocalSkillExecutor(settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE), runtime=RecordingRuntime(), active_root=active_root).run(
                record=await self._record(active_root / "multi-search" / "1.0.0"), execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="bearing")
            )
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.execution_status, "succeeded")
        self.assertEqual(result.cleanup_status, "unknown")

    async def test_execution_exception_does_not_report_second_health_result(self):
        from src.agent.audit_contracts import OperationContext
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        class Writer:
            def __init__(self): self.events = []
            def submit(self, event): self.events.append(event); return True

        class FailingRuntime(RecordingRuntime):
            async def run(self, request):
                raise RuntimeError("execution failed")

        writer = Writer()
        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE), runtime=FailingRuntime(), active_root=active_root)
            with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
                result = await executor.run(record=await self._record(active_root / "multi-search" / "1.0.0"), execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="bearing"), audit_context=OperationContext.create(None, None))
        self.assertEqual(result.error_code, "sandbox_unavailable")
        self.assertEqual([(event.event_type, event.status) for event in writer.events], [("runtime_health_started", "started"), ("runtime_health_finished", "succeeded")])

    async def test_health_failure_produces_correlated_events_without_running_container(self):
        from src.agent.audit_contracts import OperationContext
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings
        class Writer:
            def __init__(self): self.events = []
            def submit(self, item): self.events.append(item); return True
        writer = Writer()
        context = OperationContext.create(None, None)
        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            runtime.health_error = "network_policy_unavailable"
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE), runtime=runtime, active_root=active_root)
            with patch("src.api_view.services.audit_service.get_active_writer", return_value=writer):
                result = await executor.run(record=await self._record(active_root / "multi-search" / "1.0.0"), execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="bearing"), audit_context=context)
        self.assertEqual(result.error_code, "network_policy_unavailable")
        self.assertEqual(runtime.requests, [])
        self.assertEqual([event.event_type for event in writer.events], ["runtime_health_started", "runtime_health_finished"])
        self.assertEqual(writer.events[-1].status, "failed")
        self.assertTrue(all(event.operation_id == context.operation_id for event in writer.events))

    def _manifest(self) -> LocalSkillExecutionManifest:
        return LocalSkillExecutionManifest.model_validate(
            {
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
            }
        )

    async def _record(self, root: Path) -> SkillRecord:
        root.mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "SKILL.md").write_text("---\nname: multi-search\n---\n")
        (root / "scripts" / "multi_search.py").write_text("print('{}')\n")
        return SkillRecord(
            skill_id="multi-search",
            version="1.0.0",
            source_url="https://example.test/multi-search.zip",
            content_hash=_hash_directory(root),
            status=SkillStatus.ACTIVE,
            storage_path=str(root / "SKILL.md"),
            execution_manifest=self._manifest().model_dump(mode="json"),
            execution_ready=True,
        )

    async def test_disabled_executor_never_calls_runtime(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=False, image=_PINNED_TEST_IMAGE),
                runtime=runtime,
                active_root=active_root,
            )
            result = await executor.run(
                record=await self._record(active_root / "multi-search" / "1.0.0"),
                execution_manifest=self._manifest(),
                input_data=LocalWebSearchRequest(query="轴承"),
            )

        self.assertEqual(result.error_code, "sandbox_unavailable")
        self.assertEqual(runtime.requests, [])
    async def test_executor_uses_fixed_argv_and_restricted_runtime_request(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE),
                runtime=runtime,
                active_root=active_root,
            )
            result = await executor.run(
                record=await self._record(active_root / "multi-search" / "1.0.0"),
                execution_manifest=self._manifest(),
                input_data=LocalWebSearchRequest(query="轴承"),
            )

        self.assertEqual(result.status, "succeeded")
        request = runtime.requests[0]
        self.assertEqual(request.argv, ("python", "-I", "-B", "/skill/scripts/multi_search.py"))
        self.assertTrue(request.read_only_root)
        self.assertTrue(request.read_only_skill)
        self.assertTrue(request.non_root)
        self.assertTrue(request.drop_all_capabilities)
        self.assertEqual(request.network_policy, "public_web_v1")
        self.assertEqual(request.image, _PINNED_TEST_IMAGE)
        self.assertEqual(request.memory_limit, "256m")
        self.assertEqual(request.nano_cpus, 500_000_000)
        self.assertEqual(request.pids_limit, 64)
        self.assertEqual(request.tmpfs_size, "16m")
        self.assertEqual(runtime.health_checks, 1)
        self.assertNotIn("bash", request.argv)
        self.assertNotIn("sh", request.argv)

    async def test_unhealthy_runtime_fails_before_execution_with_stable_code(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        for code in ("sandbox_unavailable", "network_policy_unavailable", "host:/private container-id"):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temp_dir:
                runtime = RecordingRuntime()
                runtime.health_error = code
                active_root = Path(temp_dir) / "active"
                executor = LocalSkillExecutor(
                    settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE),
                    runtime=runtime,
                    active_root=active_root,
                )
                result = await executor.run(
                    record=await self._record(active_root / "multi-search" / "1.0.0"),
                    execution_manifest=self._manifest(),
                    input_data=LocalWebSearchRequest(query="bearing"),
                )
                self.assertEqual(result.error_code, code if code == "network_policy_unavailable" else "sandbox_unavailable")
                self.assertEqual(runtime.requests, [])

    async def test_deployment_egress_and_fixed_resources_cannot_be_overridden(self):
        from dataclasses import replace
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(
                    enabled=True, image=_PINNED_TEST_IMAGE,
                    egress_network="erp-skill-private", egress_proxy_url="http://skill-egress-proxy:3128",
                ),
                runtime=runtime, active_root=active_root,
            )
            await executor.run(
                record=await self._record(active_root / "multi-search" / "1.0.0"),
                execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="bearing"),
            )
        request = runtime.requests[0]
        self.assertEqual(request.egress_network, "erp-skill-private")
        self.assertEqual(request.egress_proxy_url, "http://skill-egress-proxy:3128")
        with self.assertRaises(FrozenInstanceError):
            request.pids_limit = 999
        for field, value in (("pids_limit", 999), ("memory_limit", "9g"), ("non_root", False)):
            with self.subTest(field=field), self.assertRaises((TypeError, ValueError)):
                replace(request, **{field: value})

    async def test_integrity_mismatch_fails_before_runtime_execution(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            skill_root = active_root / "multi-search" / "1.0.0"
            record = await self._record(skill_root)
            (skill_root / "scripts" / "multi_search.py").write_text("print('tampered')\n")
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE),
                runtime=runtime,
                active_root=active_root,
            )
            result = await executor.run(
                record=record,
                execution_manifest=self._manifest(),
                input_data=LocalWebSearchRequest(query="轴承"),
            )

        self.assertEqual(result.error_code, "skill_integrity_mismatch")
        self.assertEqual(runtime.requests, [])

    async def test_integrity_check_error_fails_closed_before_runtime_execution(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE),
                runtime=runtime,
                active_root=active_root,
            )
            with patch("src.agent.skills.local_executor._hash_directory", side_effect=OSError("file vanished")):
                result = await executor.run(
                    record=await self._record(active_root / "multi-search" / "1.0.0"),
                    execution_manifest=self._manifest(),
                    input_data=LocalWebSearchRequest(query="轴承"),
                )

        self.assertEqual(result.error_code, "skill_integrity_mismatch")
        self.assertEqual(runtime.requests, [])

    async def test_unavailable_network_policy_fails_closed_before_execution(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            runtime.supported_network_policies = set()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image=_PINNED_TEST_IMAGE),
                runtime=runtime,
                active_root=active_root,
            )
            result = await executor.run(
                record=await self._record(active_root / "multi-search" / "1.0.0"),
                execution_manifest=self._manifest(),
                input_data=LocalWebSearchRequest(query="轴承"),
            )

        self.assertEqual(result.error_code, "network_policy_unavailable")
        self.assertEqual(runtime.requests, [])

    async def test_unpinned_runtime_image_fails_before_runtime_execution(self):
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings

        with tempfile.TemporaryDirectory() as temp_dir:
            runtime = RecordingRuntime()
            active_root = Path(temp_dir) / "active"
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image="python:3.11-slim"),
                runtime=runtime,
                active_root=active_root,
            )
            result = await executor.run(
                record=await self._record(active_root / "multi-search" / "1.0.0"),
                execution_manifest=self._manifest(),
                input_data=LocalWebSearchRequest(query="轴承"),
            )

        self.assertEqual(result.error_code, "sandbox_unavailable")
        self.assertEqual(runtime.requests, [])
