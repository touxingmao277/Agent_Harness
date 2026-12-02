"""Execution contracts for server-owned adapter overlays."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from src.agent.skills.contracts import SkillRecord, SkillStatus
from src.agent.skills.execution_contracts import LockedDependencyExecutionManifest, LocalWebSearchRequest
from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings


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


def _write_adapter(root: Path) -> tuple[str, str]:
    """Create the smallest complete, server-owned adapter directory."""

    from src.agent.skills.adapters.registry import hash_adapter_tree

    (root / "entry.py").write_text("print('{}')\n", encoding="utf-8")
    lock = b"example==1.0 --hash=sha256:" + b"a" * 64 + b"\n"
    (root / "requirements.lock").write_bytes(lock)
    metadata = {
        "adapter_id": root.parent.name,
        "adapter_version": root.name.removeprefix("v"),
        "source_url": "https://example.test/archive.zip",
        "source_revision": "v1",
        "source_package_sha256": "a" * 64,
        "adapter_files_sha256": "0" * 64,
        "profile": "python_locked_deps_json_v1",
        "entrypoint": "entry.py",
        "input_schema": "local_web_search_request_v1",
        "output_schema": "local_web_search_results_v1",
        "network_policy": "public_web_v1",
        "credential_policy": "none",
        "requirements_lock_sha256": hashlib.sha256(lock).hexdigest(),
        "license": "MIT",
    }
    (root / "adapter.json").write_text(json.dumps(metadata), encoding="utf-8")
    metadata["adapter_files_sha256"] = hash_adapter_tree(root)
    (root / "adapter.json").write_text(json.dumps(metadata), encoding="utf-8")
    return metadata["adapter_files_sha256"], hashlib.sha256(lock).hexdigest()


class RecordingRuntime:
    supported_network_policies = {"public_web_v1"}

    def __init__(self):
        self.requests = []
        self.health_calls = 0

    async def check_health(self):
        from src.agent.skills.runtime_health import RuntimeHealth

        self.health_calls += 1
        return RuntimeHealth(True)

    async def run(self, request):
        self.requests.append(request)
        from src.agent.skills.local_executor import IsolatedRuntimeResult

        return IsolatedRuntimeResult(0, b'{"results":[],"warnings":[]}', b"")


class TestAdapterExecution(unittest.IsolatedAsyncioTestCase):
    def _manifest(self) -> LockedDependencyExecutionManifest:
        return LockedDependencyExecutionManifest.model_validate({
            "kind": "local_executable", "protocol": "json_v1", "runtime": "python_locked_deps",
            "entrypoint": "entry.py", "input_schema": "local_web_search_request_v1",
            "output_schema": "local_web_search_results_v1", "timeout_seconds": 30,
            "max_output_bytes": 200000, "network_policy": "public_web_v1", "dependencies": ["example==1.0"],
        })

    async def test_adapter_execution_uses_server_owned_root_and_fixed_argv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            active_root = root / "active"
            skill_root = active_root / "public-search" / "1"
            skill_root.mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: public-search\n---\n", encoding="utf-8")
            adapter_root = root / "adapters" / "public-search" / "v1"
            adapter_root.mkdir(parents=True)
            adapter_hash, lock_hash = _write_adapter(adapter_root)
            runtime = RecordingRuntime()
            record = SkillRecord(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                content_hash=_hash_directory(skill_root), source_package_hash="a" * 64,
                adapter_hash=adapter_hash, adapter_ref="public-search@1",
                status=SkillStatus.ACTIVE, storage_path=str(skill_root / "SKILL.md"),
                capability_profile="python_locked_deps_json_v1", execution_ready=True,
                execution_manifest=self._manifest().model_dump(mode="json"), lockfile_hash=lock_hash,
                runtime_image_digest="sha256:" + "c" * 64,
            )
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image="python@sha256:" + "d" * 64),
                runtime=runtime, active_root=active_root, adapter_root=root / "adapters",
            )

            result = await executor.run(record=record, execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="example"))

        self.assertEqual(result.status, "succeeded")
        request = runtime.requests[0]
        self.assertEqual(request.argv, ("python", "-I", "-B", "/adapter/entry.py"))
        self.assertEqual(request.skill_root, skill_root)
        self.assertEqual(request.adapter_root, adapter_root)

    async def test_adapter_hash_mismatch_fails_before_runtime_health(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            active_root = root / "active"
            skill_root = active_root / "public-search" / "1"
            skill_root.mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: public-search\n---\n", encoding="utf-8")
            adapter_root = root / "adapters" / "public-search" / "v1"
            adapter_root.mkdir(parents=True)
            _write_adapter(adapter_root)
            (adapter_root / "entry.py").write_text("tampered\n", encoding="utf-8")
            runtime = RecordingRuntime()
            record = SkillRecord(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                content_hash=_hash_directory(skill_root), source_package_hash="a" * 64,
                adapter_hash="0" * 64, adapter_ref="public-search@1", status=SkillStatus.ACTIVE,
                storage_path=str(skill_root / "SKILL.md"), capability_profile="python_locked_deps_json_v1",
                execution_ready=True, execution_manifest=self._manifest().model_dump(mode="json"),
                lockfile_hash="b" * 64, runtime_image_digest="sha256:" + "c" * 64,
            )
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image="python@sha256:" + "d" * 64),
                runtime=runtime, active_root=active_root, adapter_root=root / "adapters",
            )
            result = await executor.run(record=record, execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="example"))

        self.assertEqual(result.error_code, "skill_integrity_mismatch")
        self.assertEqual(runtime.health_calls, 0)
        self.assertEqual(runtime.requests, [])

    async def test_adapter_lockfile_binding_mismatch_fails_before_runtime_health(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            active_root = root / "active"
            skill_root = active_root / "public-search" / "1"
            skill_root.mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: public-search\n---\n", encoding="utf-8")
            adapter_root = root / "adapters" / "public-search" / "v1"
            adapter_root.mkdir(parents=True)
            adapter_hash, _lock_hash = _write_adapter(adapter_root)
            runtime = RecordingRuntime()
            record = SkillRecord(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                content_hash=_hash_directory(skill_root), source_package_hash="a" * 64,
                adapter_hash=adapter_hash, adapter_ref="public-search@1", status=SkillStatus.ACTIVE,
                storage_path=str(skill_root / "SKILL.md"), capability_profile="python_locked_deps_json_v1",
                execution_ready=True, execution_manifest=self._manifest().model_dump(mode="json"),
                lockfile_hash="0" * 64, runtime_image_digest="sha256:" + "c" * 64,
            )
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image="python@sha256:" + "d" * 64),
                runtime=runtime, active_root=active_root, adapter_root=root / "adapters",
            )
            result = await executor.run(record=record, execution_manifest=self._manifest(), input_data=LocalWebSearchRequest(query="example"))

        self.assertEqual(result.error_code, "skill_integrity_mismatch")
        self.assertEqual(runtime.health_calls, 0)
        self.assertEqual(runtime.requests, [])


if __name__ == "__main__":
    unittest.main()
