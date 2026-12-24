from rest_framework import serializers

from .models import Order, OrderItem, ShippingAddress


class ShippingAddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShippingAddress
        fields = ["address", "city", "state", "zipcode", "country", "date_added"]


class OrderItemSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    get_total = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = ["id", "product", "quantity", "date_added", "get_total"]

    def get_product(self, obj):
        return {"id": obj.product_id, "name": obj.product_name, "price": float(obj.unit_price),
                "image_url": obj.image_url, "imageURL": obj.image_url}

    def get_get_total(self, obj):
        return float(obj.get_total)


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    customer = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    get_cart_total = serializers.SerializerMethodField()
    get_cart_items = serializers.ReadOnlyField()
    shipping_address = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "transaction_id", "date_ordered", "complete", "status", "status_display", "customer",
                  "get_cart_total", "get_cart_items", "email_sent", "items", "shipping_address"]

    def get_customer(self, obj):
        return {"name": obj.customer_name, "email": obj.customer_email}

    def get_get_cart_total(self, obj):
        return float(obj.get_cart_total)

    def get_shipping_address(self, obj):
        addr = obj.shipping_addresses.order_by("-date_added").first()
        return ShippingAddressSerializer(addr).data if addr else None
