"""Server-rendered storefront. Data comes from catalog-, cart- and order-service;
the browser's JavaScript calls /api/* which the Ingress routes to those services."""
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime
from http.cookies import SimpleCookie

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

from service.observability import REQUEST_ID_HEADER, request_id_var

from . import clients
from .clients import ServiceUnavailable

logger = logging.getLogger(__name__)
CART_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
NOTICE = "Some store information is temporarily unavailable. Please refresh in a moment."
ORDER_STEPS = [("pending", "Pending"), ("processing", "Processing"), ("shipped", "Shipped"), ("delivered", "Delivered")]


def _cart_id(request):
    value = request.COOKIES.get(settings.CART_COOKIE_NAME, "")
    return value if CART_ID_RE.match(value) else None


def _cart_context(request):
    try:
        cart = clients.get_cart(_cart_id(request))
        notice = None
    except ServiceUnavailable:
        logger.warning("cart-service unavailable while rendering")
        cart, notice = dict(clients.EMPTY_CART), NOTICE
    order = {"get_cart_total": cart.get("cartTotal", 0), "get_cart_items": cart.get("cartItems", 0)}
    return {"items": cart.get("items", []), "order": order, "cartItems": cart.get("cartItems", 0),
            "service_notice": notice}


def _products():
    try:
        return clients.get_products(), None
    except ServiceUnavailable:
        logger.warning("catalog-service unavailable while rendering")
        return [], NOTICE


def store(request):
    context = _cart_context(request)
    products, notice = _products()
    context["products"] = products[:3]
    context["service_notice"] = context["service_notice"] or notice
    return render(request, "storefront/store.html", context)


def products(request):
    context = _cart_context(request)
    items, notice = _products()
    context["products"] = items
    context["service_notice"] = context["service_notice"] or notice
    return render(request, "storefront/products.html", context)


def cart(request):
    return render(request, "storefront/cart.html", _cart_context(request))


def checkout(request):
    return render(request, "storefront/checkout.html", _cart_context(request))


def aboutus(request):
    return render(request, "storefront/aboutus.html", _cart_context(request))


def _parse_dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _order_card(order):
    order = dict(order)
    order["date_ordered"] = _parse_dt(order.get("date_ordered"))
    order["get_status_display"] = order.get("status_display") or str(order.get("status", "")).title()
    keys = [k for k, _ in ORDER_STEPS]
    idx = keys.index(order.get("status")) if order.get("status") in keys else -1
    steps = [{"key": k, "label": label, "done": idx >= 0 and i <= idx, "current": i == idx}
             for i, (k, label) in enumerate(ORDER_STEPS)]
    return {"order": order, "items": order.get("items", []), "shipping": order.get("shipping_address"),
            "steps": steps, "cancelled": order.get("status") == "cancelled"}


def orders(request):
    transaction_id = request.GET.get("transaction_id", "").strip()
    email = request.GET.get("email", "").strip()
    context = _cart_context(request)
    lookup_error, cards = None, []
    try:
        _, data = clients.get_orders(request.COOKIES.get("recent_orders", ""), transaction_id, email)
        cards = [_order_card(o) for o in data.get("orders", [])]
        lookup_error = data.get("detail") if (transaction_id or email) else None
    except ServiceUnavailable:
        logger.warning("order-service unavailable while rendering")
        context["service_notice"] = NOTICE
    context.update({
        "order_cards": cards,
        "lookup_error": lookup_error,
        "lookup_transaction_id": transaction_id,
        "lookup_email": email,
        "lookup_performed": bool(transaction_id or email),
    })
    return render(request, "storefront/orders.html", context)


# ---------------------------------------------------------------------------
# Local-development API proxy (ENABLE_API_PROXY=true). Mirrors the Ingress rules.
# ---------------------------------------------------------------------------
_FORWARD_HEADERS = ("Content-Type", "Cookie", "X-Cart-Id", "Authorization", "Accept")


def _upstream_for(path):
    first = path.split("/", 1)[0]
    if first == "products":
        return settings.CATALOG_SERVICE_URL
    if first in ("cart", "update-item"):
        return settings.CART_SERVICE_URL
    if first in ("process-order", "orders"):
        return settings.ORDER_SERVICE_URL
    return None


@csrf_exempt
def api_proxy(request, path):
    base = _upstream_for(path)
    if base is None:
        return JsonResponse({"detail": "Not found."}, status=404)
    url = f"{base}/api/{path}" + (f"?{request.META['QUERY_STRING']}" if request.META.get("QUERY_STRING") else "")
    headers = {h: request.headers[h] for h in _FORWARD_HEADERS if h in request.headers}
    headers[REQUEST_ID_HEADER] = request_id_var.get()
    req = urllib.request.Request(url, data=request.body or None, headers=headers, method=request.method)
    try:
        resp = urllib.request.urlopen(req, timeout=settings.UPSTREAM_TIMEOUT)
    except urllib.error.HTTPError as exc:
        resp = exc
    except (urllib.error.URLError, OSError) as exc:
        logger.warning("api proxy upstream unreachable", extra={"url": url, "error": str(exc)})
        return JsonResponse({"detail": "Service temporarily unavailable."}, status=503)
    response = HttpResponse(resp.read(), status=resp.status if hasattr(resp, "status") else resp.code,
                            content_type=resp.headers.get("Content-Type", "application/json"))
    for raw in resp.headers.get_all("Set-Cookie") or []:
        response.cookies.load(SimpleCookie(raw))
    return response
