"""Common JSON response envelope helpers."""
from typing import Any


def success(data: Any, message: str = "success") -> dict[str, Any]:
    return {"code": 200, "message": message, "data": data}
