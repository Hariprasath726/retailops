# Architecture and contracts

```mermaid
flowchart TD
  A[Authenticated merchant] --> B[Django REST API]
  B --> C[Operational PostgreSQL tables]
  C --> D[CSV export command]
  D --> E[Validation and version-aware ingestion]
  E --> F[Product dimension and sales fact]
  E --> G[Run log and rejected rows]
  F --> H[Merchant sales analytics]
```

Operational and warehouse tables share one database for a small reproducible demonstration. This is a modelling boundary, not a distributed warehouse. Each operational user represents one merchant; there are no staff roles or cross-merchant administrators in the API.

## API

All `/api/` routes require `Authorization: Token <private-token>`. Health is unauthenticated and returns 503 if a database check fails. Lists are paginated at 25 rows. A per-user 120/min throttle uses Django's default local-memory cache; it is not a distributed rate limiter.

| Method and path | Input | Result |
| --- | --- | --- |
| GET /health/ | None | Database health |
| GET /api/products/?search=TEA | Optional SKU substring | Own catalog |
| POST /api/products/ | sku, name, unit_price, stock | 201; opening movement if stock > 0 |
| POST /api/products/{id}/restock/ | quantity 1–1,000,000 | Updated own product |
| GET /api/orders/ | Pagination | Own orders |
| POST /api/orders/ | Idempotency-Key header, items array | 201 new, 200 replay, 409 conflict |
| GET /api/orders/{id}/ | None | Own order or 404 |
| POST /api/orders/{id}/cancel/ | None | Cancelled order, repeat safe |
| GET /api/analytics/ | None | Confirmed fact-line count and revenue |

Items contain `product_id` and positive integer `quantity`, at most 100 distinct products. Prices come from the server and are captured on each order line. All SKU values use 1–40 uppercase letters/digits with `_` or `-`. Stocks are bounded to PostgreSQL's positive integer range. Money uses decimal arithmetic; no floating-point prices.

## Transaction choices

Each write locks the owning user row before checking keys or updating stock. Product selection is ordered by ID. PostgreSQL holds locks until transaction completion. Different merchants can progress independently, while a single merchant's writes are serialized. This simplifies correctness at the cost of throughput; a busier deployment would need a different lock strategy and benchmark evidence.

Order creation rolls back the order, all line items, stock and audit movements together. The request hash sorts products so line ordering does not change request identity. A key remains associated with its original order, including after cancellation. Replaying a cancelled order returns that cancelled order, not a new sale. Cancellations and restocks share the merchant lock. Cancellation fails with 409 if restored stock would exceed capacity.

## Sales contract

Exact ordered CSV header: `external_id,sku,occurred_at,updated_at,quantity,unit_price,status`.

Timestamps must include an offset and are normalized to UTC; updated_at cannot precede occurred_at. Quantity is 1–1,000,000. Unit price is finite, nonnegative, at most 9,999,999,999.99 and has at most two decimal places. Status is confirmed or cancelled. External IDs are 1–80 letters, digits, `_` or `-`. Export IDs combine order ID and line ID and stay stable across exports.

`WarehouseProduct` is a minimal SKU dimension keyed by merchant and SKU. `SalesFact` has one current record per merchant/external ID. This model keeps latest state, not full change history.

| Incoming record | Action |
| --- | --- |
| No existing external ID | Insert fact and dimension if needed |
| Newer updated_at | Update fact, including cancellation |
| Older updated_at | Ignore; count unchanged |
| Equal updated_at, same canonical hash | Ignore; count unchanged |
| Equal updated_at, different hash | Quarantine version conflict |
| Invalid row | Quarantine reason and CSV row number |
| Previously successful file SHA-256 | Skip entire file |
| Database/runtime failure | Roll back batch data; retain failed run; allow retry |

A success status means the valid rows committed; it may include rejected rows. Check counters as well as status. File deduplication compares exact bytes; row hashes normalize semantic values such as UTC timestamps and decimal price. The merchant lock prevents concurrent imports from racing with one another. Rejections store reasons, not raw rows, reducing accidental sensitive-data retention. The synthetic source file stays available for diagnosis.

The exporter reads current order data; run it during a quiet demo period. It does not offer a repeatable-read snapshot across an entire live workload. Production ingestion would need explicit source snapshot/watermark semantics, chunking, scheduling, alerting, retention and recovery procedures.
