# Verification record

Recorded 5 December 2026 using Python 3.12, Django 5.2.20, Django REST Framework 3.18.3 and SQLite in the development workspace.

- Django system check: no issues.
- Initial migration generated from models and included in source control.
- Behaviour suite: 33 discovered, 31 passed, 2 skipped because PostgreSQL was not available locally.
- Sample fixture test: 6 input, 3 loaded, 1 unchanged, 2 rejected; confirmed revenue 890.00.
- Failure injection test: interruption during second row rolls back the first fact, records failed run, and allows successful retry.

The Actions workflow runs PostgreSQL 17 and the two additional threaded tests: competing orders for one unit, and concurrent replays of one idempotency key. Consult the workflow run for the actual PostgreSQL result rather than inferring it from local SQLite success.

Tests exercise merchant isolation, replay conflict, atomic rollback, validation, cancellation, inventory movements, stale updates, equal-version conflicts, semantic timestamp normalization, export/import cancellation propagation and file deduplication. Error tracebacks during deliberate failed-run tests are expected.

No load, security penetration, container-build or production-deployment testing is claimed. Passing these tests demonstrates the specified scenarios; it does not prove all possible behaviour or production readiness.
