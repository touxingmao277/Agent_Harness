"""Typed contracts for Skill request classification and package validation."""

from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, Field


class SkillRequestType(StrEnum):
    CLI_BOOTSTRAP = "cli_bootstrap"
    CATALOG_SKILL = "catalog_skill"
    PACKAGE_SKILL = "package_skill"


class PackageValidationResult(BaseModel):
    valid: bool
    manifest: dict | None = None
    files: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    license: str | None = None
    error_code: str | None = None


class SkillStatus(StrEnum):
    STAGED = "staged"
    VALIDATED = "validated"
    APPROVAL_PENDING = "approval_pending"
    INSTALLED_DISABLED = "installed_disabled"
    ACTIVE = "active"
    FAILED = "failed"
    QUARANTINED = "quarantined"


class SkillRecord(BaseModel):
    skill_id: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=80)
    source_url: str = Field(min_length=1, max_length=2_000)
    content_hash: str = Field(min_length=1, max_length=256)
    status: SkillStatus = SkillStatus.STAGED
    dependencies: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    storage_path: str | None = None
    preflight_summary: str | None = None
    capability_profile: str | None = None
    load_ready: bool = False
    execution_manifest: dict | None = None
    execution_ready: bool = False
    execution_error_code: str | None = None
    license: str | None = None
    lockfile_hash: str | None = None
    runtime_image_digest: str | None = None
    adapter_ref: str | None = None
    source_package_hash: str | None = None
    adapter_hash: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
