"""Version-aware ingestion with quarantine and atomic data writes."""
import csv
import hashlib
import io
import logging
from decimal import InvalidOperation
from pathlib import Path
from django.db import transaction
from django.utils import timezone
from .models import IngestionRun, RejectedRow, SalesFact, WarehouseProduct
from .services import lock_owner
from .validation import FIELDS, validate_row

logger = logging.getLogger("operations")


def upsert_row(owner, values):
    values = dict(values)
    sku, external_id = values.pop("sku"), values.pop("external_id")
    existing = SalesFact.objects.filter(owner=owner, external_id=external_id).first()
    if existing:
        if values["source_updated_at"] < existing.source_updated_at:
            return "unchanged"
        if values["source_updated_at"] == existing.source_updated_at:
            if values["source_hash"] != existing.source_hash:
                raise ValueError("Conflicting content for the same source version.")
            return "unchanged"
    product, _ = WarehouseProduct.objects.get_or_create(owner=owner, sku=sku)
    SalesFact.objects.update_or_create(owner=owner, external_id=external_id, defaults={"product": product, **values})
    return "loaded"


def ingest(owner, path):
    with Path(path).open("rb") as source:
        raw = source.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError("Demo ingestion supports files up to 20 MiB; partition larger files.")
    digest = hashlib.sha256(raw).hexdigest()
    run = IngestionRun.objects.create(owner=owner, source_sha256=digest)
    try:
        with transaction.atomic():
            lock_owner(owner)
            if IngestionRun.objects.filter(owner=owner, source_sha256=digest, status="success").exists():
                run.status = "skipped"
            else:
                reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
                if reader.fieldnames != FIELDS:
                    raise ValueError("CSV header must match: " + ",".join(FIELDS))
                for number, row in enumerate(reader, start=2):
                    run.input_rows += 1
                    try:
                        outcome = upsert_row(owner, validate_row(row))
                        setattr(run, outcome, getattr(run, outcome) + 1)
                    except (ValueError, InvalidOperation) as error:
                        run.rejected += 1
                        RejectedRow.objects.create(run=run, row_number=number, reason=str(error)[:200])
                run.status = "success"
            run.completed_at = timezone.now()
            run.save()
        logger.info("ingestion run=%s status=%s loaded=%s rejected=%s", run.pk, run.status, run.loaded, run.rejected)
        return run
    except Exception as error:
        IngestionRun.objects.filter(pk=run.pk).update(status="failed", completed_at=timezone.now(), error_code=type(error).__name__)
        logger.exception("ingestion_failed run=%s", run.pk)
        raise
