from unittest import mock

from django.test import SimpleTestCase, override_settings

from service.http_client import ServiceUnavailable

PRODUCTS = [
    {"id": 10 + i, "name": n, "price": p, "digital": False, "image": img, "image_url": f"/static/images/{img}",
     "imageURL": f"/static/images/{img}", "stock": s, "in_stock": s > 0}
    for i, (n, p, img, s) in enumerate([
        ("Eggs", 45.0, "01.jpg", 9), ("Chicks", 43.0, "02.jpg", 0), ("white eggs", 45.0, "03.jpg", 9),
        ("Broiler", 65.0, "04.jpg", 10), ("Chicken Thighs", 32.0, "05.jpg", 10),
        ("Full chicken", 70.0, "06_FZygSnO.jpg", 9), ("laying hens", 140.0, "lay-hens.jpg", 10),
        ("hen", 85.0, "07_iIrFTrH.jpg", 10), ("Rooster", 100.0, "rooster.jpg", 10)])
]
CART = {"items": [{"product": PRODUCTS[0], "quantity": 2, "get_total": 90.0}], "cartItems": 2, "cartTotal": 90.0}
ORDER = {
    "transaction_id": "DS20261224-ABCD1234", "date_ordered": "2026-12-24T20:30:00Z", "status": "shipped",
    "status_display": "Shipped", "get_cart_total": 90.0, "get_cart_items": 2,
    "items": [{"product": {"id": 10, "name": "Eggs", "price": 45.0, "imageURL": "/static/images/01.jpg"},
               "quantity": 2, "get_total": 90.0}],
    "shipping_address": {"address": "1 Farm Rd", "city": "Pretoria", "state": "Gauteng", "zipcode": "0001"},
}


def fake(method, url, payload=None, headers=None, **kw):
    if "/api/products/" in url:
        return 200, PRODUCTS, {}
    if "/api/cart/" in url:
        return 200, (CART if (headers or {}).get("X-Cart-Id") == "cart-abc-123" else {"items": [], "cartItems": 0,
                                                                                       "cartTotal": 0}), {}
    if "/api/orders/" in url:
        if "email=wrong" in url:
            return 404, {"detail": "No order found for that order number and email.", "orders": []}, {}
        return 200, {"orders": [ORDER] if (headers or {}).get("Cookie") or "transaction_id" in url else []}, {}
    raise AssertionError(url)


@override_settings(CATALOG_SERVICE_URL="http://catalog-service:8001", CART_SERVICE_URL="http://cart-service:8002",
                   ORDER_SERVICE_URL="http://order-service:8003")
class StorefrontPageTests(SimpleTestCase):
    def setUp(self):
        p = mock.patch("service.http_client.request", side_effect=fake)
        self.http = p.start()
        self.addCleanup(p.stop)
        self.client.cookies["cart_id"] = "cart-abc-123"

    def test_home(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertIn("Dolly &amp; Sabby", html)
        self.assertIn("/static/images/01.jpg", html)
        self.assertIn('id="cart-total"', html)
        self.assertEqual(len(res.context["products"]), 3)

    def test_products_lists_all_nine_with_out_of_stock(self):
        res = self.client.get("/products/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        for p in PRODUCTS:
            self.assertIn(p["name"], html)
        self.assertIn("Out of Stock", html)
        self.assertIn('data-product="10"', html)

    def test_cart_page_shows_items_and_badge(self):
        res = self.client.get("/cart/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["cartItems"], 2)
        self.assertIn("Eggs", res.content.decode())
        self.assertIn('href="/products/"', res.content.decode())  # Continue Shopping -> products

    def test_checkout_page(self):
        res = self.client.get("/checkout/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertIn("/api/process-order/", html)
        self.assertIn('value="90.0"', html)

    def test_orders_page_recent_and_lookup(self):
        self.client.cookies["recent_orders"] = "signed-value"
        res = self.client.get("/orders/")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertIn("DS20261224-ABCD1234", html)
        self.assertIn("Shipped", html)
        self.assertIn("Pretoria", html)
        res = self.client.get("/orders/", {"transaction_id": "X", "email": "wrong"})
        self.assertIn("No order found", res.content.decode())

    def test_aboutus(self):
        res = self.client.get("/aboutus/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("vids/vlc.mp4", res.content.decode())

    def test_pages_degrade_gracefully_when_services_are_down(self):
        self.http.side_effect = ServiceUnavailable("down")
        for url in ("/", "/products/", "/cart/", "/checkout/", "/orders/", "/aboutus/"):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertIn("temporarily unavailable", res.content.decode(), url)

    def test_static_assets_and_legacy_image_urls(self):
        for path in ("/static/css/site.css", "/static/js/cart.js", "/static/images/rooster.jpg"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200, path)
        res = self.client.get("/images/rooster.jpg")
        self.assertEqual(res.status_code, 301)
        self.assertEqual(res["Location"], "/static/images/rooster.jpg")

    def test_healthz_and_readyz(self):
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["checks"]["check_templates"], "ok")

    def test_api_routes_are_not_served_without_proxy(self):
        self.assertEqual(self.client.get("/api/products/").status_code, 404)
