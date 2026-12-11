"""订单补充来源测试：验证数量、单价和订单号来自用户输入。"""

import json
import unittest
from unittest.mock import AsyncMock

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest

from src.agent.middlewares.order_supplement_provenance import OrderSupplementProvenanceMiddleware


class TestOrderSupplementProvenance(unittest.IsolatedAsyncioTestCase):
    async def test_removes_model_invented_order_fields_before_supplement(self):
        request = ToolCallRequest(
            tool_call={"name": "request_order_info", "id": "call-1", "args": {
                "extracted_data": json.dumps({"partId": 1, "orderNumber": "PO-TEST-001", "quantity": 1, "unitPrice": 12.0}),
                "missing_fields": "[]",
            }},
            tool=None, state={"messages": [HumanMessage(content="帮我下单购买零件 1")]}, runtime=None,
        )
        handler = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="call-1"))
        await OrderSupplementProvenanceMiddleware().awrap_tool_call(request, handler)
        actual = handler.await_args.args[0]
        data = json.loads(actual.tool_call["args"]["extracted_data"])
        self.assertEqual(data, {"orderDetail": [{"partId": 1}]})

    async def test_preserves_user_supplied_order_fields(self):
        request = ToolCallRequest(
            tool_call={"name": "request_order_info", "id": "call-2", "args": {
                "extracted_data": json.dumps({"partId": 1, "orderNumber": "PO-TEST-006", "quantity": 2, "unitPrice": 12.5}),
                "missing_fields": "[]",
            }},
            tool=None, state={"messages": [HumanMessage(content="下单，订单号 PO-TEST-006，零件 1，数量 2，单价 12.50")]}, runtime=None,
        )
        handler = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="call-2"))
        await OrderSupplementProvenanceMiddleware().awrap_tool_call(request, handler)
        data = json.loads(handler.await_args.args[0].tool_call["args"]["extracted_data"])
        self.assertEqual(data["orderNumber"], "PO-TEST-006")
        self.assertEqual(data["orderDetail"][0], {"partId": 1, "quantity": 2, "unitPrice": 12.5})
