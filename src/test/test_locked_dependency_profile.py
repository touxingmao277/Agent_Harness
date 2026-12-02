"""Contracts for the locked-dependency Local Skill execution profile."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
from src.agent.skills.local_executor import _hash_directory
from src.agent.skills.registry import SkillRegistry


_LOCKED_MANIFEST = """profile: python_locked_deps_json_v1
protocol: json_v1
entrypoint: skill_entry.py
input_schema: local_web_search_request_v1
output_schema: local_web_search_results_v1
timeout_seconds: 30
network_policy: public_web_v1
dependencies:
  lockfile: requirements.lock
  hashes: required
"""

_LOCKED_REQUIREMENTS = (
    "idna==3.10 --hash=sha256:"
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n"
)
_WHEEL_REQUIREMENTS = (
    "idna==3.10 --hash=sha256:"
    "ba59926159d2aa256eb8739b8da7e2b574b960e1202c6d624cbe981cef996c91\n"
)


class TestLockedDependencyProfile(unittest.TestCase):
    def test_locked_profile_accepts_hash_pinned_wheel_only_bundle(self):
        from src.agent.skills.dependency_builder import parse_locked_dependency_bundle

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
            (root / "requirements.lock").write_bytes(_LOCKED_REQUIREMENTS.encode("utf-8"))
            (root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")

            bundle = parse_locked_dependency_bundle(root)

        self.assertEqual(bundle.manifest.entrypoint, "skill_entry.py")
        self.assertEqual(bundle.manifest.profile, "python_locked_deps_json_v1")
        self.assertEqual(
            bundle.lockfile_hash,
            hashlib.sha256(_LOCKED_REQUIREMENTS.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(bundle.requirements, ("idna==3.10",))

    def test_locked_profile_rejects_unhashed_or_dynamic_dependency_inputs(self):
        from src.agent.skills.dependency_builder import LockedDependencyValidationError, parse_locked_dependency_bundle

        invalid_requirements = (
            "requests>=2.0\n",
            "idna==3.10\n",
            "--extra-index-url https://untrusted.example/simple\n",
            "idna @ https://example.test/idna.whl --hash=sha256:"
            "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n",
        )
        for requirements in invalid_requirements:
            with self.subTest(requirements=requirements), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                (root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
                (root / "requirements.lock").write_text(requirements, encoding="utf-8")
                (root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")

                with self.assertRaisesRegex(LockedDependencyValidationError, "locked_dependencies_invalid"):
                    parse_locked_dependency_bundle(root)

    def test_locked_profile_rejects_package_build_scripts_before_building(self):
        from src.agent.skills.dependency_builder import LockedDependencyValidationError, parse_locked_dependency_bundle

        for prohibited_file in ("setup.py", "pyproject.toml", "install.sh"):
            with self.subTest(prohibited_file=prohibited_file), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                (root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
                (root / "requirements.lock").write_bytes(_LOCKED_REQUIREMENTS.encode("utf-8"))
                (root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")
                (root / prohibited_file).write_text("not executed", encoding="utf-8")

                with self.assertRaisesRegex(LockedDependencyValidationError, "package_build_script_forbidden"):
                    parse_locked_dependency_bundle(root)


class TestLockedDependencyLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_locked_profile_only_becomes_executable_after_builder_returns_immutable_image(self):
        from src.agent.skills.dependency_builder import LockedDependencyBuildArtifact

        class RecordingBuilder:
            async def build(self, *, skill_root, bundle, package_hash):
                self.skill_root = skill_root
                self.bundle = bundle
                self.package_hash = package_hash
                return LockedDependencyBuildArtifact(
                    runtime_image_digest="sha256:" + "b" * 64,
                    lockfile_hash=bundle.lockfile_hash,
                )

        with tempfile.TemporaryDirectory() as temp_dir:
            builder = RecordingBuilder()
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=StaticSkillPreflight(dependency_builder=builder),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="locked-search",
                version="1.0.0",
                source_url="https://example.test/locked-search.zip",
                package_bytes=b"immutable-source-package",
                files={
                    "SKILL.md": b"---\nname: locked-search\n---\n# Locked Search\n",
                    "erp_agent.yaml": _LOCKED_MANIFEST.encode("utf-8"),
                    "requirements.lock": _LOCKED_REQUIREMENTS.encode("utf-8"),
                    "skill_entry.py": b"print('{}')\n",
                },
            )

            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertEqual(operation.record.capability_profile, "python_locked_deps_json_v1")
        self.assertTrue(operation.record.execution_ready)
        self.assertEqual(operation.record.lockfile_hash, hashlib.sha256(_LOCKED_REQUIREMENTS.encode("utf-8")).hexdigest())
        self.assertEqual(operation.record.runtime_image_digest, "sha256:" + "b" * 64)
        self.assertEqual(builder.bundle.manifest.entrypoint, "skill_entry.py")

    async def test_locked_profile_is_rejected_when_no_builder_is_configured(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            service = LocalSkillLifecycleService(
                skills_root=Path(temp_dir),
                registry=SkillRegistry(),
                preflight=StaticSkillPreflight(),
                registry_enabled=True,
            )
            record = await service.stage(
                skill_id="locked-search",
                version="1.0.0",
                source_url="https://example.test/locked-search.zip",
                package_bytes=b"immutable-source-package",
                files={
                    "SKILL.md": b"---\nname: locked-search\n---\n# Locked Search\n",
                    "erp_agent.yaml": _LOCKED_MANIFEST.encode("utf-8"),
                    "requirements.lock": _LOCKED_REQUIREMENTS.encode("utf-8"),
                    "skill_entry.py": b"print('{}')\n",
                },
            )

            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "preflight_failed")
        self.assertEqual(operation.error_code, "dependency_builder_unavailable")


class TestDockerLockedDependencyBuilder(unittest.IsolatedAsyncioTestCase):
    async def test_builder_only_copies_matching_wheels_and_uses_fixed_offline_dockerfile(self):
        from src.agent.skills.dependency_builder import (
            DockerLockedDependencyBuilder,
            LockedDependencyBuildConfig,
            parse_locked_dependency_bundle,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "skill"
            wheelhouse = Path(temp_dir) / "wheelhouse"
            root.mkdir()
            wheelhouse.mkdir()
            (root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
            (root / "requirements.lock").write_bytes(_WHEEL_REQUIREMENTS.encode("utf-8"))
            (root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")
            (wheelhouse / "idna-3.10-py3-none-any.whl").write_bytes(b"wheel")
            (wheelhouse / "unrelated-1.0-py3-none-any.whl").write_bytes(b"wheel")
            image = SimpleNamespace(id="sha256:" + "c" * 64)
            captured = {}

            def build(**kwargs):
                context = Path(kwargs["path"])
                captured["dockerfile"] = (context / "Dockerfile").read_text(encoding="utf-8")
                captured["matching_wheel"] = (context / "wheelhouse" / "idna-3.10-py3-none-any.whl").is_file()
                captured["unrelated_wheel"] = (context / "wheelhouse" / "unrelated-1.0-py3-none-any.whl").exists()
                return image, []

            client = SimpleNamespace(images=SimpleNamespace(build=Mock(side_effect=build), get=Mock()), close=Mock())
            builder = DockerLockedDependencyBuilder(
                config=LockedDependencyBuildConfig(
                    enabled=True,
                    base_image="python@sha256:" + "a" * 64,
                    wheelhouse=wheelhouse,
                ),
                client_factory=Mock(return_value=client),
            )

            artifact = await builder.build(
                skill_root=root,
                bundle=parse_locked_dependency_bundle(root),
                package_hash="b" * 64,
            )

        self.assertEqual(artifact.runtime_image_digest, "sha256:" + "c" * 64)
        kwargs = client.images.build.call_args.kwargs
        self.assertEqual(kwargs["buildargs"], {"BASE_IMAGE": "python@sha256:" + "a" * 64})
        self.assertEqual(kwargs["network_mode"], "none")
        self.assertFalse(kwargs["pull"])
        self.assertTrue(kwargs["forcerm"])
        dockerfile = captured["dockerfile"]
        self.assertIn("--no-index", dockerfile)
        self.assertIn("--only-binary=:all:", dockerfile)
        self.assertIn("--require-hashes", dockerfile)
        self.assertNotIn("pip install .", dockerfile)
        self.assertTrue(captured["matching_wheel"])
        self.assertFalse(captured["unrelated_wheel"])

    async def test_builder_fails_without_an_exact_wheel_before_docker_build(self):
        from src.agent.skills.dependency_builder import (
            DockerLockedDependencyBuilder,
            LockedDependencyBuildConfig,
            LockedDependencyValidationError,
            parse_locked_dependency_bundle,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "skill"
            wheelhouse = Path(temp_dir) / "wheelhouse"
            root.mkdir()
            wheelhouse.mkdir()
            (root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
            (root / "requirements.lock").write_bytes(_WHEEL_REQUIREMENTS.encode("utf-8"))
            (root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")
            (wheelhouse / "idna-3.10-py3-none-any.whl").write_bytes(b"wrong wheel")
            client = SimpleNamespace(images=SimpleNamespace(build=Mock()), close=Mock())
            builder = DockerLockedDependencyBuilder(
                config=LockedDependencyBuildConfig(
                    enabled=True,
                    base_image="python@sha256:" + "a" * 64,
                    wheelhouse=wheelhouse,
                ),
                client_factory=Mock(return_value=client),
            )

            with self.assertRaisesRegex(LockedDependencyValidationError, "wheelhouse_artifact_missing"):
                await builder.build(
                    skill_root=root,
                    bundle=parse_locked_dependency_bundle(root),
                    package_hash="b" * 64,
                )

        client.images.build.assert_not_called()


class TestLockedDependencyExecution(unittest.IsolatedAsyncioTestCase):
    async def test_locked_profile_uses_only_its_built_image_and_fixed_python_argv(self):
        from src.agent.skills.execution_contracts import LockedDependencyExecutionManifest
        from src.agent.skills.local_executor import (
            IsolatedRuntimeResult,
            LocalSkillExecutor,
            LocalSkillRuntimeSettings,
        )
        from src.agent.skills.contracts import SkillRecord, SkillStatus

        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_root = active_root / "locked-search" / "1.0.0"
            skill_root.mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: locked-search\n---\n", encoding="utf-8")
            (skill_root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
            (skill_root / "requirements.lock").write_bytes(_LOCKED_REQUIREMENTS.encode("utf-8"))
            (skill_root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")
            manifest = LockedDependencyExecutionManifest.model_validate({
                "kind": "local_executable",
                "protocol": "json_v1",
                "runtime": "python_locked_deps",
                "entrypoint": "skill_entry.py",
                "input_schema": "local_web_search_request_v1",
                "output_schema": "local_web_search_results_v1",
                "timeout_seconds": 30,
                "max_output_bytes": 200000,
                "network_policy": "public_web_v1",
                "dependencies": ["idna==3.10"],
            })
            record = SkillRecord(
                skill_id="locked-search",
                version="1.0.0",
                source_url="https://example.test/locked-search.zip",
                content_hash=_hash_directory(skill_root),
                status=SkillStatus.ACTIVE,
                storage_path=str(skill_root / "SKILL.md"),
                capability_profile="python_locked_deps_json_v1",
                execution_ready=True,
                execution_manifest=manifest.model_dump(mode="json"),
                lockfile_hash=hashlib.sha256(_LOCKED_REQUIREMENTS.encode("utf-8")).hexdigest(),
                runtime_image_digest="sha256:" + "d" * 64,
            )
            runtime = SimpleNamespace(
                supported_network_policies={"public_web_v1"},
                check_health=AsyncMock(return_value=SimpleNamespace(available=True, error_code=None)),
                run=AsyncMock(return_value=IsolatedRuntimeResult(0, b'{"results":[],"warnings":[]}', b"")),
            )
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(
                    enabled=True,
                    image="python@sha256:" + "a" * 64,
                    egress_network="erp-skill-private",
                    egress_proxy_url="http://skill-egress-proxy:3128",
                ),
                runtime=runtime,
                active_root=active_root,
            )
            self.assertIsNotNone(executor._validated_skill_root(record, manifest))
            from src.agent.skills.dependency_builder import parse_locked_dependency_bundle
            bundle = parse_locked_dependency_bundle(skill_root)
            self.assertEqual(bundle.lockfile_hash, record.lockfile_hash)
            self.assertEqual(tuple(bundle.requirements), tuple(manifest.dependencies))
            self.assertEqual(bundle.manifest.entrypoint, manifest.entrypoint)
            self.assertEqual(executor._execution_image(record, manifest, skill_root), "sha256:" + "d" * 64)

            result = await executor.run(
                record=record,
                execution_manifest=manifest,
                input_data=SimpleNamespace(model_dump=lambda mode: {"query": "example"}),
            )

        self.assertEqual(result.status, "succeeded", result.error_code)
        request = runtime.run.await_args.args[0]
        self.assertEqual(request.image, "sha256:" + "d" * 64)
        self.assertEqual(request.argv, ("python", "-I", "-B", "/skill/skill_entry.py"))

    async def test_locked_profile_refuses_modified_lockfile_before_runtime_health_or_container(self):
        from src.agent.skills.execution_contracts import LockedDependencyExecutionManifest
        from src.agent.skills.local_executor import LocalSkillExecutor, LocalSkillRuntimeSettings
        from src.agent.skills.contracts import SkillRecord, SkillStatus

        with tempfile.TemporaryDirectory() as temp_dir:
            active_root = Path(temp_dir) / "active"
            skill_root = active_root / "locked-search" / "1.0.0"
            skill_root.mkdir(parents=True)
            (skill_root / "SKILL.md").write_text("---\nname: locked-search\n---\n", encoding="utf-8")
            (skill_root / "erp_agent.yaml").write_text(_LOCKED_MANIFEST, encoding="utf-8")
            (skill_root / "requirements.lock").write_bytes(_LOCKED_REQUIREMENTS.encode("utf-8"))
            (skill_root / "skill_entry.py").write_text("print('{}')\n", encoding="utf-8")
            original_hash = _hash_directory(skill_root)
            (skill_root / "requirements.lock").write_text("tampered==1.0 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
            manifest = LockedDependencyExecutionManifest.model_validate({
                "kind": "local_executable", "protocol": "json_v1", "runtime": "python_locked_deps",
                "entrypoint": "skill_entry.py", "input_schema": "local_web_search_request_v1",
                "output_schema": "local_web_search_results_v1", "timeout_seconds": 30,
                "max_output_bytes": 200000, "network_policy": "public_web_v1", "dependencies": ["idna==3.10"],
            })
            record = SkillRecord(
                skill_id="locked-search", version="1.0.0", source_url="https://example.test/locked-search.zip",
                content_hash=original_hash, status=SkillStatus.ACTIVE,
                storage_path=str(skill_root / "SKILL.md"), capability_profile="python_locked_deps_json_v1",
                execution_ready=True, execution_manifest=manifest.model_dump(mode="json"),
                lockfile_hash=hashlib.sha256(_LOCKED_REQUIREMENTS.encode("utf-8")).hexdigest(),
                runtime_image_digest="sha256:" + "d" * 64,
            )
            runtime = SimpleNamespace(
                supported_network_policies={"public_web_v1"},
                check_health=AsyncMock(), run=AsyncMock(),
            )
            executor = LocalSkillExecutor(
                settings=LocalSkillRuntimeSettings(enabled=True, image="python@sha256:" + "a" * 64),
                runtime=runtime,
                active_root=active_root,
            )

            result = await executor.run(
                record=record,
                execution_manifest=manifest,
                input_data=SimpleNamespace(model_dump=lambda mode: {"query": "example"}),
            )

        self.assertEqual(result.error_code, "skill_integrity_mismatch")
        runtime.check_health.assert_not_awaited()
        runtime.run.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
