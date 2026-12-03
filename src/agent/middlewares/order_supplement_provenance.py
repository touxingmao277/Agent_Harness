"""Keep order supplement fields grounded in the user's current request."""

import json
from typing import Any, Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from ..tools.hitl_tools import normalize_order_data, parse_supplement_text


class OrderSupplementProvenanceMiddleware(AgentMiddleware):
    """Remove quantities, prices, and order numbers invented from tool data."""

    def __init__(self) -> None:
        self.tools = []

    @property
    def name(self) -> str:
        return "OrderSupplementProvenanceMiddleware"

    @staticmethod
    def _latest_user_text(state: Any) -> str:
        for message in reversed((state or {}).get("messages", [])):
            if getattr(message, "type", "") == "human":
                return str(getattr(message, "content", "") or "")
        return ""

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        if str(request.tool_call.get("name", "")) != "request_order_info":
            return await handler(request)
        args = request.tool_call.get("args") or {}
        if not isinstance(args, dict):
            return await handler(request)
        try:
            data = json.loads(args.get("extracted_data", "{}"))
        except (TypeError, json.JSONDecodeError):
            return await handler(request)
        if not isinstance(data, dict):
            return await handler(request)

        text = self._latest_user_text(request.state)
        grounded = parse_supplement_text(text, {})
        data = normalize_order_data(data)
        details = data.get("orderDetail")
        if not isinstance(details, list) or not details:
            details = [{}]
        details = [dict(item) if isinstance(item, dict) else {} for item in details]
        grounded_details = grounded.get("orderDetail") or [{}]
        for field in ("quantity", "unitPrice"):
            for index, detail in enumerate(details):
                if index >= len(grounded_details) or detail.get(field) != grounded_details[index].get(field):
                    detail.pop(field, None)
        if not grounded.get("orderNumber") or data.get("orderNumber") != grounded["orderNumber"]:
            data.pop("orderNumber", None)
        data["orderDetail"] = details
        updated_args = {**args, "extracted_data": json.dumps(data, ensure_ascii=False)}
        return await handler(request.override(tool_call={**request.tool_call, "args": updated_args}))
