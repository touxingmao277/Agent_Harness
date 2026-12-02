"""Boundary and no-side-effect tests for test ERP request parameters."""
import unittest

from fastapi.testclient import TestClient

from src.test_erp.app import create_app
from src.test_erp.models import Inventory, PurchaseOrder, Supplier
from src.test_erp.seed import reset_database
from sqlalchemy import select


class TestErpParameterValidation(unittest.TestCase):
    def setUp(self):
        self.app = create_app("sqlite://")
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.app.state.engine.dispose()

    def assert_error_envelope(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        payload = response.json()
        self.assertEqual(payload.get("code"), status)
        self.assertIsInstance(payload.get("message"), str)
        self.assertTrue(payload["message"].strip())
        self.assertIsNone(payload.get("data"))

    def test_supplier_page_rejects_out_of_range_status_and_rating(self):
        for params in ({"status": 2}, {"creditRating": "Z"}):
            with self.subTest(params=params):
                self.assert_error_envelope(
                    self.client.get("/api/suppliers/page", params=params), 400
                )

    def test_part_page_rejects_non_positive_supplier_filter(self):
        for supplier_id in (0, -1):
            with self.subTest(supplier_id=supplier_id):
                self.assert_error_envelope(
                    self.client.get("/api/parts/page", params={"supplierId": supplier_id}), 400
                )

    def test_every_paged_endpoint_rejects_page_and_size_boundaries(self):
        for path in (
            "/api/suppliers/page", "/api/parts/page", "/api/orders/page", "/api/inventory/page",
        ):
            for params in ({"current": 0}, {"size": 0}, {"size": 101}):
                with self.subTest(path=path, params=params):
                    self.assert_error_envelope(self.client.get(path, params=params), 400)

    def test_all_order_date_range_endpoints_reject_reversed_range(self):
        params = {"startDate": "2026-02-01", "endDate": "2026-01-01"}
        for path in (
            "/api/orders/page", "/api/orders/search-details", "/api/orders/statistics",
        ):
            with self.subTest(path=path):
                self.assert_error_envelope(self.client.get(path, params=params), 400)

    def test_order_create_rejects_coercion_and_invalid_total_without_insert(self):
        before = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]
        payloads = [
            {
                "orderNumber": "PO-FLOAT-QTY",
                "orderDetail": [{"partId": 1, "quantity": 1.5, "unitPrice": 10}],
            },
            {
                "orderNumber": "PO-NEGATIVE-TOTAL",
                "totalAmount": -1,
                "orderDetail": [{"partId": 1, "quantity": 1, "unitPrice": 10}],
            },
            {
                "orderNumber": "PO-INVALID-STATUS",
                "status": 5,
                "orderDetail": [{"partId": 1, "quantity": 1, "unitPrice": 10}],
            },
        ]
        for payload in payloads:
            with self.subTest(order=payload["orderNumber"]):
                self.assert_error_envelope(
                    self.client.post("/api/orders/create", json=payload), 400
                )
                after = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]
                self.assertEqual(after, before)

    def test_failed_order_update_rolls_back_deleted_details(self):
        before = self.client.get("/api/orders/get/1").json()["data"]
        response = self.client.put("/api/orders/update/1", json={
            "orderNumber": before["orderNumber"],
            "orderDetail": [{"partId": 9999, "quantity": 1, "unitPrice": 10}],
        })
        self.assert_error_envelope(response, 400)
        after = self.client.get("/api/orders/get/1").json()["data"]
        self.assertEqual(after, before)

    def test_failed_inventory_movements_leave_quantity_unchanged(self):
        inventory = self.client.get("/api/inventory/get/1").json()["data"]
        before = inventory["currentQuantity"]
        for path, params in (
            ("/api/inventory/inbound", {"partId": 1, "quantity": -1}),
            ("/api/inventory/outbound", {"partId": 1, "quantity": before + 1}),
            ("/api/inventory/outbound", {"partId": 9999, "quantity": 1}),
        ):
            with self.subTest(path=path, params=params):
                response = self.client.post(path, params=params)
                self.assertIn(response.status_code, (400, 404))
                after = self.client.get("/api/inventory/get/1").json()["data"]["currentQuantity"]
                self.assertEqual(after, before)

    def test_failed_supplier_status_and_duplicate_create_have_no_side_effect(self):
        with self.app.state.session_factory() as session:
            status_before = session.get(Supplier, 1).status
        response = self.client.patch("/api/suppliers/update-status/1", params={"status": 2})
        self.assert_error_envelope(response, 400)
        with self.app.state.session_factory() as session:
            self.assertEqual(session.get(Supplier, 1).status, status_before)

        duplicate = self.client.post("/api/suppliers/create", json={
            "supplierCode": "SUP-001", "name": "duplicate",
        })
        self.assert_error_envelope(duplicate, 409)
        with self.app.state.session_factory() as session:
            count = len(session.scalars(select(Supplier)).all())
        self.assertEqual(count, 10)


if __name__ == "__main__":
    unittest.main()
