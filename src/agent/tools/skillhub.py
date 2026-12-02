"""Agent-facing, structured tools for SkillHub service-hosted Skills."""

from __future__ import annotations

import uuid

from langchain_core.tools import tool

from ..skills.skill_request_context import mark_skillhub_failure
from ..skills.skillhub_service import SkillHubServiceAdapter


@tool(response_format="content_and_artifact")
def run_skillhub_skill(skill_ref: str, input_text: str) -> tuple[str, dict]:
    """调用 SkillHub 服务型 Skill。

    仅当用户明确要求使用 `@命名空间/技能名` 形式的 SkillHub Skill 时调用。
    调用失败时如需改用网页搜索，必须先获得用户明确同意；不得自行回退。
    """

    result = SkillHubServiceAdapter().run(skill_ref, input_text)
    if result.status != "succeeded":
        mark_skillhub_failure()
    operation = {
        "operation_id": f"skillhub-{uuid.uuid4()}",
        "type": "skillhub_service",
        "status": result.status,
        "summary": result.summary,
        "skill_ref": skill_ref,
        "provider": "skillhub",
        "error_code": result.error_code,
        "next_action": result.next_action,
    }
    content = result.output if result.status == "succeeded" and result.output else result.summary
    return content, {"skill_operation": operation}
