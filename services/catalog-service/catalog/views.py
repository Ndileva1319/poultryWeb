import logging
from collections import OrderedDict

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import Product, StockReservation
from .permissions import IsAdminToken, IsInternalService
from .serializers import ProductAdminUpdateSerializer, ProductSerializer, ReleaseSerializer, ReserveSerializer

logger = logging.getLogger(__name__)


@api_view(["GET"])
def product_list(request):
    """GET /api/products/[?ids=1,2,3] - list products (optionally filtered by id)."""
    qs = Product.objects.all()
    ids = request.query_params.get("ids")
    if ids:
        try:
            wanted = [int(i) for i in ids.split(",") if i.strip()]
        except ValueError:
            return Response({"detail": "ids must be a comma separated list of integers."}, status=400)
        qs = qs.filter(id__in=wanted)
    return Response(ProductSerializer(qs, many=True).data)


@api_view(["GET", "PATCH"])
def product_detail(request, pk):
    """GET /api/products/<id>/ ; PATCH (admin token) to update stock / price."""
    product = Product.objects.filter(pk=pk).first()
    if product is None:
        return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)
    if request.method == "PATCH":
        perm = IsAdminToken()
        if not perm.has_permission(request, None):
            return Response({"detail": perm.message}, status=status.HTTP_403_FORBIDDEN)
        serializer = ProductAdminUpdateSerializer(product, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        logger.info("product updated", extra={"product_id": product.id, "fields": list(request.data.keys())})
    return Response(ProductSerializer(product).data)


def _reservation_payload(reservation, products, http_status):
    lines = []
    for entry in reservation.items:
        p = products.get(entry["productId"])
        lines.append({
            "productId": entry["productId"],
            "quantity": entry["quantity"],
            "name": p.name if p else entry.get("name", ""),
            "price": float(p.price) if p else entry.get("price", 0),
            "digital": p.digital if p else entry.get("digital", False),
            "image_url": p.image_url if p else entry.get("image_url", ""),
            "remainingStock": p.stock if p else None,
        })
    return Response({"reservation_id": reservation.reservation_id, "status": reservation.status, "items": lines},
                    status=http_status)


@api_view(["POST"])
@permission_classes([IsInternalService])
def reserve_stock(request):
    """POST /api/products/reserve/ - atomically validate and subtract stock (saga step).

    Body: {"reservation_id": "<order transaction id>", "items": [{"productId": 10, "quantity": 2}]}
    201 on success; 200 when the same reservation_id was already applied (idempotent);
    409 with stockErrors when any line is unavailable (nothing is subtracted)."""
    serializer = ReserveSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    rid = serializer.validated_data["reservation_id"]

    wanted = OrderedDict()
    for item in serializer.validated_data["items"]:
        wanted[item["productId"]] = wanted.get(item["productId"], 0) + item["quantity"]

    with transaction.atomic():
        existing = StockReservation.objects.select_for_update().filter(reservation_id=rid).first()
        if existing is not None:
            if existing.status == StockReservation.RELEASED:
                return Response({"detail": "Reservation was already released."}, status=status.HTTP_409_CONFLICT)
            products = {p.id: p for p in Product.objects.filter(id__in=[i["productId"] for i in existing.items])}
            return _reservation_payload(existing, products, status.HTTP_200_OK)

        # Lock rows in a stable order to avoid deadlocks between concurrent checkouts.
        locked = {p.id: p for p in Product.objects.select_for_update().filter(id__in=list(wanted)).order_by("id")}
        problems = []
        for pid, qty in wanted.items():
            product = locked.get(pid)
            if product is None:
                problems.append({"productId": pid, "requested": qty, "availableStock": 0,
                                 "detail": "A product in your cart is no longer available."})
            elif product.stock <= 0:
                problems.append({"productId": pid, "name": product.name, "requested": qty, "availableStock": 0,
                                 "detail": f"{product.name} is out of stock."})
            elif qty > product.stock:
                problems.append({"productId": pid, "name": product.name, "requested": qty,
                                 "availableStock": product.stock,
                                 "detail": f"Only {product.stock} left in stock for {product.name}."})
        if problems:
            logger.info("reservation rejected", extra={"reservation_id": rid, "problems": len(problems)})
            return Response({"detail": " ".join(p["detail"] for p in problems), "stockErrors": problems},
                            status=status.HTTP_409_CONFLICT)

        for pid, qty in wanted.items():
            product = locked[pid]
            product.stock -= qty
            product.save(update_fields=["stock", "updated_at"])
        reservation = StockReservation.objects.create(
            reservation_id=rid,
            items=[{"productId": pid, "quantity": qty, "name": locked[pid].name, "price": float(locked[pid].price),
                    "digital": locked[pid].digital, "image_url": locked[pid].image_url}
                   for pid, qty in wanted.items()],
        )
    logger.info("stock reserved", extra={"reservation_id": rid, "lines": len(wanted)})
    return _reservation_payload(reservation, locked, status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsInternalService])
def release_stock(request):
    """POST /api/products/release/ - compensating action: return reserved stock (exactly once).

    Body: {"reservation_id": "..."}"""
    serializer = ReleaseSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    rid = serializer.validated_data["reservation_id"]
    with transaction.atomic():
        reservation = StockReservation.objects.select_for_update().filter(reservation_id=rid).first()
        if reservation is None:
            return Response({"detail": "Reservation not found."}, status=status.HTTP_404_NOT_FOUND)
        if reservation.status == StockReservation.RELEASED:
            return Response({"reservation_id": rid, "status": reservation.status, "alreadyReleased": True})
        ids = sorted(i["productId"] for i in reservation.items)
        locked = {p.id: p for p in Product.objects.select_for_update().filter(id__in=ids).order_by("id")}
        for entry in reservation.items:
            product = locked.get(entry["productId"])
            if product is not None:
                product.stock += entry["quantity"]
                product.save(update_fields=["stock", "updated_at"])
        reservation.status = StockReservation.RELEASED
        reservation.save(update_fields=["status", "updated_at"])
    logger.info("stock released", extra={"reservation_id": rid})
    return Response({"reservation_id": rid, "status": StockReservation.RELEASED, "alreadyReleased": False})
