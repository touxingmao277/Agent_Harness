"""Strict contracts for controlled local Skill execution.

This module intentionally accepts only the first local-execution protocol.
It parses metadata and data only; it never selects a command or runs code.
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Literal, TypeAlias
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


_MAX_INPUT_BYTES = 8_192
_MAX_OUTPUT_BYTES = 200_000
_MAX_RESULTS = 20
_FRONTMATTER = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)


class LocalSkillExecutionManifest(BaseModel):
    """The only execution metadata a local package may declare in v1."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["local_executable"]
    protocol: Literal["json_v1"]
    runtime: Literal["python_stdlib"]
    entrypoint: str
    input_schema: Literal["local_web_search_request_v1"]
    output_schema: Literal["local_web_search_results_v1"]
    timeout_seconds: int = Field(ge=1, le=60)
    max_output_bytes: int = Field(ge=1_024, le=_MAX_OUTPUT_BYTES)
    network_policy: Literal["public_web_v1"]
    dependencies: list[str]

    @field_validator("entrypoint")
    @classmethod
    def validate_entrypoint(cls, value: str) -> str:
        if not value or "\\" in value:
            raise ValueError("invalid_entrypoint")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError("invalid_entrypoint")
        if path.suffix != ".py":
            raise ValueError("invalid_entrypoint")
        return path.as_posix()

    @field_validator("dependencies")
    @classmethod
    def reject_dependencies(cls, value: list[str]) -> list[str]:
        if value:
            raise ValueError("dependencies_unsupported")
        return value


class LockedDependencyExecutionManifest(BaseModel):
    """Registered execution contract for a builder-produced dependency image.

    Downloaded metadata is parsed separately from ``erp_agent.yaml``.  This
    model only validates the server-generated record that is later passed to
    the executor.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["local_executable"]
    protocol: Literal["json_v1"]
    runtime: Literal["python_locked_deps"]
    entrypoint: str
    input_schema: Literal["local_web_search_request_v1"]
    output_schema: Literal["local_web_search_results_v1"]
    timeout_seconds: int = Field(ge=1, le=60)
    max_output_bytes: int = Field(ge=1_024, le=_MAX_OUTPUT_BYTES)
    network_policy: Literal["public_web_v1"]
    dependencies: list[str] = Field(min_length=1, max_length=100)

    @field_validator("entrypoint")
    @classmethod
    def validate_entrypoint(cls, value: str) -> str:
        return LocalSkillExecutionManifest.validate_entrypoint(value)

    @field_validator("dependencies")
    @classmethod
    def validate_dependencies(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value) or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9][A-Za-z0-9._+!-]*", item)
            for item in value
        ):
            raise ValueError("locked_dependencies_invalid")
        return value


ExecutableSkillManifest: TypeAlias = LocalSkillExecutionManifest | LockedDependencyExecutionManifest


def parse_registered_execution_manifest(
    execution_manifest: object,
    *,
    capability_profile: str | None,
) -> ExecutableSkillManifest:
    """Parse a registry record using its service-owned profile discriminator."""

    if capability_profile == "python_locked_deps_json_v1":
        return LockedDependencyExecutionManifest.model_validate(execution_manifest)
    return LocalSkillExecutionManifest.model_validate(execution_manifest)


class LocalWebSearchRequest(BaseModel):
    """V1 input format. Extra values cannot become CLI or network parameters."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query: str = Field(min_length=1, max_length=500)

    @field_validator("query")
    @classmethod
    def strip_and_require_query(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("query must not be empty")
        return normalized


class LocalWebSearchResult(BaseModel):
    """One untrusted search record emitted by a local Skill."""

    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = Field(min_length=1, max_length=500)
    url: str = Field(min_length=1, max_length=2_000)
    snippet: str = Field(min_length=1, max_length=4_000)

    @field_validator("title", "snippet")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be empty")
        return value

    @field_validator("url")
    @classmethod
    def validate_public_http_url_shape(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("invalid_result_url")
        return value


class LocalWebSearchResults(BaseModel):
    """V1 stdout document. Network-level URL checks happen after execution."""

    model_config = ConfigDict(extra="forbid", strict=True)

    results: list[LocalWebSearchResult] = Field(max_length=_MAX_RESULTS)
    warnings: list[str] = Field(default_factory=list, max_length=20)


def _parse_frontmatter(skill_markdown: str) -> dict:
    if not isinstance(skill_markdown, str):
        raise ValueError("execution_manifest_invalid")
    matched = _FRONTMATTER.match(skill_markdown)
    if matched is None:
        raise ValueError("execution_manifest_invalid")
    try:
        parsed = yaml.safe_load(matched.group(1))
    except yaml.YAMLError as exc:
        raise ValueError("execution_manifest_invalid") from exc
    if not isinstance(parsed, dict):
        raise ValueError("execution_manifest_invalid")
    return parsed


def _error_code(exc: ValidationError) -> str:
    messages = " ".join(error.get("msg", "") for error in exc.errors())
    if "dependencies_unsupported" in messages:
        return "dependencies_unsupported"
    if "invalid_entrypoint" in messages:
        return "invalid_entrypoint"
    return "execution_manifest_invalid"


def parse_execution_manifest(skill_markdown: str) -> LocalSkillExecutionManifest:
    """Parse only the supported execution block from SKILL.md frontmatter."""

    frontmatter = _parse_frontmatter(skill_markdown)
    execution = frontmatter.get("erp_agent")
    if execution is None:
        raise ValueError("execution_manifest_missing")
    if not isinstance(execution, dict):
        raise ValueError("execution_manifest_invalid")
    try:
        return LocalSkillExecutionManifest.model_validate(execution)
    except ValidationError as exc:
        raise ValueError(_error_code(exc)) from exc


def validate_local_skill_input(
    manifest: ExecutableSkillManifest,
    payload: object,
) -> LocalWebSearchRequest:
    """Validate the single supported request schema and its serialized size."""

    if manifest.input_schema != "local_web_search_request_v1":
        raise ValueError("unsupported_input_schema")
    try:
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid_skill_input") from exc
    if len(serialized) > _MAX_INPUT_BYTES:
        raise ValueError("input_too_large")
    try:
        return LocalWebSearchRequest.model_validate(payload)
    except ValidationError as exc:
        raise ValueError("invalid_skill_input") from exc


def validate_local_skill_output(
    manifest: ExecutableSkillManifest,
    stdout: bytes,
) -> LocalWebSearchResults:
    """Require one bounded JSON document; human text cannot be mixed into stdout."""

    if manifest.output_schema != "local_web_search_results_v1":
        raise ValueError("unsupported_output_schema")
    if not isinstance(stdout, bytes) or not stdout or len(stdout) > manifest.max_output_bytes:
        raise ValueError("invalid_skill_output")
    try:
        decoded = stdout.decode("utf-8", errors="strict")
        payload = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_skill_output") from exc
    try:
        return LocalWebSearchResults.model_validate(payload)
    except ValidationError as exc:
        raise ValueError("invalid_skill_output") from exc
