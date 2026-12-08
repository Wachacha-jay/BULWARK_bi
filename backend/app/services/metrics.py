"""Governed metric layer. One definition per metric; dashboards, reports and exports all call these functions.
Arithmetic is Decimal throughout; floats appear only at the JSON edge (fl)."""
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from ..models import (AgingRow, CreditTerms, Customer, Expense, Issue, Payment, Product, Recommendation, Region, SaleLine, Salesperson,
                      SourceFile)
from .settings import load_cfg

Z = Decimal("0")
UNASSIGNED = "Unassigned"


def fl(x) -> float:
    return float(Decimal(x).quantize(Decimal("0.01"))) if x is not None else 0.0


def pct(a: Decimal, b: Decimal):
    return None if not b else float(((a - b) / b * 100).quantize(Decimal("0.1")))


def share(a: Decimal, b: Decimal):
    return 0.0 if not b else float((a / b * 100).quantize(Decimal("0.1")))


@dataclass
class Filters:
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    region: str | None = None
    salesperson: str | None = None
    product: str | None = None
    as_of: dt.date | None = None
    cfg: dict = field(default_factory=dict)


def data_range(db: Session):
    lo, hi = db.query(func.min(SaleLine.sale_date), func.max(SaleLine.sale_date)).one()
    return lo, hi


def resolve(db: Session, f: Filters) -> Filters:
    """Fill defaults: period = the 30 days ending at the latest sale date; as_of = period end."""
    if not f.cfg:
        f.cfg = load_cfg(db)
    lo, hi = data_range(db)
    if not f.date_to:
        f.date_to = hi or dt.date.today()
    if not f.date_from:
        f.date_from = max(lo, f.date_to - dt.timedelta(days=29)) if lo else f.date_to - dt.timedelta(days=29)
    f.as_of = f.as_of or f.date_to
    return f


def prev_period(f: Filters) -> tuple[dt.date, dt.date]:
    n = (f.date_to - f.date_from).days + 1
    pt = f.date_from - dt.timedelta(days=1)
    return pt - dt.timedelta(days=n - 1), pt


def period_label(f: Filters) -> str:
    return f"{f.date_from:%d %b %Y} to {f.date_to:%d %b %Y}"


def kpi(key, label, value, unit, definition, period, comparison=None, caveat=None):
    return {"key": key, "label": label, "value": value, "unit": unit, "definition": definition, "period": period,
            "comparison": comparison, "caveat": caveat}


# ------------------------------------------------------------------ row fetchers
def sales_rows(db: Session, f: Filters, d_from=None, d_to=None, all_history=False) -> list[dict]:
    R1, R2, SP, P, C = aliased(Region), aliased(Region), Salesperson, Product, Customer
    reg = func.coalesce(R1.name, R2.name)
    q = (select(SaleLine.id, SaleLine.sale_date, SaleLine.invoice_no, SaleLine.quantity, SaleLine.unit_price,
                SaleLine.discount, SaleLine.cashback_coupons, SaleLine.cashback_amount, SaleLine.vat_amount,
                SaleLine.net_amount, SaleLine.line_total, SaleLine.stated_total, SaleLine.price_includes_vat,
                SaleLine.previous_debt, SaleLine.flagged, SaleLine.payment_terms, C.id.label("cid"), C.name.label("customer"),
                C.opening_debt.label("customer_opening_debt"),
                SP.name.label("salesperson"), P.name.label("product"), reg.label("region"))
         .join(C, C.id == SaleLine.customer_id).join(SP, SP.id == SaleLine.salesperson_id).join(P, P.id == SaleLine.product_id)
         .outerjoin(R1, R1.id == SaleLine.region_id).outerjoin(R2, R2.id == C.region_id))
    if not all_history:
        q = q.where(SaleLine.sale_date >= (d_from or f.date_from), SaleLine.sale_date <= (d_to or f.date_to))
    else:
        q = q.where(SaleLine.sale_date <= f.as_of)
    if f.region:
        q = q.where(reg.is_(None)) if f.region == UNASSIGNED else q.where(reg == f.region)
    if f.salesperson:
        q = q.where(SP.name == f.salesperson)
    if f.product:
        q = q.where(P.name == f.product)
    return [dict(r._mapping, region=r.region or UNASSIGNED) for r in db.execute(q.order_by(SaleLine.sale_date, SaleLine.id))]


def payment_rows(db: Session, f: Filters, d_from=None, d_to=None) -> list[dict]:
    C, SP, SPC, R = Customer, aliased(Salesperson), aliased(Salesperson), Region
    sp = func.coalesce(SP.name, SPC.name)
    q = (select(Payment.id, Payment.payment_date, Payment.amount, Payment.method, Payment.reference_no, Payment.invoice_no, Payment.flagged,
                C.id.label("cid"), C.name.label("customer"), sp.label("salesperson"), R.name.label("region"))
         .join(C, C.id == Payment.customer_id).outerjoin(SP, SP.id == Payment.salesperson_id).outerjoin(SPC, SPC.id == C.salesperson_id)
         .outerjoin(R, R.id == C.region_id).where(Payment.payment_date >= (d_from or f.date_from), Payment.payment_date <= (d_to or f.date_to)))
    if f.region:
        q = q.where(R.name.is_(None)) if f.region == UNASSIGNED else q.where(R.name == f.region)
    if f.salesperson:
        q = q.where(sp == f.salesperson)
    rows = [dict(r._mapping, region=r.region or UNASSIGNED) for r in db.execute(q.order_by(Payment.payment_date, Payment.id))]
    invoices = {i for (i,) in db.query(SaleLine.invoice_no).filter(SaleLine.invoice_no.isnot(None)).distinct()}
    for r in rows:  # allocation is derived: invoice-level only when the invoice number exists in the sales ledger
        r["allocation"] = "invoice" if r["invoice_no"] and r["invoice_no"] in invoices else "customer_level"
    return rows


def expense_rows(db: Session, f: Filters, d_from=None, d_to=None) -> list[dict]:
    SP, R = Salesperson, Region
    q = (select(Expense.id, Expense.expense_date, Expense.cost_centre, Expense.record_type, Expense.category, Expense.description,
                Expense.amount, Expense.reference_no, Expense.flagged, Expense.product_line, Expense.date_note, SP.name.label("salesperson"),
                R.name.label("region"))
         .outerjoin(SP, SP.id == Expense.salesperson_id).outerjoin(R, R.id == Expense.region_id)
         .where(Expense.expense_date >= (d_from or f.date_from), Expense.expense_date <= (d_to or f.date_to)))
    if f.region:
        q = q.where(R.name.is_(None)) if f.region == UNASSIGNED else q.where(R.name == f.region)
    if f.salesperson:
        q = q.where(SP.name == f.salesperson)
    rows = [dict(r._mapping, region=r.region or UNASSIGNED) for r in db.execute(q.order_by(Expense.expense_date, Expense.id))]
    for r in rows:
        r["treatment"] = f.cfg["record_types"].get(r["record_type"], "review")
    return rows


def snapshot_dates(db: Session) -> list[dt.date]:
    return [d for (d,) in db.query(AgingRow.snapshot_date).distinct().order_by(AgingRow.snapshot_date)]


def aging_rows(db: Session, snap: dt.date, f: Filters) -> list[dict]:
    R1, R2, SP1, SP2, C = aliased(Region), aliased(Region), aliased(Salesperson), aliased(Salesperson), Customer
    reg, sp = func.coalesce(R1.name, R2.name), func.coalesce(SP1.name, SP2.name)
    q = (select(AgingRow, C.name.label("customer"), sp.label("salesperson"), reg.label("region"), CreditTerms.credit_limit, CreditTerms.terms_days)
         .join(C, C.id == AgingRow.customer_id).outerjoin(R1, R1.id == AgingRow.region_id).outerjoin(R2, R2.id == C.region_id)
         .outerjoin(SP1, SP1.id == AgingRow.salesperson_id).outerjoin(SP2, SP2.id == C.salesperson_id)
         .outerjoin(CreditTerms, CreditTerms.customer_id == C.id).where(AgingRow.snapshot_date == snap))
    if f.region:
        q = q.where(reg.is_(None)) if f.region == UNASSIGNED else q.where(reg == f.region)
    if f.salesperson:
        q = q.where(sp == f.salesperson)
    out = []
    for a, cname, sname, rname, limit, terms in db.execute(q):
        overdue = a.d1_30 + a.d31_60 + a.d61_90 + a.d90_plus
        out.append({"cid": a.customer_id, "customer": cname, "salesperson": sname, "region": rname or UNASSIGNED, "current": a.current_amt,
                    "d1_30": a.d1_30, "d31_60": a.d31_60, "d61_90": a.d61_90, "d90_plus": a.d90_plus, "total": a.total, "overdue": overdue,
                    "basis": a.aging_basis, "last_payment_date": a.last_payment_date, "promise_date": a.promise_date,
                    "promise_amount": a.promise_amount, "credit_limit": limit, "terms_days": terms, "snapshot": a.snapshot_date})
    return out


def latest_snapshot(db: Session, as_of: dt.date):
    return db.query(func.max(AgingRow.snapshot_date)).filter(AgingRow.snapshot_date <= as_of).scalar()


# ------------------------------------------------------------------ sales
def sales_summary(db, f):
    rows, (pf, pt) = sales_rows(db, f), prev_period(f)
    prev = sales_rows(db, f, pf, pt)
    val, bags = sum((r["line_total"] for r in rows), Z), sum((r["quantity"] for r in rows), Z)
    pval, pbags = sum((r["line_total"] for r in prev), Z), sum((r["quantity"] for r in prev), Z)
    vat_val = sum((r.get("vat_amount") or Z for r in rows), Z)
    net_val = sum((r.get("net_amount") or r["line_total"] for r in rows), Z)
    cashback_val = sum((r.get("cashback_amount") or Z for r in rows), Z)
    coupons_count = sum((r.get("cashback_coupons") or 0 for r in rows))
    prev_debt_val = sum((r.get("previous_debt") or Z for r in rows), Z)
    by_prod = defaultdict(lambda: [Z, Z])
    for r in rows:
        by_prod[r["product"]][0] += r["quantity"]
        by_prod[r["product"]][1] += r["line_total"]
    mix = [{"product": p, "bags": fl(q), "value": fl(v), "share_bags": share(q, bags), "share_value": share(v, val), "avg_price": fl(v / q) if q else 0}
           for p, (q, v) in sorted(by_prod.items())]
    return {"value": fl(val), "net_value": fl(net_val), "vat_value": fl(vat_val),
            "cashback_value": fl(cashback_val), "cashback_coupons": coupons_count, "previous_debt": fl(prev_debt_val),
            "bags": fl(bags), "prev_value": fl(pval), "prev_bags": fl(pbags), "value_growth_pct": pct(val, pval),
            "bags_growth_pct": pct(bags, pbags), "active_customers": len({r["cid"] for r in rows}), "lines": len(rows),
            "flagged_lines": sum(1 for r in rows if r["flagged"]), "mix": mix, "avg_price": fl(val / bags) if bags else 0,
            "prev_period": f"{pf:%d %b %Y} to {pt:%d %b %Y}"}


def _bucket(d: dt.date, grain: str) -> str:
    if grain == "day":
        return d.isoformat()
    if grain == "week":
        return (d - dt.timedelta(days=d.weekday())).isoformat()
    return d.strftime("%Y-%m")


def sales_trend(db, f, grain="day"):
    agg = defaultdict(lambda: defaultdict(lambda: [Z, Z]))
    for r in sales_rows(db, f):
        b = agg[_bucket(r["sale_date"], grain)][r["product"]]
        b[0] += r["quantity"]
        b[1] += r["line_total"]
    products = sorted({p for v in agg.values() for p in v})
    series = []
    for k in sorted(agg):
        row = {"period": k, "value": fl(sum((x[1] for x in agg[k].values()), Z)), "bags": fl(sum((x[0] for x in agg[k].values()), Z))}
        for p in products:
            row[f"value_{p}"], row[f"bags_{p}"] = fl(agg[k][p][1]) if p in agg[k] else 0, fl(agg[k][p][0]) if p in agg[k] else 0
        series.append(row)
    return {"grain": grain, "products": products, "series": series}


def sales_breakdown(db, f, dim):
    rows = sales_rows(db, f)
    key = {"salesperson": "salesperson", "region": "region", "customer": "customer", "product": "product"}[dim]
    agg = defaultdict(lambda: {"value": Z, "bags": Z, "lines": 0, "cids": set(), "economy": Z, "premium": Z})
    for r in rows:
        a = agg[r[key]]
        a["value"] += r["line_total"]
        a["bags"] += r["quantity"]
        a["lines"] += 1
        a["cids"].add(r["cid"])
        a["economy" if r["product"] == "Economy" else "premium"] += r["quantity"]
    total = sum((a["value"] for a in agg.values()), Z)
    items = sorted(({"name": k, "value": fl(a["value"]), "bags": fl(a["bags"]), "share_pct": share(a["value"], total),
                     "avg_price": fl(a["value"] / a["bags"]) if a["bags"] else 0, "customers": len(a["cids"]),
                     "economy_bags": fl(a["economy"]), "premium_bags": fl(a["premium"])} for k, a in agg.items()),
                   key=lambda x: -x["value"])
    top5 = sum(Decimal(str(i["value"])) for i in items[:5])
    return {"dimension": dim, "total": fl(total), "items": items, "top5_share_pct": share(top5, total) if dim == "customer" else None}


def price_analysis(db, f):
    rows = sales_rows(db, f)
    thr = Decimal(str(f.cfg["price_deviation_pct"]))
    out = {}
    for prod in sorted({r["product"] for r in rows}):
        pr = [r for r in rows if r["product"] == prod]
        dist = defaultdict(Decimal)
        for r in pr:
            dist[r["unit_price"]] += r["quantity"]
        modal = max(dist.items(), key=lambda kv: kv[1])[0]
        out[prod] = {"modal_price": fl(modal), "distribution": [{"price": fl(p), "bags": fl(q)} for p, q in sorted(dist.items())],
                     "deviations": [{"customer": r["customer"], "date": r["sale_date"].isoformat(), "price": fl(r["unit_price"]),
                                     "deviation_pct": pct(r["unit_price"], modal)} for r in pr
                                    if abs((r["unit_price"] - modal) / modal * 100) > thr][:50]}
    return {"products": out, "note": "No approved price list is loaded; deviations are measured against each product's most common (modal) price in the period."}


def drill_sales(db, f, page=1, size=50, customer_id=None):
    rows = [r for r in sales_rows(db, f) if not customer_id or r["cid"] == customer_id]
    rows.reverse()
    s = (page - 1) * size
    return {"total": len(rows), "page": page, "size": size, "items": [
        {"id": r["id"], "date": r["sale_date"].isoformat(), "invoice_no": r["invoice_no"], "customer": r["customer"], "salesperson": r["salesperson"],
         "region": r["region"], "product": r["product"], "bags": fl(r["quantity"]), "unit_price": fl(r["unit_price"]),
         "discount": fl(r.get("discount") or 0),
         "cashback_coupons": r.get("cashback_coupons") or 0,
         "cashback_amount": fl(r.get("cashback_amount") or 0),
         "vat_amount": fl(r.get("vat_amount") or 0),
         "net_amount": fl(r.get("net_amount") or r["line_total"]),
         "total": fl(r["line_total"]),
         "price_includes_vat": r.get("price_includes_vat"),
         "previous_debt": fl(r.get("previous_debt") or 0),
         "stated_total": None if r["stated_total"] is None else fl(r["stated_total"]), "flagged": r["flagged"]} for r in rows[s:s + size]]}


# ------------------------------------------------------------------ receivables & collections
def receivables(db, f):
    snaps = snapshot_dates(db)
    snap = latest_snapshot(db, f.as_of)
    if not snap:
        return {"snapshot_date": None, "available_snapshots": [d.isoformat() for d in snaps], "total": 0, "overdue": 0, "distribution": [], "worklist": [],
                "movement": None, "note": "No aging snapshot loaded on or before this date."}
    rows = aging_rows(db, snap, f)
    tot = sum((r["total"] for r in rows), Z)
    buckets = [("Not due", "current"), ("1-30 days", "d1_30"), ("31-60 days", "d31_60"), ("61-90 days", "d61_90"), ("Over 90 days", "d90_plus")]
    dist = [{"bucket": n, "amount": fl(sum((r[k] for r in rows), Z)), "pct": share(sum((r[k] for r in rows), Z), tot)} for n, k in buckets]
    overdue = sum((r["overdue"] for r in rows), Z)
    bases = sorted({r["basis"] for r in rows})
    work = []
    for r in sorted(rows, key=lambda x: -x["overdue"]):
        if r["overdue"] <= 0:
            continue
        util = share(r["total"], r["credit_limit"]) if r["credit_limit"] else None
        work.append({"customer_id": r["cid"], "customer": r["customer"], "salesperson": r["salesperson"], "region": r["region"], "total": fl(r["total"]),
                     "overdue": fl(r["overdue"]), "d90_plus": fl(r["d90_plus"]), "overdue_share_pct": share(r["overdue"], r["total"]),
                     "credit_limit": None if r["credit_limit"] is None else fl(r["credit_limit"]), "limit_utilisation_pct": util,
                     "promise_date": r["promise_date"].isoformat() if r["promise_date"] else None})
    prev_snap = next((d for d in reversed(snaps) if d < snap), None)
    movement = None
    if prev_snap:
        prev = {r["cid"]: r for r in aging_rows(db, prev_snap, f)}
        cur = {r["cid"]: r for r in rows}
        deltas = []
        for cid in set(prev) | set(cur):
            a, b = cur.get(cid), prev.get(cid)
            d_total = (a["total"] if a else Z) - (b["total"] if b else Z)
            d_over = (a["overdue"] if a else Z) - (b["overdue"] if b else Z)
            if d_total or d_over:
                deltas.append({"customer": (a or b)["customer"], "total_change": fl(d_total), "overdue_change": fl(d_over),
                               "status": "new" if not b else ("cleared" if not a else "changed")})
        prev_tot = sum((r["total"] for r in prev.values()), Z)
        movement = {"previous_snapshot": prev_snap.isoformat(), "previous_total": fl(prev_tot), "total_change": fl(tot - prev_tot),
                    "change_pct": pct(tot, prev_tot), "customers": sorted(deltas, key=lambda x: -abs(x["overdue_change"]))[:25]}
    by_sp, by_rg = defaultdict(lambda: [Z, Z]), defaultdict(lambda: [Z, Z])
    for r in rows:
        by_sp[r["salesperson"] or UNASSIGNED][0] += r["total"]
        by_sp[r["salesperson"] or UNASSIGNED][1] += r["overdue"]
        by_rg[r["region"]][0] += r["total"]
        by_rg[r["region"]][1] += r["overdue"]
    return {"snapshot_date": snap.isoformat(), "available_snapshots": [d.isoformat() for d in snaps], "total": fl(tot), "overdue": fl(overdue),
            "overdue_share_pct": share(overdue, tot), "customers": len(rows), "distribution": dist, "worklist": work[:100], "movement": movement,
            "exposure_by_salesperson": [{"name": k, "total": fl(v[0]), "overdue": fl(v[1])} for k, v in sorted(by_sp.items(), key=lambda kv: -kv[1][1])],
            "exposure_by_region": [{"name": k, "total": fl(v[0]), "overdue": fl(v[1])} for k, v in sorted(by_rg.items(), key=lambda kv: -kv[1][1])],
            "aging_basis": bases,
            "note": "Snapshot balances are point-in-time and are never summed across dates. "
                    + ("Buckets are counted from invoice date, so they show balance age, not days past due." if "Invoice date" in bases else
                       "Buckets are counted from the due date, so 1+ days means overdue.")}


def collections(db, f):
    rows = payment_rows(db, f)
    tot = sum((r["amount"] for r in rows), Z)
    pf, pt = prev_period(f)
    ptot = sum((r["amount"] for r in payment_rows(db, f, pf, pt)), Z)
    def group(key):
        g = defaultdict(lambda: [Z, 0])
        for r in rows:
            g[r[key] or UNASSIGNED][0] += r["amount"]
            g[r[key] or UNASSIGNED][1] += 1
        return [{"name": k, "amount": fl(v[0]), "payments": v[1]} for k, v in sorted(g.items(), key=lambda kv: -kv[1][0])]
    alloc = sum((r["amount"] for r in rows if r["allocation"] == "invoice"), Z)
    un = [r for r in rows if r["allocation"] == "customer_level"]
    return {"total": fl(tot), "prev_total": fl(ptot), "growth_pct": pct(tot, ptot), "count": len(rows), "by_customer": group("customer")[:25],
            "by_salesperson": group("salesperson"), "by_region": group("region"), "by_method": group("method"),
            "allocated_to_invoice": fl(alloc), "customer_level_only": fl(tot - alloc), "unallocated_pct": share(tot - alloc, tot),
            "unallocated": [{"id": r["id"], "date": r["payment_date"].isoformat(), "customer": r["customer"], "amount": fl(r["amount"]),
                             "reference_no": r["reference_no"], "invoice_no": r["invoice_no"]} for r in reversed(un)][:100],
            "note": "Payments are matched to invoices only when Invoice_No exists in the sales ledger; the rest are held at customer level."}


# ------------------------------------------------------------------ expenses
def expenses_summary(db, f):
    rows, (pf, pt) = expense_rows(db, f), prev_period(f)
    prev = expense_rows(db, f, pf, pt)
    sums = lambda rs, t: sum((r["amount"] for r in rs if r["treatment"] == t), Z)  # noqa: E731
    exp, pur, rev, other = sums(rows, "expense"), sums(rows, "inventory_purchase"), sums(rows, "review"), sums(rows, "non_expense")
    sales = sales_summary(db, f)
    bags = Decimal(str(sales["bags"]))
    def group(key, treat="expense"):
        g = defaultdict(Decimal)
        for r in rows:
            if r["treatment"] == treat:
                g[r[key] or UNASSIGNED] += r["amount"]
        return [{"name": k, "amount": fl(v)} for k, v in sorted(g.items(), key=lambda kv: -kv[1])]
    cur_c, prev_c = defaultdict(Decimal), defaultdict(Decimal)
    for r in rows:
        if r["treatment"] == "expense":
            cur_c[r["category"]] += r["amount"]
    for r in prev:
        if r["treatment"] == "expense":
            prev_c[r["category"]] += r["amount"]
    spike = Decimal(str(f.cfg["expense_spike_pct"]))
    spikes = [{"category": c, "current": fl(v), "previous": fl(prev_c[c]), "change_pct": pct(v, prev_c[c])} for c, v in cur_c.items()
              if prev_c[c] > 0 and v - prev_c[c] >= 1000 and (v - prev_c[c]) / prev_c[c] * 100 >= spike]
    trend = defaultdict(lambda: defaultdict(Decimal))
    for r in rows:
        trend[_bucket(r["expense_date"], "week")][r["treatment"]] += r["amount"]
    return {"expenses": fl(exp), "purchases": fl(pur), "unclassified": fl(rev), "non_expense": fl(other), "prev_expenses": fl(sums(prev, "expense")),
            "growth_pct": pct(exp, sums(prev, "expense")), "expense_to_sales_pct": share(exp, Decimal(str(sales["value"]))) if sales["value"] else None,
            "expense_per_bag": fl(exp / bags) if bags else None, "by_category": group("category"), "by_cost_centre": group("cost_centre"),
            "by_salesperson": group("salesperson"), "by_region": group("region"), "purchases_by_category": group("category", "inventory_purchase"),
            "trend": [{"week": k, "expenses": fl(v["expense"]), "purchases": fl(v["inventory_purchase"])} for k, v in sorted(trend.items())],
            "spikes": spikes, "missing_reference": sum(1 for r in rows if not r["reference_no"] and r["amount"] >= Decimal(str(f.cfg["doc_threshold_kes"]))),
            "date_flagged": sum(1 for r in rows if r["date_note"]), "rows": len(rows),
            "label": "Partial cost view",
            "note": "Operating expenses exclude raw-material purchases and unclassified records (treatment set in settings). Expense-to-sales and per-bag figures are partial: "
                    "no cost of goods sold or inventory data exists, so this is not a margin or profit measure."}


# ------------------------------------------------------------------ customers
def customer_stats(db, f):
    hist = sales_rows(db, f, all_history=True)
    cur = {r["id"] for r in sales_rows(db, f)}
    pf, pt = prev_period(f)
    by = defaultdict(list)
    for r in hist:
        by[r["cid"]].append(r)
    out = []
    thr_days, decl = int(f.cfg["inactive_days"]), Decimal(str(f.cfg["decline_pct"]))
    for cid, rs in by.items():
        dates = sorted({r["sale_date"] for r in rs})
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        avg_gap = sum(gaps) / len(gaps) if gaps else None
        recency = (f.as_of - dates[-1]).days
        cur_b = sum((r["quantity"] for r in rs if r["id"] in cur), Z)
        prev_b = sum((r["quantity"] for r in rs if pf <= r["sale_date"] <= pt), Z)
        val = sum((r["line_total"] for r in rs if r["id"] in cur), Z)
        allv = sum((r["line_total"] for r in rs), Z)
        mix = defaultdict(Decimal)
        for r in rs:
            mix[r["product"]] += r["quantity"]
        out.append({"customer_id": cid, "customer": rs[0]["customer"], "region": rs[0]["region"], "salesperson": rs[0]["salesperson"],
                    "period_value": val, "total_value": allv, "bags_period": cur_b, "bags_prev": prev_b, "orders": len(dates),
                    "first_purchase": dates[0], "last_purchase": dates[-1], "recency_days": recency, "avg_interval_days": avg_gap,
                    "mix": {k: fl(v) for k, v in mix.items()}, "repeat": len(dates) >= 2, "new_in_period": f.date_from <= dates[0] <= f.date_to,
                    "inactive": recency > max(thr_days, 2 * avg_gap if avg_gap else 0), "declining": prev_b > 0 and cur_b <= prev_b * (1 - decl / 100),
                    "overdue_for_reorder": bool(avg_gap and recency > 1.5 * avg_gap and recency >= 7)})
    ranked = sorted(out, key=lambda x: -x["total_value"])
    n = len(ranked)
    for i, c in enumerate(ranked):
        c["segment"] = "A" if i < max(1, round(n * 0.2)) else ("B" if i < round(n * 0.5) else "C")
    return ranked


def customers_view(db, f, risk_by_cid=None):
    stats = customer_stats(db, f)
    risk_by_cid = risk_by_cid or {}
    items = []
    for c in stats:
        rk = risk_by_cid.get(c["customer_id"], {})
        items.append({**{k: (fl(v) if isinstance(v, Decimal) else (v.isoformat() if isinstance(v, dt.date) else v)) for k, v in c.items()},
                      "avg_interval_days": None if c["avg_interval_days"] is None else round(c["avg_interval_days"], 1),
                      "risk_tier": rk.get("tier"), "risk_reasons": rk.get("reasons", []), "outstanding": rk.get("total"), "overdue": rk.get("overdue")})
    return {"items": items, "summary": {"customers": len(items), "new": sum(1 for i in items if i["new_in_period"]),
                                        "repeat": sum(1 for i in items if i["repeat"]), "inactive": sum(1 for i in items if i["inactive"]),
                                        "declining": sum(1 for i in items if i["declining"])}}


# ------------------------------------------------------------------ regional
def regional(db, f):
    f2 = Filters(**{**f.__dict__, "region": None})
    sales = sales_rows(db, f2)
    pf, pt = prev_period(f2)
    psales = sales_rows(db, f2, pf, pt)
    pay = payment_rows(db, f2)
    exp = [r for r in expense_rows(db, f2) if r["treatment"] == "expense"]
    snap = latest_snapshot(db, f.as_of)
    age = aging_rows(db, snap, f2) if snap else []
    regions = sorted({r["region"] for r in sales} | {r["region"] for r in pay} | {r["region"] for r in age})
    total_sales = sum((r["line_total"] for r in sales), Z)
    rows = []
    for g in regions:
        s = [r for r in sales if r["region"] == g]
        v = sum((r["line_total"] for r in s), Z)
        pv = sum((r["line_total"] for r in psales if r["region"] == g), Z)
        p = sum((r["amount"] for r in pay if r["region"] == g), Z)
        a = [r for r in age if r["region"] == g]
        out, od = sum((r["total"] for r in a), Z), sum((r["overdue"] for r in a), Z)
        e = sum((r["amount"] for r in exp if r["region"] == g), Z)
        cust = defaultdict(Decimal)
        for r in s:
            cust[r["cid"]] += r["line_total"]
        bags = sum((r["quantity"] for r in s), Z)
        eco = sum((r["quantity"] for r in s if r["product"] == "Economy"), Z)
        rows.append({"region": g, "sales": v, "prev_sales": pv, "bags": bags, "economy_pct": share(eco, bags), "collections": p, "outstanding": out,
                     "overdue": od, "overdue_share": (od / out) if out else None, "expenses": e, "customers": len(cust),
                     "top_customer_share": share(max(cust.values()), v) if cust else 0})
    attributed = sum((r["line_total"] for r in sales if r["region"] != UNASSIGNED), Z)
    confidence = float(attributed / total_sales) if total_sales else 0.0
    w = f.cfg["expansion_weights"]
    max_sales = max((r["sales"] for r in rows), default=Z)
    items = []
    for r in rows:
        comp, used = {}, {}
        comp["demand"] = float(r["sales"] / max_sales) if max_sales else None
        comp["collections"] = None if r["overdue_share"] is None else float(1 - r["overdue_share"])
        comp["cost"] = None if not r["expenses"] or not r["sales"] else max(0.0, 1 - float(r["expenses"] / r["sales"]) * 5)
        for k, v in comp.items():
            if v is not None:
                used[k] = w[k]
        wsum = sum(used.values())
        score = round(sum(comp[k] * wt for k, wt in used.items()) / wsum * 100, 1) if wsum else None
        gaps = [k for k, v in comp.items() if v is None]
        items.append({"region": r["region"], "sales": fl(r["sales"]), "sales_growth_pct": pct(r["sales"], r["prev_sales"]), "bags": fl(r["bags"]),
                      "economy_pct": r["economy_pct"], "collections": fl(r["collections"]), "outstanding": fl(r["outstanding"]), "overdue": fl(r["overdue"]),
                      "overdue_share_pct": None if r["overdue_share"] is None else round(float(r["overdue_share"]) * 100, 1),
                      "attributed_expenses": fl(r["expenses"]), "customers": r["customers"], "top_customer_share_pct": r["top_customer_share"],
                      "scorecard": {"score": None if r["region"] == UNASSIGNED else score, "components": {k: None if v is None else round(v, 2) for k, v in comp.items()},
                                    "missing_inputs": gaps}})
    return {"items": sorted(items, key=lambda x: -x["sales"]), "data_confidence": round(confidence, 2),
            "note": "Indicative only. Score blends demand, collection quality and cost efficiency (weights in settings); components with no data are excluded and listed. "
                    f"{round((1 - confidence) * 100)}% of sales value has no region and is shown as 'Unassigned'. Never use sales volume alone to choose expansion regions."}


# ------------------------------------------------------------------ executive
def executive(db, f, risk=None):
    s, c, e, r = sales_summary(db, f), collections(db, f), expenses_summary(db, f), receivables(db, f)
    per = period_label(f)
    prev = s["prev_period"]
    last = db.query(func.max(SourceFile.committed_at)).scalar()
    top = lambda dim: sales_breakdown(db, f, dim)["items"][:5]  # noqa: E731
    open_issues = {sev: n for sev, n in db.query(Issue.severity, func.count()).filter(Issue.status.in_(("open", "under_review"))).group_by(Issue.severity)}
    recs = (db.query(Recommendation).filter(Recommendation.status.in_(("new", "acknowledged", "in_progress")))
            .order_by(Recommendation.priority.asc(), Recommendation.created_at.desc()).limit(40).all())
    order = {"High": 0, "Medium": 1, "Low": 2}
    recs = sorted(recs, key=lambda x: order.get(x.priority, 3))[:6]
    asof = f"as at {r['snapshot_date']}" if r.get("snapshot_date") else "no snapshot loaded"
    return {"period": {"from": f.date_from.isoformat(), "to": f.date_to.isoformat(), "previous": prev},
            "last_refresh": last.isoformat() if last else None,
            "kpis": [
                kpi("sales_value", "Sales value", s["value"], "KES", "Sum of qty x unit price - discount for sale lines in the period (gross, as recorded; revenue recognition unconfirmed).", per,
                    {"label": f"vs {prev}", "value": s["prev_value"], "change_pct": s["value_growth_pct"]}),
                kpi("bags", "Bags sold", s["bags"], "bags", "Sum of bags on sale lines in the period.", per, {"label": f"vs {prev}", "value": s["prev_bags"], "change_pct": s["bags_growth_pct"]}),
                kpi("collected", "Payments received", c["total"], "KES", "Sum of payments dated within the period (all customers matching filters). Not a collection rate.", per,
                    {"label": f"vs {prev}", "value": c["prev_total"], "change_pct": c["growth_pct"]}),
                kpi("outstanding", "Outstanding receivables", r["total"], "KES", "Total of the latest aging snapshot on/before the end date. Point-in-time; never summed across snapshots.", asof),
                kpi("overdue", "Overdue receivables", r["overdue"], "KES", "Aging buckets 1+ days in the latest snapshot.", asof, None,
                    r.get("note")),
                kpi("expenses", "Operating expenses", e["expenses"], "KES", "Expense records whose record type is treated as an operating expense (excludes raw-material purchases).", per,
                    {"label": f"vs {prev}", "value": e["prev_expenses"], "change_pct": e["growth_pct"]}, "Partial cost view: not a profit measure."),
                kpi("purchases", "Raw-material purchases", e["purchases"], "KES", "Records classed as inventory/production purchases; tracked separately from expenses.", per)],
            "mix": s["mix"], "top_customers": top("customer"), "top_salespeople": top("salesperson"), "top_regions": top("region"),
            "open_issues": open_issues, "recommendations": [{"id": x.id, "title": x.title, "priority": x.priority, "entity": x.entity_name, "status": x.status} for x in recs]}
