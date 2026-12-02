"""Strict, immutable contracts for best-effort Local Skill audit events.

Only server-supplied structured fields are accepted; free text is never a
valid summary. An operation belongs to one process, but may span threads.
"""

from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator


_EVENTS = {
    "stage_started": ("started", "开始暂存 Skill。"),
    "stage_succeeded": ("succeeded", "Skill 已暂存。"),
    "stage_failed": ("failed", "Skill 暂存失败。"),
    "preflight_started": ("started", "开始预检 Skill。"),
    "preflight_succeeded": ("succeeded", "已完成静态预检。"),
    "preflight_failed": ("failed", "Skill 预检失败。"),
    "activation_started": ("started", "开始启用 Skill。"),
    "activation_succeeded": ("succeeded", "Skill 已启用。"),
    "activation_failed": ("failed", "Skill 启用失败。"),
    "deactivation_succeeded": ("succeeded", "Skill 已停用。"),
    "deactivation_failed": ("failed", "Skill 停用失败。"),
    "run_requested": ("started", "已请求运行 Skill。"),
    "run_rejected": ("failed", "Skill 运行请求被拒绝。"),
    "run_succeeded": ("succeeded", "Skill 运行完成。"),
    "run_failed": ("failed", "Skill 运行失败。"),
    "runtime_health_started": ("started", "开始检查运行环境。"),
    "runtime_health_finished": (None, "运行环境检查已结束。"),
    "container_started": ("succeeded", "受控容器已启动。"),
    "container_finished": (None, "受控容器已结束。"),
    "cleanup_started": ("started", "开始清理运行资源。"),
    "cleanup_succeeded": ("succeeded", "运行资源已清理。"),
    "cleanup_failed": ("failed", "运行资源清理失败。"),
    "diagnostic_check_finished": (None, "基础诊断已结束。"),
    "instruction_load_started": ("started", "开始加载 Skill 说明。"),
    "instruction_load_succeeded": ("succeeded", "Skill 说明已加载。"),
    "instruction_load_failed": ("failed", "Skill 说明加载失败。"),
    "resource_read_started": ("started", "开始读取 Skill 资源。"),
    "resource_read_succeeded": ("succeeded", "Skill 资源已读取。"),
    "resource_read_failed": ("failed", "Skill 资源读取失败。"),
    "chat_error": ("failed", "聊天请求失败。"),
}


class OperationContext:
    """Server-owned correlation ID and thread-safe sequence allocator."""

    def __init__(self, thread_id: str | None, request_id: str | None):
        self._operation_id = str(uuid4())
        self._thread_id = thread_id
        self._request_id = request_id
        self._sequence = 0
        self._lock = Lock()

    @classmethod
    def create(cls, thread_id: str | None, request_id: str | None) -> "OperationContext":
        return cls(thread_id, request_id)

    @property
    def operation_id(self) -> str:
        return self._operation_id

    @property
    def thread_id(self) -> str | None:
        return self._thread_id

    @property
    def request_id(self) -> str | None:
        return self._request_id

    def next_sequence(self) -> int:
        with self._lock:
            self._sequence += 1
            return self._sequence


class AuditMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    network_policy: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9_]+$")
    adapter_ref: str | None = Field(default=None, max_length=128, pattern=r"^[a-zA-Z0-9_.@-]+$")


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    audit_id: str
    operation_id: str
    sequence: int = Field(ge=1)
    error_id: str | None = Field(default=None, max_length=120, pattern=r"^[a-zA-Z0-9_-]+$")
    thread_id: str | None = Field(default=None, max_length=120, pattern=r"^[a-zA-Z0-9_-]+$")
    request_id: str | None = Field(default=None, max_length=120, pattern=r"^[a-zA-Z0-9_-]+$")
    skill_id: str | None = Field(default=None, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")
    skill_version: str | None = Field(default=None, max_length=80, pattern=r"^[a-zA-Z0-9_.+-]+$")
    skill_ref: str | None = Field(default=None, max_length=209)
    source_package_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    capability_profile: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9_]+$")
    event_type: str
    status: str
    execution_status: Literal["not_started", "running", "succeeded", "failed", "unknown"] | None = None
    summary: str
    error_code: Literal["invalid_url", "unknown_source", "non_package_source", "download_timeout", "download_failed", "package_validation_failed", "stage_failed", "skill_not_found", "skill_not_active", "skill_not_loadable", "skill_registry_disabled", "skill_registry_unavailable", "skill_integrity_mismatch", "skill_content_hash_mismatch", "skill_content_too_large", "instruction_only", "skill_resource_type_unsupported", "skill_resource_too_large", "skill_resource_missing", "sandbox_unavailable", "network_policy_unavailable", "skill_timeout", "invalid_skill_output", "skill_execution_failed", "invalid_skill_id", "invalid_skill_input", "local_skill_execution_disabled", "skill_resource_path_invalid", "agent_store_error", "agent_tool_error", "agent_model_error", "agent_internal_error"] | None = None
    diagnostic_code: Literal["runtime_timeout", "proxy_not_ready", "docker_unavailable", "runtime_image_missing", "store_unavailable", "erp_unavailable", "mcp_unavailable", "registry_unavailable", "cleanup_failed"] | None = None
    next_action: Literal["none", "retry", "confirm_preflight", "activate_skill", "enable_skill_registry", "configure_runtime", "start_local_skill_topology", "check_local_resources", "restage_skill", "reduce_skill_content", "run_supported_profile"] = "none"
    metadata: AuditMetadata = Field(default_factory=AuditMetadata)
    created_at: datetime
    retention_until: datetime
    schema_version: int = 1

    @model_validator(mode="after")
    def validate_event_template(self):
        expected_ref = f"{self.skill_id}@{self.skill_version}" if self.skill_id and self.skill_version else None
        if self.skill_ref != expected_ref:
            raise ValueError("invalid skill reference")
        template = _EVENTS.get(self.event_type)
        if template is None:
            raise ValueError("unknown audit event")
        expected, summary = template
        if self.summary != summary or (expected is not None and self.status != expected):
            raise ValueError("invalid audit event template")
        if expected is None and self.status not in {"succeeded", "failed", "unknown"}:
            raise ValueError("invalid audit event status")
        return self

    @field_validator("created_at", "retention_until")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("timestamp must be UTC")
        return value


_INPUT_FIELDS = {"skill_id", "skill_version", "source_package_hash", "capability_profile", "metadata", "error_id", "error_code", "diagnostic_code", "next_action", "execution_status"}

_OPTIONAL_ENUM_FIELDS = {
    "error_code": Literal["invalid_url", "unknown_source", "non_package_source", "download_timeout", "download_failed", "package_validation_failed", "stage_failed", "skill_not_found", "skill_not_active", "skill_not_loadable", "skill_registry_disabled", "skill_registry_unavailable", "skill_integrity_mismatch", "skill_content_hash_mismatch", "skill_content_too_large", "instruction_only", "skill_resource_type_unsupported", "skill_resource_too_large", "skill_resource_missing", "sandbox_unavailable", "network_policy_unavailable", "skill_timeout", "invalid_skill_output", "skill_execution_failed", "invalid_skill_id", "invalid_skill_input", "local_skill_execution_disabled", "skill_resource_path_invalid", "agent_store_error", "agent_tool_error", "agent_model_error", "agent_internal_error"] | None,
    "diagnostic_code": Literal["runtime_timeout", "proxy_not_ready", "docker_unavailable", "runtime_image_missing", "store_unavailable", "erp_unavailable", "mcp_unavailable", "registry_unavailable", "cleanup_failed"] | None,
    "next_action": Literal["none", "retry", "confirm_preflight", "activate_skill", "enable_skill_registry", "configure_runtime", "start_local_skill_topology", "check_local_resources", "restage_skill", "reduce_skill_content", "run_supported_profile"],
    "execution_status": Literal["not_started", "running", "succeeded", "failed", "unknown"] | None,
}
_OPTIONAL_ENUM_ADAPTERS = {name: TypeAdapter(annotation) for name, annotation in _OPTIONAL_ENUM_FIELDS.items()}


def build_audit_event(context: OperationContext, event_type: str, status: str, *, fields: dict) -> AuditEvent:
    """Construct an event without accepting caller-provided IDs or text."""
    if event_type not in _EVENTS or status not in {"started", "succeeded", "failed", "unknown"}:
        raise ValueError("unknown audit event or status")
    expected, summary = _EVENTS[event_type]
    if (expected is not None and status != expected) or (expected is None and status not in {"succeeded", "failed", "unknown"}):
        raise ValueError("status does not match event type")
    if not isinstance(fields, dict) or fields.keys() - _INPUT_FIELDS:
        raise ValueError("unapproved audit fields")
    values = dict(fields)
    # Keep the contract strict. Lifecycle producers may use the filter below
    # when adapting optional diagnostics from evolving runtime components.
    values["skill_ref"] = f"{values['skill_id']}@{values['skill_version']}" if values.get("skill_id") and values.get("skill_version") else None
    if "metadata" in values:
        values["metadata"] = AuditMetadata.model_validate(values["metadata"])
    now = datetime.now(timezone.utc)
    event = AuditEvent(audit_id=str(uuid4()), operation_id=context.operation_id,
                       sequence=context.next_sequence(), thread_id=context.thread_id,
                       request_id=context.request_id, event_type=event_type, status=status,
                       summary=summary, created_at=now, retention_until=now + timedelta(days=30), **values)
    if len(event.model_dump_json().encode("utf-8")) > 8192:
        raise ValueError("audit event exceeds 8 KiB")
    return event


def filter_optional_audit_fields(fields: dict) -> dict:
    """Drop unknown optional enum values while retaining safe correlation data."""
    values = dict(fields)
    for name, adapter in _OPTIONAL_ENUM_ADAPTERS.items():
        if name not in values:
            continue
        try:
            values[name] = adapter.validate_python(values[name])
        except Exception:
            values.pop(name, None)
    return values


def derive_operation_status(events: list[AuditEvent]) -> tuple[str, str]:
    """Return execution and cleanup separately; missing completion stays unknown."""
    execution, cleanup = "incomplete", "unknown"
    for event in sorted(events, key=lambda item: item.sequence):
        if event.event_type == "run_succeeded":
            execution = "succeeded"
        elif event.event_type in {"run_failed", "run_rejected"}:
            execution = event.execution_status or "failed"
        elif event.event_type == "cleanup_succeeded":
            cleanup = "succeeded"
        elif event.event_type == "cleanup_failed":
            cleanup = "failed"
    return execution, cleanup
