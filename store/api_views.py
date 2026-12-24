import datetime
import json
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Customer, Order, OrderItem, Product, ShippingAddress
from .serializers import OrderSerializer, ProductSerializer, ShippingAddressSerializer

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_customer(user):
    """Return the Customer for a logged-in user, creating one if missing."""
    customer, created = Customer.objects.get_or_create(user=user)
    if created:
        customer.name = user.username
        customer.email = user.email or ''
        customer.save()
    return customer


def _guest_cookie_cart(request):
    """Parse the guest 'cart' cookie written by static/js/cart.js.

    Format: {"<productId>": {"quantity": <int>}, ...}
    """
    raw = request.COOKIES.get('cart')
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _guest_cart_payload(cookie_cart):
    """Build a cart representation for guests that mirrors OrderSerializer."""
    items = []
    cart_total = 0
    cart_items = 0
    for product_id, entry in cookie_cart.items():
        try:
            product = Product.objects.get(id=product_id)
            quantity = int(entry.get('quantity', 0))
        except (Product.DoesNotExist, ValueError, TypeError, AttributeError):
            continue
        if quantity <= 0:
            continue
        total = product.price * quantity
        cart_total += total
        cart_items += quantity
        items.append({
            'id': None,
            'product': ProductSerializer(product).data,
            'quantity': quantity,
            'date_added': None,
            'get_total': total,
        })
    return {
        'authenticated': False,
        'order': {
            'id': None,
            'customer': None,
            'complete': False,
            'transaction_id': None,
            'get_cart_total': cart_total,
            'get_cart_items': cart_items,
            'items': items,
        },
        'items': items,
        'cartItems': cart_items,
        'cartTotal': cart_total,
    }


def _user_cart_payload(order):
    data = OrderSerializer(order).data
    return {
        'authenticated': True,
        'order': data,
        'items': data['items'],
        'cartItems': order.get_cart_items,
        'cartTotal': order.get_cart_total,
    }


def _cart_payload(request):
    if request.user.is_authenticated:
        customer = _get_customer(request.user)
        order, _ = Order.objects.get_or_create(customer=customer, complete=False)
        return _user_cart_payload(order)
    return _guest_cart_payload(_guest_cookie_cart(request))


def _shipping_required(products):
    return any(not p.digital for p in products if p is not None)


def _stock_error(product, current, new_qty):
    """Return a 400 Response if increasing the cart quantity beyond stock, else None.

    Decreases (remove/delete) are always allowed, even when stock is 0.
    """
    if new_qty <= current or new_qty <= 0:
        return None
    if product.stock <= 0:
        return Response(
            {'detail': f'{product.name} is out of stock.', 'outOfStock': True, 'availableStock': 0},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if new_qty > product.stock:
        return Response(
            {'detail': f'Only {product.stock} left in stock for {product.name}.',
             'availableStock': product.stock},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


def _remember_recent_order(request, transaction_id):
    """Keep up to 10 recent transaction IDs in the session (for guest tracking)."""
    recent = request.session.get('recent_orders', [])
    if not isinstance(recent, list):
        recent = []
    recent = [t for t in recent if t != transaction_id]
    recent.insert(0, transaction_id)
    request.session['recent_orders'] = recent[:10]
    request.session.modified = True


def _format_rand(value):
    return f'R{float(value):,.2f}'


def _send_order_confirmation(order, recipient, request=None):
    """Send the order confirmation email. Never raises."""
    if not recipient:
        return False
    try:
        customer = order.customer
        name = (customer.name if customer and customer.name else '') or 'there'
        lines = []
        for item in order.orderitem_set.select_related('product').all():
            pname = item.product.name if item.product else 'Item'
            lines.append(f'  - {pname}  x {item.quantity}  = {_format_rand(item.get_total if item.product else 0)}')

        body = [
            f'Hi {name},',
            '',
            'Thank you for your order from Dolly & Sabby Poultry!',
            '',
            f'Order number: {order.transaction_id}',
            f'Order status: {order.get_status_display()}',
            f'Order date: {order.date_ordered:%d %b %Y %H:%M}',
            '',
            'Items:',
            *lines,
            '',
            f'Order total: {_format_rand(order.get_cart_total)}',
        ]
        addr = order.shippingaddress_set.order_by('-date_added').first()
        if addr:
            body += [
                '',
                'Shipping address:',
                f'  {addr.address}',
                f'  {addr.city}, {addr.state} {addr.zipcode}',
            ]
        track_url = '/orders/'
        if request is not None:
            try:
                track_url = request.build_absolute_uri('/orders/')
            except Exception:
                pass
        body += [
            '',
            f'Track your order any time at {track_url}',
            f'Use your order number ({order.transaction_id}) and this email address.',
            '',
            'Kind regards,',
            'Dolly & Sabby Poultry',
        ]
        subject = f'Order Confirmation #{order.transaction_id} \u2014 Dolly & Sabby Poultry'
        sent = send_mail(
            subject,
            '\n'.join(body),
            settings.DEFAULT_FROM_EMAIL,
            [recipient],
            fail_silently=False,
        )
        return bool(sent)
    except Exception:
        logger.exception('Could not send order confirmation email for order %s', order.pk)
        return False


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------

@api_view(['GET'])
def product_list(request):
    """GET /api/products/ - list all products."""
    products = Product.objects.all()
    return Response(ProductSerializer(products, many=True).data)


@api_view(['GET'])
def product_detail(request, pk):
    """GET /api/products/<pk>/ - single product."""
    try:
        product = Product.objects.get(pk=pk)
    except Product.DoesNotExist:
        return Response({'detail': 'Product not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response(ProductSerializer(product).data)


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------

@api_view(['GET'])
def cart(request):
    """GET /api/cart/ - cart items, order totals and cart item count.

    Logged-in users: open (incomplete) Order from the database.
    Guests: cart read from the 'cart' cookie (same cookie cart.js uses).
    """
    return Response(_cart_payload(request))


@api_view(['POST'])
def update_item(request):
    """POST /api/update-item/ - add/remove quantity of a product in the cart.

    Body: {"productId": <id>, "action": "add" | "remove" | "delete"}
    Optionally "quantity": <int> to set an absolute quantity.

    Increases are rejected with 400 when the product is out of stock or the
    requested quantity exceeds Product.stock.

    Logged-in users: updates the database Order/OrderItem.
    Guests: updates and returns the 'cart' cookie.
    """
    data = request.data if isinstance(request.data, dict) else {}
    product_id = data.get('productId')
    action = data.get('action')
    quantity = data.get('quantity')

    if product_id is None:
        return Response({'detail': 'productId is required.'}, status=status.HTTP_400_BAD_REQUEST)
    if quantity is None and action not in ('add', 'remove', 'delete'):
        return Response(
            {'detail': "action must be 'add', 'remove' or 'delete' (or provide quantity)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        product = Product.objects.get(id=product_id)
    except (Product.DoesNotExist, ValueError, TypeError):
        return Response({'detail': 'Product not found.'}, status=status.HTTP_404_NOT_FOUND)

    if quantity is not None:
        try:
            quantity = int(quantity)
        except (ValueError, TypeError):
            return Response({'detail': 'quantity must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)

    if request.user.is_authenticated:
        customer = _get_customer(request.user)
        order, _ = Order.objects.get_or_create(customer=customer, complete=False)
        order_item, _ = OrderItem.objects.get_or_create(order=order, product=product)
        current = order_item.quantity or 0

        if quantity is not None:
            new_qty = quantity
        elif action == 'add':
            new_qty = current + 1
        elif action == 'remove':
            new_qty = current - 1
        else:  # delete
            new_qty = 0

        err = _stock_error(product, current, new_qty)
        if err is not None:
            if not order_item.pk or current <= 0:
                order_item.delete()
            return err

        if new_qty <= 0:
            order_item.delete()
            message = 'Item was removed'
        else:
            order_item.quantity = new_qty
            order_item.save()
            message = 'Item was added' if action == 'add' else 'Item was updated'

        payload = _user_cart_payload(order)
        payload['message'] = message
        return Response(payload)

    # Guest: update the cookie cart
    cookie_cart = _guest_cookie_cart(request)
    key = str(product.id)
    entry = cookie_cart.get(key) or {}
    try:
        current = int(entry.get('quantity', 0))
    except (ValueError, TypeError, AttributeError):
        current = 0

    if quantity is not None:
        new_qty = quantity
    elif action == 'add':
        new_qty = current + 1
    elif action == 'remove':
        new_qty = current - 1
    else:
        new_qty = 0

    err = _stock_error(product, current, new_qty)
    if err is not None:
        return err

    if new_qty <= 0:
        cookie_cart.pop(key, None)
        message = 'Item was removed'
    else:
        cookie_cart[key] = {'quantity': new_qty}
        message = 'Item was added' if action == 'add' else 'Item was updated'

    payload = _guest_cart_payload(cookie_cart)
    payload['message'] = message
    response = Response(payload)
    response.set_cookie('cart', json.dumps(cookie_cart), path='/')
    return response


# ---------------------------------------------------------------------------
# Process order
# ---------------------------------------------------------------------------

class _InsufficientStock(Exception):
    def __init__(self, problems):
        self.problems = problems


@api_view(['POST'])
def process_order(request):
    """POST /api/process-order/ - complete the current cart.

    Accepts either the classic nested shape:
        {"form": {"total": <number>},
         "shipping": {"address": .., "city": .., "state": .., "zipcode": ..},
         "userForm": {"name": .., "email": ..}}   # userForm only for guests
    or a flat shape:
        {"total": .., "address": .., "city": .., "state": .., "zipcode": ..,
         "name": .., "email": ..}

    If a total is supplied it must match the cart total.
    Validates stock, subtracts ordered quantities, marks the order processing,
    then emails a confirmation to the customer.
    """
    data = request.data if isinstance(request.data, dict) else {}
    form = data.get('form') if isinstance(data.get('form'), dict) else {}
    shipping = data.get('shipping') if isinstance(data.get('shipping'), dict) else {}
    user_form = data.get('userForm') if isinstance(data.get('userForm'), dict) else {}

    def pick(section, key):
        return section.get(key, data.get(key))

    total = pick(form, 'total')
    transaction_id = str(datetime.datetime.now().timestamp())
    is_guest = not request.user.is_authenticated

    cookie_cart = {}
    if not is_guest:
        customer = _get_customer(request.user)
        order, _ = Order.objects.get_or_create(customer=customer, complete=False)
        products = [i.product for i in order.orderitem_set.all()]
        cart_total = order.get_cart_total
        cart_items = order.get_cart_items
    else:
        cookie_cart = _guest_cookie_cart(request)
        guest = _guest_cart_payload(cookie_cart)
        cart_total = guest['cartTotal']
        cart_items = guest['cartItems']
        products = [Product.objects.get(id=i['product']['id']) for i in guest['items']]
        order = None
        customer = None

    if cart_items == 0:
        return Response({'detail': 'Cart is empty.'}, status=status.HTTP_400_BAD_REQUEST)

    if total is not None:
        try:
            if float(total) != float(cart_total):
                return Response(
                    {'detail': 'Total does not match cart total.', 'cartTotal': cart_total},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except (ValueError, TypeError):
            return Response({'detail': 'total must be a number.'}, status=status.HTTP_400_BAD_REQUEST)

    needs_shipping = _shipping_required(products)
    ship_fields = {k: pick(shipping, k) for k in ('address', 'city', 'state', 'zipcode')}
    if needs_shipping and not all(ship_fields.values()):
        return Response(
            {'detail': 'Shipping address, city, state and zipcode are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    form_email = (pick(user_form, 'email') or '').strip()
    form_name = (pick(user_form, 'name') or '').strip()

    try:
        with transaction.atomic():
            if is_guest:
                # Guest checkout: create a Customer, Order and OrderItems from the cookie
                customer = Customer.objects.create(name=form_name or 'Guest', email=form_email)
                order = Order.objects.create(customer=customer, complete=False)
                for item in _guest_cart_payload(cookie_cart)['items']:
                    OrderItem.objects.create(
                        product_id=item['product']['id'], order=order, quantity=item['quantity']
                    )

            items = list(order.orderitem_set.all())
            product_ids = [i.product_id for i in items if i.product_id]
            locked = {p.id: p for p in Product.objects.select_for_update().filter(id__in=product_ids)}

            problems = []
            for item in items:
                product = locked.get(item.product_id)
                qty = item.quantity or 0
                if qty <= 0:
                    continue
                if product is None:
                    problems.append({'detail': 'A product in your cart is no longer available.'})
                elif product.stock <= 0:
                    problems.append({'productId': product.id, 'name': product.name,
                                     'requested': qty, 'availableStock': 0,
                                     'detail': f'{product.name} is out of stock.'})
                elif qty > product.stock:
                    problems.append({'productId': product.id, 'name': product.name,
                                     'requested': qty, 'availableStock': product.stock,
                                     'detail': f'Only {product.stock} left in stock for {product.name}.'})
            if problems:
                raise _InsufficientStock(problems)

            for item in items:
                product = locked.get(item.product_id)
                qty = item.quantity or 0
                if product is None or qty <= 0:
                    continue
                product.stock = product.stock - qty
                product.save(update_fields=['stock'])

            order.transaction_id = transaction_id
            order.complete = True
            order.status = 'processing'
            order.save()

            if needs_shipping:
                ShippingAddress.objects.create(customer=customer, order=order, **ship_fields)

            if not is_guest and customer is not None:
                changed = []
                if form_email and not customer.email:
                    customer.email = form_email
                    changed.append('email')
                if form_name and not customer.name:
                    customer.name = form_name
                    changed.append('name')
                if changed:
                    customer.save(update_fields=changed)
    except _InsufficientStock as exc:
        detail = ' '.join(p['detail'] for p in exc.problems) + ' Please update your cart.'
        return Response(
            {'detail': detail, 'stockErrors': exc.problems},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # --- after the DB commit: email + session bookkeeping -------------------
    recipient = form_email or (customer.email if customer else '') or (
        request.user.email if request.user.is_authenticated else ''
    )
    email_sent = _send_order_confirmation(order, recipient, request)
    _remember_recent_order(request, transaction_id)

    result = {
        'message': 'Order placed successfully.',
        'transaction_id': transaction_id,
        'status': order.status,
        'emailSent': email_sent,
        'email': recipient or None,
        'order': OrderSerializer(order).data,
        'shippingAddress': OrderSerializer(order).data.get('shipping_address'),
    }
    response = Response(result, status=status.HTTP_201_CREATED)
    if is_guest:
        response.delete_cookie('cart', path='/')
    return response


# ---------------------------------------------------------------------------
# Orders (tracking)
# ---------------------------------------------------------------------------

def _visible_orders(request, transaction_id=None, email=None):
    """Orders the requester is allowed to see.

    - Logged-in users: their own completed orders.
    - Anyone: orders placed in this browser session (recent_orders).
    - Lookup: transaction_id + email must BOTH match (case-insensitive email).
    Returns (queryset, lookup_error or None).
    """
    from django.db.models import Q

    allowed = Q(pk__in=[])
    if request.user.is_authenticated:
        try:
            customer = request.user.customer
            allowed |= Q(customer=customer)
        except Customer.DoesNotExist:
            pass
    recent = request.session.get('recent_orders', [])
    if isinstance(recent, list) and recent:
        allowed |= Q(transaction_id__in=[str(t) for t in recent])

    lookup_error = None
    transaction_id = (transaction_id or '').strip()
    email = (email or '').strip()
    if transaction_id or email:
        if not (transaction_id and email):
            lookup_error = 'Please enter both your order number and the email used at checkout.'
        else:
            match = Order.objects.filter(
                complete=True, transaction_id=transaction_id, customer__email__iexact=email
            )
            if match.exists():
                allowed |= Q(pk__in=list(match.values_list('pk', flat=True)))
            else:
                lookup_error = 'No order found for that order number and email. Please check and try again.'

    qs = (Order.objects.filter(allowed, complete=True)
          .select_related('customer')
          .prefetch_related('orderitem_set__product', 'shippingaddress_set')
          .order_by('-date_ordered').distinct())
    return qs, lookup_error


@api_view(['GET'])
def order_list(request):
    """GET /api/orders/[?transaction_id=..&email=..] - track orders."""
    qs, lookup_error = _visible_orders(
        request, request.query_params.get('transaction_id'), request.query_params.get('email')
    )
    if lookup_error and (request.query_params.get('transaction_id') or request.query_params.get('email')):
        code = status.HTTP_404_NOT_FOUND if lookup_error.startswith('No order') else status.HTTP_400_BAD_REQUEST
        return Response({'detail': lookup_error, 'orders': OrderSerializer(qs, many=True).data}, status=code)
    return Response({'orders': OrderSerializer(qs, many=True).data})


@api_view(['GET'])
def order_detail(request, transaction_id):
    """GET /api/orders/<transaction_id>/[?email=..] - single order if allowed."""
    qs, _ = _visible_orders(request, transaction_id, request.query_params.get('email'))
    order = qs.filter(transaction_id=transaction_id).first()
    if order is None:
        return Response({'detail': 'Order not found.'}, status=status.HTTP_404_NOT_FOUND)
    return Response(OrderSerializer(order).data)
