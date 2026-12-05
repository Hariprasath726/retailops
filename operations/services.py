"""Business transactions. Lock a merchant first, then products in ID order."""
import hashlib
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import APIException, NotFound, ValidationError

from .models import Order, OrderItem, Product, StockMovement


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"


def lock_owner(owner):
    get_user_model().objects.select_for_update().get(pk=owner.pk)


@transaction.atomic
def create_order(owner, key, lines):
    if not key or not key.strip() or len(key) > 100:
        raise ValidationError({"Idempotency-Key": "Provide a key of 1-100 characters."})
    normalised = sorted(lines, key=lambda x: x["product_id"])
    ids = [line["product_id"] for line in normalised]
    if len(ids) != len(set(ids)):
        raise ValidationError({"items": "Each product must appear once."})
    fingerprint = hashlib.sha256(json.dumps(normalised, sort_keys=True).encode()).hexdigest()
    lock_owner(owner)
    previous = Order.objects.filter(owner=owner, idempotency_key=key).first()
    if previous:
        if previous.request_hash != fingerprint:
            raise Conflict("This idempotency key was already used with different items.")
        return previous, False
    products = {p.pk: p for p in Product.objects.select_for_update().filter(owner=owner, pk__in=ids).order_by("pk")}
    if len(products) != len(ids):
        raise NotFound("One or more products do not exist in your catalog.")
    order = Order.objects.create(owner=owner, idempotency_key=key, request_hash=fingerprint)
    total = Decimal("0.00")
    for line in normalised:
        product, quantity = products[line["product_id"]], line["quantity"]
        changed = Product.objects.filter(pk=product.pk, stock__gte=quantity).update(stock=F("stock") - quantity)
        if not changed:
            raise Conflict(f"Insufficient stock for {product.sku}.")
        OrderItem.objects.create(order=order, product=product, quantity=quantity, unit_price=product.unit_price)
        StockMovement.objects.create(product=product, order=order, delta=-quantity, reason="sale")
        total += quantity * product.unit_price
    if total > Decimal("99999999999999.99"):
        raise ValidationError({"items": "Order total exceeds the supported amount."})
    order.total = total
    order.save(update_fields=["total", "updated_at"])
    return order, True


@transaction.atomic
def cancel_order(owner, order_id):
    lock_owner(owner)
    order = Order.objects.select_for_update().filter(owner=owner, pk=order_id).first()
    if order is None:
        raise NotFound("Order not found.")
    if order.status == "cancelled":
        return order
    for item in order.items.select_related("product").order_by("product_id"):
        if item.product.stock + item.quantity > 2147483647:
            raise Conflict("Cancellation would exceed stock capacity; reconcile inventory first.")
        Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
        StockMovement.objects.create(product=item.product, order=order, delta=item.quantity, reason="cancel")
    order.status = "cancelled"
    order.save(update_fields=["status", "updated_at"])
    return order


@transaction.atomic
def restock(owner, product_id, quantity):
    lock_owner(owner)
    product = Product.objects.select_for_update().filter(owner=owner, pk=product_id).first()
    if product is None:
        raise NotFound("Product not found.")
    if product.stock + quantity > 2147483647:
        raise ValidationError({"quantity": "Resulting stock exceeds supported capacity."})
    Product.objects.filter(pk=product.pk).update(stock=F("stock") + quantity)
    StockMovement.objects.create(product=product, delta=quantity, reason="restock")
    product.refresh_from_db()
    return product
