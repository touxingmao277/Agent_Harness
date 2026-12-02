"""Contract regression: every HTTP endpoint consumed by an MCP tool."""
import unittest

from fastapi.testclient import TestClient

from src.test_erp.app import create_app
from src.test_erp.models import Base
from src.test_erp.seed import reset_database


class TestMcpHttpContract(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        Base.metadata.create_all(self.app.state.engine)
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.engine.dispose()

    def test_all_twenty_three_mcp_routes_keep_their_contract(self) -> None:
        calls = [
            ("GET", "/api/suppliers/search", {"params": {"name": ""}}),
            ("GET", "/api/suppliers/page", {"params": {"current": 1, "size": 2}}),
            ("GET", "/api/suppliers/get/1", {}),
            ("POST", "/api/suppliers/create", {"json": {"supplierCode": "SUP-CONTRACT", "name": "契约供应商"}}),
            ("PATCH", "/api/suppliers/update-status/1", {"params": {"status": 0}}),
            ("GET", "/api/parts/get/1", {}),
            ("GET", "/api/parts/search", {"params": {"name": "活塞"}}),
            ("GET", "/api/parts/supplier/1", {}),
            ("GET", "/api/parts/page", {"params": {"current": 1, "size": 2}}),
            ("POST", "/api/parts/create", {"json": {"partCode": "PART-CONTRACT", "name": "契约零件", "purchasePrice": 12, "supplierId": 1}}),
        ]
        created_order = self.client.post("/api/orders/create", json={
            "orderNumber": "PO-CONTRACT-001", "status": 0,
            "orderDetail": [{"partId": 1, "quantity": 2, "unitPrice": 12.5}],
        })
        self.assertEqual(created_order.status_code, 200, created_order.text)
        created_payload = created_order.json()
        self.assertEqual(created_payload.get("code"), 200)
        self.assertIn("orderDetail", created_payload["data"])
        order_id = created_payload["data"]["id"]
        calls.extend([
            ("PUT", f"/api/orders/update/{order_id}", {"json": {
                "orderNumber": "PO-CONTRACT-001", "status": 0,
                "orderDetail": [{"partId": 1, "quantity": 3, "unitPrice": 12.5}],
            }}),
            ("GET", "/api/orders/page", {"params": {"current": 1, "size": 2}}),
            ("GET", f"/api/orders/get/{order_id}", {}),
            ("GET", "/api/orders/search-details", {"params": {"partName": "活塞"}}),
            ("GET", "/api/orders/statistics", {}),
            ("PATCH", f"/api/orders/update-status/{order_id}", {"params": {"status": 1}}),
            ("GET", "/api/inventory/warning", {}),
            ("GET", "/api/inventory/page", {"params": {"current": 1, "size": 2}}),
            ("GET", "/api/inventory/check", {}),
            ("POST", "/api/inventory/inbound", {"params": {"partId": 1, "quantity": 1}}),
            ("POST", "/api/inventory/outbound", {"params": {"partId": 1, "quantity": 1}}),
            ("GET", "/api/inventory/get/1", {}),
        ])

        self.assertEqual(len(calls) + 1, 23)
        responses = []
        for method, path, kwargs in calls:
            response = self.client.request(method, path, **kwargs)
            self.assertEqual(response.status_code, 200, f"{method} {path}: {response.text}")
            payload = response.json()
            self.assertEqual(payload.get("code"), 200, f"{method} {path}: {payload}")
            self.assertEqual(payload.get("message"), "success", f"{method} {path}: {payload}")
            self.assertIn("data", payload, f"{method} {path}: {payload}")
            responses.append((path, payload["data"]))

        for path, data in responses:
            if path.endswith("/page"):
                self.assertEqual(
                    {"records", "total", "current", "size", "pages"} - data.keys(),
                    set(),
                    f"Invalid pagination payload from {path}: {data}",
                )

    def test_invalid_write_requests_return_structured_errors(self) -> None:
        cases = [
            ("POST", "/api/suppliers/create", {"json": {"supplierCode": "SUP-001", "name": "duplicate"}}, 409),
            ("POST", "/api/parts/create", {"json": {"partCode": "BAD", "name": "bad", "purchasePrice": -1}}, 400),
            ("POST", "/api/orders/create", {"json": {"orderNumber": "PO-EMPTY", "orderDetail": []}}, 400),
            ("POST", "/api/inventory/outbound", {"params": {"partId": 6, "quantity": 1}}, 400),
        ]

        for method, path, kwargs, expected_status in cases:
            with self.subTest(method=method, path=path):
                response = self.client.request(method, path, **kwargs)
                self.assertEqual(response.status_code, expected_status, response.text)
                payload = response.json()
                self.assertEqual(payload["code"], expected_status)
                self.assertIsInstance(payload["message"], str)
                self.assertIsNone(payload["data"])


if __name__ == "__main__":
    unittest.main()
