"""Contracts for server-owned Local Skill execution adapters."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path


def _write_adapter(root: Path, *, source_hash: str = "a" * 64) -> Path:
    from src.agent.skills.adapters.registry import hash_adapter_tree

    adapter_root = root / "public-web-search" / "v1"
    adapter_root.mkdir(parents=True)
    (adapter_root / "entry.py").write_text("print('{}')\n", encoding="utf-8")
    lock = b"example==1.0 --hash=sha256:" + b"b" * 64 + b"\n"
    (adapter_root / "requirements.lock").write_bytes(lock)
    (adapter_root / "adapter.json").write_text(
        json.dumps(
            {
                "adapter_id": "public-web-search",
                "adapter_version": "1",
                "source_url": "https://example.test/archive.zip",
                "source_revision": "v1.0.0",
                "source_package_sha256": source_hash,
                "adapter_files_sha256": "0" * 64,
                "profile": "python_locked_deps_json_v1",
                "entrypoint": "entry.py",
                "input_schema": "local_web_search_request_v1",
                "output_schema": "local_web_search_results_v1",
                "network_policy": "public_web_v1",
                "credential_policy": "none",
                "requirements_lock_sha256": hashlib.sha256(lock).hexdigest(),
                "license": "MIT",
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    metadata = json.loads((adapter_root / "adapter.json").read_text(encoding="utf-8"))
    metadata["adapter_files_sha256"] = hash_adapter_tree(adapter_root)
    (adapter_root / "adapter.json").write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
    return adapter_root


class TestAdapterRegistry(unittest.TestCase):
    def test_resolves_only_exact_source_url_and_archive_hash(self):
        from src.agent.skills.adapters.registry import AdapterRegistry

        with tempfile.TemporaryDirectory() as temp_dir:
            _write_adapter(Path(temp_dir))
            registry = AdapterRegistry(Path(temp_dir))

            record = registry.resolve("https://example.test/archive.zip", "a" * 64)

            self.assertIsNotNone(record)
            self.assertEqual(record.ref, "public-web-search@1")
            self.assertIsNone(registry.resolve("https://example.test/archive.zip", "c" * 64))
            self.assertIsNone(registry.resolve("https://example.test/other.zip", "a" * 64))

    def test_rejects_adapter_when_declared_tree_hash_does_not_match_files(self):
        from src.agent.skills.adapters.registry import AdapterRegistry

        with tempfile.TemporaryDirectory() as temp_dir:
            adapter_root = _write_adapter(Path(temp_dir))
            metadata = json.loads((adapter_root / "adapter.json").read_text(encoding="utf-8"))
            metadata["adapter_files_sha256"] = "0" * 64
            (adapter_root / "adapter.json").write_text(json.dumps(metadata), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "adapter_hash_mismatch"):
                AdapterRegistry(Path(temp_dir)).resolve("https://example.test/archive.zip", "a" * 64)

    def test_rejects_traversal_or_extra_adapter_metadata(self):
        from src.agent.skills.adapters.registry import AdapterRegistry

        with tempfile.TemporaryDirectory() as temp_dir:
            adapter_root = _write_adapter(Path(temp_dir))
            metadata = json.loads((adapter_root / "adapter.json").read_text(encoding="utf-8"))
            metadata["entrypoint"] = "../escape.py"
            metadata["unexpected"] = "must reject"
            (adapter_root / "adapter.json").write_text(json.dumps(metadata), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "adapter_metadata_invalid"):
                AdapterRegistry(Path(temp_dir)).resolve("https://example.test/archive.zip", "a" * 64)

    def test_rejects_symlink_directory_inside_adapter_tree(self):
        from src.agent.skills.adapters.registry import hash_adapter_tree

        with tempfile.TemporaryDirectory() as temp_dir:
            adapter_root = _write_adapter(Path(temp_dir))
            outside = Path(temp_dir) / "outside"
            outside.mkdir()
            (outside / "unexpected.py").write_text("not part of adapter\n", encoding="utf-8")
            link = adapter_root / "linked"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"symlink creation unavailable: {exc}")

            with self.assertRaisesRegex(ValueError, "adapter_tree_invalid"):
                hash_adapter_tree(adapter_root)


class TestAdapterLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_exact_adapter_can_build_public_package_without_package_manifest(self):
        from src.agent.skills.adapters.registry import AdapterRegistry
        from src.agent.skills.dependency_builder import LockedDependencyBuildArtifact
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry

        class Builder:
            async def build(self, *, skill_root, bundle, package_hash):
                self.skill_root = skill_root
                self.bundle = bundle
                self.package_hash = package_hash
                return LockedDependencyBuildArtifact("sha256:" + "c" * 64, bundle.lockfile_hash)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            adapter_root = root / "adapters"
            package_bytes = b"fixed-public-archive"
            _write_adapter(adapter_root, source_hash=hashlib.sha256(package_bytes).hexdigest())
            builder = Builder()
            service = LocalSkillLifecycleService(
                skills_root=root / "skills", registry=SkillRegistry(), registry_enabled=True,
                preflight=StaticSkillPreflight(
                    dependency_builder=builder, adapter_registry=AdapterRegistry(adapter_root),
                ),
            )
            record = await service.stage(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                package_bytes=package_bytes, files={"SKILL.md": b"---\nname: public-search\n---\n"},
            )
            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertTrue(operation.record.execution_ready)
        self.assertEqual(operation.record.adapter_ref, "public-web-search@1")
        self.assertEqual(operation.record.source_package_hash, hashlib.sha256(b"fixed-public-archive").hexdigest())
        self.assertEqual(builder.skill_root, adapter_root / "public-web-search" / "v1")
        self.assertEqual(builder.package_hash, hashlib.sha256(b"fixed-public-archive").hexdigest())

    async def test_adapter_hash_mismatch_does_not_grant_execution(self):
        from src.agent.skills.adapters.registry import AdapterRegistry
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            package_bytes = b"fixed-public-archive"
            adapter_root = _write_adapter(root / "adapters", source_hash=hashlib.sha256(package_bytes).hexdigest())
            (adapter_root / "entry.py").write_text("tampered\n", encoding="utf-8")
            service = LocalSkillLifecycleService(
                skills_root=root / "skills", registry=SkillRegistry(), registry_enabled=True,
                preflight=StaticSkillPreflight(adapter_registry=AdapterRegistry(root / "adapters")),
            )
            record = await service.stage(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                package_bytes=package_bytes, files={"SKILL.md": b"---\nname: public-search\n---\n"},
            )
            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertFalse(operation.record.execution_ready)
        self.assertEqual(operation.record.capability_profile, "instruction_only_v1")

    async def test_matching_adapter_without_builder_never_falls_back_to_package_manifest(self):
        """A matched adapter owns execution policy even when its build cannot run."""
        from src.agent.skills.adapters.registry import AdapterRegistry
        from src.agent.skills.lifecycle_service import LocalSkillLifecycleService, StaticSkillPreflight
        from src.agent.skills.registry import SkillRegistry

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            package_bytes = b"fixed-public-archive"
            _write_adapter(root / "adapters", source_hash=hashlib.sha256(package_bytes).hexdigest())
            service = LocalSkillLifecycleService(
                skills_root=root / "skills", registry=SkillRegistry(), registry_enabled=True,
                preflight=StaticSkillPreflight(adapter_registry=AdapterRegistry(root / "adapters")),
            )
            record = await service.stage(
                skill_id="public-search", version="1", source_url="https://example.test/archive.zip",
                package_bytes=package_bytes,
                files={
                    "SKILL.md": b"---\nname: public-search\n---\n# Public search\n",
                    "erp_agent.yaml": (
                        b"profile: python_locked_deps_json_v1\nprotocol: json_v1\n"
                        b"entrypoint: scripts/search.py\ninput_schema: local_web_search_request_v1\n"
                        b"output_schema: local_web_search_results_v1\ntimeout_seconds: 30\n"
                        b"network_policy: public_web_v1\ndependencies:\n"
                        b"  lockfile: requirements.lock\n  hashes: required\n"
                    ),
                    "requirements.lock": b"unexpected==1.0 --hash=sha256:" + b"a" * 64 + b"\n",
                    "scripts/search.py": b"print('{}')\n",
                },
            )
            operation = await service.activate(record.skill_id, record.version, confirmed=True)

        self.assertEqual(operation.status, "active")
        self.assertFalse(operation.record.execution_ready)
        self.assertTrue(operation.record.load_ready)
        self.assertEqual(operation.record.capability_profile, "instruction_only_v1")


if __name__ == "__main__":
    unittest.main()
