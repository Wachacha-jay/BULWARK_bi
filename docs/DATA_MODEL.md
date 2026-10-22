# Data model (PostgreSQL system of record; SQLite for local dev/tests)

Money: `NUMERIC(18,2)`, Python `Decimal` only. Quantities `NUMERIC(14,2)`. API JSON shows money as numbers for display; no financial arithmetic is done on floats.

**Identity & access:** `users` (role, optional `salesperson_scope`), `audit_events`.
**Ingestion:** `upload_batches` → `source_files` (hash, status, counts, timings, error) → `staged_rows` (validated rows, raw values, messages, `row_key`, `occurrence`, `imported`).
**Reference:** `customers` (stable id, original name, normalised `name_key`, optional `code`, `needs_review`), `customer_aliases`, `salespeople` (`is_channel` for Office), `regions`, `products`.
**Ledgers:** `sale_lines`, `payments`, `expenses`, `aging_rows`, `credit_terms`. Each carries `file_id`, sheet, row number (lineage). Unique `(row_key, occurrence)` makes imports idempotent. CHECK constraints: quantity/price/amount > 0.
**Quality:** `issues` (severity, status, observed/expected, explanation, impact, recommendation, assignee, resolution note), `issue_events` (history).
**Decision support:** `recommendations` (+ `recommendation_events`), `report_runs`, `settings` (all thresholds and business rules).

Designed-for-later (no tables yet): invoices, credit notes, returns, inventory, production, dispatch, COGS, campaigns. `sale_lines.invoice_no` and `payments.invoice_no` are the hooks for invoice-level allocation.
