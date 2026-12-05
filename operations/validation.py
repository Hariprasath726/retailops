"""Pure Python data-contract validation; no Django dependency."""
import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal

FIELDS = ["external_id", "sku", "occurred_at", "updated_at", "quantity", "unit_price", "status"]


def parse_timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Timestamp must include a UTC offset.")
    return parsed.astimezone(timezone.utc)


def validate_row(row):
    if any(row.get(field) is None for field in FIELDS):
        raise ValueError("Missing required field.")
    if None in row:
        raise ValueError("Unexpected extra CSV fields.")
    external_id, sku = row["external_id"].strip(), row["sku"].strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", external_id):
        raise ValueError("Invalid external_id.")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,39}", sku):
        raise ValueError("Invalid SKU.")
    quantity = int(row["quantity"])
    if not 1 <= quantity <= 1000000:
        raise ValueError("Quantity must be between 1 and 1000000.")
    price = Decimal(row["unit_price"])
    if not price.is_finite() or price < 0 or price > Decimal("9999999999.99"):
        raise ValueError("Invalid unit price.")
    if price != price.quantize(Decimal("0.01")):
        raise ValueError("Unit price must have at most two decimal places.")
    if row["status"] not in {"confirmed", "cancelled"}:
        raise ValueError("Invalid status.")
    occurred, updated = parse_timestamp(row["occurred_at"]), parse_timestamp(row["updated_at"])
    if updated < occurred:
        raise ValueError("updated_at precedes occurred_at.")
    values = {"external_id": external_id, "sku": sku, "occurred_at": occurred,
              "source_updated_at": updated, "quantity": quantity,
              "unit_price": price.quantize(Decimal("0.01")), "status": row["status"]}
    canonical = json.dumps({k: str(v) for k, v in values.items()}, sort_keys=True)
    values["source_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return values
