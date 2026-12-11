"""受控本地 Skill 执行使用的严格数据契约。

模块只解析元数据和数据，不选择命令、不运行代码。"""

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
    """v1 本地 Skill 包唯一允许自行声明的执行元数据。"""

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
    """由服务端构建器生成并登记的依赖镜像执行契约。"""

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
    """根据服务端维护的能力档案标识解析注册表记录。"""

    if capability_profile == "python_locked_deps_json_v1":
        return LockedDependencyExecutionManifest.model_validate(execution_manifest)
    return LocalSkillExecutionManifest.model_validate(execution_manifest)


class LocalWebSearchRequest(BaseModel):
    """v1 输入格式；额外字段不会被解释为命令行或网络参数。"""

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
    """本地 Skill 输出的一条不可信搜索记录。"""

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
    """v1 标准输出 JSON 文档；URL 的网络安全检查在执行后仍需单独进行。"""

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
    """只解析 SKILL.md frontmatter 中受支持的执行声明区块。"""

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
    """校验唯一受支持的请求结构及序列化后的大小。"""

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
    """要求标准输出仅包含一份有大小限制的 JSON 文档，不允许混入说明文字。"""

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
