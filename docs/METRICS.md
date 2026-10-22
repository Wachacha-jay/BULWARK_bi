# Metric definitions (single implementation: `backend/app/services/metrics.py`, `credit.py`)

Default period = 30 days ending at the latest sale date; comparison = the equal-length period immediately before. Every KPI returns its definition, period, comparison and caveat.

| Metric | Definition |
|---|---|
| Sales value | Σ(quantity × unit price − discount), gross as recorded. Not called revenue: VAT/discount recognition unconfirmed |
| Bags, ASP | Σ bags; value ÷ bags |
| Growth | (current − previous) ÷ previous for the comparison period |
| Payments received | Σ payments dated in the period. **Not a collection rate** (different invoice cohorts) |
| Outstanding receivables | Total of the latest aging snapshot ≤ as-of date. Point-in-time; snapshots never summed |
| Overdue | Buckets 1–30, 31–60, 61–90, 90+ of that snapshot. If `Aging_Basis` = Invoice date the UI states these are balance ages, not days past due |
| Payment matching | Invoice-level only when `Invoice_No` exists in the sales ledger; otherwise customer-level |
| Operating expenses | Expense lines whose record type maps to treatment `expense` |
| Purchases | Treatment `inventory_purchase` (e.g. white cement) |
| Expense-to-sales, per bag | Operating expenses ÷ sales value / ÷ bags. **Partial cost view**: no COGS/inventory, so never margin or profit |
| Customer flags | inactive: days since last purchase > max(inactive_days, 2× usual gap); declining: bags ≤ previous × (1 − decline_pct); reorder due: > 1.5× usual gap |
| Credit risk tier | Watch < Elevated < High from listed rules (over 90 days, large overdue, overdue share, overdue growth, buying while overdue, credit-limit use, missed promise). Reasons always shown; not a default prediction |
| Regional scorecard | weighted blend of demand, collection quality, cost efficiency (weights in settings); missing components excluded and listed; unassigned-region share shown as data confidence |

Not computed on purpose: DSO, gross margin, net profit, regional profitability, forecasts (required inputs do not exist).
