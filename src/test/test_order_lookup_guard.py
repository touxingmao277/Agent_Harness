"""Runtime guard tests for read-only order lookup turns."""
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from src.agent.middlewares.order_lookup_guard import OrderLookupGuardMiddleware


class TestOrderLookupGuard(unittest.IsolatedAsyncioTestCase):
    async def test_blocks_order_supplement_and_writes_during_lookup(self):
        middleware = OrderLookupGuardMiddleware()
        handler = AsyncMock(return_value=ToolMessage(content="executed", tool_call_id="call-1"))
        for name in ("request_order_info", "order_create", "order_update", "order_update_status"):
            with self.subTest(name=name):
                request = ToolCallRequest(
                    tool_call={"name": name, "args": {}, "id": "call-1"},
                    tool=None,
                    state={"review_task_type": "order_lookup"},
                    runtime=None,
                )
                result = await middleware.awrap_tool_call(request, handler)
                self.assertEqual(result.status, "error")
                self.assertIn("只读订单查询", result.content)
        handler.assert_not_awaited()

    async def test_allows_order_page_and_writes_in_other_tasks(self):
        middleware = OrderLookupGuardMiddleware()
        handler = AsyncMock(return_value=ToolMessage(content="executed", tool_call_id="call-1"))
        request = ToolCallRequest(
            tool_call={"name": "order_page", "args": {}, "id": "call-1"},
            tool=None,
            state={"review_task_type": "order_lookup"},
            runtime=None,
        )
        result = await middleware.awrap_tool_call(request, handler)
        self.assertEqual(result.content, "executed")
        handler.assert_awaited_once()
