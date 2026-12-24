"""Clients for the services that take part in the checkout saga."""
from django.conf import settings

from service import http_client
from service.http_client import ServiceUnavailable  # noqa: F401 - re-exported


class StockConflict(Exception):
    def __init__(self, data):
        super().__init__(data.get("detail", "Insufficient stock"))
        self.data = data


def get_cart(cart_id):
    status, data, _ = http_client.request("GET", f"{settings.CART_SERVICE_URL}/api/cart/",
                                          headers={"X-Cart-Id": cart_id})
    if status != 200:
        raise ServiceUnavailable(f"cart-service returned {status}")
    return data


def clear_cart(cart_id):
    http_client.request("DELETE", f"{settings.CART_SERVICE_URL}/api/cart/", headers={"X-Cart-Id": cart_id})


def get_products(ids):
    status, data, _ = http_client.request(
        "GET", f"{settings.CATALOG_SERVICE_URL}/api/products/?ids={','.join(str(int(i)) for i in ids)}")
    if status != 200:
        raise ServiceUnavailable(f"catalog-service returned {status}")
    return {p["id"]: p for p in data}


def reserve_stock(reservation_id, items):
    status, data, _ = http_client.request(
        "POST", f"{settings.CATALOG_SERVICE_URL}/api/products/reserve/",
        {"reservation_id": reservation_id, "items": items})
    if status in (200, 201):
        return data
    if status in (400, 409):
        raise StockConflict(data if isinstance(data, dict) else {})
    raise ServiceUnavailable(f"catalog-service reserve returned {status}")


def release_stock(reservation_id):
    # Compensating action: retried because it is idempotent on the catalog side.
    status, data, _ = http_client.request(
        "POST", f"{settings.CATALOG_SERVICE_URL}/api/products/release/",
        {"reservation_id": reservation_id}, retries=3)
    return status in (200, 404), data


def send_confirmation(order_payload, recipient, track_url):
    status, data, _ = http_client.request(
        "POST", f"{settings.NOTIFICATION_SERVICE_URL}/api/notifications/order-confirmation/",
        {"to": recipient, "order": order_payload, "track_url": track_url},
        timeout=settings.NOTIFICATION_TIMEOUT, retries=0)
    return status in (200, 202) and bool(isinstance(data, dict) and data.get("sent"))
