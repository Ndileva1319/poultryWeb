import hmac
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .emails import build_order_confirmation

logger = logging.getLogger(__name__)


def _authorised(request):
    expected = settings.INTERNAL_API_TOKEN
    return not expected or hmac.compare_digest(request.headers.get("X-Internal-Token", ""), expected)


@api_view(["POST"])
def order_confirmation(request):
    """POST /api/notifications/order-confirmation/  {"to": email, "order": {...}, "track_url": "..."}

    Internal endpoint (X-Internal-Token). 202 {"sent": true} on success, 502 {"sent": false} when the
    mail server fails."""
    if not _authorised(request):
        return Response({"detail": "Internal endpoint."}, status=status.HTTP_403_FORBIDDEN)
    data = request.data if isinstance(request.data, dict) else {}
    recipient = str(data.get("to") or "").strip()
    order = data.get("order") if isinstance(data.get("order"), dict) else None
    try:
        validate_email(recipient)
    except ValidationError:
        return Response({"sent": False, "detail": "A valid 'to' email is required."}, status=400)
    if not order or not order.get("transaction_id"):
        return Response({"sent": False, "detail": "'order' with a transaction_id is required."}, status=400)

    subject, body = build_order_confirmation(order, data.get("track_url"))
    message = EmailMessage(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient],
                           reply_to=[settings.DEFAULT_FROM_EMAIL])
    try:
        sent = message.send(fail_silently=False)
    except Exception as exc:  # noqa: BLE001 - SMTP errors are reported, not raised
        logger.exception("order confirmation email failed",
                         extra={"transaction_id": order["transaction_id"], "error": exc.__class__.__name__})
        return Response({"sent": False, "detail": "Mail server error."}, status=status.HTTP_502_BAD_GATEWAY)
    logger.info("order confirmation email sent", extra={"transaction_id": order["transaction_id"]})
    return Response({"sent": bool(sent), "from": settings.DEFAULT_FROM_EMAIL}, status=status.HTTP_202_ACCEPTED)
