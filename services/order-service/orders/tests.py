from unittest import mock

from django.db import DatabaseError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from service.http_client import ServiceUnavailable

from .models import Order, OrderItem, ShippingAddress


class FakeUpstreams:
    """In-memory stand-ins for catalog-service, cart-service and notification-service."""

    def __init__(self):
        self.products = {
            10: {"id": 10, "name": "Eggs", "price": 45.0, "digital": False, "image_url": "/static/images/01.jpg",
                 "imageURL": "/static/images/01.jpg", "stock": 9, "in_stock": True},
            18: {"id": 18, "name": "Rooster", "price": 100.0, "digital": False,
                 "image_url": "/static/images/rooster.jpg", "imageURL": "/static/images/rooster.jpg",
                 "stock": 1, "in_stock": True},
        }
        self.carts = {}
        self.reservations = {}
        self.emails = []
        self.calls = []
        self.notification_up = True

    def request(self, method, url, payload=None, headers=None, **kw):
        host, path = url.split("://", 1)[1].split("/", 1)
        self.calls.append((method, host, "/" + path))
        headers = headers or {}
        if host.startswith("cart-service"):
            cid = headers.get("X-Cart-Id")
            if method == "DELETE":
                self.carts.pop(cid, None)
                return 200, {"cleared": True}, {}
            items = [{"product": self.products[p], "quantity": q, "get_total": self.products[p]["price"] * q}
                     for p, q in self.carts.get(cid, {}).items()]
            return 200, {"items": items, "cartItems": sum(i["quantity"] for i in items)}, {}
        if host.startswith("catalog-service"):
            if path.startswith("api/products/?ids="):
                ids = [int(i) for i in path.split("=", 1)[1].split(",")]
                return 200, [self.products[i] for i in ids if i in self.products], {}
            if path == "api/products/reserve/":
                errors = []
                for item in payload["items"]:
                    p = self.products.get(item["productId"])
                    if p is None or p["stock"] < item["quantity"]:
                        avail = p["stock"] if p else 0
                        errors.append({"productId": item["productId"], "availableStock": avail,
                                       "detail": f"Only {avail} left in stock for {p['name']}." if avail
                                       else f"{p['name'] if p else 'Item'} is out of stock."})
                if errors:
                    return 409, {"detail": " ".join(e["detail"] for e in errors), "stockErrors": errors}, {}
                lines = []
                for item in payload["items"]:
                    p = self.products[item["productId"]]
                    p["stock"] -= item["quantity"]
                    lines.append({"productId": p["id"], "quantity": item["quantity"], "name": p["name"],
                                  "price": p["price"], "digital": p["digital"], "image_url": p["image_url"]})
                self.reservations[payload["reservation_id"]] = {"items": lines, "status": "reserved"}
                return 201, {"reservation_id": payload["reservation_id"], "status": "reserved", "items": lines}, {}
            if path == "api/products/release/":
                r = self.reservations.get(payload["reservation_id"])
                if r is None:
                    return 404, {"detail": "Reservation not found."}, {}
                if r["status"] == "reserved":
                    for line in r["items"]:
                        self.products[line["productId"]]["stock"] += line["quantity"]
                    r["status"] = "released"
                return 200, {"status": "released"}, {}
        if host.startswith("notification-service"):
            if not self.notification_up:
                raise ServiceUnavailable("notification-service down")
            self.emails.append(payload)
            return 202, {"sent": True}, {}
        raise AssertionError(url)


CHECKOUT = {
    "form": {"total": 190.0},
    "userForm": {"name": "Thandi", "email": "thandi@example.com"},
    "shipping": {"address": "1 Farm Rd", "city": "Pretoria", "state": "Gauteng", "zipcode": "0001",
                 "country": "South Africa"},
}


@override_settings(CATALOG_SERVICE_URL="http://catalog-service:8001", CART_SERVICE_URL="http://cart-service:8002",
                   NOTIFICATION_SERVICE_URL="http://notification-service:8004", ADMIN_API_TOKEN="staff-token",
                   PUBLIC_BASE_URL="https://poultry.example.com")
class CheckoutSagaTests(TestCase):
    def setUp(self):
        self.up = FakeUpstreams()
        patcher = mock.patch("service.http_client.request", side_effect=self.up.request)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = APIClient()
        self.client.cookies["cart_id"] = "cart-abc-123"
        self.up.carts["cart-abc-123"] = {10: 2, 18: 1}

    def checkout(self, body=None, client=None):
        return (client or self.client).post("/api/process-order/", body or CHECKOUT, format="json")

    def test_successful_checkout_runs_every_saga_step(self):
        res = self.checkout()
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        txn = body["transaction_id"]
        # stock reserved and subtracted in catalog-service
        self.assertEqual(self.up.products[10]["stock"], 7)
        self.assertEqual(self.up.products[18]["stock"], 0)
        self.assertEqual(self.up.reservations[txn]["status"], "reserved")
        # order persisted with product snapshots + shipping address
        order = Order.objects.get(transaction_id=txn)
        self.assertEqual(order.status, "processing")
        self.assertEqual(order.customer_email, "thandi@example.com")
        self.assertEqual(float(order.get_cart_total), 190.0)
        self.assertEqual(order.get_cart_items, 3)
        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)
        self.assertEqual(ShippingAddress.objects.get(order=order).city, "Pretoria")
        # cart cleared in cart-service
        self.assertNotIn("cart-abc-123", self.up.carts)
        # confirmation email requested from notification-service
        self.assertEqual(len(self.up.emails), 1)
        self.assertEqual(self.up.emails[0]["to"], "thandi@example.com")
        self.assertEqual(self.up.emails[0]["track_url"], "https://poultry.example.com/orders/")
        self.assertTrue(body["emailSent"])
        self.assertTrue(Order.objects.get(pk=order.pk).email_sent)
        self.assertEqual(body["shippingAddress"]["address"], "1 Farm Rd")
        self.assertEqual(body["order"]["items"][0]["product"]["imageURL"], "/static/images/01.jpg")
        # browser remembers the order for tracking
        self.assertIn("recent_orders", res.cookies)

    def test_empty_cart(self):
        self.up.carts.clear()
        res = self.checkout()
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], "Cart is empty.")

    def test_total_mismatch(self):
        res = self.checkout({**CHECKOUT, "form": {"total": 1.0}})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.up.products[10]["stock"], 9)

    def test_missing_shipping(self):
        res = self.checkout({**CHECKOUT, "shipping": {"address": "x"}})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(self.up.reservations)

    def test_invalid_email(self):
        res = self.checkout({**CHECKOUT, "userForm": {"name": "x", "email": "not-an-email"}})
        self.assertEqual(res.status_code, 400)

    def test_out_of_stock_rejects_without_creating_order(self):
        self.up.products[18]["stock"] = 0
        res = self.checkout()
        self.assertEqual(res.status_code, 400)
        self.assertIn("out of stock", res.json()["detail"])
        self.assertTrue(res.json()["stockErrors"])
        self.assertEqual(Order.objects.count(), 0)
        self.assertIn("cart-abc-123", self.up.carts)  # cart kept so the user can fix it

    def test_db_failure_compensates_by_releasing_stock(self):
        with mock.patch("orders.views.OrderItem.objects.bulk_create", side_effect=DatabaseError("disk full")):
            res = self.checkout()
        self.assertEqual(res.status_code, 500)
        self.assertTrue(res.json()["stockReleased"])
        self.assertEqual(self.up.products[10]["stock"], 9)  # stock restored
        self.assertEqual(self.up.products[18]["stock"], 1)
        self.assertEqual(Order.objects.count(), 0)  # atomic: no partial order
        self.assertEqual(list(self.up.reservations.values())[0]["status"], "released")
        self.assertIn("cart-abc-123", self.up.carts)
        self.assertFalse(self.up.emails)

    def test_notification_failure_does_not_fail_order(self):
        self.up.notification_up = False
        res = self.checkout()
        self.assertEqual(res.status_code, 201)
        self.assertFalse(res.json()["emailSent"])
        self.assertEqual(Order.objects.count(), 1)

    def test_catalog_outage_returns_503(self):
        original = self.up.request

        def flaky(method, url, *a, **kw):
            if "catalog-service" in url:
                raise ServiceUnavailable("catalog down")
            return original(method, url, *a, **kw)

        self.up.request = flaky
        with mock.patch("service.http_client.request", side_effect=flaky):
            res = self.checkout()
        self.assertEqual(res.status_code, 503)

    def test_explicit_items_payload(self):
        body = {**CHECKOUT, "form": {"total": 45.0}, "items": [{"productId": 10, "quantity": 1}]}
        res = self.checkout(body, client=APIClient())
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.up.products[10]["stock"], 8)
        self.assertIn("cart-abc-123", self.up.carts)  # stored cart untouched

    # --- tracking & privacy ---------------------------------------------------
    def test_recent_orders_visible_to_same_browser_only(self):
        txn = self.checkout().json()["transaction_id"]
        mine = self.client.get("/api/orders/").json()["orders"]
        self.assertEqual([o["transaction_id"] for o in mine], [txn])
        self.assertEqual(APIClient().get("/api/orders/").json()["orders"], [])
        self.assertEqual(APIClient().get(f"/api/orders/{txn}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/orders/{txn}/").json()["status"], "processing")

    def test_forged_recent_orders_cookie_is_ignored(self):
        txn = self.checkout().json()["transaction_id"]
        stranger = APIClient()
        stranger.cookies["recent_orders"] = f'["{txn}"]'
        self.assertEqual(stranger.get("/api/orders/").json()["orders"], [])

    def test_lookup_requires_matching_email(self):
        txn = self.checkout().json()["transaction_id"]
        other = APIClient()
        ok = other.get("/api/orders/", {"transaction_id": txn, "email": "THANDI@example.com"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(len(ok.json()["orders"]), 1)
        self.assertEqual(other.get("/api/orders/", {"transaction_id": txn, "email": "x@y.com"}).status_code, 404)
        self.assertEqual(other.get("/api/orders/", {"transaction_id": txn}).status_code, 400)
        self.assertEqual(other.get(f"/api/orders/{txn}/", {"email": "thandi@example.com"}).status_code, 200)

    def test_status_update_requires_admin_and_cancel_releases_stock(self):
        txn = self.checkout().json()["transaction_id"]
        url = f"/api/orders/{txn}/status/"
        self.assertEqual(self.client.patch(url, {"status": "shipped"}, format="json").status_code, 403)
        admin = {"HTTP_AUTHORIZATION": "Bearer staff-token"}
        self.assertEqual(self.client.patch(url, {"status": "lost"}, format="json", **admin).status_code, 400)
        res = self.client.patch(url, {"status": "shipped"}, format="json", **admin)
        self.assertEqual(res.json()["status"], "shipped")
        self.assertEqual(res.json()["status_display"], "Shipped")
        res = self.client.patch(url, {"status": "cancelled"}, format="json", **admin)
        self.assertTrue(res.json()["stockReleased"])
        self.assertEqual(self.up.products[10]["stock"], 9)
        self.assertEqual(self.client.patch(url, {"status": "shipped"}, format="json", **admin).status_code, 409)
        self.assertEqual(self.client.patch("/api/orders/nope/status/", {"status": "shipped"}, format="json",
                                           **admin).status_code, 404)

    def test_admin_can_list_all_orders(self):
        self.checkout()
        res = APIClient().get("/api/orders/", HTTP_AUTHORIZATION="Bearer staff-token")
        self.assertEqual(len(res.json()["orders"]), 1)

    # --- probes ------------------------------------------------------------------
    def test_healthz_and_readyz(self):
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["checks"]["check_database"], "ok")
