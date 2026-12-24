from rest_framework import serializers

from .models import Customer, Order, OrderItem, Product, ShippingAddress


class ProductSerializer(serializers.ModelSerializer):
    imageURL = serializers.ReadOnlyField()
    in_stock = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = ['id', 'name', 'price', 'digital', 'image', 'imageURL', 'stock', 'in_stock']


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ['id', 'user', 'name', 'email']


class ShippingAddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShippingAddress
        fields = ['id', 'customer', 'order', 'address', 'city', 'state', 'zipcode', 'date_added']


class OrderItemSerializer(serializers.ModelSerializer):
    product = ProductSerializer(read_only=True)
    get_total = serializers.ReadOnlyField()

    class Meta:
        model = OrderItem
        fields = ['id', 'product', 'quantity', 'date_added', 'get_total']


class OrderSerializer(serializers.ModelSerializer):
    customer = CustomerSerializer(read_only=True)
    items = OrderItemSerializer(source='orderitem_set', many=True, read_only=True)
    get_cart_total = serializers.ReadOnlyField()
    get_cart_items = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    shipping_address = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            'id', 'customer', 'date_ordered', 'complete', 'transaction_id',
            'status', 'status_display', 'get_cart_total', 'get_cart_items',
            'items', 'shipping_address',
        ]

    def get_shipping_address(self, obj):
        addr = obj.shippingaddress_set.order_by('-date_added').first()
        return ShippingAddressSerializer(addr).data if addr else None
