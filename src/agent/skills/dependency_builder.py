"""Build-time validation for hash-locked Python Local Skill dependencies.

Downloaded packages never supply Dockerfiles or build commands.  This module
only validates the narrow metadata required by the server-owned builder; it
does not execute package code, ``pip``, or Docker commands itself.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from typing import Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


_REQUIREMENT = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*)"
    r"(?P<hashes>(?:\s+--hash=sha256:[0-9a-fA-F]{64})+)$"
)
_FORBIDDEN_BUILD_FILES = frozenset({
    "setup.py",
    "setup.cfg",
    "pyproject.toml",
    "install.sh",
    "build.sh",
    "package.json",
})
_WHEEL_FILENAME = re.compile(
    r"^(?P<name>[A-Za-z0-9_.-]+?)-(?P<version>[0-9][A-Za-z0-9_.+!-]*?)-.+\.whl$",
    re.IGNORECASE,
)
_IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
_DOCKERFILE = """ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER root
COPY requirements.lock /build/requirements.lock
COPY wheelhouse /wheelhouse
RUN python -m pip install --no-index --find-links=/wheelhouse --only-binary=:all: --require-hashes --no-deps -r /build/requirements.lock \\
    && rm -rf /wheelhouse /build
USER 65532:65532
"""


class LockedDependencyValidationError(ValueError):
    """Stable rejection for unsafe or unsupported dependency declarations."""


class LockedDependencyDeclaration(BaseModel):
    """The only dependency declaration accepted by the first locked profile."""

    model_config = ConfigDict(extra="forbid", strict=True)

    lockfile: str
    hashes: str

    @field_validator("lockfile")
    @classmethod
    def validate_lockfile(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            value != "requirements.lock"
            or "\\" in value
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in path.parts)
        ):
            raise ValueError("invalid_lockfile")
        return value

    @field_validator("hashes")
    @classmethod
    def require_hashes(cls, value: str) -> str:
        if value != "required":
            raise ValueError("hashes_required")
        return value


class LockedDependencyManifest(BaseModel):
    """Untrusted package declaration limited to the fixed JSON contract."""

    model_config = ConfigDict(extra="forbid", strict=True)

    profile: str
    protocol: str
    entrypoint: str
    input_schema: str
    output_schema: str
    timeout_seconds: int = Field(ge=1, le=60)
    network_policy: str
    dependencies: LockedDependencyDeclaration

    @field_validator("profile")
    @classmethod
    def validate_profile(cls, value: str) -> str:
        if value != "python_locked_deps_json_v1":
            raise ValueError("unsupported_profile")
        return value

    @field_validator("protocol")
    @classmethod
    def validate_protocol(cls, value: str) -> str:
        if value != "json_v1":
            raise ValueError("unsupported_protocol")
        return value

    @field_validator("entrypoint")
    @classmethod
    def validate_entrypoint(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            not value
            or "\\" in value
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in path.parts)
            or path.suffix != ".py"
        ):
            raise ValueError("invalid_entrypoint")
        return path.as_posix()

    @field_validator("input_schema")
    @classmethod
    def validate_input_schema(cls, value: str) -> str:
        if value != "local_web_search_request_v1":
            raise ValueError("unsupported_input_schema")
        return value

    @field_validator("output_schema")
    @classmethod
    def validate_output_schema(cls, value: str) -> str:
        if value != "local_web_search_results_v1":
            raise ValueError("unsupported_output_schema")
        return value

    @field_validator("network_policy")
    @classmethod
    def validate_network_policy(cls, value: str) -> str:
        if value != "public_web_v1":
            raise ValueError("unsupported_network_policy")
        return value


@dataclass(frozen=True)
class LockedDependencyBundle:
    """Validated, build-safe input for a server-owned image builder."""

    manifest: LockedDependencyManifest
    lockfile_path: Path
    lockfile_hash: str
    requirements: tuple[str, ...]
    requirement_hashes: tuple[tuple[str, tuple[str, ...]], ...]
    adapter_hash: str | None = None


@dataclass(frozen=True)
class LockedDependencyBuildArtifact:
    """Immutable runtime image and lockfile binding produced by a builder."""

    runtime_image_digest: str
    lockfile_hash: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.runtime_image_digest):
            raise ValueError("runtime_image_invalid")
        if not re.fullmatch(r"[0-9a-f]{64}", self.lockfile_hash):
            raise ValueError("lockfile_hash_invalid")


class LockedDependencyBuilder(Protocol):
    """Server-owned builder; packages never provide a build command."""

    async def build(
        self,
        *,
        skill_root: Path,
        bundle: LockedDependencyBundle,
        package_hash: str,
    ) -> LockedDependencyBuildArtifact: ...


@dataclass(frozen=True)
class LockedDependencyBuildConfig:
    """Explicit server configuration for the offline locked-dependency builder."""

    enabled: bool = False
    base_image: str = ""
    wheelhouse: Path | None = None

    @property
    def configured(self) -> bool:
        return (
            self.enabled
            and bool(_IMAGE_ID.fullmatch(self.base_image.split("@", 1)[-1]) if "@" in self.base_image else _IMAGE_ID.fullmatch(self.base_image))
            and self.wheelhouse is not None
            and self.wheelhouse.is_absolute()
            and self.wheelhouse.is_dir()
            and not self.wheelhouse.is_symlink()
        )


def _docker_client():
    try:
        import docker

        return docker.from_env()
    except Exception:
        raise RuntimeError("dependency_builder_unavailable") from None


class DockerLockedDependencyBuilder:
    """Build a dependency image from an offline, server-owned wheelhouse only."""

    def __init__(self, *, config: LockedDependencyBuildConfig, client_factory=_docker_client) -> None:
        self._config = config
        self._client_factory = client_factory

    async def build(
        self,
        *,
        skill_root: Path,
        bundle: LockedDependencyBundle,
        package_hash: str,
    ) -> LockedDependencyBuildArtifact:
        if not self._config.configured or not re.fullmatch(r"[0-9a-f]{64}", package_hash):
            raise LockedDependencyValidationError("dependency_builder_unavailable")
        return await asyncio.to_thread(self._build, skill_root, bundle, package_hash)

    def _build(
        self,
        skill_root: Path,
        bundle: LockedDependencyBundle,
        package_hash: str,
    ) -> LockedDependencyBuildArtifact:
        # Reparse immediately before copying so a post-preflight filesystem
        # change cannot become a Docker build input. Adapter bundles are
        # likewise re-derived only from the reviewed server-owned directory.
        if bundle.adapter_hash is None:
            verified = parse_locked_dependency_bundle(skill_root)
        else:
            from .adapters.registry import hash_adapter_tree

            if hash_adapter_tree(skill_root) != bundle.adapter_hash:
                raise LockedDependencyValidationError("adapter_hash_mismatch")
            lockfile_path = skill_root / "requirements.lock"
            try:
                lock_content = lockfile_path.read_bytes()
                verified = LockedDependencyBundle(
                    manifest=bundle.manifest,
                    lockfile_path=lockfile_path,
                    lockfile_hash=hashlib.sha256(lock_content).hexdigest(),
                    requirements=_parse_requirements(lock_content),
                    requirement_hashes=_parse_requirement_hashes(lock_content),
                    adapter_hash=bundle.adapter_hash,
                )
            except (OSError, UnicodeDecodeError) as exc:
                raise LockedDependencyValidationError("locked_dependencies_invalid") from exc
        if verified.lockfile_hash != bundle.lockfile_hash or verified.manifest != bundle.manifest:
            raise LockedDependencyValidationError("lockfile_hash_mismatch")
        wheelhouse = self._config.wheelhouse
        if wheelhouse is None:
            raise LockedDependencyValidationError("dependency_builder_unavailable")
        selected_wheels = _select_wheels(
            wheelhouse,
            verified.requirements,
            dict(verified.requirement_hashes),
        )
        client = None
        try:
            with tempfile.TemporaryDirectory(prefix="erp-locked-skill-build-") as temp_dir:
                context = Path(temp_dir)
                (context / "Dockerfile").write_text(_DOCKERFILE, encoding="utf-8", newline="\n")
                shutil.copyfile(verified.lockfile_path, context / "requirements.lock")
                target_wheels = context / "wheelhouse"
                target_wheels.mkdir()
                for wheel in selected_wheels:
                    shutil.copyfile(wheel, target_wheels / wheel.name)
                client = self._client_factory()
                image, _logs = client.images.build(
                    path=str(context),
                    dockerfile="Dockerfile",
                    buildargs={"BASE_IMAGE": self._config.base_image},
                    network_mode="none",
                    pull=False,
                    rm=True,
                    forcerm=True,
                    labels={
                        "erp.local-skill.managed": "true",
                        "erp.local-skill.kind": "locked-dependency-runtime",
                        "erp.local-skill.package-sha256": package_hash,
                        "erp.local-skill.lockfile-sha256": verified.lockfile_hash,
                    },
                )
                image_id = str(getattr(image, "id", ""))
                if not _IMAGE_ID.fullmatch(image_id):
                    raise LockedDependencyValidationError("runtime_image_invalid")
                return LockedDependencyBuildArtifact(
                    runtime_image_digest=image_id,
                    lockfile_hash=verified.lockfile_hash,
                )
        except LockedDependencyValidationError:
            raise
        except Exception:
            raise LockedDependencyValidationError("dependency_build_failed") from None
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass


def parse_locked_dependency_bundle(skill_root: Path) -> LockedDependencyBundle:
    """Validate a staged package without executing code or invoking Docker."""

    root = skill_root.resolve(strict=True)
    _reject_build_scripts(root)
    manifest_path = root / "erp_agent.yaml"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise LockedDependencyValidationError("locked_dependencies_invalid")
    try:
        parsed = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        manifest = LockedDependencyManifest.model_validate(parsed)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError, TypeError) as exc:
        raise LockedDependencyValidationError("locked_dependencies_invalid") from exc

    lockfile_path = root / manifest.dependencies.lockfile
    if lockfile_path.is_symlink() or not lockfile_path.is_file():
        raise LockedDependencyValidationError("locked_dependencies_invalid")
    try:
        content = lockfile_path.read_bytes()
        requirements = _parse_requirements(content)
        requirement_hashes = _parse_requirement_hashes(content)
    except (OSError, UnicodeDecodeError) as exc:
        raise LockedDependencyValidationError("locked_dependencies_invalid") from exc

    entrypoint = (root / manifest.entrypoint).resolve()
    try:
        entrypoint.relative_to(root)
    except ValueError as exc:
        raise LockedDependencyValidationError("locked_dependencies_invalid") from exc
    if entrypoint.is_symlink() or not entrypoint.is_file():
        raise LockedDependencyValidationError("invalid_entrypoint")

    return LockedDependencyBundle(
        manifest=manifest,
        lockfile_path=lockfile_path,
        lockfile_hash=hashlib.sha256(content).hexdigest(),
        requirements=requirements,
        requirement_hashes=requirement_hashes,
    )


def parse_adapter_dependency_bundle(adapter) -> LockedDependencyBundle:
    """Create a build bundle from reviewed server-owned adapter files only."""

    root = adapter.root.resolve(strict=True)
    from .adapters.registry import hash_adapter_tree

    if hash_adapter_tree(root) != adapter.adapter_files_sha256:
        raise LockedDependencyValidationError("adapter_hash_mismatch")
    lockfile_path = root / "requirements.lock"
    try:
        content = lockfile_path.read_bytes()
        requirements = _parse_requirements(content)
        requirement_hashes = _parse_requirement_hashes(content)
    except (OSError, UnicodeDecodeError) as exc:
        raise LockedDependencyValidationError("locked_dependencies_invalid") from exc
    if hashlib.sha256(content).hexdigest() != adapter.requirements_lock_sha256:
        raise LockedDependencyValidationError("adapter_lockfile_hash_mismatch")
    try:
        manifest = LockedDependencyManifest.model_validate({
            "profile": adapter.profile,
            "protocol": "json_v1",
            "entrypoint": adapter.entrypoint,
            "input_schema": adapter.input_schema,
            "output_schema": adapter.output_schema,
            "timeout_seconds": 30,
            "network_policy": adapter.network_policy,
            "dependencies": {"lockfile": "requirements.lock", "hashes": "required"},
        })
    except ValidationError as exc:
        raise LockedDependencyValidationError("locked_dependencies_invalid") from exc
    return LockedDependencyBundle(
        manifest=manifest,
        lockfile_path=lockfile_path,
        lockfile_hash=hashlib.sha256(content).hexdigest(),
        requirements=requirements,
        requirement_hashes=requirement_hashes,
        adapter_hash=adapter.adapter_files_sha256,
    )


def _reject_build_scripts(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_symlink():
            raise LockedDependencyValidationError("package_build_script_forbidden")
        if path.is_file() and path.name.lower() in _FORBIDDEN_BUILD_FILES:
            raise LockedDependencyValidationError("package_build_script_forbidden")


def _parse_requirements(content: bytes) -> tuple[str, ...]:
    text = content.decode("utf-8", errors="strict")
    requirements: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        matched = _REQUIREMENT.fullmatch(line)
        if matched is None:
            raise LockedDependencyValidationError("locked_dependencies_invalid")
        requirements.append(f"{matched.group('name')}=={matched.group('version')}")
    if not requirements or len(requirements) > 100 or len(set(requirements)) != len(requirements):
        raise LockedDependencyValidationError("locked_dependencies_invalid")
    return tuple(requirements)


def _parse_requirement_hashes(content: bytes) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return each normalized requirement and lockfile-authorized artifact hashes."""

    entries: list[tuple[str, tuple[str, ...]]] = []
    for raw_line in content.decode("utf-8", errors="strict").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        matched = _REQUIREMENT.fullmatch(line)
        if matched is None:
            raise LockedDependencyValidationError("locked_dependencies_invalid")
        hashes = tuple(re.findall(r"--hash=sha256:([0-9a-fA-F]{64})", matched.group("hashes")))
        entries.append((f"{matched.group('name')}=={matched.group('version')}", hashes))
    return tuple(entries)


def _normalize_distribution(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _select_wheels(
    wheelhouse: Path,
    requirements: tuple[str, ...],
    allowed_hashes: dict[str, tuple[str, ...]],
) -> tuple[Path, ...]:
    """Select exact regular wheel artifacts without consulting indexes or URLs."""

    try:
        entries = list(wheelhouse.iterdir())
    except OSError as exc:
        raise LockedDependencyValidationError("wheelhouse_unavailable") from exc
    found: list[Path] = []
    for requirement in requirements:
        name, version = requirement.split("==", 1)
        expected_name = _normalize_distribution(name)
        matches: list[Path] = []
        for path in entries:
            if path.is_symlink() or not path.is_file():
                continue
            matched = _WHEEL_FILENAME.fullmatch(path.name)
            if matched is None:
                continue
            if (
                _normalize_distribution(matched.group("name")) == expected_name
                and matched.group("version") == version
                and _hash_file(path) in {digest.lower() for digest in allowed_hashes.get(requirement, ())}
            ):
                matches.append(path)
        if not matches:
            raise LockedDependencyValidationError("wheelhouse_artifact_missing")
        found.extend(sorted(matches))
    return tuple(found)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
