from decimal import Decimal

from django.db import models


class Order(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("shipped", "Shipped"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
    )
    transaction_id = models.CharField(max_length=100, unique=True)
    customer_name = models.CharField(max_length=200, blank=True, default="")
    customer_email = models.EmailField(max_length=254, blank=True, default="", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    complete = models.BooleanField(default=True)
    email_sent = models.BooleanField(default=False)
    date_ordered = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_ordered", "-id"]

    def __str__(self):
        return self.transaction_id

    @property
    def get_cart_total(self):
        return sum((item.get_total for item in self.items.all()), Decimal("0"))

    @property
    def get_cart_items(self):
        return sum(item.quantity for item in self.items.all())


class OrderItem(models.Model):
    """Line item with a snapshot of the product at purchase time (no cross-service FK)."""

    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE)
    product_id = models.PositiveIntegerField()
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    image_url = models.CharField(max_length=500, blank=True, default="")
    quantity = models.PositiveIntegerField()
    date_added = models.DateTimeField(auto_now_add=True)

    @property
    def get_total(self):
        return self.unit_price * self.quantity


class ShippingAddress(models.Model):
    order = models.ForeignKey(Order, related_name="shipping_addresses", on_delete=models.CASCADE)
    address = models.CharField(max_length=200)
    city = models.CharField(max_length=200)
    state = models.CharField(max_length=200)
    zipcode = models.CharField(max_length=200)
    country = models.CharField(max_length=200, blank=True, default="")
    date_added = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.address
