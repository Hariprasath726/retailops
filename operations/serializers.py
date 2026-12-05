from django.db import transaction
from rest_framework import serializers
from .models import Order, OrderItem, Product, StockMovement
from .services import lock_owner


class ProductSerializer(serializers.ModelSerializer):
    stock = serializers.IntegerField(min_value=0, max_value=2147483647, default=0)

    class Meta:
        model = Product
        fields = ["id", "sku", "name", "unit_price", "stock"]

    @transaction.atomic
    def create(self, validated_data):
        owner = self.context["request"].user
        lock_owner(owner)
        if Product.objects.filter(owner=owner, sku=validated_data["sku"]).exists():
            raise serializers.ValidationError({"sku": "This SKU already exists in your catalog."})
        product = Product.objects.create(owner=owner, **validated_data)
        if product.stock:
            StockMovement.objects.create(product=product, delta=product.stock, reason="initial")
        return product


class LineInput(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=1000000)


class OrderInput(serializers.Serializer):
    items = LineInput(many=True, allow_empty=False, max_length=100)


class RestockInput(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=1000000)


class OrderItemSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = OrderItem
        fields = ["id", "product_id", "sku", "quantity", "unit_price"]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = ["id", "status", "total", "created_at", "updated_at", "items"]
