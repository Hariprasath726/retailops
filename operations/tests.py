import csv
import tempfile
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from . import etl
from .etl import ingest
from .models import IngestionRun, Order, Product, SalesFact, StockMovement
from .services import Conflict, cancel_order, create_order
from .validation import FIELDS, validate_row


class APITests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="merchant")
        self.other = get_user_model().objects.create_user(username="other")
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=self.owner).key)
        self.product = Product.objects.create(owner=self.owner, sku="TEA-01", name="Tea", unit_price="120.25", stock=5)
        self.foreign = Product.objects.create(owner=self.other, sku="OTHER", name="Other", unit_price="9.00", stock=5)

    def order(self, quantity=2, key="request-1", items=None):
        return self.client.post("/api/orders/", {"items": items if items is not None else [
            {"product_id": self.product.pk, "quantity": quantity}]}, format="json", HTTP_IDEMPOTENCY_KEY=key)

    def test_anonymous_requires_auth(self):
        self.assertEqual(APIClient().get("/api/products/").status_code, 401)

    def test_catalog_owner_isolation(self):
        response = self.client.get("/api/products/")
        self.assertEqual([p["sku"] for p in response.data["results"]], ["TEA-01"])

    def test_order_captures_price_and_stock_movement(self):
        response = self.order()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["total"], "240.50")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.assertEqual(StockMovement.objects.get().delta, -2)

    def test_replay_does_not_sell_twice(self):
        original, replay = self.order(), self.order()
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(original.data["id"], replay.data["id"])
        self.assertEqual(Order.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)

    def test_reused_key_different_payload_conflicts(self):
        self.order()
        self.assertEqual(self.order(quantity=1).status_code, 409)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)

    def test_oversell_rolls_back(self):
        self.assertEqual(self.order(quantity=6).status_code, 409)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)
        self.assertFalse(Order.objects.exists())

    def test_multiline_failure_rolls_back_all_lines(self):
        second = Product.objects.create(owner=self.owner, sku="B", name="B", unit_price=1, stock=0)
        response = self.order(items=[{"product_id": self.product.pk, "quantity": 2}, {"product_id": second.pk, "quantity": 1}])
        self.assertEqual(response.status_code, 409)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)
        self.assertFalse(StockMovement.objects.exists())

    def test_cannot_order_other_merchant_product(self):
        self.assertEqual(self.order(items=[{"product_id": self.foreign.pk, "quantity": 1}]).status_code, 404)

    def test_key_required(self):
        self.assertEqual(self.order(key="").status_code, 400)

    def test_quantity_and_empty_input_validation(self):
        for quantity in [0, -1, 1000001]:
            self.assertEqual(self.order(quantity=quantity).status_code, 400)
        self.assertEqual(self.order(items=[]).status_code, 400)

    def test_duplicate_lines_rejected(self):
        line = {"product_id": self.product.pk, "quantity": 1}
        self.assertEqual(self.order(items=[line, line]).status_code, 400)

    def test_cancellation_restores_once(self):
        order_id = self.order().data["id"]
        for _ in range(2):
            self.assertEqual(self.client.post(f"/api/orders/{order_id}/cancel/").status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)
        self.assertEqual(StockMovement.objects.filter(reason="cancel").count(), 1)

    def test_cannot_read_or_cancel_foreign_order(self):
        order, _ = create_order(self.other, "x", [{"product_id": self.foreign.pk, "quantity": 1}])
        self.assertEqual(self.client.get(f"/api/orders/{order.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/orders/{order.pk}/cancel/").status_code, 404)

    def test_restock_owner_isolation_and_movement(self):
        self.assertEqual(self.client.post(f"/api/products/{self.foreign.pk}/restock/", {"quantity": 2}).status_code, 404)
        self.assertEqual(self.client.post(f"/api/products/{self.product.pk}/restock/", {"quantity": 2}).status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 7)
        self.assertEqual(StockMovement.objects.get().delta, 2)

    def test_product_validation(self):
        for change in [{"sku": "=FORMULA"}, {"unit_price": "-1"}, {"stock": -1}]:
            data = {"sku": "NEW", "name": "New", "unit_price": "1.00", "stock": 3, **change}
            self.assertEqual(self.client.post("/api/products/", data).status_code, 400)

    def test_new_product_initial_movement_and_duplicate_sku(self):
        data = {"sku": "NEW", "name": "New", "unit_price": "1.00", "stock": 3}
        self.assertEqual(self.client.post("/api/products/", data).status_code, 201)
        self.assertEqual(StockMovement.objects.get().delta, 3)
        self.assertEqual(self.client.post("/api/products/", data).status_code, 400)

    def test_same_sku_allowed_for_different_merchant(self):
        self.assertEqual(self.client.post("/api/products/", {"sku": "OTHER", "name": "Own", "unit_price": "1"}).status_code, 201)

    def test_cancellation_capacity_conflict_rolls_back(self):
        order_id = self.order().data["id"]
        Product.objects.filter(pk=self.product.pk).update(stock=2147483647)
        self.assertEqual(self.client.post(f"/api/orders/{order_id}/cancel/").status_code, 409)
        self.assertEqual(Order.objects.get(pk=order_id).status, "confirmed")


class ETLTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="etl")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "input.csv"

    def row(self, **changes):
        return {"external_id": "WEB-1", "sku": "TEA-01", "occurred_at": "2026-12-01T10:00:00Z",
                "updated_at": "2026-12-01T10:00:00Z", "quantity": "2", "unit_price": "120.00", "status": "confirmed", **changes}

    def write(self, rows):
        with self.path.open("w", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        return self.path

    def test_sample_contract_and_revenue(self):
        run = ingest(self.owner, Path(__file__).resolve().parent.parent / "data/sample_sales.csv")
        self.assertEqual((run.input_rows, run.loaded, run.unchanged, run.rejected), (6, 3, 1, 2))
        self.assertEqual(run.rejections.count(), 2)
        revenue = sum(f.quantity * f.unit_price for f in SalesFact.objects.filter(status="confirmed"))
        self.assertEqual(revenue, Decimal("890.00"))

    def test_repeat_file_skipped(self):
        self.write([self.row()])
        ingest(self.owner, self.path)
        self.assertEqual(ingest(self.owner, self.path).status, "skipped")
        self.assertEqual(SalesFact.objects.count(), 1)

    def test_new_file_unchanged_and_new_row(self):
        ingest(self.owner, self.write([self.row()]))
        run = ingest(self.owner, self.write([self.row(), self.row(external_id="WEB-2")]))
        self.assertEqual((run.loaded, run.unchanged), (1, 1))

    def test_newer_cancellation_and_stale_update(self):
        ingest(self.owner, self.write([self.row()]))
        ingest(self.owner, self.write([self.row(status="cancelled", updated_at="2026-12-02T10:00:00Z")]))
        run = ingest(self.owner, self.write([self.row(), self.row()]))
        self.assertEqual(run.unchanged, 2)
        self.assertEqual(SalesFact.objects.get().status, "cancelled")

    def test_equal_version_conflict_quarantined(self):
        ingest(self.owner, self.write([self.row()]))
        run = ingest(self.owner, self.write([self.row(quantity="3")]))
        self.assertEqual(run.rejected, 1)
        self.assertEqual(SalesFact.objects.get().quantity, 2)

    def test_invalid_data_quarantined(self):
        changes = [{"unit_price": x} for x in ["NaN", "Infinity", "-1", "1.234"]]
        changes += [{"quantity": "0"}, {"updated_at": "2026-12-01T10:00:00"},
                    {"updated_at": "2026-11-30T10:00:00Z"}, {"sku": "=BAD"}, {"status": "unknown"}]
        run = ingest(self.owner, self.write([self.row(**change) for change in changes]))
        self.assertEqual(run.rejected, 9)
        self.assertFalse(SalesFact.objects.exists())

    def test_equivalent_timezones_share_fingerprint(self):
        a = validate_row(self.row())
        b = validate_row(self.row(occurred_at="2026-12-01T15:30:00+05:30", updated_at="2026-12-01T15:30:00+05:30"))
        self.assertEqual(a["source_hash"], b["source_hash"])

    def test_invalid_header_records_failure(self):
        self.path.write_text("bad,header\n1,2\n")
        with self.assertRaises(ValueError):
            ingest(self.owner, self.path)
        self.assertEqual(IngestionRun.objects.get().status, "failed")

    def test_failed_batch_rolls_back_then_retries(self):
        self.write([self.row(), self.row(external_id="WEB-2")])
        original = etl.upsert_row
        def fail_second(owner, values):
            if values["external_id"] == "WEB-2":
                raise RuntimeError("simulated database interruption")
            return original(owner, values)
        with patch("operations.etl.upsert_row", side_effect=fail_second):
            with self.assertRaises(RuntimeError):
                ingest(self.owner, self.path)
        self.assertFalse(SalesFact.objects.exists())
        self.assertEqual(IngestionRun.objects.get().status, "failed")
        self.assertEqual(ingest(self.owner, self.path).loaded, 2)

    def test_merchants_have_independent_external_ids(self):
        other = get_user_model().objects.create_user(username="other")
        self.write([self.row()])
        ingest(self.owner, self.path)
        ingest(other, self.path)
        self.assertEqual(SalesFact.objects.count(), 2)

    def test_export_ingest_cancel_round_trip(self):
        product = Product.objects.create(owner=self.owner, sku="TEA", name="Tea", unit_price=120, stock=5)
        order, _ = create_order(self.owner, "test", [{"product_id": product.pk, "quantity": 2}])
        call_command("export_sales", str(self.path), owner=self.owner.username, verbosity=0)
        self.assertEqual(ingest(self.owner, self.path).loaded, 1)
        cancel_order(self.owner, order.pk)
        call_command("export_sales", str(self.path), owner=self.owner.username, verbosity=0)
        self.assertEqual(ingest(self.owner, self.path).loaded, 1)
        self.assertEqual(SalesFact.objects.get().status, "cancelled")

    def test_analytics_owner_isolation(self):
        self.write([self.row()])
        ingest(self.owner, self.path)
        other = get_user_model().objects.create_user(username="other")
        client = APIClient()
        client.force_authenticate(other)
        self.assertEqual(client.get("/api/analytics/").data, {"confirmed_sales_lines": 0, "revenue": "0.00"})

    def test_extra_csv_column_rejected(self):
        self.write([self.row()])
        with self.path.open("a") as output:
            output.write(",,,,,,,extra\n")
        self.assertEqual(ingest(self.owner, self.path).rejected, 1)


@skipUnless(connection.vendor == "postgresql", "Real row locks require PostgreSQL")
class ConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.barrier = Barrier(2)
        self.owner = get_user_model().objects.create_user(username="concurrent")
        self.product = Product.objects.create(owner=self.owner, sku="LAST", name="Last unit", unit_price=5, stock=1)

    def worker(self, key):
        close_old_connections()
        try:
            owner = get_user_model().objects.get(pk=self.owner.pk)
            self.barrier.wait(timeout=10)
            try:
                order, created = create_order(owner, key, [{"product_id": self.product.pk, "quantity": 1}])
                return (order.pk, created)
            except Conflict:
                return "conflict"
        finally:
            # Persistent connections remain healthy, so close_old_connections
            # alone would leak worker sessions past test database teardown.
            connections.close_all()

    def test_competing_orders_cannot_oversell(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, ["a", "b"]))
        self.assertEqual(results.count("conflict"), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)
        self.assertEqual(Order.objects.count(), 1)

    def test_concurrent_replay_returns_one_order(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.worker, ["same", "same"]))
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(sorted(x[1] for x in results), [False, True])
        self.assertEqual(Order.objects.count(), 1)
