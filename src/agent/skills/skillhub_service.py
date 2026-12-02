"""Controlled adapter for SkillHub service-hosted Skills."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
import subprocess


_SKILL_REF_PATTERN = re.compile(r"^@[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}/[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$")
_MAX_INPUT_CHARS = 8_000


@dataclass(frozen=True)
class SkillHubRunResult:
    """Safe, user-presentable outcome of one remote SkillHub invocation."""

    status: str
    summary: str
    output: str = ""
    error_code: str | None = None
    next_action: str = "none"


class SkillHubServiceAdapter:
    """Run service-hosted Skills without exposing arbitrary CLI execution."""

    def run(self, skill_ref: str, input_text: str) -> SkillHubRunResult:
        if not isinstance(skill_ref, str) or not _SKILL_REF_PATTERN.fullmatch(skill_ref.strip()):
            return SkillHubRunResult(
                status="failed",
                summary="SkillHub Skill 标识无效，必须使用 @命名空间/技能名 格式。",
                error_code="invalid_skill_reference",
            )
        if not isinstance(input_text, str) or not input_text.strip():
            return SkillHubRunResult(
                status="failed",
                summary="SkillHub 调用内容不能为空。",
                error_code="invalid_input",
            )
        if len(input_text) > _MAX_INPUT_CHARS:
            return SkillHubRunResult(
                status="failed",
                summary=f"SkillHub 调用内容超过 {_MAX_INPUT_CHARS} 字符限制。",
                error_code="input_too_large",
            )

        token = os.getenv("SKILLHUB_API_KEY", "").strip()
        if not token:
            return SkillHubRunResult(
                status="authentication_required",
                summary="该 SkillHub 服务型 Skill 需要配置服务端访问凭据后才能运行。",
                error_code="skillhub_credentials_missing",
                next_action="configure_credentials",
            )

        timeout = _get_timeout()
        command = [
            "skillhub",
            "run",
            "--skill",
            skill_ref.strip(),
            "--token",
            token,
            input_text.strip(),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                shell=False,
            )
        except FileNotFoundError:
            return SkillHubRunResult(
                status="failed",
                summary="SkillHub CLI 不可用，无法调用远程 Skill。",
                error_code="skillhub_cli_unavailable",
                next_action="configure_skillhub",
            )
        except subprocess.TimeoutExpired:
            return SkillHubRunResult(
                status="failed",
                summary="SkillHub 远程调用超时。",
                error_code="skillhub_timeout",
                next_action="retry",
            )

        stdout = (completed.stdout or "").strip()
        stderr = (completed.stderr or "").strip()
        combined = "\n".join(part for part in (stdout, stderr) if part)[:20_000]
        if completed.returncode == 0:
            return SkillHubRunResult(
                status="succeeded",
                summary="SkillHub 服务型 Skill 已完成调用。",
                output=combined,
            )
        if _is_authentication_error(combined):
            return SkillHubRunResult(
                status="authentication_required",
                summary="SkillHub 凭据无效或已失效，当前远程 Skill 未被执行。",
                error_code="skillhub_authentication_required",
                next_action="configure_credentials",
            )
        return SkillHubRunResult(
            status="failed",
            summary="SkillHub 服务型 Skill 调用失败。",
            error_code="skillhub_run_failed",
            next_action="retry",
        )


def _get_timeout() -> int:
    try:
        configured = int(os.getenv("SKILLHUB_RUN_TIMEOUT_SECONDS", "60"))
    except ValueError:
        return 60
    return min(max(configured, 1), 300)


def _is_authentication_error(message: str) -> bool:
    normalized = message.lower()
    return any(token in normalized for token in ("未登录", "请先执行: skillhub login", "unauthorized", "authentication", "invalid token"))
