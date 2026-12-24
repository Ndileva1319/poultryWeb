from decimal import Decimal

from django.conf import settings
from django.db import models


class Product(models.Model):
    name = models.CharField(max_length=200)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    digital = models.BooleanField(default=False)
    # Image file name (served by web-frontend under PRODUCT_IMAGE_BASE_URL) or an absolute URL.
    image = models.CharField(max_length=500, blank=True, default="")
    stock = models.PositiveIntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=models.Q(stock__gte=0), name="product_stock_non_negative")]

    def __str__(self):
        return self.name

    @property
    def in_stock(self):
        return self.stock > 0

    @property
    def image_url(self):
        if not self.image:
            return ""
        if self.image.startswith(("http://", "https://", "/")):
            return self.image
        return settings.PRODUCT_IMAGE_BASE_URL.rstrip("/") + "/" + self.image

    @property
    def unit_price(self):
        return Decimal(self.price)


class StockReservation(models.Model):
    """Saga record: stock subtracted for an order (reservation_id = order transaction id).

    Makes reserve idempotent and release (the compensating action) exactly-once."""

    RESERVED, RELEASED = "reserved", "released"
    STATUS_CHOICES = ((RESERVED, "Reserved"), (RELEASED, "Released"))

    reservation_id = models.CharField(max_length=100, unique=True)
    items = models.JSONField(default=list)  # [{"productId": int, "quantity": int}]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=RESERVED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.reservation_id} ({self.status})"
