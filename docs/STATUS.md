# Honest status (what the code and tests actually support)

## Implemented and tested (46 backend tests, frontend type-checks and builds)
* Template-driven ingestion of all four uploads; tolerant of header/order/sheet-name variation; rejects missing required columns, macros, external links, wrong extensions, exact re-uploads.
* Staging, preview, approval of warnings with reason, transactional commit with rollback, idempotent re-import, in-file duplicate flagging, customer similarity flagging with human-confirmed merge.
* Data-quality engine with 4 severities, statuses, assignment, comments, history; reconciliation (consolidated vs detail, totals, aging); week-on-week anomaly flag.
* Legacy importers for the August sales and expenses workbooks (verified against your real files: findings in `PHASE1_DISCOVERY.md`; tests use synthetic stand-ins).
* Governed metrics, filters (date, region, salesperson, product) applied consistently; CSV export (audited).
* Explainable credit-risk rules and 13 recommendation rules with evidence/metric/threshold, action tracking and outcomes.
* Weekly report (JSON, PDF, Excel), automatic on batch completion, provisional/block policy.
* JWT auth, 5 roles, server-side checks, salesperson scoping, login rate limit, audit log, structured logs, request ids, consistent errors.
* Dashboards: Executive, Sales, Credit & collections, Expenses, Customers (+profile), Regions, Data quality & uploads, Actions, Reports, Administration.

## Not done / limited (so you are not surprised)
* **Docker/PostgreSQL were not run in the build environment**; tests and the live smoke run used SQLite. The Alembic migration, compose file and scripts are written for PostgreSQL but unverified: run `docker compose up` and the test suite against PostgreSQL before go-live.
* No automated frontend or browser end-to-end tests (end-to-end is covered at API level).
* Report e-mail/messaging delivery is **not implemented** (reports are downloadable only).
* Background jobs use FastAPI background tasks with persisted status and a manual Retry; no Celery/Redis (not needed at this scale).
* Not implemented: budget vs actual, approved-price comparison (only deviation from modal price), promise-to-pay beyond the snapshot columns, DSO, forecasting, invoices/inventory/COGS.
* Login rate limiting is in-memory per process. Metrics are computed in Python from query results (fine for tens of thousands of rows; move to SQL aggregates/materialised views if volume grows).
* Legacy data has no region, so regional views show "Unassigned" until regions are supplied.
* Settings editor is a basic JSON/number editor without per-field validation beyond type.
