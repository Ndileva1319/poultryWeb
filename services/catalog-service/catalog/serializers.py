from rest_framework import serializers

from .models import Product


class ProductSerializer(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    image_url = serializers.ReadOnlyField()
    imageURL = serializers.ReadOnlyField(source="image_url")  # backwards compatible with the monolith API
    in_stock = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = ["id", "name", "price", "digital", "image", "image_url", "imageURL", "stock", "in_stock"]


class ProductAdminUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["name", "price", "digital", "image", "stock"]


class ReserveItemSerializer(serializers.Serializer):
    productId = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=1000)


class ReserveSerializer(serializers.Serializer):
    reservation_id = serializers.CharField(max_length=100)
    items = ReserveItemSerializer(many=True, allow_empty=False)


class ReleaseSerializer(serializers.Serializer):
    reservation_id = serializers.CharField(max_length=100)
