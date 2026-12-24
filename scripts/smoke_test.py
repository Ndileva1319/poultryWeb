#!/usr/bin/env python3
"""End-to-end smoke test through the single public origin (gateway / Ingress /
run-local proxy). Stdlib only.

    python scripts/smoke_test.py http://127.0.0.1:8000     # scripts/run-local.sh
    python scripts/smoke_test.py http://localhost:8080     # docker compose
"""
import http.cookiejar
import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with opener.open(req, timeout=10) as r:
            raw = r.read()
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def j(raw):
    return json.loads(raw.decode())


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


for page in ("/", "/products/", "/cart/", "/checkout/", "/orders/", "/aboutus/", "/healthz", "/readyz",
             "/static/css/site.css", "/static/images/rooster.jpg"):
    status, _ = call("GET", page)
    check(status == 200, f"GET {page} -> {status}")

status, raw = call("GET", "/api/products/")
products = j(raw)
check(status == 200 and len(products) == 9, f"catalog lists {len(products)} products")
eggs = next(p for p in products if p["name"] == "Eggs")
rooster = next(p for p in products if p["name"] == "Rooster")

status, raw = call("POST", "/api/update-item/", {"productId": eggs["id"], "action": "add"})
check(status == 200 and j(raw)["cartItems"] == 1, "add Eggs to cart")
status, raw = call("POST", "/api/update-item/", {"productId": rooster["id"], "action": "add"})
check(status == 200 and j(raw)["cartItems"] == 2, "add Rooster to cart (badge = 2)")
status, raw = call("POST", "/api/update-item/", {"productId": eggs["id"], "quantity": eggs["stock"] + 1})
check(status == 400 and "left in stock" in j(raw)["detail"], "stock limit enforced: " + j(raw).get("detail", ""))
status, raw = call("GET", "/cart/")
check(b"Rooster" in raw, "cart page renders cart items")

cart = j(call("GET", "/api/cart/")[1])
payload = {
    "form": {"total": cart["cartTotal"]},
    "userForm": {"name": "Smoke Test", "email": "smoke@example.com"},
    "shipping": {"address": "1 Farm Rd", "city": "Pretoria", "state": "Gauteng", "zipcode": "0001",
                 "country": "South Africa"},
}
status, raw = call("POST", "/api/process-order/", payload)
body = j(raw)
check(status == 201, f"checkout -> {status} {body.get('detail', '')}")
txn = body["transaction_id"]
print(f"     order {txn}, emailSent={body['emailSent']}")
check(j(call("GET", "/api/cart/")[1])["cartItems"] == 0, "cart cleared after checkout")
after = j(call("GET", f"/api/products/{rooster['id']}/")[1])
check(after["stock"] == rooster["stock"] - 1, f"stock subtracted ({rooster['stock']} -> {after['stock']})")
status, raw = call("GET", "/orders/")
check(txn.encode() in raw, "order visible on /orders/ (tracking)")
status, raw = call("GET", f"/api/orders/{txn}/")
check(status == 200 and j(raw)["status"] == "processing", "GET /api/orders/<id>/ -> processing")
status, raw = call("POST", "/api/products/reserve/", {"reservation_id": "x", "items": [{"productId": 10, "quantity": 1}]})
check(status == 403, f"internal reserve endpoint is protected from browsers ({status})")
print("SMOKE TEST PASSED")
