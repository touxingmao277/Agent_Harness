"""统一 JSON 响应结构辅助函数。"""
from typing import Any


def success(data: Any, message: str = "success") -> dict[str, Any]:
    return {"code": 200, "message": message, "data": data}
