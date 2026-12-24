import logging
import re
import uuid

from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from service.http_client import ServiceUnavailable

from . import catalog
from .store import get_store

logger = logging.getLogger(__name__)
CART_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
UNAVAILABLE = {"detail": "The product catalogue is temporarily unavailable. Please try again shortly."}


def _cart_id(request):
    """Cart id from X-Cart-Id (service calls / SSR) or the cart_id cookie (browser)."""
    for value in (request.headers.get("X-Cart-Id"), request.COOKIES.get(settings.CART_COOKIE_NAME)):
        if value and CART_ID_RE.match(value):
            return value
    return None


def _with_cookie(response, cart_id):
    response.set_cookie(settings.CART_COOKIE_NAME, cart_id, max_age=settings.CART_TTL_SECONDS, path="/",
                        httponly=True, samesite="Lax", secure=settings.COOKIE_SECURE)
    return response


def build_cart(cart_id):
    """Cart payload enriched with live catalogue data (same shape as the monolith API)."""
    raw = get_store().get(cart_id) if cart_id else {}
    products = catalog.get_products(raw.keys()) if raw else {}
    items, total, count = [], 0.0, 0
    for pid, qty in raw.items():
        product = products.get(int(pid))
        if product is None or qty <= 0:
            continue  # product removed from the catalogue
        line_total = round(float(product["price"]) * qty, 2)
        total += line_total
        count += qty
        items.append({"product": product, "quantity": qty, "get_total": line_total})
    total = round(total, 2)
    return {
        "authenticated": False,
        "cartId": cart_id,
        "order": {"get_cart_total": total, "get_cart_items": count, "items": items},
        "items": items,
        "cartItems": count,
        "cartTotal": total,
    }


def _stock_error(product, current, new_qty):
    """Increases beyond live stock are rejected; decreases are always allowed."""
    if new_qty <= current or new_qty <= 0:
        return None
    if product["stock"] <= 0:
        return Response({"detail": f"{product['name']} is out of stock.", "outOfStock": True, "availableStock": 0},
                        status=status.HTTP_400_BAD_REQUEST)
    if new_qty > product["stock"]:
        return Response({"detail": f"Only {product['stock']} left in stock for {product['name']}.",
                         "availableStock": product["stock"]}, status=status.HTTP_400_BAD_REQUEST)
    return None


@api_view(["GET", "DELETE"])
def cart(request):
    """GET /api/cart/ - cart with live prices; DELETE /api/cart/ - clear (used after checkout)."""
    cart_id = _cart_id(request)
    if request.method == "DELETE":
        if cart_id:
            get_store().clear(cart_id)
            logger.info("cart cleared", extra={"cart_id": cart_id})
        return Response({"cleared": True, "cartId": cart_id})
    try:
        return Response(build_cart(cart_id))
    except ServiceUnavailable:
        logger.warning("catalog unavailable while reading cart")
        return Response(UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)


@api_view(["POST"])
def update_item(request):
    """POST /api/update-item/  {"productId": 10, "action": "add"|"remove"|"delete"} or {"quantity": n}."""
    data = request.data if isinstance(request.data, dict) else {}
    product_id, action, quantity = data.get("productId"), data.get("action"), data.get("quantity")
    if product_id is None:
        return Response({"detail": "productId is required."}, status=status.HTTP_400_BAD_REQUEST)
    if quantity is None and action not in ("add", "remove", "delete"):
        return Response({"detail": "action must be 'add', 'remove' or 'delete' (or provide quantity)."},
                        status=status.HTTP_400_BAD_REQUEST)
    if quantity is not None:
        try:
            quantity = int(quantity)
        except (TypeError, ValueError):
            return Response({"detail": "quantity must be an integer."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        product = catalog.get_product(product_id)
    except (catalog.ProductNotFound, TypeError, ValueError):
        return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)
    except ServiceUnavailable:
        return Response(UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    cart_id = _cart_id(request) or uuid.uuid4().hex
    store = get_store()
    current = store.get(cart_id).get(str(product["id"]), 0)
    if quantity is not None:
        new_qty = quantity
    elif action == "add":
        new_qty = current + 1
    elif action == "remove":
        new_qty = current - 1
    else:
        new_qty = 0
    if new_qty > settings.MAX_QUANTITY_PER_ITEM:
        return Response({"detail": f"You can order at most {settings.MAX_QUANTITY_PER_ITEM} of one item."},
                        status=status.HTTP_400_BAD_REQUEST)
    err = _stock_error(product, current, new_qty)
    if err is not None:
        return err
    store.set_quantity(cart_id, product["id"], new_qty)
    message = "Item was removed" if new_qty <= 0 else ("Item was added" if action == "add" else "Item was updated")
    try:
        payload = build_cart(cart_id)
    except ServiceUnavailable:
        return Response(UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    payload["message"] = message
    return _with_cookie(Response(payload), cart_id)
