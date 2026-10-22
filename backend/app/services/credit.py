"""Explainable repayment-behaviour rules. Tiers: Watch < Elevated < High. Every tier lists the rule(s) that fired."""
from decimal import Decimal

from .metrics import Z, aging_rows, fl, latest_snapshot, sales_rows, snapshot_dates

RANK = {"Watch": 1, "Elevated": 2, "High": 3}


def credit_risk(db, f) -> dict:
    snap = latest_snapshot(db, f.as_of)
    if not snap:
        return {}
    cfg = f.cfg
    rows = aging_rows(db, snap, f)
    prev_snap = next((d for d in reversed(snapshot_dates(db)) if d < snap), None)
    prev = {r["cid"]: r for r in aging_rows(db, prev_snap, f)} if prev_snap else {}
    last_buy = {}
    for r in sales_rows(db, f, all_history=True):
        last_buy[r["cid"]] = max(last_buy.get(r["cid"], r["sale_date"]), r["sale_date"])
    alert = Decimal(str(cfg["overdue_alert_kes"]))
    out = {}
    for r in rows:
        reasons = []
        add = lambda tier, rule, text: reasons.append({"tier": tier, "rule": rule, "text": text})  # noqa: E731
        if r["d90_plus"] > 0:
            add("High", "over_90", f"KES {fl(r['d90_plus']):,.0f} is over 90 days old")
        if r["overdue"] >= alert:
            add("Elevated", "large_overdue", f"Overdue KES {fl(r['overdue']):,.0f} is at/above the KES {fl(alert):,.0f} alert level")
        if r["total"] > 0 and r["overdue"] > 0 and r["overdue"] / r["total"] * 100 >= Decimal(str(cfg["overdue_share_pct"])):
            add("Elevated", "overdue_share", f"{float(r['overdue'] / r['total'] * 100):.0f}% of the balance is overdue (threshold {cfg['overdue_share_pct']}%)")
        p = prev.get(r["cid"])
        if p and p["overdue"] > 0 and (r["overdue"] - p["overdue"]) >= Decimal("5000") and (r["overdue"] - p["overdue"]) / p["overdue"] * 100 >= Decimal(str(cfg["overdue_growth_pct"])):
            add("Elevated", "overdue_growing", f"Overdue rose from KES {fl(p['overdue']):,.0f} to KES {fl(r['overdue']):,.0f} since {prev_snap}")
        lb = last_buy.get(r["cid"])
        if r["overdue"] >= alert and lb and (f.as_of - lb).days <= int(cfg["buying_window_days"]):
            add("Elevated", "buying_while_overdue", f"Still buying (last purchase {lb}) while KES {fl(r['overdue']):,.0f} is overdue")
        if r["credit_limit"]:
            util = r["total"] / r["credit_limit"] * 100
            if util >= 100:
                add("High", "over_limit", f"Balance is {float(util):.0f}% of the credit limit")
            elif util >= Decimal(str(cfg["limit_watch_pct"])):
                add("Watch", "near_limit", f"Balance is {float(util):.0f}% of the credit limit")
        if r["promise_date"] and r["promise_date"] < snap and (not r["last_payment_date"] or r["last_payment_date"] < r["promise_date"]):
            add("Elevated", "promise_missed", f"Promised payment on {r['promise_date']} not evidenced by a later payment")
        if r["overdue"] > 0 and not reasons:
            add("Watch", "any_overdue", f"KES {fl(r['overdue']):,.0f} overdue")
        tier = max((x["tier"] for x in reasons), key=lambda t: RANK[t]) if reasons else None
        out[r["cid"]] = {"tier": tier, "reasons": reasons, "total": fl(r["total"]), "overdue": fl(r["overdue"]), "customer": r["customer"],
                         "region": r["region"], "salesperson": r["salesperson"], "snapshot": snap.isoformat(),
                         "prev_overdue": fl(p["overdue"]) if p else None, "prev_total": fl(p["total"]) if p else None}
    return out
