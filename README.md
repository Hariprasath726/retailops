# RetailOps

[![Behaviour tests](https://github.com/Hariprasath726/retailops/actions/workflows/tests.yml/badge.svg)](https://github.com/Hariprasath726/retailops/actions/workflows/tests.yml)

An AI-assisted learning portfolio: a merchant-scoped Django REST inventory/order API and a version-aware sales ETL pipeline. Uses synthetic data only. Built to demonstrate backend transactions, SQL modelling and data-quality decisions. This is a reference implementation under active learning, with no commercial users or claimed business savings.

## Business problem

A small retailer needs orders to reduce stock once, cancellations to restore it once, and sales reports to reflect corrections without duplicating revenue. RetailOps models those failure cases in a compact system that can be demonstrated locally.

| Component | Behaviour | Evidence |
| --- | --- | --- |
| Order API | Owner isolation, validated inputs, atomic multi-item stock updates | API behaviour tests |
| Retry handling | Same key and items return the original order; changed items return 409 | Replay and conflict tests |
| Inventory | Audit movements for opening stock, sales, cancellations and restocks | Movement and rollback tests |
| Sales ETL | UTC timestamps, decimal prices, row quarantine, file hashes, version-aware upserts | Contract, retry and cancellation tests |
| Analytics | Confirmed sales revenue scoped to one merchant | Synthetic fixture and isolation tests |
| PostgreSQL | Merchant row locks serialize inventory writes and ingestion | Two threaded tests in Actions |

## Quick start: Python 3.12 and SQLite

SQLite is convenient for learning; use PostgreSQL for concurrency checks. Run commands from this repository.

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell instead:
# .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Set an environment variable for this terminal. Generate a private value with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

```bash
# Linux/macOS:
export DJANGO_SECRET_KEY='paste-generated-value'
# Windows PowerShell instead:
# $env:DJANGO_SECRET_KEY = 'paste-generated-value'
python manage.py migrate
python manage.py create_demo --username demo
python manage.py runserver 127.0.0.1:8000
```

Keep the printed token private. The `.env` file is only read by Docker Compose; shell-based commands use environment variables. No public signup or token issuance endpoint is exposed. `create_demo` never replaces an existing user's credentials.

In a second terminal, copy the token to a private variable. On Windows use `curl.exe` and adapt shell variable syntax.

```bash
export RETAILOPS_TOKEN='paste-local-token'
curl http://127.0.0.1:8000/api/products/ -H "Authorization: Token $RETAILOPS_TOKEN"
# Replace product_id with your catalog ID, not an assumed value.
curl -X POST http://127.0.0.1:8000/api/orders/ \
  -H "Authorization: Token $RETAILOPS_TOKEN" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-order-001' \
  -d '{"items":[{"product_id":1,"quantity":2}]}'
```

Repeat the same order request: first response is 201, replay is 200 with the same order ID. Change quantity with the same key: 409. Cancel using `POST /api/orders/<id>/cancel/`, then repeat cancellation; stock restores once.

## Run the ETL demonstration

```bash
python manage.py ingest_sales data/sample_sales.csv --owner demo
python manage.py ingest_sales data/sample_sales.csv --owner demo
python manage.py export_sales data/export-demo.csv --owner demo
python manage.py ingest_sales data/export-demo.csv --owner demo
```

For a fresh demo merchant, the sample's first run produces **6 input rows, 3 loaded, 1 unchanged, 2 rejected**. The three stored lines include one cancelled sale. Confirmed sample revenue is **890.00 currency units**. The identical second file is skipped. No currency conversion is implemented; one deployment must use a single currency.

Rejections are stored with row number and reason in `RejectedRow`; failed batches retain an `IngestionRun` with an error code and roll back facts. View aggregate data at authenticated `GET /api/analytics/`. The data contract and version semantics are in [docs/architecture.md](docs/architecture.md).

## PostgreSQL and Docker

Copy `.env.example` to `.env`, replace both placeholder secrets, and keep `POSTGRES_HOST=db`. Docker must be installed locally.

```bash
docker compose up --build -d
docker compose exec api python manage.py migrate
docker compose exec api python manage.py create_demo --username demo
docker compose exec api python manage.py test operations --verbosity 2
docker compose exec api python manage.py ingest_sales data/sample_sales.csv --owner demo
```

The API binds to localhost. Database storage uses a named volume. Existing demo usernames cause a safe error; choose another name. For host-based PostgreSQL commands, set all `POSTGRES_*` variables with `POSTGRES_HOST=127.0.0.1`.

## Verification and interview walkthrough

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test operations --verbosity 2
```

The suite has 33 tests: SQLite runs 31 and skips 2 PostgreSQL row-lock tests. Actions runs all 33 against PostgreSQL. The badge links to actual run status; see [docs/verification.md](docs/verification.md) for recorded local results and limits. Container execution is provided as configuration and is not claimed to have been verified locally.

For a five-minute interview: show a sale, replay it, trigger insufficient stock, cancel twice, run the sample twice, and explain why stale source updates cannot undo a newer cancellation. Then open the tests and explain the merchant lock tradeoff.

## Scope and next work

This is not a production service. It has no live payment gateway, deployment, load benchmark, scheduler, monitoring stack, backup process, refunds, tax calculation or external integrations. Token auth requires HTTPS before any public deployment. Per-merchant locking deliberately limits throughput. Restock requests are not idempotent. The CSV runner reads at most 20 MiB and is manually invoked. Don't present this project as employment, real client delivery or independently mastered expertise.

Learning tasks and honest role-specific descriptions: [docs/learning.md](docs/learning.md). Licence: [MIT](LICENSE).
