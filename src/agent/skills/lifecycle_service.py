"""File-system lifecycle for validated local Skill packages."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import shutil

from .capability_profiles import resolve_capability_profile
from .contracts import SkillRecord, SkillStatus
from .preflight import SkillPreflight
from .registry import SkillRegistry


_PATH_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


@dataclass(frozen=True)
class SkillLifecycleOperation:
    status: str
    summary: str
    record: SkillRecord | None = None
    error_code: str | None = None
    next_action: str = "none"


class StaticSkillPreflight:
    """Safe metadata-only preflight used when no disposable runtime is available."""

    def __init__(self, dependency_builder=None, adapter_registry=None) -> None:
        self._dependency_builder = dependency_builder
        self._adapter_registry = adapter_registry

    @staticmethod
    def _adapter_instruction_fallback(record: SkillRecord):
        """Keep a failed adapter binding from delegating execution to the package."""

        from .preflight import PreflightResult

        try:
            profile = resolve_capability_profile(
                Path(record.storage_path or "").read_text(encoding="utf-8"),
                dependencies=record.dependencies,
            )
        except (OSError, UnicodeDecodeError, ValueError):
            profile = None
        if profile is not None and profile.profile is not None and profile.load_ready:
            return PreflightResult(
                passed=True,
                summary="受审核适配器不可用；Skill 仅作为说明启用，包内代码不会执行。",
                risks=list(record.risks),
                capability_profile="instruction_only_v1",
                load_ready=True,
                execution_ready=False,
                execution_error_code="adapter_unavailable",
            )
        return PreflightResult.failed(
            "受审核适配器不可用，且 Skill 不符合说明型加载条件。",
            error_code="adapter_unavailable",
        )

    async def run(self, record: SkillRecord, *, confirmed: bool):
        if not confirmed:
            from .preflight import PreflightResult

            return PreflightResult.failed(
                "Skill 预检需要用户确认。",
                error_code="confirmation_required",
            )
        manifest = Path(record.storage_path or "")
        if manifest.name != "SKILL.md" or not manifest.is_file():
            from .preflight import PreflightResult

            return PreflightResult.failed("暂存 Skill 文件不完整。", error_code="manifest_missing")
        from .preflight import PreflightResult

        adapter = None
        if self._adapter_registry is not None and record.source_package_hash:
            try:
                adapter = self._adapter_registry.resolve(record.source_url, record.source_package_hash)
            except ValueError:
                # A broken server-owned adapter must never grant execution.
                return self._adapter_instruction_fallback(record)

        if adapter is not None:
            from .dependency_builder import LockedDependencyValidationError, parse_adapter_dependency_bundle

            try:
                bundle = parse_adapter_dependency_bundle(adapter)
            except LockedDependencyValidationError:
                return self._adapter_instruction_fallback(record)
            if self._dependency_builder is None:
                return self._adapter_instruction_fallback(record)
            try:
                artifact = await self._dependency_builder.build(
                    skill_root=adapter.root,
                    bundle=bundle,
                    package_hash=record.source_package_hash,
                )
            except Exception:
                return self._adapter_instruction_fallback(record)
            if artifact.lockfile_hash != bundle.lockfile_hash:
                return self._adapter_instruction_fallback(record)
            return PreflightResult(
                passed=True,
                summary="已完成受审核适配器的 lockfile 校验并构建受控依赖运行镜像。",
                risks=list(record.risks),
                capability_profile="python_locked_deps_json_v1",
                load_ready=False,
                execution_manifest={
                    "kind": "local_executable", "protocol": "json_v1",
                    "runtime": "python_locked_deps", "entrypoint": adapter.entrypoint,
                    "input_schema": adapter.input_schema, "output_schema": adapter.output_schema,
                    "timeout_seconds": bundle.manifest.timeout_seconds, "max_output_bytes": 200_000,
                    "network_policy": adapter.network_policy, "dependencies": list(bundle.requirements),
                },
                execution_ready=True, lockfile_hash=bundle.lockfile_hash,
                runtime_image_digest=artifact.runtime_image_digest,
                adapter_ref=adapter.ref, adapter_hash=adapter.adapter_files_sha256,
            )

        locked_declaration = manifest.parent / "erp_agent.yaml"
        if locked_declaration.exists():
            from .dependency_builder import LockedDependencyValidationError, parse_locked_dependency_bundle

            try:
                bundle = parse_locked_dependency_bundle(manifest.parent)
            except LockedDependencyValidationError as exc:
                return PreflightResult.failed(
                    "锁定依赖 Skill 未通过执行清单或 lockfile 校验。",
                    error_code=str(exc),
                )
            if self._dependency_builder is None:
                return PreflightResult.failed(
                    "锁定依赖构建环境尚未配置。",
                    error_code="dependency_builder_unavailable",
                )
            try:
                artifact = await self._dependency_builder.build(
                    skill_root=manifest.parent,
                    bundle=bundle,
                    package_hash=record.content_hash,
                )
            except Exception:
                return PreflightResult.failed(
                    "锁定依赖运行镜像构建失败。",
                    error_code="dependency_build_failed",
                )
            if artifact.lockfile_hash != bundle.lockfile_hash:
                return PreflightResult.failed(
                    "锁定依赖构建产物与当前 lockfile 不匹配。",
                    error_code="lockfile_hash_mismatch",
                )
            return PreflightResult(
                passed=True,
                summary="已完成 lockfile 校验并构建受控依赖运行镜像，未执行包内脚本。",
                risks=list(record.risks),
                capability_profile="python_locked_deps_json_v1",
                load_ready=False,
                execution_manifest={
                    "kind": "local_executable",
                    "protocol": bundle.manifest.protocol,
                    "runtime": "python_locked_deps",
                    "entrypoint": bundle.manifest.entrypoint,
                    "input_schema": bundle.manifest.input_schema,
                    "output_schema": bundle.manifest.output_schema,
                    "timeout_seconds": bundle.manifest.timeout_seconds,
                    "max_output_bytes": 200_000,
                    "network_policy": bundle.manifest.network_policy,
                    "dependencies": list(bundle.requirements),
                },
                execution_ready=True,
                lockfile_hash=bundle.lockfile_hash,
                runtime_image_digest=artifact.runtime_image_digest,
            )

        try:
            profile = resolve_capability_profile(
                manifest.read_text(encoding="utf-8"),
                dependencies=record.dependencies,
            )
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            return PreflightResult(
                passed=False,
                summary="暂存 Skill 元数据无法完成安全能力识别。",
                risks=list(record.risks),
                error_code="profile_unknown",
            )
        if profile.profile is None:
            return PreflightResult.failed(
                "Skill 声明了当前不支持的执行 Profile，未启用。",
                error_code=profile.error_code or "profile_unknown",
            )
        if not profile.execution_ready:
            return PreflightResult(
                passed=True,
                summary="已完成静态预检：Skill 可作为说明启用，包内脚本不会执行。",
                risks=list(record.risks),
                capability_profile=profile.profile.value,
                load_ready=profile.load_ready,
                execution_manifest=profile.execution_manifest,
                execution_ready=False,
                execution_error_code=profile.error_code,
            )
        entrypoint = manifest.parent / str(profile.execution_manifest["entrypoint"])
        if entrypoint.is_symlink() or not entrypoint.is_file():
            return PreflightResult.failed(
                "受控执行入口不存在或不是普通文件。",
                error_code="invalid_entrypoint",
            )
        return PreflightResult(
            passed=True,
            summary="已完成静态预检：已验证受控路径、执行清单和固定入口，未执行脚本或安装依赖。",
            risks=list(record.risks),
            capability_profile=profile.profile.value,
            load_ready=profile.load_ready,
            execution_manifest=profile.execution_manifest,
            execution_ready=profile.execution_ready,
        )


class LocalSkillLifecycleService:
    """Stage, preflight, and activate local packages under trusted roots only."""

    def __init__(
        self,
        *,
        skills_root: Path,
        registry: SkillRegistry,
        preflight: SkillPreflight,
        registry_enabled: bool,
    ) -> None:
        self.skills_root = skills_root
        self.registry = registry
        self.preflight = preflight
        self.registry_enabled = registry_enabled

    async def stage(
        self,
        *,
        skill_id: str,
        version: str,
        source_url: str,
        package_bytes: bytes,
        files: dict[str, bytes],
        dependencies: list[str] | None = None,
        risks: list[str] | None = None,
        license: str | None = None,
    ) -> SkillRecord:
        self._validate_token(skill_id, "skill_id")
        self._validate_token(version, "version")
        target = self.skills_root / "staging" / skill_id / version
        target.mkdir(parents=True, exist_ok=True)
        for relative_path, content in files.items():
            destination = self._safe_destination(target, relative_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)

        manifest = target / "SKILL.md"
        if not manifest.is_file():
            raise ValueError("staged package must contain SKILL.md")
        record = SkillRecord(
            skill_id=skill_id,
            version=version,
            source_url=source_url,
            content_hash=hashlib.sha256(package_bytes).hexdigest(),
            source_package_hash=hashlib.sha256(package_bytes).hexdigest(),
            status=SkillStatus.INSTALLED_DISABLED,
            dependencies=list(dependencies or []),
            risks=list(risks or []),
            storage_path=str(manifest),
            license=license,
        )
        return await self.registry.stage(record)

    async def activate(self, skill_id: str, version: str, *, confirmed: bool) -> SkillLifecycleOperation:
        return await self.activate_with_audit(skill_id, version, confirmed=confirmed, audit_context=None)

    async def activate_with_audit(self, skill_id: str, version: str, *, confirmed: bool, audit_context=None) -> SkillLifecycleOperation:
        def record_audit(event_type: str, status: str, fields=None):
            if audit_context is None:
                return
            try:
                from ..audit_contracts import build_audit_event
                from ...api_view.services.audit_service import get_active_writer
                writer = get_active_writer()
                if writer is not None:
                    event_fields = dict(fields or {})
                    if event_type == "activation_failed" and getattr(audit_context, "_activation_error_id", None):
                        event_fields["error_id"] = audit_context._activation_error_id
                    writer.submit(build_audit_event(audit_context, event_type, status, fields=event_fields))
            except Exception:
                pass
        record_audit("activation_started", "started")
        try:
            record = await self.registry.get(skill_id, version)
        except Exception:
            record_audit("activation_failed", "failed")
            raise
        if not self.registry_enabled:
            record_audit("activation_failed", "failed")
            return SkillLifecycleOperation(
                status="registry_disabled",
                summary="Skill 注册能力未启用，当前 Skill 不能供 Agent 调用。",
                record=record,
                error_code="skill_registry_disabled",
                next_action="enable_skill_registry",
            )

        audit_fields = {"skill_id": record.skill_id, "skill_version": record.version}
        if record.source_package_hash:
            audit_fields["source_package_hash"] = record.source_package_hash
        record_audit("preflight_started", "started", audit_fields)
        result = await self.preflight.run(record, confirmed=confirmed)
        checked = await self.registry.mark_preflight(skill_id, version, result)
        if not result.passed:
            record_audit("preflight_failed", "failed", audit_fields)
            record_audit("activation_failed", "failed", audit_fields)
            return SkillLifecycleOperation(
                status="preflight_failed",
                summary=result.summary,
                record=checked,
                error_code=result.error_code,
                next_action="confirm_preflight" if result.error_code == "confirmation_required" else "retry",
            )

        record_audit("preflight_succeeded", "succeeded", audit_fields)
        source = Path(checked.storage_path or "").resolve()
        staging_root = (self.skills_root / "staging").resolve()
        try:
            source.relative_to(staging_root)
        except ValueError as exc:
            raise ValueError("registered Skill is not located in the trusted staging directory") from exc
        active_dir = self.skills_root / "active" / skill_id / version
        if active_dir.exists():
            shutil.rmtree(active_dir)
        shutil.copytree(source.parent, active_dir)
        active_hash = self._hash_directory(active_dir)
        promoted = checked.model_copy(
            update={
                "status": SkillStatus.VALIDATED,
                "storage_path": str(active_dir / "SKILL.md"),
                "content_hash": active_hash,
            }
        )
        await self.registry.stage(promoted)
        active = await self.registry.activate(skill_id, version)
        record_audit("activation_succeeded", "succeeded", audit_fields)
        return SkillLifecycleOperation(
            status="active",
            summary="Skill 已完成预检并启用；新会话将加载该版本。",
            record=active,
        )

    @staticmethod
    def _validate_token(value: str, label: str) -> None:
        if not isinstance(value, str) or not _PATH_TOKEN.fullmatch(value):
            raise ValueError(f"{label} contains unsupported characters")

    @staticmethod
    def _safe_destination(root: Path, relative_path: str) -> Path:
        if not isinstance(relative_path, str) or not relative_path or Path(relative_path).is_absolute():
            raise ValueError("invalid Skill package path")
        destination = (root / relative_path).resolve()
        try:
            destination.relative_to(root.resolve())
        except ValueError as exc:
            raise ValueError("Skill package path escapes staging directory") from exc
        return destination

    @staticmethod
    def _hash_directory(root: Path) -> str:
        """Hash the promoted regular files in a deterministic, path-bound form."""

        digest = hashlib.sha256()
        for path in sorted(root.rglob("*")):
            if path.is_dir():
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError("active Skill contains an unsupported file")
            relative = path.relative_to(root).as_posix().encode("utf-8")
            digest.update(len(relative).to_bytes(4, "big"))
            digest.update(relative)
            content = path.read_bytes()
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
        return digest.hexdigest()
