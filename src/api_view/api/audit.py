"""本机只读审计查询接口。

接口先校验操作或错误标识，再查询审计仓储；查询异常统一转换为安全错误，
避免把数据库异常细节直接返回给客户端。
"""

from datetime import datetime, timezone
from uuid import UUID
import re

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/audit", tags=["audit"])


def _validate_id(value: str) -> str:
    try:
        return str(UUID(value))
    except (TypeError, ValueError):
        if re.fullmatch(r"(?:local-skill|skill|operation)-[A-Za-z0-9_-]{1,100}", value or ""):
            return value
        raise HTTPException(status_code=404, detail="Audit record not found") from None


def _validate_error_id(value: str) -> str:
    if re.fullmatch(r"[A-Fa-f0-9]{32}", value or ""):
        return value.lower()
    return _validate_id(value)


@router.get("/errors/{error_id}")
async def get_error_audit(error_id: str, request: Request):
    error_id = _validate_error_id(error_id)
    repository = getattr(request.app.state, "audit_repository", None)
    if repository is None:
        raise HTTPException(status_code=503, detail="Audit records unavailable")
    try:
        event = await repository.find_error(error_id, datetime.now(timezone.utc))
    except Exception:
        raise HTTPException(status_code=503, detail="Audit records unavailable") from None
    if event is None:
        raise HTTPException(status_code=404, detail="Audit record not found")
    return {
        "operation_id": None if event.event_type == "chat_error" else event.operation_id,
        "association_status": "unknown" if event.event_type == "chat_error" else "associated",
        "error_id": event.error_id,
        "error_code": event.error_code,
        "diagnostic_code": event.diagnostic_code,
        "summary": event.summary,
        "next_action": event.next_action,
        "status": event.status,
    }


@router.get("/{operation_id}")
async def get_operation_audit(operation_id: str, request: Request,
                              after_sequence: int | None = Query(default=None, ge=0),
                              limit: int = Query(default=50, ge=1, le=100)):
    operation_id = _validate_id(operation_id)
    repository = getattr(request.app.state, "audit_repository", None)
    if repository is None:
        raise HTTPException(status_code=503, detail="Audit records unavailable")
    try:
        events = await repository.list_operation(operation_id, after_sequence, limit, datetime.now(timezone.utc))
    except Exception:
        raise HTTPException(status_code=503, detail="Audit records unavailable") from None
    if not events:
        raise HTTPException(status_code=404, detail="Audit record not found")
    return {"operation_id": operation_id, "events": [event.model_dump(mode="json") for event in events],
            "next_after_sequence": events[-1].sequence}
