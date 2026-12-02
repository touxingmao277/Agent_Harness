"""Dedicated execution boundary for approved local Skill packages.

The shared Agent sandbox accepts shell strings and project files, so it is
deliberately not imported here. A deployment must provide an implementation
of :class:`IsolatedSkillRuntime` that enforces the request restrictions below.
Until then the default runtime fails closed.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from ..audit_contracts import OperationContext

from .runtime_health import RuntimeHealth

from .contracts import SkillRecord, SkillStatus
from .execution_contracts import (
    ExecutableSkillManifest,
    LockedDependencyExecutionManifest,
    LocalSkillExecutionManifest,
    LocalWebSearchRequest,
    LocalWebSearchResults,
    validate_local_skill_output,
)


@dataclass(frozen=True)
class LocalSkillRuntimeSettings:
    """Server-controlled limits; no values are derived from Agent input."""

    enabled: bool = False
    image: str = ""
    timeout_seconds: int = 30
    max_output_bytes: int = 200_000
    egress_network: str = ""
    egress_proxy_url: str = ""

    def __post_init__(self) -> None:
        if not 1 <= self.timeout_seconds <= 60:
            raise ValueError("invalid_local_skill_timeout")
        if not 1_024 <= self.max_output_bytes <= 200_000:
            raise ValueError("invalid_local_skill_output_limit")


@dataclass(frozen=True)
class IsolatedRuntimeRequest:
    """Complete, fixed deployment request for one short-lived Skill run."""

    image: str
    argv: tuple[str, ...]
    skill_root: Path
    input_json: bytes
    timeout_seconds: int
    max_output_bytes: int
    network_policy: str
    egress_network: str
    egress_proxy_url: str
    adapter_root: Path | None = None
    audit_context: OperationContext | None = None
    memory_limit: str = field(default="256m", init=False)
    nano_cpus: int = field(default=500_000_000, init=False)
    pids_limit: int = field(default=64, init=False)
    tmpfs_size: str = field(default="16m", init=False)
    read_only_root: bool = field(default=True, init=False)
    read_only_skill: bool = field(default=True, init=False)
    non_root: bool = field(default=True, init=False)
    drop_all_capabilities: bool = field(default=True, init=False)
    mount_host_credentials: bool = field(default=False, init=False)
    mount_project_directory: bool = field(default=False, init=False)
    mount_docker_socket: bool = field(default=False, init=False)


@dataclass(frozen=True)
class IsolatedRuntimeResult:
    exit_code: int
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    output_limit_exceeded: bool = False
    cleanup_status: str = "unknown"


class RuntimeCleanupError(RuntimeError):
    """Safe failure that retains a completed runtime outcome for diagnostics."""

    def __init__(self, result: IsolatedRuntimeResult | None):
        super().__init__("isolated_runtime_unavailable")
        self.result = result


class IsolatedSkillRuntime(Protocol):
    """Narrow adapter implemented only by a short-lived isolated runtime."""

    supported_network_policies: set[str]

    async def check_health(self) -> RuntimeHealth: ...

    async def run(self, request: IsolatedRuntimeRequest) -> IsolatedRuntimeResult: ...


class UnavailableIsolatedSkillRuntime:
    """Default until the deployment supplies verifiable containment and egress."""

    supported_network_policies: set[str] = set()

    async def check_health(self) -> RuntimeHealth:
        return RuntimeHealth(False, "sandbox_unavailable")

    async def run(self, request: IsolatedRuntimeRequest) -> IsolatedRuntimeResult:
        raise RuntimeError("isolated runtime is not configured")


@dataclass(frozen=True)
class LocalSkillExecutionResult:
    status: str
    error_code: str | None = None
    output: LocalWebSearchResults | None = None
    execution_status: str = "not_started"
    cleanup_status: str = "unknown"


class LocalSkillExecutor:
    """Validate an ACTIVE package and issue one fixed runtime request."""

    def __init__(
        self,
        *,
        settings: LocalSkillRuntimeSettings,
        runtime: IsolatedSkillRuntime | None = None,
        active_root: Path | None = None,
        adapter_root: Path | None = None,
    ) -> None:
        self._settings = settings
        self._runtime = runtime or UnavailableIsolatedSkillRuntime()
        self._active_root = (active_root or Path(__file__).resolve().parents[2] / "skills" / "active").resolve()
        self._adapter_root = (adapter_root or Path(__file__).resolve().parent / "adapters").resolve()

    async def run(
        self,
        *,
        record: SkillRecord,
        execution_manifest: ExecutableSkillManifest,
        input_data: LocalWebSearchRequest,
        audit_context: OperationContext | None = None,
    ) -> LocalSkillExecutionResult:
        def audit(event_type: str, status: str) -> None:
            if audit_context is None:
                return
            try:
                from ..audit_contracts import build_audit_event
                from ...api_view.services.audit_service import get_active_writer
                writer = get_active_writer()
                if writer is not None:
                    writer.submit(build_audit_event(audit_context, event_type, status, fields={}))
            except Exception:
                pass
        if not self._settings.enabled or not _is_digest_pinned_image(self._settings.image):
            return LocalSkillExecutionResult(status="failed", error_code="sandbox_unavailable")
        skill_root = self._validated_skill_root(record, execution_manifest)
        if skill_root is None:
            return LocalSkillExecutionResult(status="failed", error_code="skill_integrity_mismatch")
        adapter_root = self._validated_adapter_root(record)
        if record.adapter_ref is not None and adapter_root is None:
            return LocalSkillExecutionResult(status="failed", error_code="skill_integrity_mismatch")
        image = self._execution_image(record, execution_manifest, skill_root, adapter_root)
        if image is None:
            return LocalSkillExecutionResult(status="failed", error_code="skill_integrity_mismatch")

        audit("runtime_health_started", "started")
        try:
            health = await self._runtime.check_health()
        except Exception:
            audit("runtime_health_finished", "failed")
            return LocalSkillExecutionResult(status="failed", error_code="sandbox_unavailable")
        audit("runtime_health_finished", "succeeded" if health.available else "failed")
        try:
            if not health.available:
                code = "network_policy_unavailable" if health.error_code == "network_policy_unavailable" else "sandbox_unavailable"
                return LocalSkillExecutionResult(status="failed", error_code=code)
            if execution_manifest.network_policy not in self._runtime.supported_network_policies:
                return LocalSkillExecutionResult(status="failed", error_code="network_policy_unavailable")
            input_json = json.dumps(
                input_data.model_dump(mode="json"),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            result = await self._runtime.run(
                IsolatedRuntimeRequest(
                    image=image,
                    argv=("python", "-I", "-B", "/adapter/entry.py") if adapter_root else (
                        "python", "-I", "-B", f"/skill/{execution_manifest.entrypoint}"
                    ),
                    skill_root=skill_root,
                    adapter_root=adapter_root,
                    input_json=input_json,
                    timeout_seconds=min(execution_manifest.timeout_seconds, self._settings.timeout_seconds),
                    max_output_bytes=min(execution_manifest.max_output_bytes, self._settings.max_output_bytes),
                    network_policy=execution_manifest.network_policy,
                    egress_network=self._settings.egress_network,
                    egress_proxy_url=self._settings.egress_proxy_url,
                    audit_context=audit_context,
                )
            )
        except RuntimeCleanupError as exc:
            result = exc.result
            execution_status = "unknown"
            if result is not None:
                execution_status = "failed"
                if result.exit_code == 0 and not result.timed_out and not result.output_limit_exceeded and len(result.stdout) <= min(execution_manifest.max_output_bytes, self._settings.max_output_bytes):
                    try:
                        validate_local_skill_output(execution_manifest, result.stdout)
                        execution_status = "succeeded"
                    except ValueError:
                        pass
            return LocalSkillExecutionResult(status="failed", error_code="sandbox_unavailable", execution_status=execution_status, cleanup_status="failed")
        except Exception:
            return LocalSkillExecutionResult(status="failed", error_code="sandbox_unavailable", execution_status="unknown", cleanup_status="unknown")

        if result.timed_out:
            return LocalSkillExecutionResult(status="failed", error_code="skill_timeout", execution_status="failed", cleanup_status=result.cleanup_status)
        if result.output_limit_exceeded:
            return LocalSkillExecutionResult(status="failed", error_code="invalid_skill_output", execution_status="failed", cleanup_status=result.cleanup_status)
        if result.exit_code != 0:
            return LocalSkillExecutionResult(status="failed", error_code="skill_execution_failed", execution_status="failed", cleanup_status=result.cleanup_status)
        if len(result.stdout) > min(execution_manifest.max_output_bytes, self._settings.max_output_bytes):
            return LocalSkillExecutionResult(status="failed", error_code="invalid_skill_output", execution_status="failed", cleanup_status=result.cleanup_status)
        try:
            output = validate_local_skill_output(execution_manifest, result.stdout)
        except ValueError:
            return LocalSkillExecutionResult(status="failed", error_code="invalid_skill_output", execution_status="failed", cleanup_status=result.cleanup_status)
        return LocalSkillExecutionResult(status="succeeded", output=output, execution_status="succeeded", cleanup_status=result.cleanup_status)

    def _validated_skill_root(
        self,
        record: SkillRecord,
        execution_manifest: ExecutableSkillManifest,
    ) -> Path | None:
        if record.status is not SkillStatus.ACTIVE or not record.execution_ready:
            return None
        manifest_path = Path(record.storage_path or "")
        try:
            resolved_manifest = manifest_path.resolve(strict=True)
            resolved_manifest.relative_to(self._active_root)
        except (OSError, ValueError):
            return None
        if resolved_manifest.name != "SKILL.md" or resolved_manifest.is_symlink():
            return None
        skill_root = resolved_manifest.parent
        if record.adapter_ref is None:
            entrypoint = (skill_root / execution_manifest.entrypoint).resolve()
            try:
                entrypoint.relative_to(skill_root)
            except ValueError:
                return None
            if entrypoint.is_symlink() or not entrypoint.is_file():
                return None
        try:
            actual_hash = _hash_directory(skill_root)
        except (OSError, ValueError):
            return None
        if actual_hash != record.content_hash:
            return None
        return skill_root

    def _validated_adapter_root(self, record: SkillRecord) -> Path | None:
        """Resolve a service-owned adapter from its fixed reference only."""

        if record.adapter_ref is None:
            return None
        if not record.adapter_hash or not re.fullmatch(r"[0-9a-f]{64}", record.adapter_hash):
            return None
        adapter_id, marker, version = record.adapter_ref.partition("@")
        if not marker or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", adapter_id) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", version):
            return None
        try:
            from .adapters.registry import AdapterRegistry

            adapter = AdapterRegistry(self._adapter_root).resolve(
                record.source_url, record.source_package_hash or "",
            )
            if adapter is None or adapter.ref != record.adapter_ref or adapter.adapter_files_sha256 != record.adapter_hash:
                return None
            root = adapter.root
            entrypoint = (root / "entry.py").resolve(strict=True)
            entrypoint.relative_to(root)
        except (OSError, ValueError):
            return None
        if root.is_symlink() or entrypoint.is_symlink() or not entrypoint.is_file():
            return None
        return root

    def _execution_image(
        self,
        record: SkillRecord,
        execution_manifest: ExecutableSkillManifest,
        skill_root: Path,
        adapter_root: Path | None = None,
    ) -> str | None:
        if not isinstance(execution_manifest, LockedDependencyExecutionManifest):
            return self._settings.image if record.capability_profile != "python_locked_deps_json_v1" else None
        if record.capability_profile != "python_locked_deps_json_v1":
            return None
        if not _is_digest_pinned_image(record.runtime_image_digest or ""):
            return None
        if not record.lockfile_hash or len(record.lockfile_hash) != 64:
            return None
        if adapter_root is not None:
            try:
                from .adapters.registry import AdapterRegistry
                from .dependency_builder import parse_adapter_dependency_bundle

                adapter = AdapterRegistry(self._adapter_root).resolve(
                    record.source_url, record.source_package_hash or "",
                )
                if adapter is None or adapter.ref != record.adapter_ref:
                    return None
                bundle = parse_adapter_dependency_bundle(adapter)
                if (
                    bundle.lockfile_hash != record.lockfile_hash
                    or tuple(bundle.requirements) != tuple(execution_manifest.dependencies)
                    or bundle.manifest.entrypoint != execution_manifest.entrypoint
                ):
                    return None
            except Exception:
                return None
            return record.runtime_image_digest
        try:
            from .dependency_builder import parse_locked_dependency_bundle

            bundle = parse_locked_dependency_bundle(skill_root)
        except Exception:
            return None
        if (
            bundle.lockfile_hash != record.lockfile_hash
            or bundle.manifest.entrypoint != execution_manifest.entrypoint
            or bundle.manifest.timeout_seconds != execution_manifest.timeout_seconds
            or bundle.manifest.network_policy != execution_manifest.network_policy
            or tuple(bundle.requirements) != tuple(execution_manifest.dependencies)
        ):
            return None
        return record.runtime_image_digest


def _hash_directory(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError("unsupported active Skill file")
        relative = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def _is_digest_pinned_image(image: str) -> bool:
    """Require an immutable OCI image reference or local content-addressed ID."""

    if re.fullmatch(r"sha256:[0-9a-f]{64}", image.lower()):
        return True
    repository, marker, digest = image.rpartition("@sha256:")
    if not marker or not repository or len(digest) != 64:
        return False
    return all(character in "0123456789abcdef" for character in digest.lower())
