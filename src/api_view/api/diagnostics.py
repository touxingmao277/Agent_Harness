"""只读诊断接口。

从应用状态获取诊断服务，返回依赖组件的安全状态摘要；
指定 Skill 不存在时返回 404，不暴露底层异常或连接凭据。
"""

from fastapi import APIRouter, Request

from ...agent.backends.sandbox_holder import get_sandbox_state
from ..services.diagnostic_service import DiagnosticService

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])


def _service(request: Request) -> DiagnosticService:
    service = getattr(request.app.state, "diagnostic_service", None)
    return service or DiagnosticService()


@router.get("")
async def get_diagnostics(request: Request):
    result = await _service(request).get_diagnostics()
    return {"status": result.status, "checked_at": result.checked_at.isoformat(),
            "agent_backend": get_sandbox_state(), "audit_writer": result.audit_writer,
            "items": [item.__dict__ | {"checked_at": item.checked_at.isoformat()} for item in result.items]}


@router.get("/skills/{skill_id}")
async def get_skill_diagnostics(skill_id: str, request: Request):
    result = await _service(request).get_skill_diagnostics(skill_id)
    if result is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Skill diagnostics unavailable")
    return result
