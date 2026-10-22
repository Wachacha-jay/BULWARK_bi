# Bulwark BI Platform

Management decision-support for Bulwark Industries: four standard Excel uploads in, validated and reconciled data, dashboards, explainable recommendations and weekly reports out.

```
backend/    FastAPI + SQLAlchemy 2 + Alembic (modular monolith)   -> app/ingest, app/services, app/routers, tests/
frontend/   React + TypeScript + Recharts (Vite)                  -> src/pages
backend/templates/   THE four upload templates (also downloadable inside the app)
demo/       synthetic filled templates with known totals
docs/       discovery findings, data model, metric definitions, operations, honest status
scripts/    backup.sh, restore.sh
```

## The four uploads (fixed formats)
| Template | Sheet(s) | One row = |
|---|---|---|
| `Bulwark_Template_1_Sales.xlsx` | `Sales` | one **product** on one sale |
| `Bulwark_Template_2_Expenses.xlsx` | `Expenses` | one cost / purchase |
| `Bulwark_Template_3_Payments.xlsx` | `Payments` | one payment received |
| `Bulwark_Template_4_Credit_Repayment.xlsx` | `Aging_Snapshot`, `Customer_Credit_Terms` | one customer's balance at a date / one customer's terms |

Each template has a README sheet (column dictionary), dropdowns, date validation and a synthetic Example sheet. The importer reads sheets and headers **by name**, tolerates spelling/order/case variations, and rejects missing required columns outright.

## Run locally (SQLite, no Docker)
```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                    # set BOOTSTRAP_ADMIN_PASSWORD
alembic upgrade head
uvicorn app.main:app --reload           # API + docs at http://localhost:8000/docs
# second terminal
cd frontend && npm install && npm run dev   # http://localhost:5173
```
Sign in as the bootstrap admin, open **Data quality & uploads**, upload the four files in `demo/` into one batch, commit each, then set the date filters to 02-Aug-2026 .. 31-Aug-2026.

## Run with Docker (PostgreSQL)
```bash
cp .env.example .env     # fill in POSTGRES_PASSWORD, SECRET_KEY (openssl rand -hex 32), BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
# open http://localhost:8080  (put an HTTPS reverse proxy in front for production)
```

## Load the existing August workbooks (one-time)
```bash
cd backend
python -m app.cli import-legacy --sales /path/SALES_REPORT_FOR_AUGUST_2026.xlsx --expenses /path/expences_godown.xlsx
```
This stages and validates them through the same pipeline (consolidated sheet used for reconciliation only; ambiguous dates and derived amounts flagged). Review in the app, then commit (add `--commit --include-warnings` only after review).

## Tests
```bash
cd backend && pytest        # 46 tests; ~2.5 min because every test fills the real 2,000-row templates
cd frontend && npm run build   # type-checks and builds
```
See `docs/STATUS.md` for exactly what is and is not implemented.
