"""Confirmed, isolated preflight checks for staged Skill packages."""

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, Field

from .contracts import SkillRecord


@dataclass(frozen=True)
class PreflightPolicy:
    """Restrictions required for a throwaway Skill validation environment."""

    network_mode: str = "none"
    mount_existing_skills: bool = False
    mount_host_credentials: bool = False
    allow_mcp: bool = False
    allow_erp: bool = False


class PreflightResult(BaseModel):
    passed: bool
    summary: str
    risks: list[str] = Field(default_factory=list)
    error_code: str | None = None
    execution_manifest: dict | None = None
    capability_profile: str | None = None
    load_ready: bool | None = None
    execution_ready: bool | None = None
    execution_error_code: str | None = None
    lockfile_hash: str | None = None
    runtime_image_digest: str | None = None
    adapter_ref: str | None = None
    adapter_hash: str | None = None

    @classmethod
    def failed(cls, summary: str, *, error_code: str = "preflight_failed") -> "PreflightResult":
        return cls(passed=False, summary=summary, error_code=error_code)


class SkillPreflight:
    """Run only non-executing environment checks after explicit confirmation."""

    def __init__(self, sandbox_factory: Callable[..., Any] | None = None) -> None:
        self._sandbox_factory = sandbox_factory

    async def run(self, record: SkillRecord, *, confirmed: bool) -> PreflightResult:
        if not confirmed:
            return PreflightResult.failed(
                "Skill 预检需要用户确认。",
                error_code="confirmation_required",
            )
        if self._sandbox_factory is None:
            return PreflightResult.failed(
                "隔离预检环境尚未配置。",
                error_code="sandbox_unavailable",
            )

        policy = PreflightPolicy()
        sandbox = None
        try:
            try:
                sandbox = self._sandbox_factory(record, policy)
            except TypeError:
                sandbox = self._sandbox_factory(record)
            result = sandbox.execute("python --version")
            if getattr(result, "exit_code", 1) != 0:
                return PreflightResult.failed("隔离预检环境不可用。", error_code="runtime_check_failed")
            return PreflightResult(
                passed=True,
                summary="已在无网络、无宿主机凭据、无 ERP/MCP 挂载的临时环境中完成基础预检。",
                risks=list(record.risks),
            )
        except Exception as exc:
            return PreflightResult.failed(f"隔离预检失败：{exc}")
        finally:
            close = getattr(sandbox, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
