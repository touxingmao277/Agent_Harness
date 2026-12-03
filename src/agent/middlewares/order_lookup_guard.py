"""Enforce read-only behavior for order lookup tasks at the tool boundary."""

from typing import Any, Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware, ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command


class OrderLookupGuardMiddleware(AgentMiddleware):
    """Prevent a model from turning an order lookup into a write workflow."""

    _BLOCKED_TOOLS = {
        "request_order_info",
        "order_create",
        "order_update",
        "order_update_status",
    }

    def __init__(self) -> None:
        self.tools = []

    @property
    def name(self) -> str:
        return "OrderLookupGuardMiddleware"

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        task_type = (request.state or {}).get("review_task_type")
        tool_name = str(request.tool_call.get("name", ""))
        if task_type == "order_lookup" and tool_name in self._BLOCKED_TOOLS:
            return ToolMessage(
                content="当前是只读订单查询，禁止补充订单字段或执行创建、修改、状态变更操作。",
                tool_call_id=str(request.tool_call.get("id", "")),
                status="error",
            )
        return await handler(request)
