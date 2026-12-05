from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

SKU_VALIDATOR = RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]{0,39}\Z", "Use 1-40 uppercase letters, digits, _ or -.")


class Product(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    sku = models.CharField(max_length=40, validators=[SKU_VALIDATOR])
    name = models.CharField(max_length=120)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "sku"], name="product_owner_sku"),
            models.CheckConstraint(condition=models.Q(stock__gte=0), name="stock_nonnegative"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="price_nonnegative"),
        ]


class Order(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    idempotency_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=12, default="confirmed")
    total = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "idempotency_key"], name="order_owner_key"),
            models.CheckConstraint(condition=models.Q(status__in=["confirmed", "cancelled"]), name="order_valid_status"),
        ]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="order_product_once"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="item_quantity_positive"),
        ]


class StockMovement(models.Model):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.PROTECT)
    delta = models.IntegerField()
    reason = models.CharField(max_length=12)
    created_at = models.DateTimeField(auto_now_add=True)


class IngestionRun(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    source_sha256 = models.CharField(max_length=64, db_index=True)
    status = models.CharField(max_length=12, default="running")
    input_rows = models.PositiveIntegerField(default=0)
    loaded = models.PositiveIntegerField(default=0)
    unchanged = models.PositiveIntegerField(default=0)
    rejected = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=64, blank=True)


class RejectedRow(models.Model):
    run = models.ForeignKey(IngestionRun, on_delete=models.CASCADE, related_name="rejections")
    row_number = models.PositiveIntegerField()
    reason = models.CharField(max_length=200)


class WarehouseProduct(models.Model):
    """Type-1 product dimension, scoped to one merchant."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    sku = models.CharField(max_length=40)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "sku"], name="dim_owner_sku")]


class SalesFact(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    external_id = models.CharField(max_length=80)
    product = models.ForeignKey(WarehouseProduct, on_delete=models.PROTECT)
    occurred_at = models.DateTimeField(db_index=True)
    source_updated_at = models.DateTimeField()
    source_hash = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=12)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "external_id"], name="fact_owner_external"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="fact_quantity_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="fact_price_nonnegative"),
            models.CheckConstraint(condition=models.Q(status__in=["confirmed", "cancelled"]), name="fact_valid_status"),
        ]
