from unittest import mock

from django.core import mail
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

ORDER = {
    "transaction_id": "DS20261224-ABCD1234",
    "date_ordered": "2026-12-24T20:30:00Z",
    "status": "processing",
    "status_display": "Processing",
    "customer": {"name": "Thandi", "email": "thandi@example.com"},
    "get_cart_total": 190.0,
    "items": [
        {"product": {"name": "Eggs"}, "quantity": 2, "get_total": 90.0},
        {"product": {"name": "Rooster"}, "quantity": 1, "get_total": 100.0},
    ],
    "shipping_address": {"address": "1 Farm Rd", "city": "Pretoria", "state": "Gauteng", "zipcode": "0001"},
}


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   DEFAULT_FROM_EMAIL="sandileva@protonmail.com", INTERNAL_API_TOKEN="tok")
class OrderConfirmationTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def post(self, body, token="tok"):
        return self.client.post("/api/notifications/order-confirmation/", body, format="json",
                                HTTP_X_INTERNAL_TOKEN=token)

    def test_sends_confirmation_from_sandileva(self):
        res = self.post({"to": "thandi@example.com", "order": ORDER,
                         "track_url": "https://poultry.example.com/orders/"})
        self.assertEqual(res.status_code, 202, res.content)
        self.assertTrue(res.json()["sent"])
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.from_email, "sandileva@protonmail.com")
        self.assertEqual(msg.to, ["thandi@example.com"])
        self.assertIn("DS20261224-ABCD1234", msg.subject)
        self.assertIn("Dolly & Sabby Poultry", msg.subject)
        self.assertIn("Eggs  x 2  = R90.00", msg.body)
        self.assertIn("Order total: R190.00", msg.body)
        self.assertIn("Pretoria, Gauteng 0001", msg.body)
        self.assertIn("https://poultry.example.com/orders/", msg.body)

    def test_requires_internal_token(self):
        self.assertEqual(self.post({"to": "a@b.com", "order": ORDER}, token="bad").status_code, 403)
        self.assertEqual(len(mail.outbox), 0)

    def test_validation(self):
        self.assertEqual(self.post({"to": "nope", "order": ORDER}).status_code, 400)
        self.assertEqual(self.post({"to": "a@b.com", "order": {}}).status_code, 400)

    def test_smtp_failure_returns_502(self):
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("smtp down")):
            res = self.post({"to": "thandi@example.com", "order": ORDER})
        self.assertEqual(res.status_code, 502)
        self.assertFalse(res.json()["sent"])

    def test_healthz_and_readyz(self):
        self.assertEqual(self.client.get("/healthz").json()["status"], "ok")
        res = self.client.get("/readyz")
        self.assertEqual(res.status_code, 200)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="")
    def test_readyz_fails_on_bad_smtp_config(self):
        self.assertEqual(self.client.get("/readyz").status_code, 503)


class DefaultsTests(SimpleTestCase):
    def test_defaults_to_proton_and_console_without_credentials(self):
        from django.conf import settings

        self.assertEqual(settings.DEFAULT_FROM_EMAIL, "sandileva@protonmail.com")
        self.assertEqual(settings.EMAIL_HOST, "smtp.protonmail.ch")
        self.assertEqual(settings.EMAIL_PORT, 587)
        self.assertTrue(settings.EMAIL_USE_TLS)
