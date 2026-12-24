"""Server-side calls from the storefront to the backend services."""
from django.conf import settings

from service import http_client
from service.http_client import ServiceUnavailable  # noqa: F401

EMPTY_CART = {"items": [], "cartItems": 0, "cartTotal": 0}


def get_products():
    status, data, _ = http_client.request("GET", f"{settings.CATALOG_SERVICE_URL}/api/products/")
    if status != 200 or not isinstance(data, list):
        raise ServiceUnavailable(f"catalog returned {status}")
    return data


def get_cart(cart_id):
    if not cart_id:
        return dict(EMPTY_CART)
    status, data, _ = http_client.request("GET", f"{settings.CART_SERVICE_URL}/api/cart/",
                                          headers={"X-Cart-Id": cart_id})
    if status != 200:
        raise ServiceUnavailable(f"cart returned {status}")
    return data


def get_orders(recent_cookie, transaction_id="", email=""):
    from urllib.parse import urlencode

    query = urlencode({k: v for k, v in (("transaction_id", transaction_id), ("email", email)) if v})
    headers = {"Cookie": f"recent_orders={recent_cookie}"} if recent_cookie else {}
    status, data, _ = http_client.request(
        "GET", f"{settings.ORDER_SERVICE_URL}/api/orders/" + (f"?{query}" if query else ""), headers=headers)
    if status >= 500 or not isinstance(data, dict):
        raise ServiceUnavailable(f"orders returned {status}")
    return status, data
