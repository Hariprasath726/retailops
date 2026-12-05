import csv
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from operations.validation import FIELDS
from operations.models import OrderItem


class Command(BaseCommand):
    help = "Export operational order lines as versioned warehouse input."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--owner", required=True)

    def handle(self, *args, **options):
        owner = get_user_model().objects.get(username=options["owner"])
        path = Path(options["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=FIELDS)
            writer.writeheader()
            for item in OrderItem.objects.filter(order__owner=owner).select_related("order", "product").order_by("pk"):
                writer.writerow({"external_id": f"{item.order_id}-{item.pk}", "sku": item.product.sku,
                                 "occurred_at": item.order.created_at.isoformat(), "updated_at": item.order.updated_at.isoformat(),
                                 "quantity": item.quantity, "unit_price": str(item.unit_price), "status": item.order.status})
        self.stdout.write(f"Exported merchant order lines to {path}")
