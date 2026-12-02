"""Immutable catalog of reviewed Local Skill execution adapters."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class AdapterRecord(BaseModel):
    """One exact source-package binding reviewed by this application."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    adapter_id: str = Field(min_length=1, max_length=120)
    adapter_version: str = Field(min_length=1, max_length=80)
    source_url: str = Field(min_length=1, max_length=2_000)
    source_revision: str = Field(min_length=1, max_length=256)
    source_package_sha256: str
    adapter_files_sha256: str
    profile: str
    entrypoint: str
    input_schema: str
    output_schema: str
    network_policy: str
    credential_policy: str
    requirements_lock_sha256: str
    license: str = Field(min_length=1, max_length=100)
    root: Path = Field(exclude=True)

    @property
    def ref(self) -> str:
        return f"{self.adapter_id}@{self.adapter_version}"

    @field_validator("adapter_id", "adapter_version")
    @classmethod
    def validate_token(cls, value: str) -> str:
        if _TOKEN.fullmatch(value) is None:
            raise ValueError("invalid_adapter_token")
        return value

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("invalid_adapter_source_url")
        return value

    @field_validator("source_package_sha256", "adapter_files_sha256", "requirements_lock_sha256")
    @classmethod
    def validate_hash(cls, value: str) -> str:
        if _SHA256.fullmatch(value) is None:
            raise ValueError("invalid_adapter_hash")
        return value

    @field_validator("profile")
    @classmethod
    def validate_profile(cls, value: str) -> str:
        if value != "python_locked_deps_json_v1":
            raise ValueError("unsupported_adapter_profile")
        return value

    @field_validator("entrypoint")
    @classmethod
    def validate_entrypoint(cls, value: str) -> str:
        path = PurePosixPath(value)
        if value != "entry.py" or "\\" in value or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError("invalid_adapter_entrypoint")
        return value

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

    @field_validator("credential_policy")
    @classmethod
    def validate_credential_policy(cls, value: str) -> str:
        if value != "none":
            raise ValueError("unsupported_credential_policy")
        return value


def hash_adapter_tree(root: Path) -> str:
    """Hash exactly the reviewed adapter files, normalizing its self-hash."""

    resolved_root = root.resolve(strict=True)
    digest = hashlib.sha256()
    expected = {"adapter.json", "entry.py", "requirements.lock"}
    found: set[str] = set()
    for path in sorted(resolved_root.rglob("*")):
        if path.is_symlink():
            raise ValueError("adapter_tree_invalid")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("adapter_tree_invalid")
        relative = path.relative_to(resolved_root).as_posix()
        if relative not in expected:
            raise ValueError("adapter_tree_invalid")
        found.add(relative)
        content = path.read_bytes()
        if relative == "adapter.json":
            try:
                metadata = json.loads(content.decode("utf-8"))
                if not isinstance(metadata, dict):
                    raise ValueError("adapter_tree_invalid")
                metadata["adapter_files_sha256"] = "0" * 64
                content = json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
                raise ValueError("adapter_tree_invalid") from exc
        encoded_path = relative.encode("utf-8")
        digest.update(len(encoded_path).to_bytes(4, "big"))
        digest.update(encoded_path)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    if found != expected:
        raise ValueError("adapter_tree_invalid")
    return digest.hexdigest()


class AdapterRegistry:
    """Resolve only exact reviewed adapter bindings from an owned root."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def resolve(self, source_url: str, source_package_hash: str) -> AdapterRecord | None:
        if not isinstance(source_url, str) or _SHA256.fullmatch(source_package_hash or "") is None:
            return None
        if not self._root.is_dir() or self._root.is_symlink():
            return None
        matches: list[AdapterRecord] = []
        for metadata_path in self._root.glob("*/*/adapter.json"):
            record = self._load(metadata_path)
            if record.source_url == source_url and record.source_package_sha256 == source_package_hash:
                matches.append(record)
        if len(matches) > 1:
            raise ValueError("adapter_binding_ambiguous")
        return matches[0] if matches else None

    def _load(self, metadata_path: Path) -> AdapterRecord:
        try:
            root = metadata_path.parent.resolve(strict=True)
            root.relative_to(self._root)
            if root.is_symlink() or metadata_path.is_symlink():
                raise ValueError("adapter_metadata_invalid")
            raw = json.loads(metadata_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("adapter_metadata_invalid")
            record = AdapterRecord.model_validate({**raw, "root": root})
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            if isinstance(exc, ValueError) and str(exc) in {"adapter_metadata_invalid", "adapter_tree_invalid"}:
                raise
            raise ValueError("adapter_metadata_invalid") from exc
        if root.name != f"v{record.adapter_version}" or root.parent.name != record.adapter_id:
            raise ValueError("adapter_metadata_invalid")
        if hash_adapter_tree(root) != record.adapter_files_sha256:
            raise ValueError("adapter_hash_mismatch")
        if hashlib.sha256((root / "requirements.lock").read_bytes()).hexdigest() != record.requirements_lock_sha256:
            raise ValueError("adapter_lockfile_hash_mismatch")
        return record
