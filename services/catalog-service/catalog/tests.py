from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Product, StockReservation
from .seed import PRODUCTS

TOKEN = "test-internal-token"


@override_settings(INTERNAL_API_TOKEN=TOKEN, ADMIN_API_TOKEN="admin-token")
class CatalogApiTests(TestCase):
    def setUp(self):
        call_command("seed_products", verbosity=0)
        self.client = APIClient()
        self.internal = {"HTTP_X_INTERNAL_TOKEN": TOKEN}

    # --- seed -----------------------------------------------------------
    def test_seed_creates_the_nine_poultry_products(self):
        self.assertEqual(Product.objects.count(), 9)
        names = list(Product.objects.order_by("id").values_list("name", flat=True))
        self.assertEqual(names, [p["name"] for p in PRODUCTS])
        self.assertIn("Eggs", names)
        self.assertIn("Rooster", names)

    def test_seed_is_idempotent_and_keeps_live_stock(self):
        Product.objects.filter(id=10).update(stock=3)
        call_command("seed_products", verbosity=0)
        self.assertEqual(Product.objects.count(), 9)
        self.assertEqual(Product.objects.get(id=10).stock, 3)
        call_command("seed_products", "--reset-stock", verbosity=0)
        self.assertEqual(Product.objects.get(id=10).stock, 9)

    def test_new_products_do_not_collide_with_seeded_ids(self):
        p = Product.objects.create(name="Duck", price="99.00", stock=1)
        self.assertGreater(p.id, 18)

    # --- list / detail ---------------------------------------------------
    def test_product_list(self):
        res = self.client.get("/api/products/")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 9)
        eggs = data[0]
        self.assertEqual(eggs["name"], "Eggs")
        self.assertEqual(eggs["price"], 45.0)
        self.assertEqual(eggs["image_url"], "/static/images/01.jpg")
        self.assertEqual(eggs["imageURL"], "/static/images/01.jpg")
        self.assertTrue(eggs["in_stock"])
        for key in ("id", "name", "price", "digital", "image_url", "stock", "in_stock"):
            self.assertIn(key, eggs)

    def test_product_list_filter_by_ids(self):
        res = self.client.get("/api/products/?ids=11,18")
        self.assertEqual([p["id"] for p in res.json()], [11, 18])
        self.assertEqual(self.client.get("/api/products/?ids=x").status_code, 400)

    def test_product_detail_and_404(self):
        res = self.client.get("/api/products/18/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["name"], "Rooster")
        self.assertEqual(self.client.get("/api/products/999/").status_code, 404)

    def test_out_of_stock_flag(self):
        Product.objects.filter(id=12).update(stock=0)
        data = self.client.get("/api/products/12/").json()
        self.assertFalse(data["in_stock"])
        self.assertEqual(data["stock"], 0)

    def test_admin_patch_requires_token(self):
        self.assertEqual(self.client.patch("/api/products/10/", {"stock": 50}, format="json").status_code, 403)
        res = self.client.patch("/api/products/10/", {"stock": 50}, format="json",
                                HTTP_AUTHORIZATION="Bearer admin-token")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Product.objects.get(id=10).stock, 50)

    # --- reserve / release (saga) ----------------------------------------
    def _reserve(self, rid, items, **extra):
        return self.client.post("/api/products/reserve/", {"reservation_id": rid, "items": items},
                                format="json", **(extra or self.internal))

    def test_reserve_requires_internal_token(self):
        res = self._reserve("T1", [{"productId": 10, "quantity": 1}], HTTP_X_INTERNAL_TOKEN="wrong")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(Product.objects.get(id=10).stock, 9)

    def test_reserve_subtracts_stock_atomically(self):
        res = self._reserve("T1", [{"productId": 10, "quantity": 2}, {"productId": 18, "quantity": 1},
                                   {"productId": 10, "quantity": 1}])
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        self.assertEqual(body["status"], "reserved")
        lines = {i["productId"]: i for i in body["items"]}
        self.assertEqual(lines[10]["quantity"], 3)
        self.assertEqual(lines[10]["price"], 45.0)
        self.assertEqual(lines[10]["name"], "Eggs")
        self.assertEqual(Product.objects.get(id=10).stock, 6)
        self.assertEqual(Product.objects.get(id=18).stock, 9)

    def test_reserve_is_idempotent(self):
        self._reserve("T1", [{"productId": 10, "quantity": 2}])
        res = self._reserve("T1", [{"productId": 10, "quantity": 2}])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Product.objects.get(id=10).stock, 7)

    def test_out_of_stock_rejection_changes_nothing(self):
        Product.objects.filter(id=11).update(stock=0)
        res = self._reserve("T2", [{"productId": 10, "quantity": 1}, {"productId": 11, "quantity": 1}])
        self.assertEqual(res.status_code, 409)
        body = res.json()
        self.assertIn("Chicks is out of stock.", body["detail"])
        self.assertEqual(body["stockErrors"][0]["availableStock"], 0)
        self.assertEqual(Product.objects.get(id=10).stock, 9)  # untouched: all-or-nothing
        self.assertFalse(StockReservation.objects.filter(reservation_id="T2").exists())

    def test_exceeding_stock_is_rejected(self):
        res = self._reserve("T3", [{"productId": 13, "quantity": 11}])
        self.assertEqual(res.status_code, 409)
        self.assertIn("Only 10 left in stock for Broiler.", res.json()["detail"])

    def test_unknown_product_is_rejected(self):
        res = self._reserve("T4", [{"productId": 999, "quantity": 1}])
        self.assertEqual(res.status_code, 409)

    def test_invalid_payload(self):
        res = self._reserve("T5", [])
        self.assertEqual(res.status_code, 400)

    def test_release_rolls_back_stock_exactly_once(self):
        self._reserve("T6", [{"productId": 16, "quantity": 4}])
        self.assertEqual(Product.objects.get(id=16).stock, 6)
        res = self.client.post("/api/products/release/", {"reservation_id": "T6"}, format="json", **self.internal)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["alreadyReleased"])
        self.assertEqual(Product.objects.get(id=16).stock, 10)
        again = self.client.post("/api/products/release/", {"reservation_id": "T6"}, format="json", **self.internal)
        self.assertTrue(again.json()["alreadyReleased"])
        self.assertEqual(Product.objects.get(id=16).stock, 10)
        # A released reservation cannot be re-applied.
        self.assertEqual(self._reserve("T6", [{"productId": 16, "quantity": 4}]).status_code, 409)

    def test_release_unknown_reservation(self):
        res = self.client.post("/api/products/release/", {"reservation_id": "nope"}, format="json", **self.internal)
        self.assertEqual(res.status_code, 404)

    # --- probes ------------------------------------------------------------
    def test_healthz(self):
        res = self.client.get("/healthz", HTTP_HOST="10.0.0.12:8001")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

    def test_readyz_checks_database(self):
        res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["checks"]["check_database"], "ok")

    def test_readyz_reports_database_failure(self):
        from unittest import mock

        with mock.patch("service.health.check_database", side_effect=RuntimeError("db down")), \
                override_settings(READINESS_CHECKS=["service.health.check_database"]):
            res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 503)

    def test_request_id_is_propagated(self):
        res = self.client.get("/api/products/", HTTP_X_REQUEST_ID="abc123")
        self.assertEqual(res["X-Request-ID"], "abc123")
