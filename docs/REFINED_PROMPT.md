# PROJECT: BULWARK BUSINESS INTELLIGENCE PLATFORM (v2, template-driven)

## 1. Role and mission

Act as a senior full-stack engineer, data engineer, financial data analyst, database designer, QA engineer and DevOps engineer.

Build a working, secure, tested analytics platform for **Bulwark Industries**, a Kenyan construction-products manufacturer and distributor (cement-based products sold in bags, two product lines: **Economy** and **Premium**; currency **KES**).

The platform turns **four standard Excel upload templates** into governed analytics on sales, expenses, collections and customer credit behaviour, and tells management what to do next. It is a decision-support system, not a decorative dashboard.

Non-negotiables: financial accuracy, traceability to the source row, explainable rules, no fabricated data, no silent repairs.

## 2. The four uploads (the input contract)

The company uploads four workbooks, weekly. Their layouts are fixed by the supplied templates (`Bulwark_Template_1_Sales.xlsx` to `Bulwark_Template_4_Credit_Repayment.xlsx`). Treat the templates as the schema contract. Header names, sheet names and column meanings are defined in each template's README sheet. Generate the ingestion mappings from them and keep mappings configurable (tolerate header spelling/order variation, reject unsafe structural changes).

| # | Workbook | Sheet(s) | Grain |
|---|----------|----------|-------|
| 1 | Sales | `Sales` | One row per **product per sale** (Economy and Premium on one sale = two rows) |
| 2 | Expenses & purchases | `Expenses` | One row per cost or purchase |
| 3 | Customer payments | `Payments` | One row per payment received (one row per invoice if a payment splits) |
| 4 | Credit & repayment behaviour | `Aging_Snapshot`, `Customer_Credit_Terms` | Snapshot: one row per customer per snapshot date. Terms: one row per customer |

Rules that follow from this design:
- Salesperson summary sheets and consolidated totals are **not** uploaded. The system derives them. This removes the double-counting risk in the legacy files.
- The aging snapshot is a **point-in-time balance**, never a transaction. Never add snapshots across weeks.
- A payment is **invoice-allocated** only when a valid `Invoice_No` matches; otherwise it is **customer-level (unallocated to invoice)**. Show both, plus unresolved differences.
- Batch completeness is configurable (default: all four uploads present for a period). Partial batches are marked provisional.

### Legacy backfill mode
The existing August 2026 files (`SALES_REPORT_FOR_AUGUST_2026.xlsx`, `expences_godown.xlsx`, plus the payments and aging files when supplied) are in a different layout. Provide a **one-time legacy importer** with its own mapping config, clearly labelled as legacy, that converts them into the same staging model, with every exception logged. Do not make the main upload path depend on legacy quirks.

## 3. Findings from inspecting the real files (verify, do not assume)

Phase 1 must re-profile the files and confirm or correct each point below.

**Sales workbook** (sheets: `Sales data`, `BENJAMIN`, `BOXER`, `GREG`, `OFFICE`)
- `Sales data` is a consolidated copy of the four salesperson sheets: one row per sale, with salesperson **codes** (`BEN`, `BOXER`, `OFFICE`/`OFF`, `GREG`/`GRE`) instead of names. It must be used for **reconciliation only**, never loaded as transactions.
- Detail sheets total **KES 1,856,550** (2,614 bags) versus consolidated **KES 1,794,450** (2,540 bags). The difference of **KES 62,100 / 74 bags** is one row: `EXCEL HARDWARE`, Boxer, 05-Aug-2026 (54 Economy + 20 Premium). It is missing from the consolidated sheet.
- That same row is internally inconsistent: 54×650 + 20×900 = **53,100**, but the recorded total is **62,100** (the Premium line shows 27,000, implying 30 bags, not 20). A **KES 9,000** unresolved discrepancy to be flagged, not corrected.
- Per-sheet totals: Benjamin 396,500; Boxer 615,600; Greg 358,100; Office 486,350.
- Layouts differ by sheet (`BENJAMIN` has no Premium columns; others do), totals/"TOTAL BAGS SOLD"/"TOTAL SALES" rows sit under the data, row numbering is hand-typed (Benjamin skips no. 8), and one cell is a hard-coded value where others are formulas.
- Dates are **text** such as `Mon, Aug 31, 2026 12:00 AM`; they must be parsed explicitly.
- Column header `INTERNAL` is the **Economy** line (confirmed by management: Economy = internal skimming coat). Map `INTERNAL` to `Economy` in the legacy importer.
- Customer names are free text (casing, spacing, trailing town names, e.g. `selina`, `KIBOSUA  GLASSMART`); the same customer recurs across rows and sheets. Customer matching must be a managed workflow.
- Two identical-looking Kingdom Seekers rows on 04-Aug-2026 (320 and 50 Premium bags at 930) must be flagged as *possible duplicates for review*, not removed.
- Prices vary by customer/channel (Economy 480, 500, 600, 650, 700; Premium 900, 930, 950). No approved price list exists yet.

**Expenses workbook** (`Sheet1`, godown only, 54 data rows, no salesperson/office rows)
- **Day/month swap corruption:** many dates were stored as real dates with day and month reversed (e.g. `2026-04-08` is almost certainly 4 Aug; `2026-10-08` is 10 Aug; `2026-03-09` is 3 Sep), while others are text `dd/mm/yyyy`. Dates must be normalised by an explicit, logged rule with every ambiguous date flagged, never silently converted.
- Expense dates run 21-Jul to 04-Sep-2026; sales run 02-Aug to 31-Aug-2026. Periods do not align.
- Mixed record types in one list: running costs (labour, loading, driver, fuel, water), **raw-material purchases** (`white cement`, ~KES 94,500, the largest items), and **production labour computed as rate × quantity** in a side block (some rows have formulas, others have values only, and the meaning of "quantity 7" is unclear).
- One amount is a formula (`=600+600`). Descriptions are inconsistent (`loading `, `Labour cost`, `labour`).
- No supplier, reference number, payment status, region or product-line columns.

## 4. Business rules and conventions to implement

- Currency KES; quantities in bags; store money as Decimal / integer minor units, never floats.
- Prices: record whether VAT-inclusive (template field). Do not call gross sales "revenue" until management confirms the definition.
- Salesperson `Office` is a direct-sales channel, not a person. Treat as a salesperson-like dimension with its own label.
- Purchases of raw materials are **inventory/production inputs** by default, not income-statement expenses, until finance confirms an accounting rule. Make classification configurable (`Record_Type`, `Category` to treatment). Unknown categories go to review.
- No gross margin, net profit or regional profitability until cost of goods sold and cost allocation exist. Partial cost views must be labelled "partial".
- Overdue status requires a due date or a documented aging convention (`Aging_Basis` + `Credit_Terms_Days`). Otherwise label "balance", not "overdue".
- Never compute a "collection rate" as same-week payments ÷ same-week sales. Define numerator, denominator and cohort explicitly, and display the definition on every KPI.
- Configurable thresholds (overdue limits, inactivity days, expense spike %, price-deviation %) live in a settings table, not in code.

## 5. Ingestion workflow

1. Authenticated upload; validate extension, size, readability, macros/external links (reject), sheet names against templates.
2. File hash (exact re-upload detection) then register upload batch with uploader, time, period.
3. Parse to **staging tables**; profile; validate types, dates, required fields, positive quantities/prices, line totals (`qty × price − discount`), template formula tampering.
4. Normalise names, map entities (customers, salespeople, regions, categories); queue ambiguous customer matches with confidence scores for manual confirmation. Never merge on name similarity alone.
5. Duplicate detection by configurable business keys (e.g. sales: date + customer + salesperson + product + qty + price; payments: reference no. first, then date + customer + amount; expenses: date + category + amount + reference), flagging rather than deleting.
6. Cross-dataset reconciliation: payments to customers/invoices; aging balances against sales minus payments where a ledger is derivable; sales vs credit terms.
7. Preview: accepted, warning and rejected rows with reasons.
8. Authorised users resolve or accept exceptions with a reason.
9. Commit transactionally; failed import leaves existing data untouched; reprocessing is idempotent.
10. Refresh analytics and reports only after a successful commit; write batch summary and audit trail.

Every record keeps lineage: batch, source file, worksheet, source row, original value(s). Originals are never overwritten; approved corrections are stored separately with author, reason and timestamp.

## 6. Data quality engine

Severity: Critical / High / Medium / Low. Each exception stores ID, batch, source location, category, observed value, expected rule, plain-language explanation, business impact, recommended action, status (open / under review / resolved / accepted with reason / rejected), assignee, timestamps and history. Provide an exception workbench (filter, assign, comment, resolve).

Must detect at minimum: missing required fields; ambiguous or swapped dates; wrong line totals; consolidated-vs-detail mismatches; possible duplicates; unmatched customers; payments with no customer or invoice; unallocated payments; aging total ≠ sum of buckets (`Reported_Total_KES`); aging vs ledger gaps; non-KES or malformed numbers; unmapped products/regions/categories; Premium/Economy mislabelling; unusual week-on-week jumps; partial batches; failed jobs.

## 7. Metric layer (single governed definition per metric)

Same logic feeds API, charts, reports and exports. Each KPI exposes: definition, numerator/denominator, period, comparison period, last refresh, data-quality caveat.

- **Sales:** bags and value by product, day/week/month, customer, salesperson, region; Economy/Premium mix; average selling price; growth vs previous comparable period; active/new/repeat customers; purchase frequency and intervals; top-customer concentration; price deviation vs approved prices (if supplied). Average order value only if `Invoice_No` is reliable.
- **Collections & credit:** payments received by period/customer/salesperson/region; outstanding as at a stated snapshot date; aging distribution (amount, %); movement between snapshots; largest and fastest-growing overdue; credit-limit utilisation; limit breaches; payment lag (invoice date to payment date where allocated); unallocated payments; promise-to-pay kept/missed; DSO only if assumptions are defensible.
- **Repayment behaviour (explainable scoring):** per customer, days-to-pay distribution, share of balance overdue, trend in overdue, promise-keeping rate, buying-while-overdue flag, credit-limit usage. Output rule-based risk tiers (e.g. Watch / Elevated / High) with the rule that fired. No opaque scores; never "certain to default".
- **Expenses:** spend by period, cost centre, category, record type, salesperson, region; purchases vs expenses; production labour cost per bag; logistics cost per bag; expense-to-sales ratio (labelled partial); spikes vs baseline; missing references; budget vs actual when budgets exist.
- **Regional:** sales, collections, outstanding, customer count, product mix, concentration, partial cost-to-serve. An **expansion scorecard** combining demand, collection quality, cost-to-serve and data confidence. Never recommend expansion from sales volume alone.

## 8. Dashboards (all with date, region, salesperson, product filters; drill-down to source rows; CSV/Excel export)

A. Executive Overview. B. Sales Intelligence. C. Credit & Collections. D. Expense & Cost Control. E. Customer Intelligence (unified profile with data-quality flags). F. Regional & Market Expansion. G. Data Quality & Upload Monitoring (batches, completeness, exceptions, reconciliation, failed jobs).

Include loading, empty and error states, accessible controls, responsive layout.

## 9. Recommendation engine (rule-based, explainable)

Each recommendation records: what happened, evidence and period, why it matters, entity affected, recommended action, priority, estimated impact (only if defensible), confidence/data-quality note, and the **metric and threshold** that triggered it. Management can acknowledge, assign, annotate and mark outcomes; history is retained to measure whether actions worked.

Starter rules: large overdue balance while still buying; customer crosses overdue threshold; sales rising while collections fall in a region; Economy volume drop vs comparable period; salesperson with high sales and rising overdue exposure; customer past normal reorder interval; expense category spike vs baseline; material unexplained reconciliation gap; customer over credit limit; broken promise-to-pay.

No forecasting or ML until enough history and reliable targets exist.

## 10. Weekly report

Generated after a complete, validated batch (configurable block/provisional policy): executive summary; sales vs prior period; product mix; collections; outstanding and overdue; customers needing follow-up; expense and purchase trends; regional view; data quality and reconciliation status; changes since last report; actions for the coming week; limitations and open exceptions. Formats: dashboard view, PDF, Excel/CSV. Delivery channels configurable, never hard-coded to personal accounts.

## 11. Architecture

Modular monolith. React + TypeScript + ECharts or Recharts. Python + FastAPI + Pydantic. SQLAlchemy 2 + Alembic. PostgreSQL with FK, unique and check constraints and indexes. Pandas/openpyxl for ingestion. Background jobs with persisted status, progress, errors, retries (start with a lightweight worker; add a queue only if load demands). Docker Compose with separate frontend, backend, database; env-based config; health checks; structured JSON logs with request/job/batch IDs; backups and a tested restore procedure.

Services (no business logic in route handlers): ingestion, reconciliation, metrics, recommendations, reporting.

## 12. Security

Authentication, server-side RBAC (Administrator, Management, Finance, Sales Manager, Read-only Analyst), salesperson data scoping by role, hashed passwords, secrets in env, upload size/type limits, workbook sanitisation, parameterised queries, rate limiting, HTTPS in production, audit log for exports, corrections, user changes. Never log credentials or full financial records. Use synthetic data only in tests and fixtures; real customer data never goes in source control.

## 13. Testing (written before dashboards are trusted)

Unit tests for metrics and Decimal rounding; template header/sheet variations; swapped and invalid dates; consolidated-vs-detail reconciliation (use the Excel Hardware case as a fixture, synthetic names); duplicate and idempotent re-import; payment allocation vs unallocated; snapshot comparison; partial batch and failed import rollback; authorisation; migrations; API integration; end-to-end upload-to-dashboard. Fixtures have known expected totals. Never change a metric's definition to make a total match.

## 14. Delivery phases (stop for review at each gate)

0. **Confirm open questions** (section 15) and approve the data model.
1. **Discovery & profiling:** re-profile real files, source-to-target mapping, reconciliation rules, data-quality report. *Gate: management signs off on findings.*
2. **Data foundation:** schema, migrations, staging, templates ingestion, legacy importer, exceptions, idempotency, tests.
3. **Core analytics:** metric layer, API, tests; totals validated against source.
4. **Dashboards:** A–G with drill-down, filters, exports.
5. **Decision intelligence:** rules, action tracking, weekly report.
6. **Production readiness:** hardening, logging, Docker, backup/restore docs, full test run.

Each phase delivers working code, file structure, migrations, tests with results, setup instructions, `.env.example`, assumptions and known limitations. Do not claim a feature is done unless code and tests prove it.

## 15. Open questions (answer before Phase 2; ask nothing else unless a rule truly cannot be inferred)

1. (`INTERNAL` = Economy = internal skimming coat: confirmed.) What are the bag sizes/weights of Economy and Premium, and are they the same?
2. Are sales prices VAT-inclusive? Are any discounts or bonus bags given outside the price?
3. Is the Excel Hardware row (05-Aug-2026): 20 or 30 Premium bags, and was it invoiced at 53,100 or 62,100?
4. Is `Office` a sales channel or a person? What do `OFF`, `BEN`, `GRE` map to?
5. Do invoice numbers exist? If not, can we start issuing them (it unlocks invoice-level allocation, payment lag and AOV)?
6. Are customers sold on cash or credit by default? What credit terms and limits apply per customer?
7. Does the existing aging report count days from invoice date or due date? What bucket boundaries does it use?
8. Expenses: confirm day/month swap correction (e.g. 2026-04-08 = 4 Aug). What is "quantity 7" in the production-labour block? Is white cement a production input to be tracked as inventory?
9. Which regions/territories does management use, and which towns belong to each?
10. Who may see which customers' data (per-salesperson restrictions)?
11. Are there budgets, approved price lists or targets to load?
12. Report recipients and delivery channel; official publication policy for incomplete batches.

Begin with step 0 and Phase 1. Report actual findings before proposing the schema.
