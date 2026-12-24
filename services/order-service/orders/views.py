"""Order service: checkout saga + order tracking."""
import hmac
import json
import logging
import re
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import clients
from .clients import ServiceUnavailable, StockConflict
from .models import Order, OrderItem, ShippingAddress
from .serializers import OrderSerializer

logger = logging.getLogger(__name__)
CART_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
RECENT_SALT = "order-service.recent-orders"
SHIPPING_FIELDS = ("address", "city", "state", "zipcode")
STATUSES = {key for key, _ in Order.STATUS_CHOICES}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _cart_id(request):
    for value in (request.headers.get("X-Cart-Id"), request.COOKIES.get(settings.CART_COOKIE_NAME)):
        if value and CART_ID_RE.match(value):
            return value
    return None


def _new_transaction_id():
    return f"DS{timezone.now():%Y%m%d}-{secrets.token_hex(4).upper()}"


def _recent_orders(request):
    try:
        raw = request.get_signed_cookie(settings.RECENT_ORDERS_COOKIE, default=None, salt=RECENT_SALT)
        recent = json.loads(raw) if raw else []
        return [str(t) for t in recent if isinstance(t, str)][:10] if isinstance(recent, list) else []
    except (ValueError, TypeError):
        return []


def _remember(response, request, transaction_id):
    recent = [t for t in _recent_orders(request) if t != transaction_id]
    recent.insert(0, transaction_id)
    response.set_signed_cookie(settings.RECENT_ORDERS_COOKIE, json.dumps(recent[:10]), salt=RECENT_SALT,
                               max_age=settings.RECENT_ORDERS_MAX_AGE, path="/", httponly=True, samesite="Lax",
                               secure=settings.COOKIE_SECURE)


def _is_admin(request):
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ""
    return bool(settings.ADMIN_API_TOKEN) and hmac.compare_digest(token, settings.ADMIN_API_TOKEN)


def _track_url(request):
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.rstrip("/") + "/orders/"
    try:
        return request.build_absolute_uri("/orders/")
    except Exception:  # noqa: BLE001 - disallowed host etc.
        return "/orders/"


def _lines_from_payload(items):
    """Explicit {"items": [{"productId", "quantity"}]} checkout (API clients)."""
    wanted = {}
    for entry in items:
        try:
            pid, qty = int(entry["productId"]), int(entry["quantity"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("items must be a list of {productId, quantity}.")
        if qty > 0:
            wanted[pid] = wanted.get(pid, 0) + qty
    products = clients.get_products(wanted) if wanted else {}
    lines = []
    for pid, qty in wanted.items():
        product = products.get(pid)
        if product is None:
            raise ValueError(f"Product {pid} not found.")
        lines.append({"product": product, "quantity": qty})
    return lines


# ---------------------------------------------------------------------------
# checkout saga
# ---------------------------------------------------------------------------
@api_view(["POST"])
def process_order(request):
    """POST /api/process-order/ - checkout saga.

    1. read the cart (cart-service, via cart_id cookie / X-Cart-Id) or explicit "items"
    2. reserve stock atomically in catalog-service
    3. persist Order/OrderItems/ShippingAddress; on failure release the stock (compensation)
    4. clear the cart in cart-service (best effort)
    5. ask notification-service to email the confirmation (failure => emailSent: false)

    Body (monolith-compatible): {"form": {"total": 90}, "userForm": {"name", "email"},
                                 "shipping": {"address", "city", "state", "zipcode", "country"}}"""
    data = request.data if isinstance(request.data, dict) else {}
    form = data.get("form") if isinstance(data.get("form"), dict) else {}
    shipping = data.get("shipping") if isinstance(data.get("shipping"), dict) else {}
    user_form = data.get("userForm") if isinstance(data.get("userForm"), dict) else {}

    def pick(section, key):
        value = section.get(key, data.get(key))
        return value.strip() if isinstance(value, str) else value

    email = (pick(user_form, "email") or "").strip()
    name = (pick(user_form, "name") or "").strip()[:200]
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return Response({"detail": "Please enter a valid email address."}, status=status.HTTP_400_BAD_REQUEST)

    # 1. cart -------------------------------------------------------------
    cart_id = _cart_id(request)
    try:
        if isinstance(data.get("items"), list):
            lines = _lines_from_payload(data["items"])
            cart_id = None  # explicit items: do not touch any stored cart
        elif cart_id:
            lines = [{"product": i["product"], "quantity": int(i["quantity"])}
                     for i in clients.get_cart(cart_id).get("items", []) if int(i.get("quantity", 0)) > 0]
        else:
            lines = []
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except ServiceUnavailable:
        logger.warning("checkout: cart/catalog unavailable")
        return Response({"detail": "Checkout is temporarily unavailable. Please try again shortly."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)
    if not lines:
        return Response({"detail": "Cart is empty."}, status=status.HTTP_400_BAD_REQUEST)

    cart_total = round(sum(float(l["product"]["price"]) * l["quantity"] for l in lines), 2)
    total = pick(form, "total")
    if total not in (None, ""):
        try:
            if abs(float(total) - cart_total) > 0.005:
                return Response({"detail": "Total does not match cart total.", "cartTotal": cart_total},
                                status=status.HTTP_400_BAD_REQUEST)
        except (TypeError, ValueError):
            return Response({"detail": "total must be a number."}, status=status.HTTP_400_BAD_REQUEST)

    needs_shipping = any(not l["product"].get("digital") for l in lines)
    ship = {k: (pick(shipping, k) or "") for k in (*SHIPPING_FIELDS, "country")}
    if needs_shipping and not all(ship[k] for k in SHIPPING_FIELDS):
        return Response({"detail": "Shipping address, city, state and zipcode are required."},
                        status=status.HTTP_400_BAD_REQUEST)

    # 2. reserve stock ------------------------------------------------------
    transaction_id = _new_transaction_id()
    try:
        reservation = clients.reserve_stock(
            transaction_id, [{"productId": l["product"]["id"], "quantity": l["quantity"]} for l in lines])
    except StockConflict as exc:
        detail = (exc.data.get("detail") or "Some items are no longer available.") + " Please update your cart."
        return Response({"detail": detail, "stockErrors": exc.data.get("stockErrors", [])},
                        status=status.HTTP_400_BAD_REQUEST)
    except ServiceUnavailable:
        logger.warning("checkout: catalog unavailable for reservation", extra={"transaction_id": transaction_id})
        return Response({"detail": "Checkout is temporarily unavailable. Please try again shortly."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)

    # 3. persist order (compensate on failure) ------------------------------
    try:
        with transaction.atomic():
            order = Order.objects.create(transaction_id=transaction_id, customer_name=name or "Guest",
                                         customer_email=email, status="processing", complete=True)
            OrderItem.objects.bulk_create([
                OrderItem(order=order, product_id=i["productId"], product_name=i["name"],
                          unit_price=Decimal(str(i["price"])), image_url=i.get("image_url", ""),
                          quantity=i["quantity"])
                for i in reservation["items"]
            ])
            if needs_shipping:
                ShippingAddress.objects.create(order=order, **ship)
    except Exception:  # noqa: BLE001 - any persistence failure triggers the compensating action
        logger.exception("checkout: order persistence failed, releasing stock",
                         extra={"transaction_id": transaction_id})
        try:
            released, _ = clients.release_stock(transaction_id)
        except ServiceUnavailable:
            released = False
        if not released:
            logger.error("checkout: COMPENSATION FAILED - stock must be reconciled",
                         extra={"transaction_id": transaction_id})
        return Response({"detail": "We could not place your order. Please try again.", "stockReleased": released},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    logger.info("order created", extra={"transaction_id": transaction_id, "total": cart_total})

    # 4. clear cart (best effort) -------------------------------------------
    if cart_id:
        try:
            clients.clear_cart(cart_id)
        except ServiceUnavailable:
            logger.warning("checkout: could not clear cart", extra={"transaction_id": transaction_id})

    # 5. confirmation email (resilient) ---------------------------------------
    order_data = OrderSerializer(order).data
    email_sent = False
    if email:
        try:
            email_sent = clients.send_confirmation(order_data, email, _track_url(request))
        except ServiceUnavailable:
            email_sent = False
        except Exception:  # noqa: BLE001 - never fail a placed order because of email
            logger.exception("checkout: notification call failed")
            email_sent = False
        if not email_sent:
            logger.warning("order confirmation email not sent", extra={"transaction_id": transaction_id})
        else:
            Order.objects.filter(pk=order.pk).update(email_sent=True)
            order_data["email_sent"] = True

    response = Response({
        "message": "Order placed successfully.",
        "transaction_id": transaction_id,
        "status": order.status,
        "emailSent": email_sent,
        "email": email or None,
        "order": order_data,
        "shippingAddress": order_data.get("shipping_address"),
    }, status=status.HTTP_201_CREATED)
    _remember(response, request, transaction_id)
    return response


# ---------------------------------------------------------------------------
# tracking
# ---------------------------------------------------------------------------
def _visible_orders(request, transaction_id=None, email=None):
    """Orders the requester may see: orders placed from this browser (signed
    cookie) plus an explicit lookup where order number AND email both match."""
    allowed = Q(pk__in=[])
    recent = _recent_orders(request)
    if recent:
        allowed |= Q(transaction_id__in=recent)
    lookup_error = None
    transaction_id = (transaction_id or "").strip()
    email = (email or "").strip()
    if transaction_id or email:
        if not (transaction_id and email):
            lookup_error = "Please enter both your order number and the email used at checkout."
        else:
            match = Order.objects.filter(transaction_id=transaction_id, customer_email__iexact=email)
            if match.exists():
                allowed |= Q(pk__in=list(match.values_list("pk", flat=True)))
            else:
                lookup_error = "No order found for that order number and email. Please check and try again."
    qs = (Order.objects.filter(allowed).prefetch_related("items", "shipping_addresses")
          .order_by("-date_ordered", "-id").distinct())
    return qs, lookup_error


@api_view(["GET"])
def order_list(request):
    """GET /api/orders/[?transaction_id=..&email=..] - orders visible to this browser (+ lookup).
    With the staff bearer token: the 100 most recent orders."""
    if _is_admin(request):
        qs = Order.objects.prefetch_related("items", "shipping_addresses")[:100]
        return Response({"orders": OrderSerializer(qs, many=True).data})
    txn, email = request.query_params.get("transaction_id"), request.query_params.get("email")
    qs, lookup_error = _visible_orders(request, txn, email)
    data = OrderSerializer(qs, many=True).data
    if lookup_error:
        code = status.HTTP_404_NOT_FOUND if lookup_error.startswith("No order") else status.HTTP_400_BAD_REQUEST
        return Response({"detail": lookup_error, "orders": data}, status=code)
    return Response({"orders": data})


@api_view(["GET"])
def order_detail(request, transaction_id):
    """GET /api/orders/<transaction_id>/[?email=..]"""
    if _is_admin(request):
        order = Order.objects.filter(transaction_id=transaction_id).first()
    else:
        qs, _ = _visible_orders(request, transaction_id, request.query_params.get("email"))
        order = qs.filter(transaction_id=transaction_id).first()
    if order is None:
        return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
    return Response(OrderSerializer(order).data)


@api_view(["PATCH"])
def order_status(request, transaction_id):
    """PATCH /api/orders/<transaction_id>/status/  {"status": "shipped"} - staff only (bearer token).
    Cancelling an order returns its stock to the catalogue (saga compensation)."""
    if not _is_admin(request):
        return Response({"detail": "Admin token required."}, status=status.HTTP_403_FORBIDDEN)
    new_status = str((request.data or {}).get("status", "")).strip().lower()
    if new_status not in STATUSES:
        return Response({"detail": f"status must be one of: {', '.join(sorted(STATUSES))}."},
                        status=status.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(transaction_id=transaction_id).first()
        if order is None:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        if order.status == "cancelled" and new_status != "cancelled":
            return Response({"detail": "Cancelled orders cannot be reopened."}, status=status.HTTP_409_CONFLICT)
        previous = order.status
        order.status = new_status
        order.save(update_fields=["status", "updated_at"])
    stock_released = None
    if new_status == "cancelled" and previous != "cancelled":
        try:
            stock_released, _ = clients.release_stock(transaction_id)
        except ServiceUnavailable:
            stock_released = False
            logger.error("cancel: stock release failed", extra={"transaction_id": transaction_id})
    logger.info("order status changed", extra={"transaction_id": transaction_id, "from": previous, "to": new_status})
    body = OrderSerializer(order).data
    if stock_released is not None:
        body["stockReleased"] = stock_released
    return Response(body)
