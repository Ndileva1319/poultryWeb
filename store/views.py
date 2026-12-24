import json

from django.shortcuts import render
from .models import *


def _guest_cart(request):
    """Read the guest 'cart' cookie (same format cart.js / the API use)."""
    raw = request.COOKIES.get('cart')
    items = []
    if raw:
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            data = {}
        if isinstance(data, dict):
            for product_id, entry in data.items():
                try:
                    product = Product.objects.get(id=product_id)
                    quantity = int(entry.get('quantity', 0))
                except (Product.DoesNotExist, ValueError, TypeError, AttributeError):
                    continue
                if quantity <= 0:
                    continue
                items.append({
                    'product': product,
                    'quantity': quantity,
                    'get_total': product.price * quantity,
                })
    order = {
        'get_cart_total': sum(i['get_total'] for i in items),
        'get_cart_items': sum(i['quantity'] for i in items),
    }
    return items, order


def _cart_context(request):
    if request.user.is_authenticated:
        try:
            customer = request.user.customer
        except Customer.DoesNotExist:
            customer = Customer.objects.create(
                user=request.user, name=request.user.username, email=request.user.email or ''
            )
        order, created = Order.objects.get_or_create(customer=customer, complete=False)
        items = order.orderitem_set.all()
    else:
        items, order = _guest_cart(request)

    cart_items = order.get_cart_items if request.user.is_authenticated else order['get_cart_items']
    return {'items': items, 'order': order, 'cartItems': cart_items}


def store(request):
    context = _cart_context(request)
    context['products'] = Product.objects.all()[:3]
    return render(request, 'store/store.html', context)


def products(request):
    products = Product.objects.all()
    context = _cart_context(request)
    context['products'] = products
    return render(request, 'store/products.html', context)


def cart(request):
    context = _cart_context(request)
    return render(request, 'store/cart.html', context)


def checkout(request):
    context = _cart_context(request)
    return render(request, 'store/checkout.html', context)


def aboutus(request):
    context = _cart_context(request)
    return render(request, 'store/aboutus.html', context)


ORDER_STEPS = [
    ('pending', 'Pending'),
    ('processing', 'Processing'),
    ('shipped', 'Shipped'),
    ('delivered', 'Delivered'),
]


def orders(request):
    """Order tracking page: own orders (logged in), session orders (guests),
    plus lookup by transaction ID + email."""
    from .api_views import _visible_orders

    transaction_id = request.GET.get('transaction_id', '').strip()
    email = request.GET.get('email', '').strip()
    qs, lookup_error = _visible_orders(request, transaction_id, email)

    order_cards = []
    for order in qs:
        keys = [k for k, _ in ORDER_STEPS]
        idx = keys.index(order.status) if order.status in keys else -1
        steps = [
            {'key': k, 'label': label, 'done': idx >= 0 and i <= idx, 'current': i == idx}
            for i, (k, label) in enumerate(ORDER_STEPS)
        ]
        order_cards.append({
            'order': order,
            'items': list(order.orderitem_set.all()),
            'shipping': order.shippingaddress_set.order_by('-date_added').first(),
            'steps': steps,
            'cancelled': order.status == 'cancelled',
        })

    context = _cart_context(request)
    context.update({
        'order_cards': order_cards,
        'lookup_error': lookup_error if (transaction_id or email) else None,
        'lookup_transaction_id': transaction_id,
        'lookup_email': email,
        'lookup_performed': bool(transaction_id or email),
    })
    return render(request, 'store/orders.html', context)
