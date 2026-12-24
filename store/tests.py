import json

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings

from .models import Customer, Order, OrderItem, Product


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class StoreFeatureTests(TestCase):
    def setUp(self):
        self.eggs = Product.objects.create(name='Eggs', price=50.0, stock=10)
        self.gone = Product.objects.create(name='Rooster', price=200.0, stock=0)

    def add(self, product, **extra):
        body = {'productId': product.id, 'action': 'add'}
        body.update(extra)
        return self.client.post('/api/update-item/', data=json.dumps(body), content_type='application/json')

    def place(self, email='guest@example.com'):
        return self.client.post('/api/process-order/', data=json.dumps({
            'form': {},
            'userForm': {'name': 'Guest Buyer', 'email': email},
            'shipping': {'address': '1 Farm Rd', 'city': 'Pretoria', 'state': 'Gauteng', 'zipcode': '0001'},
        }), content_type='application/json')

    def test_pages(self):
        for url in ['/', '/products/', '/cart/', '/checkout/', '/orders/', '/aboutus/',
                    '/api/products/', '/api/orders/', '/api/cart/']:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_api_products_has_stock(self):
        data = self.client.get('/api/products/').json()
        self.assertIn('stock', data[0])
        self.assertIn('in_stock', data[0])

    def test_out_of_stock_ui_and_api(self):
        html = self.client.get('/products/').content.decode()
        self.assertIn('Out of Stock', html)
        r = self.add(self.gone)
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json()['outOfStock'])

    def test_exceed_stock(self):
        r = self.add(self.eggs, action=None, quantity=11)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['availableStock'], 10)
        self.assertEqual(self.add(self.eggs, quantity=10).status_code, 200)

    def test_remove_allowed_when_out_of_stock(self):
        self.client.cookies['cart'] = json.dumps({str(self.gone.id): {'quantity': 2}})
        r = self.client.post('/api/update-item/', data=json.dumps({'productId': self.gone.id, 'action': 'delete'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)

    def test_guest_order_flow(self):
        self.assertEqual(self.add(self.eggs).status_code, 200)
        self.assertEqual(self.add(self.eggs).status_code, 200)
        r = self.place()
        self.assertEqual(r.status_code, 201, r.content)
        data = r.json()
        self.eggs.refresh_from_db()
        self.assertEqual(self.eggs.stock, 8)
        order = Order.objects.get(transaction_id=data['transaction_id'])
        self.assertTrue(order.complete)
        self.assertEqual(order.status, 'processing')
        self.assertTrue(data['emailSent'])
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.from_email, 'sandileva@protonmail.com')
        self.assertEqual(msg.to, ['guest@example.com'])
        self.assertIn(data['transaction_id'], msg.subject)
        self.assertIn('Eggs', msg.body)
        # session shows the order on /orders/ and /api/orders/
        page = self.client.get('/orders/').content.decode()
        self.assertIn(data['transaction_id'], page)
        api = self.client.get('/api/orders/').json()
        self.assertEqual(api['orders'][0]['transaction_id'], data['transaction_id'])
        self.assertEqual(api['orders'][0]['status_display'], 'Processing')
        self.assertEqual(api['orders'][0]['shipping_address']['city'], 'Pretoria')

        # a different browser cannot see it without lookup
        from django.test import Client
        other = Client()
        self.assertNotIn(data['transaction_id'], other.get('/orders/').content.decode())
        self.assertEqual(other.get('/api/orders/').json()['orders'], [])
        self.assertEqual(other.get('/api/orders/' + data['transaction_id'] + '/').status_code, 404)
        # wrong email fails, correct email (case-insensitive) works
        bad = other.get('/orders/', {'transaction_id': data['transaction_id'], 'email': 'x@example.com'})
        self.assertNotIn('#' + data['transaction_id'], bad.content.decode())
        self.assertEqual(other.get('/api/orders/', {'transaction_id': data['transaction_id'], 'email': 'x@example.com'}).status_code, 404)
        good = other.get('/api/orders/', {'transaction_id': data['transaction_id'], 'email': 'GUEST@Example.com'})
        self.assertEqual(good.status_code, 200)
        self.assertEqual(len(good.json()['orders']), 1)
        self.assertEqual(other.get('/api/orders/' + data['transaction_id'] + '/', {'email': 'guest@example.com'}).status_code, 200)
        self.assertEqual(other.get('/orders/', {'transaction_id': data['transaction_id']}).status_code, 200)

    def test_insufficient_stock_at_checkout(self):
        self.assertEqual(self.add(self.eggs, quantity=5).status_code, 200)
        Product.objects.filter(pk=self.eggs.pk).update(stock=3)
        before_orders = Order.objects.count()
        before_customers = Customer.objects.count()
        r = self.place()
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('Only 3 left', r.json()['detail'])
        self.eggs.refresh_from_db()
        self.assertEqual(self.eggs.stock, 3)
        self.assertEqual(Order.objects.filter(complete=True).count(), 0)
        self.assertEqual(Order.objects.count(), before_orders)
        self.assertEqual(Customer.objects.count(), before_customers)
        self.assertEqual(len(mail.outbox), 0)

    def test_logged_in_user(self):
        user = User.objects.create_user('buyer', 'buyer@example.com', 'pw12345!')
        self.client.force_login(user)
        self.assertEqual(self.add(self.eggs).status_code, 200)
        self.assertEqual(self.add(self.eggs).status_code, 200)
        self.assertEqual(self.add(self.eggs).status_code, 200)
        r = self.place(email='')
        self.assertEqual(r.status_code, 201, r.content)
        self.eggs.refresh_from_db()
        self.assertEqual(self.eggs.stock, 7)
        self.assertEqual(mail.outbox[0].to, ['buyer@example.com'])
        self.assertIn(r.json()['transaction_id'], self.client.get('/orders/').content.decode())
        # stock limit for logged in user
        Product.objects.filter(pk=self.eggs.pk).update(stock=1)
        self.assertEqual(self.add(self.eggs).status_code, 200)
        self.assertEqual(self.add(self.eggs).status_code, 400)
        self.assertEqual(self.add(self.gone).status_code, 400)
