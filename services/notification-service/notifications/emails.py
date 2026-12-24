from datetime import datetime

from django.conf import settings


def rand(value):
    return f"R{float(value or 0):,.2f}"


def _order_date(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%d %b %Y %H:%M")
    except (TypeError, ValueError):
        return str(value or "")


def build_order_confirmation(order, track_url):
    """Return (subject, body) for an order confirmation, same wording as the monolith."""
    store = settings.STORE_NAME
    txn = order.get("transaction_id", "")
    customer = order.get("customer") or {}
    name = customer.get("name") or "there"
    lines = [f"  - {i.get('product', {}).get('name', 'Item')}  x {i.get('quantity', 0)}  = {rand(i.get('get_total'))}"
             for i in order.get("items", [])]
    body = [
        f"Hi {name},",
        "",
        f"Thank you for your order from {store}!",
        "",
        f"Order number: {txn}",
        f"Order status: {order.get('status_display') or str(order.get('status', '')).title()}",
        f"Order date: {_order_date(order.get('date_ordered'))}",
        "",
        "Items:",
        *lines,
        "",
        f"Order total: {rand(order.get('get_cart_total'))}",
    ]
    addr = order.get("shipping_address")
    if addr:
        body += ["", "Shipping address:", f"  {addr.get('address', '')}",
                 f"  {addr.get('city', '')}, {addr.get('state', '')} {addr.get('zipcode', '')}"]
    body += [
        "",
        f"Track your order any time at {track_url or '/orders/'}",
        f"Use your order number ({txn}) and this email address.",
        "",
        "Kind regards,",
        store,
    ]
    subject = f"Order Confirmation #{txn} \u2014 {store}"
    return subject, "\n".join(body)
