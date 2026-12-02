"""本地测试 ERP 的 HTTP API 回归测试。"""
import unittest
import os
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from src.test_erp.app import app as default_app
from src.test_erp.app import create_app
from src.test_erp.models import (
    Base,
    Inventory,
    Part,
    PurchaseOrder,
    PurchaseOrderDetail,
    Supplier,
)
from src.test_erp.seed import reset_database


class TestApplicationErrors(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.engine.dispose()

    def test_unknown_path_uses_standard_not_found_response(self) -> None:
        response = self.client.get("/not-found")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(),
            {"code": 404, "message": "Not Found", "data": None},
        )

    def test_health_reports_service_ready(self) -> None:
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"code": 200, "message": "success", "data": {"status": "ok"}},
        )

    def test_invalid_path_parameter_uses_standard_bad_request_response(self) -> None:
        response = self.client.get("/api/suppliers/get/not-an-integer")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], 400)
        self.assertIsNone(response.json()["data"])


class TestSeedData(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        Base.metadata.create_all(self.app.state.engine)

    def tearDown(self) -> None:
        self.app.state.engine.dispose()

    def test_reset_creates_deterministic_business_scenarios(self) -> None:
        with self.app.state.session_factory() as session:
            reset_database(session)
            first_counts = {
                model.__tablename__: session.scalar(select(func.count()).select_from(model))
                for model in (Supplier, Part, Inventory, PurchaseOrder, PurchaseOrderDetail)
            }
            warnings = session.scalars(
                select(Inventory).where(Inventory.current_quantity < Inventory.safety_stock)
            ).all()
            statuses = set(session.scalars(select(PurchaseOrder.status)).all())
            inactive_supplier = session.scalar(select(Supplier).where(Supplier.status == 0))

            self.assertEqual(first_counts, {
                "suppliers": 10,
                "parts": 40,
                "inventory": 40,
                "purchase_orders": 25,
                "purchase_order_details": 50,
            })
            self.assertGreaterEqual(len(warnings), 6)
            self.assertIn(0, [item.current_quantity for item in session.scalars(select(Inventory))])
            self.assertEqual(statuses, {0, 1, 2, 3, 4})
            self.assertIn(inactive_supplier.credit_rating, {"C", "D"})

            restored_inventory_id = warnings[0].id
            original_quantity = warnings[0].current_quantity
            warnings[0].current_quantity = 999
            session.commit()
            reset_database(session)
            second_counts = {
                model.__tablename__: session.scalar(select(func.count()).select_from(model))
                for model in (Supplier, Part, Inventory, PurchaseOrder, PurchaseOrderDetail)
            }
            restored_quantity = session.scalar(
                select(Inventory.current_quantity).where(Inventory.id == restored_inventory_id)
            )

        self.assertEqual(first_counts, second_counts)
        self.assertEqual(restored_quantity, original_quantity)

    def test_reset_route_exists_only_when_enabled(self) -> None:
        with patch.dict(os.environ, {"TEST_ERP_ALLOW_RESET": "true"}):
            enabled_app = create_app("sqlite://")
        with patch.dict(os.environ, {"TEST_ERP_ALLOW_RESET": "false"}):
            disabled_app = create_app("sqlite://")

        with TestClient(enabled_app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as enabled_client:
            self.assertEqual(enabled_client.post("/api/test/reset").status_code, 200)
        with TestClient(disabled_app) as disabled_client:
            self.assertEqual(disabled_client.post("/api/test/reset").status_code, 404)
        enabled_app.state.engine.dispose()
        disabled_app.state.engine.dispose()

    def test_enabled_reset_rejects_non_loopback_client_without_mutation(self) -> None:
        with patch.dict(os.environ, {"TEST_ERP_ALLOW_RESET": "true"}):
            app = create_app("sqlite:///:memory:")
        with app.state.session_factory() as session:
            reset_database(session)
            before = session.scalar(select(func.count()).select_from(Supplier))
        with TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.10", 1234)) as client:
            response = client.post("/api/test/reset")
            with app.state.session_factory() as session:
                after = session.scalar(select(func.count()).select_from(Supplier))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(after, before)
        app.state.engine.dispose()

    def test_enabled_reset_rejects_non_loopback_host(self) -> None:
        with patch.dict(os.environ, {"TEST_ERP_ALLOW_RESET": "true"}):
            app = create_app("sqlite:///:memory:")
        with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
            response = client.post("/api/test/reset", headers={"Host": "example.com"})
        self.assertEqual(response.status_code, 403)
        app.state.engine.dispose()


class TestMasterDataApi(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.engine.dispose()

    def test_supplier_pagination_returns_distinct_records_and_totals(self) -> None:
        first = self.client.get("/api/suppliers/page", params={"current": 1, "size": 3}).json()["data"]
        second = self.client.get("/api/suppliers/page", params={"current": 2, "size": 3}).json()["data"]

        self.assertEqual((first["total"], first["pages"]), (10, 4))
        self.assertEqual((second["current"], second["size"], len(second["records"])), (2, 3, 3))
        self.assertTrue(set(row["id"] for row in first["records"]).isdisjoint(
            row["id"] for row in second["records"]
        ))

    def test_supplier_filters_and_search_match_names(self) -> None:
        response = self.client.get("/api/suppliers/page", params={"status": 0})
        search = self.client.get("/api/suppliers/search", params={"name": "制动"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["total"], 1)
        self.assertEqual(response.json()["data"]["records"][0]["status"], 0)
        self.assertTrue(all("制动" in row["name"] for row in search.json()["data"]))

    def test_part_filters_by_supplier_and_category(self) -> None:
        response = self.client.get("/api/parts/page", params={"supplierId": 1, "category": "发动机系统"})

        self.assertEqual(response.status_code, 200)
        for record in response.json()["data"]["records"]:
            self.assertEqual(record["supplierId"], 1)
            self.assertEqual(record["category"], "发动机系统")

    def test_duplicate_supplier_code_is_conflict(self) -> None:
        response = self.client.post("/api/suppliers/create", json={
            "supplierCode": "SUP-001", "name": "重复编码供应商",
        })

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], 409)

    def test_supplier_status_update_rejects_invalid_state(self) -> None:
        response = self.client.patch("/api/suppliers/update-status/1", params={"status": 2})

        self.assertEqual(response.status_code, 400)
        supplier = self.client.get("/api/suppliers/get/1").json()["data"]
        self.assertEqual(supplier["status"], 1)

    def test_supplier_create_rejects_invalid_credit_rating(self) -> None:
        response = self.client.post("/api/suppliers/create", json={
            "supplierCode": "SUP-INVALID-RATING", "name": "无效评级", "creditRating": "Z",
        })

        self.assertEqual(response.status_code, 400)

    def test_creating_part_with_unknown_supplier_is_rejected(self) -> None:
        response = self.client.post("/api/parts/create", json={
            "partCode": "PART-NEW", "name": "新零件", "purchasePrice": 10,
            "supplierId": 9999,
        })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], 400)


class TestOrderApi(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.engine.dispose()

    def test_order_create_recalculates_total_from_details(self) -> None:
        response = self.client.post("/api/orders/create", json={
            "orderNumber": "PO-NEW-001",
            "totalAmount": 1,
            "status": 0,
            "orderDetail": [
                {"partId": 1, "quantity": 2, "unitPrice": 12.50},
                {"partId": 2, "quantity": 3, "unitPrice": 20},
            ],
        })

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["totalAmount"], 85.0)
        self.assertEqual(len(response.json()["data"]["orderDetail"]), 2)

    def test_status_transition_rejects_skip_without_changing_order(self) -> None:
        response = self.client.patch("/api/orders/update-status/1", params={"status": 2})
        current = self.client.get("/api/orders/get/1").json()

        self.assertEqual(response.status_code, 400)
        self.assertEqual(current["data"]["status"], 0)

    def test_status_transition_allows_only_next_state(self) -> None:
        for status in range(1, 5):
            response = self.client.patch(
                "/api/orders/update-status/1", params={"status": status}
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["data"]["status"], status)

    def test_order_create_rejects_client_selected_non_pending_status(self) -> None:
        before = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]
        response = self.client.post("/api/orders/create", json={
            "orderNumber": "PO-CLIENT-APPROVED",
            "status": 1,
            "orderDetail": [{"partId": 1, "quantity": 1, "unitPrice": 10}],
        })
        self.assertEqual(response.status_code, 400, response.text)
        after = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]
        self.assertEqual(after, before)

    def test_order_statistics_filter_matches_seeded_orders(self) -> None:
        response = self.client.get("/api/orders/statistics", params={
            "startDate": "2026-01-01", "endDate": "2026-01-31",
        })

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["orderCount"], 5)
        self.assertEqual(sum(response.json()["data"]["statusCounts"].values()), 5)

    def test_order_create_with_unknown_part_is_rejected_without_inserting_order(self) -> None:
        before = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]
        response = self.client.post("/api/orders/create", json={
            "orderNumber": "PO-BAD-PART",
            "orderDetail": [{"partId": 9999, "quantity": 1, "unitPrice": 1}],
        })
        after = self.client.get("/api/orders/page", params={"size": 100}).json()["data"]["total"]

        self.assertEqual(response.status_code, 400)
        self.assertEqual(after, before)

    def test_order_update_rejects_non_pending_order(self) -> None:
        response = self.client.put("/api/orders/update/2", json={
            "orderNumber": "PO202602002",
            "orderDetail": [{"partId": 1, "quantity": 1, "unitPrice": 10}],
        })

        self.assertEqual(response.status_code, 400)


class TestInventoryApi(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app("sqlite://")
        with self.app.state.session_factory() as session:
            reset_database(session)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.engine.dispose()

    def test_warning_returns_only_below_safety_stock(self) -> None:
        response = self.client.get("/api/inventory/warning")

        self.assertEqual(response.status_code, 200, response.text)
        records = response.json()["data"]
        self.assertGreaterEqual(len(records), 6)
        self.assertTrue(all(row["currentQuantity"] < row["safetyStock"] for row in records))
        self.assertTrue(all("partDetail" in row for row in records))

    def test_quantity_equal_to_safety_stock_is_not_a_warning(self) -> None:
        with self.app.state.session_factory() as session:
            inventory = session.get(Inventory, 10)
            inventory.current_quantity = inventory.safety_stock
            session.commit()

        response = self.client.get("/api/inventory/warning")
        warning_ids = {row["id"] for row in response.json()["data"]}

        self.assertNotIn(10, warning_ids)

    def test_inbound_rejects_non_positive_quantity(self) -> None:
        response = self.client.post(
            "/api/inventory/inbound", params={"partId": 1, "quantity": 0}
        )

        self.assertEqual(response.status_code, 400)

    def test_inbound_then_outbound_change_quantity(self) -> None:
        before = self.client.get("/api/inventory/get/1").json()["data"]["currentQuantity"]
        inbound = self.client.post("/api/inventory/inbound", params={"partId": 1, "quantity": 10})
        outbound = self.client.post("/api/inventory/outbound", params={"partId": 1, "quantity": 4})
        after = self.client.get("/api/inventory/get/1").json()["data"]["currentQuantity"]

        self.assertEqual(inbound.status_code, 200, inbound.text)
        self.assertEqual(outbound.status_code, 200, outbound.text)
        self.assertEqual(after, before + 6)

    def test_outbound_rejects_shortage_without_partial_change(self) -> None:
        before = self.client.get("/api/inventory/get/1").json()["data"]["currentQuantity"]
        response = self.client.post(
            "/api/inventory/outbound", params={"partId": 1, "quantity": before + 1}
        )
        after = self.client.get("/api/inventory/get/1").json()["data"]["currentQuantity"]

        self.assertEqual(response.status_code, 400)
        self.assertEqual(after, before)

    def test_inventory_check_matches_current_records(self) -> None:
        response = self.client.get("/api/inventory/check")

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(data["skuCount"], 40)
        self.assertGreater(data["warningCount"], 0)
        self.assertGreater(data["totalQuantity"], 0)
        self.assertGreater(data["totalValue"], 0)

if __name__ == "__main__":
    unittest.main()


def tearDownModule() -> None:
    default_app.state.engine.dispose()
