# Phase 1: discovery of the existing workbooks

Inputs: `SALES_REPORT_FOR_AUGUST_2026.xlsx`, `expences_godown.xlsx`. (Payments and aging workbooks had not been supplied; their layout is defined by templates 3 and 4.)

## Sales workbook (sheets `Sales data`, `BENJAMIN`, `BOXER`, `GREG`, `OFFICE`)
* `Sales data` is a **consolidated copy** of the four salesperson sheets (one row per sale, salesperson *codes* BEN/BOXER/OFFICE/OFF/GREG/GRE). It is used for reconciliation only and is **not** imported as transactions.
* Detail sheets state **KES 1,856,550** (2,614 bags); consolidated states **KES 1,794,450** (2,540 bags). Difference **KES 62,100 / 74 bags** = one row: EXCEL HARDWARE, Boxer, 05-Aug-2026 (54 Economy + 20 Premium), absent from the consolidated sheet.
* The same row is internally inconsistent: 54×650 + 20×900 = **53,100**, stated total **62,100** (Premium line shows 27,000, which implies 30 bags). KES **9,000 unresolved**. The platform stores the recomputed 53,100 *and* the stated figure, and raises High issues; it does not pick a winner. After import the recalculated ledger total is **KES 1,847,550** (52 product lines, 34 customers).
* Layouts differ per sheet (BENJAMIN has no Premium columns), totals rows sit under the data, row numbers are hand-typed, dates are text (`Mon, Aug 31, 2026 12:00 AM`).
* `INTERNAL` = Economy (internal skimming coat), confirmed by management.
* Two same-day Kingdom Seekers rows are flagged as possible duplicates (kept, not deleted). No region field exists in the legacy file, so sales show as **Unassigned** until regions are supplied (Template 1 `Region` column or Template 4 customer terms).

## Expenses workbook (`Sheet1`, godown only, 54 rows → 57 lines)
* **Day/month swap corruption:** many dates are stored as real dates with day and month reversed (e.g. 2026-04-08 is almost certainly 4 Aug). The legacy importer corrects them by an explicit rule and raises a Medium issue on each (14 flagged). *Management should confirm.*
* Mixed record types: operating costs, **raw-material purchases** (white cement, KES 94,600 over 5 rows, the largest items) and production labour computed as rate × quantity. Raw-material purchases are stored as purchases, not expenses. 8 labour lines have **derived amounts**; what "quantity 7" counts is unconfirmed (flagged).
* Expense dates run 21-Jul to 04-Sep-2026 while sales run 02-Aug to 31-Aug: periods do not align.
* No supplier, reference, region, payment status or product-line columns; Template 2 adds them.

## Source-to-target mapping (templates → tables)
| Template / sheet | Target | Notes |
|---|---|---|
| Sales | `sale_lines` (+ customers, salespeople, regions, products) | `line_total` recomputed; `stated_total` kept; lineage `file_id, sheet, row_no` |
| Expenses | `expenses` | `record_type` → treatment (expense / inventory_purchase / non_expense / review) via setting `record_types` |
| Payments | `payments` | allocation derived at query time: invoice-level only if `Invoice_No` exists in sales ledger |
| Aging_Snapshot | `aging_rows` | unique (snapshot_date, customer); never summed across dates |
| Customer_Credit_Terms | `credit_terms` (+ customer region/salesperson) | upsert per customer |
| Legacy sales | `sale_lines` via `app.ingest.legacy` | consolidated sheet → reconciliation issues only |
| Legacy expenses | `expenses` via `app.ingest.legacy` | swapped-date rule, derived amounts flagged |

## Reconciliation rules implemented
1. Consolidated vs detail: multiset match on (customer, date, Economy qty, Premium qty); unmatched rows and total difference become High issues.
2. Stated total vs qty × price − discount, per line and per legacy row.
3. Aging buckets vs `Reported_Total_KES`.
4. Duplicates: business key per dataset + occurrence number; identical rows in one file are flagged and kept; rows already in the ledger from an earlier file are skipped (idempotent).
5. Week-on-week movement of an upload's total vs the previous upload of the same dataset (default threshold 50%).

## Open questions (still unanswered)
Premium product name and bag weights; VAT inclusion; the correct Excel Hardware figures (20 or 30 Premium bags, 53,100 or 62,100); meaning of "quantity 7"; confirmation of the date-swap rule; whether BEN/OFF/GRE alias mapping is right; regions per town; credit terms per customer; aging convention (due date vs invoice date); who may see which customers.
