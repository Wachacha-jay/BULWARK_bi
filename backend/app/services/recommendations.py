"""Rule-based recommendation engine. Each rule records the metric and threshold that fired it. Not a forecast."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func

from ..models import Issue, Recommendation, now
from .credit import credit_risk
from .metrics import (Z, collections, customer_stats, expenses_summary, fl, pct, prev_period, receivables, sales_rows, payment_rows, expense_rows)


def _upsert(db, as_of, r: dict) -> bool:
    ex = db.query(Recommendation).filter_by(rule_key=r["rule_key"], entity_type=r["entity_type"], entity_key=r["entity_key"], as_of=as_of).first()
    if ex:
        if ex.status == "new":
            for k, v in r.items():
                setattr(ex, k, v)
        return False
    db.add(Recommendation(as_of=as_of, **r))
    return True


def _rec(rule, etype, ekey, ename, title, what, evidence, why, action, priority, metric, threshold, impact=None, conf=""):
    return dict(rule_key=rule, entity_type=etype, entity_key=str(ekey), entity_name=ename, title=title, what_happened=what, evidence=evidence,
                why_it_matters=why, action=action, priority=priority, metric=metric, threshold=threshold,
                impact_kes=None if impact is None else Decimal(str(impact)), confidence_note=conf)


def generate(db, f) -> dict:
    cfg, recs = f.cfg, []
    risk = credit_risk(db, f)
    base_conf = "Based on the uploaded history only; no open High/Critical data-quality issues affect this finding."
    hi = db.query(func.count(Issue.id)).filter(Issue.status.in_(("open", "under_review")), Issue.severity.in_(("Critical", "High"))).scalar()
    if hi:
        base_conf = f"{hi} open High/Critical data-quality issue(s) may affect this finding."
    alert = Decimal(str(cfg["overdue_alert_kes"]))
    snap_txt = lambda c: f"snapshot {c['snapshot']}"  # noqa: E731

    for cid, c in risk.items():
        rules = {x["rule"]: x for x in c["reasons"]}
        ev = {"snapshot": c["snapshot"], "total": c["total"], "overdue": c["overdue"], "reasons": [x["text"] for x in c["reasons"]]}
        if "buying_while_overdue" in rules:
            recs.append(_rec("overdue_still_buying", "customer", cid, c["customer"], f"{c['customer']}: still buying with large overdue balance",
                             rules["buying_while_overdue"]["text"] + ".", ev, "Extending more credit to a slow payer increases exposure.",
                             "Agree a payment date before the next delivery; consider supplying against payment until overdue is cleared.",
                             "High" if c["overdue"] >= float(alert) * 2 else "Medium", "overdue balance and purchase within window",
                             f"overdue >= KES {alert:,.0f} and purchase within {cfg['buying_window_days']} days", c["overdue"], base_conf))
        if c["prev_overdue"] is not None and c["prev_overdue"] < float(alert) <= c["overdue"]:
            recs.append(_rec("overdue_threshold_crossed", "customer", cid, c["customer"], f"{c['customer']}: crossed the overdue alert level",
                             f"Overdue moved from KES {c['prev_overdue']:,.0f} to KES {c['overdue']:,.0f}.", ev, "A previously lower-risk account is now above the management threshold.",
                             "Call the customer this week and record a promise-to-pay.", "Medium", "overdue balance (latest vs previous snapshot)",
                             f">= KES {alert:,.0f}", c["overdue"], base_conf))
        if "over_limit" in rules:
            recs.append(_rec("credit_limit_breach", "customer", cid, c["customer"], f"{c['customer']}: over credit limit", rules["over_limit"]["text"] + ".", ev,
                             "Exposure exceeds the limit agreed by management.", "Hold new credit sales until the balance is brought under the limit or the limit is re-approved.",
                             "High", "balance / credit limit", ">= 100%", c["total"], base_conf))
        if "promise_missed" in rules:
            recs.append(_rec("promise_missed", "customer", cid, c["customer"], f"{c['customer']}: payment promise not kept", rules["promise_missed"]["text"] + ".", ev,
                             "Broken promises are an early warning of default risk.", "Escalate to the sales manager and agree a firm revised date.", "Medium",
                             "promise date vs last payment date", "promise date passed without payment", c["overdue"], base_conf))
        if "over_90" in rules:
            recs.append(_rec("balance_over_90", "customer", cid, c["customer"], f"{c['customer']}: balance over 90 days", rules["over_90"]["text"] + ".", ev,
                             "Old balances are the least likely to be recovered.", "Escalate for formal recovery steps and review the credit terms.", "High",
                             "balance over 90 days", "> 0", None, base_conf))

    # period comparisons -----------------------------------------------------------
    pf, pt = prev_period(f)
    cur_s, prev_s = sales_rows(db, f), sales_rows(db, f, pf, pt)
    cur_p, prev_p = payment_rows(db, f), payment_rows(db, f, pf, pt)
    agg = lambda rows, key, val: _sum(rows, key, val)  # noqa: E731
    cs, ps = agg(cur_s, "region", "line_total"), agg(prev_s, "region", "line_total")
    cp, pp = agg(cur_p, "region", "amount"), agg(prev_p, "region", "amount")
    for g in cs:
        if g == "Unassigned" or ps.get(g, Z) <= 0 or pp.get(g, Z) <= 0:
            continue
        sg, pg = pct(cs[g], ps[g]), pct(cp.get(g, Z), pp[g])
        if sg is not None and pg is not None and sg >= 10 and pg <= -10:
            recs.append(_rec("sales_up_collections_down", "region", g, g, f"{g}: sales rising while payments fall", f"Sales {sg:+.0f}% and payments {pg:+.0f}% versus the previous period.",
                             {"sales": fl(cs[g]), "prev_sales": fl(ps[g]), "payments": fl(cp.get(g, Z)), "prev_payments": fl(pp[g])},
                             "Growth that is not being paid for raises credit exposure.", "Review credit terms and follow-up for this region's accounts.", "Medium",
                             "sales growth vs payments growth (period on period; not a collection rate)", "sales >= +10% and payments <= -10%", None, base_conf))
    eco = lambda rows: sum((r["quantity"] for r in rows if r["product"] == "Economy"), Z)  # noqa: E731
    if eco(prev_s) > 0:
        chg = pct(eco(cur_s), eco(prev_s))
        if chg is not None and chg <= -float(cfg["decline_pct"]):
            recs.append(_rec("economy_volume_drop", "product", "Economy", "Economy", "Economy volume has fallen", f"Economy bags {chg:+.0f}% versus the previous period.",
                             {"bags": fl(eco(cur_s)), "prev_bags": fl(eco(prev_s))}, "Economy is the volume line; a drop affects revenue and fixed-cost absorption.",
                             "Check stock-outs, competitor pricing and the top Economy customers' orders.", "Medium", "Economy bags vs previous period",
                             f"<= -{cfg['decline_pct']}%", None, base_conf))
    sp_now = receivables(db, f)
    # salesperson exposure rising
    snap = sp_now.get("snapshot_date")
    if snap and sp_now.get("movement"):
        from .metrics import aging_rows
        prev_rows = aging_rows(db, dt.date.fromisoformat(sp_now["movement"]["previous_snapshot"]), f)
        prev_by = defaultdict(Decimal)
        for r in prev_rows:
            prev_by[r["salesperson"] or "Unassigned"] += r["overdue"]
        tot_sales = sum((r["line_total"] for r in cur_s), Z)
        sp_sales = _sum(cur_s, "salesperson", "line_total")
        for row in sp_now["exposure_by_salesperson"]:
            n, p = Decimal(str(row["overdue"])), prev_by.get(row["name"], Z)
            if p > 0 and n - p >= 10000 and (n - p) / p * 100 >= Decimal(str(cfg["overdue_growth_pct"])) and tot_sales and sp_sales.get(row["name"], Z) / tot_sales >= Decimal("0.2"):
                recs.append(_rec("salesperson_exposure_rising", "salesperson", row["name"], row["name"], f"{row['name']}: high sales with rising overdue exposure",
                                 f"Overdue grew from KES {fl(p):,.0f} to KES {fl(n):,.0f} while carrying {float(sp_sales[row['name']] / tot_sales * 100):.0f}% of sales.",
                                 {"overdue": fl(n), "prev_overdue": fl(p)}, "Sales are being generated with credit risk accumulating.",
                                 "Review this portfolio's overdue list with the salesperson and set collection targets.", "Medium", "overdue change by salesperson",
                                 f">= +{cfg['overdue_growth_pct']}% and >= KES 10,000", fl(n - p), base_conf))
    # region expenses vs sales
    ce = _sum([r for r in expense_rows(db, f) if r["treatment"] == "expense"], "region", "amount")
    pe = _sum([r for r in expense_rows(db, f, pf, pt) if r["treatment"] == "expense"], "region", "amount")
    for g in ce:
        if g == "Unassigned" or pe.get(g, Z) <= 0 or ps.get(g, Z) <= 0:
            continue
        eg, sg = pct(ce[g], pe[g]), pct(cs.get(g, Z), ps[g])
        if eg is not None and sg is not None and eg - sg >= 20 and eg > 0:
            recs.append(_rec("region_costs_outpacing_sales", "region", g, g, f"{g}: costs growing faster than sales", f"Attributed expenses {eg:+.0f}% vs sales {sg:+.0f}%.",
                             {"expenses": fl(ce[g]), "prev_expenses": fl(pe[g])}, "Cost-to-serve is rising relative to demand (partial cost view).", "Review the region's cost lines.", "Low",
                             "expense growth minus sales growth", ">= 20 percentage points", None, "Partial cost view: only region-tagged operating expenses are included."))
    for s in expenses_summary(db, f)["spikes"]:
        recs.append(_rec("expense_category_spike", "category", s["category"], s["category"], f"{s['category']} spend jumped", f"{s['change_pct']:+.0f}% versus the previous period.", s,
                         "An unusual rise may indicate a one-off, error or leakage.", "Check receipts and approvals for this category.", "Low", "category spend vs previous period",
                         f">= +{cfg['expense_spike_pct']}% and >= KES 1,000", s["current"] - s["previous"], base_conf))
    # customer behaviour
    for c in customer_stats(db, f):
        if c["segment"] in ("A", "B") and c["overdue_for_reorder"] and not c["inactive"]:
            recs.append(_rec("reorder_overdue", "customer", c["customer_id"], c["customer"], f"{c['customer']}: past their normal reorder interval",
                             f"{c['recency_days']} days since last purchase vs a usual gap of about {c['avg_interval_days']:.0f} days.",
                             {"last_purchase": c["last_purchase"].isoformat(), "avg_interval_days": round(c["avg_interval_days"], 1), "segment": c["segment"]},
                             "A good customer may be buying elsewhere.", "Call to check stock needs and any service issue.", "Low", "days since last purchase vs average interval",
                             "> 1.5 x average interval", None, "Needs at least two purchase dates to estimate an interval."))
        if c["segment"] == "A" and c["inactive"]:
            recs.append(_rec("top_customer_inactive", "customer", c["customer_id"], c["customer"], f"{c['customer']}: top customer has gone quiet",
                             f"No purchase for {c['recency_days']} days.", {"last_purchase": c["last_purchase"].isoformat(), "total_value": fl(c["total_value"])},
                             "Loss of a top-segment customer materially affects sales.", "Visit or call within the week.", "Medium", "days since last purchase",
                             f"> max({cfg['inactive_days']} days, 2 x usual interval)", fl(c["total_value"]), "Based on available history (~months), so intervals are rough."))
    # reconciliation
    rows = (db.query(Issue.category, func.count(Issue.id)).filter(Issue.status.in_(("open", "under_review")), Issue.severity.in_(("High", "Critical")),
            Issue.category.in_(("consolidated_total_mismatch", "consolidated_missing", "row_total_mismatch", "line_total_mismatch", "aging_total_mismatch")))
            .group_by(Issue.category).all())
    for cat, n in rows:
        recs.append(_rec("reconciliation_gap", "data", cat, cat.replace("_", " "), f"Unresolved reconciliation difference: {cat.replace('_', ' ')}",
                         f"{n} open High/Critical issue(s) of this type.", {"count": n}, "Figures may be misstated until the difference is explained.",
                         "Finance to review these exceptions in the workbench and correct the source or accept with a reason.", "High", "open reconciliation exceptions", "> 0", None))
    created = sum(1 for r in recs if _upsert(db, f.as_of, r))
    db.commit()
    return {"generated": len(recs), "new": created, "as_of": f.as_of.isoformat()}


def _sum(rows, key, val):
    out = defaultdict(Decimal)
    for r in rows:
        out[r[key] or "Unassigned"] += r[val]
    return out
