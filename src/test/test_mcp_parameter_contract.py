"""In-process FastMCP-to-ERP parameter and payload mapping tests."""
import json
import unittest

import httpx
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from src.mcp_server.http_base import erp_client
from src.mcp_server.tools.inventory_tools import register_inventory_tools
from src.mcp_server.tools.order_tools import register_order_tools
from src.mcp_server.tools.parts_tools import register_parts_tools
from src.mcp_server.tools.suppliers_tools import register_supplier_tools
from src.test_erp.app import create_app
from src.test_erp.seed import reset_database


def decode_tool_result(result):
    if result.is_error:
        raise AssertionError(f"MCP returned tool error: {result.content!r}")
    text = next(
        (item.text for item in result.content if getattr(item, "text", None) is not None),
        None,
    )
    if text is None:
        raise AssertionError(f"MCP returned no text content: {result.content!r}")
    return json.loads(text)


class TestMcpParameterContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app("sqlite://")
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.http_client_before = erp_client._client
        self.erp_http = httpx.AsyncClient(
            base_url="http://testserver",
            transport=httpx.ASGITransport(app=self.app),
        )
        erp_client._client = self.erp_http
        self.server = FastMCP("parameter-contract")
        register_supplier_tools(self.server)
        register_parts_tools(self.server)
        register_order_tools(self.server)
        register_inventory_tools(self.server)
        self.client = Client(self.server)
        await self.client.__aenter__()

    async def asyncTearDown(self):
        await self.client.__aexit__(None, None, None)
        await self.erp_http.aclose()
        erp_client._client = self.http_client_before
        self.app.state.engine.dispose()

    async def call(self, name, args=None):
        return decode_tool_result(await self.client.call_tool(name, args))

    async def test_all_twenty_three_tools_map_valid_arguments_to_erp(self):
        cases = [
            ("supplier_query", {"name": ""}),
            ("supplier_page", {"current": 1, "size": 2, "credit_rating": "A"}),
            ("supplier_get", {"id": 1}),
            ("supplier_create", {"supplier_code": "SUP-MCP-NEW", "name": "MCP测试供应商"}),
            ("supplier_update_status", {"id": 10, "status": 0}),
            ("part_query", {"id": 1}),
            ("part_search", {"name": "活塞"}),
            ("part_by_supplier", {"supplier_id": 1}),
            ("part_page", {"current": 1, "size": 2, "supplier_id": 1}),
            ("part_create", {"part_code": "PART-MCP-NEW", "name": "MCP测试零件", "purchase_price": 12.5, "supplier_id": 1}),
            ("order_create", {"order_data": json.dumps({"orderNumber": "PO-MCP-NEW", "orderDetail": [{"partId": 1, "quantity": 2, "unitPrice": 10}]})}),
            ("order_update", {"id": 1, "order_data": json.dumps({"orderNumber": "PO202601001", "orderDetail": [{"partId": 1, "quantity": 3, "unitPrice": 10}]})}),
            ("order_page", {"current": 1, "size": 2, "order_number": "PO2026", "start_date": "2026-01-01", "end_date": "2026-01-31"}),
            ("order_get", {"id": 1}),
            ("order_search_details", {"part_name": "活塞", "start_date": "2026-01-01", "end_date": "2026-01-31"}),
            ("order_statistics", {"start_date": "2026-01-01", "end_date": "2026-01-31"}),
            ("order_update_status", {"id": 1, "status": 1}),
            ("inventory_warning", {}),
            ("inventory_page", {"current": 1, "size": 2, "part_name": "活塞", "warehouse_location": "主仓库"}),
            ("inventory_check", {}),
            ("inventory_inbound", {"part_id": 1, "quantity": 1, "warehouse_location": "MCP测试仓"}),
            ("inventory_outbound", {"part_id": 1, "quantity": 1}),
            ("inventory_get", {"id": 1}),
        ]
        tools = {tool.name for tool in await self.client.list_tools()}
        self.assertEqual(len(cases), 23)
        self.assertEqual({name for name, _ in cases}, tools)

        for name, arguments in cases:
            with self.subTest(tool=name, arguments=arguments):
                payload = await self.call(name, arguments)
                self.assertEqual(payload.get("code"), 200, (name, payload))
                self.assertEqual(payload.get("message"), "success", (name, payload))
                self.assertIn("data", payload, (name, payload))
                if name == "supplier_page":
                    self.assertTrue(all(row["creditRating"] == "A" for row in payload["data"]["records"]))
                elif name == "part_page":
                    self.assertTrue(all(row["supplierId"] == 1 for row in payload["data"]["records"]))
                elif name == "order_page":
                    self.assertTrue(all(row["orderTime"].startswith("2026-01-") for row in payload["data"]["records"]))
                elif name == "inventory_page":
                    self.assertTrue(all("活塞" in row["partDetail"]["name"] for row in payload["data"]["records"]))

    async def test_parameterized_tools_reject_invalid_arguments_at_the_correct_layer(self):
        cases = [
            ("supplier_query", {}, 400),
            ("supplier_page", {"current": 0}, 400),
            ("supplier_get", {"id": 9999}, 404),
            ("supplier_create", {"supplier_code": "SUP-MISSING-NAME"}, 400),
            ("supplier_update_status", {"id": 1, "status": 2}, 400),
            ("part_query", {"id": 9999}, 404),
            ("part_search", {"name": 1}, 400),
            ("part_by_supplier", {"supplier_id": 9999}, 404),
            ("part_page", {"supplier_id": -1}, 400),
            ("part_create", {"part_code": "PART-BAD-SUPPLIER", "name": "Bad", "purchase_price": 1, "supplier_id": 9999}, 400),
            ("order_create", {"order_data": "{bad json"}, 400),
            ("order_update", {"id": 2, "order_data": json.dumps({"orderNumber": "PO202602002", "orderDetail": [{"partId": 1, "quantity": 1, "unitPrice": 10}]})}, 400),
            ("order_page", {"size": 101}, 400),
            ("order_get", {"id": 9999}, 404),
            ("order_search_details", {"start_date": "2026-02-01", "end_date": "2026-01-01"}, 400),
            ("order_statistics", {"start_date": "2026-02-01", "end_date": "2026-01-01"}, 400),
            ("order_update_status", {"id": 1, "status": 2}, 400),
            ("inventory_page", {"size": 101}, 400),
            ("inventory_inbound", {"part_id": 1, "quantity": 0}, 400),
            ("inventory_outbound", {"part_id": 1, "quantity": 0}, 400),
            ("inventory_get", {"id": 9999}, 404),
        ]
        before_inventory = (await self.call("inventory_get", {"id": 1}))["data"]["currentQuantity"]
        before_orders = (await self.call("order_page", {"size": 100}))["data"]["total"]

        for name, arguments, expected_code in cases:
            with self.subTest(tool=name, arguments=arguments):
                try:
                    payload = await self.call(name, arguments)
                except ToolError:
                    payload = {"code": 400, "message": "MCP input schema validation failed", "data": None}
                self.assertEqual(payload.get("code"), expected_code, (name, payload))
                self.assertIsInstance(payload.get("message"), str)
                self.assertTrue(payload["message"].strip())
                self.assertIsNone(payload.get("data"))

        after_inventory = (await self.call("inventory_get", {"id": 1}))["data"]["currentQuantity"]
        after_orders = (await self.call("order_page", {"size": 100}))["data"]["total"]
        self.assertEqual(after_inventory, before_inventory)
        self.assertEqual(after_orders, before_orders)

    async def test_mcp_preserves_erp_parameter_error_envelope(self):
        payload = await self.call("inventory_inbound", {"part_id": 1, "quantity": 0})

        self.assertEqual(payload.get("code"), 400)
        self.assertIsInstance(payload.get("message"), str)
        self.assertTrue(payload["message"].strip())
        self.assertIsNone(payload.get("data"))

        inventory = await self.call("inventory_get", {"id": 1})
        self.assertEqual(inventory["code"], 200)
        self.assertGreater(inventory["data"]["currentQuantity"], 0)

    async def test_mcp_maps_missing_required_input_to_tool_error_without_erp_call(self):
        requests = []
        original_send = self.erp_http.send

        async def capture_send(request, **kwargs):
            requests.append(request)
            return await original_send(request, **kwargs)

        self.erp_http.send = capture_send
        with self.assertRaises(ToolError):
            await self.client.call_tool("inventory_outbound", {"part_id": 1})
        self.assertEqual(requests, [])


if __name__ == "__main__":
    unittest.main()
