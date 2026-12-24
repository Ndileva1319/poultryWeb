from unittest import mock

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from service.http_client import ServiceUnavailable

from . import store as store_mod
from .store import MemoryCartStore, RedisCartStore

CATALOG = {
    10: {"id": 10, "name": "Eggs", "price": 45.0, "digital": False, "image_url": "/static/images/01.jpg",
         "imageURL": "/static/images/01.jpg", "stock": 3, "in_stock": True},
    11: {"id": 11, "name": "Chicks", "price": 43.0, "digital": False, "image_url": "/static/images/02.jpg",
         "imageURL": "/static/images/02.jpg", "stock": 0, "in_stock": False},
    18: {"id": 18, "name": "Rooster", "price": 100.0, "digital": False, "image_url": "/static/images/rooster.jpg",
         "imageURL": "/static/images/rooster.jpg", "stock": 10, "in_stock": True},
}


def fake_request(method, url, payload=None, headers=None, **kw):
    """Stands in for catalog-service."""
    path = url.split("://", 1)[1].split("/", 1)[1]
    if path.startswith("api/products/?ids="):
        ids = [int(i) for i in path.split("=", 1)[1].split(",")]
        return 200, [CATALOG[i] for i in ids if i in CATALOG], {}
    if path.startswith("api/products/"):
        pid = int(path.split("/")[2])
        return (200, CATALOG[pid], {}) if pid in CATALOG else (404, {"detail": "Product not found."}, {})
    raise AssertionError(url)


@override_settings(CATALOG_SERVICE_URL="http://catalog-service:8001", REDIS_URL="")
class CartApiTests(SimpleTestCase):
    def setUp(self):
        store_mod.reset_store(MemoryCartStore())
        patcher = mock.patch("service.http_client.request", side_effect=fake_request)
        self.http = patcher.start()
        self.addCleanup(patcher.stop)
        self.client = APIClient()

    def update(self, **body):
        return self.client.post("/api/update-item/", body, format="json")

    def test_add_sets_cart_cookie_and_counts_items(self):
        res = self.update(productId=10, action="add")
        self.assertEqual(res.status_code, 200, res.content)
        cart_id = res.cookies["cart_id"].value
        self.assertTrue(res.cookies["cart_id"]["httponly"])
        self.assertEqual(res.json()["cartItems"], 1)
        self.assertEqual(res.json()["message"], "Item was added")
        res = self.update(productId=10, action="add")
        self.assertEqual(res.json()["cartItems"], 2)
        self.assertEqual(res.cookies["cart_id"].value, cart_id)  # same cart reused
        res = self.update(productId=18, action="add")
        body = res.json()
        self.assertEqual(body["cartItems"], 3)
        self.assertEqual(body["cartTotal"], 190.0)
        self.assertEqual(body["order"]["get_cart_total"], 190.0)

    def test_get_cart_with_live_product_data(self):
        self.update(productId=18, action="add")
        res = self.client.get("/api/cart/")
        self.assertEqual(res.status_code, 200)
        item = res.json()["items"][0]
        self.assertEqual(item["product"]["name"], "Rooster")
        self.assertEqual(item["product"]["imageURL"], "/static/images/rooster.jpg")
        self.assertEqual(item["get_total"], 100.0)

    def test_empty_cart_for_new_visitor(self):
        res = self.client.get("/api/cart/")
        self.assertEqual(res.json()["cartItems"], 0)
        self.assertEqual(res.json()["items"], [])

    def test_cart_id_header_is_supported(self):
        self.client.post("/api/update-item/", {"productId": 18, "action": "add"}, format="json",
                         HTTP_X_CART_ID="cartabc123")
        res = APIClient().get("/api/cart/", HTTP_X_CART_ID="cartabc123")
        self.assertEqual(res.json()["cartItems"], 1)

    def test_remove_and_delete(self):
        self.update(productId=18, quantity=3)
        res = self.update(productId=18, action="remove")
        self.assertEqual(res.json()["cartItems"], 2)
        res = self.update(productId=18, action="delete")
        self.assertEqual(res.json()["cartItems"], 0)
        self.assertEqual(res.json()["message"], "Item was removed")

    def test_out_of_stock_rejected(self):
        res = self.update(productId=11, action="add")
        self.assertEqual(res.status_code, 400)
        self.assertTrue(res.json()["outOfStock"])
        self.assertEqual(res.json()["detail"], "Chicks is out of stock.")

    def test_stock_limit_enforced(self):
        for _ in range(3):
            self.assertEqual(self.update(productId=10, action="add").status_code, 200)
        res = self.update(productId=10, action="add")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], "Only 3 left in stock for Eggs.")
        self.assertEqual(self.client.get("/api/cart/").json()["cartItems"], 3)
        # Decreasing is always allowed even when at the limit.
        self.assertEqual(self.update(productId=10, action="remove").status_code, 200)

    def test_validation_errors(self):
        self.assertEqual(self.update(action="add").status_code, 400)
        self.assertEqual(self.update(productId=10, action="explode").status_code, 400)
        self.assertEqual(self.update(productId=10, quantity="many").status_code, 400)
        self.assertEqual(self.update(productId=999, action="add").status_code, 404)

    def test_clear_cart(self):
        self.update(productId=18, action="add")
        res = self.client.delete("/api/cart/")
        self.assertTrue(res.json()["cleared"])
        self.assertEqual(self.client.get("/api/cart/").json()["cartItems"], 0)

    def test_catalog_outage_returns_503(self):
        self.update(productId=18, action="add")
        self.http.side_effect = ServiceUnavailable("down")
        self.assertEqual(self.client.get("/api/cart/").status_code, 503)
        self.assertEqual(self.update(productId=18, action="add").status_code, 503)

    def test_healthz_and_readyz(self):
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["checks"]["check_store"], "ok")

    def test_readyz_fails_when_redis_down(self):
        broken = mock.Mock()
        broken.ping.side_effect = ConnectionError("redis down")
        store_mod.reset_store(broken)
        self.assertEqual(self.client.get("/readyz").status_code, 503)


class RedisStoreTests(SimpleTestCase):
    """Exercises the Redis implementation against fakeredis when it is installed."""

    def test_redis_store_roundtrip(self):
        try:
            import fakeredis
        except ImportError:
            self.skipTest("fakeredis not installed")
        s = RedisCartStore.__new__(RedisCartStore)
        s.ttl = 60
        s.client = fakeredis.FakeRedis(decode_responses=True)
        s.set_quantity("cart1234", 10, 2)
        s.set_quantity("cart1234", 18, 1)
        self.assertEqual(s.get("cart1234"), {"10": 2, "18": 1})
        self.assertGreater(s.client.ttl("cart:cart1234"), 0)
        s.set_quantity("cart1234", 10, 0)
        self.assertEqual(s.get("cart1234"), {"18": 1})
        s.clear("cart1234")
        self.assertEqual(s.get("cart1234"), {})
        self.assertTrue(s.ping())
