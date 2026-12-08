import csv
import datetime as dt
import io
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import get_filters, unscoped
from ..ingest.pipeline import batch_status
from ..models import (AgingRow, CreditTerms, Customer, Issue, Payment, Product, Region, Salesperson, SaleLine, SourceFile, UploadBatch, User)
from ..security import ANALYSTS, current_user, require
from ..services import metrics as M
from ..services.credit import credit_risk
from ..services.settings import load_cfg

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/meta")
def meta(db: Session = Depends(get_db), user: User = Depends(current_user)):
    lo, hi = M.data_range(db)
    last = db.query(func.max(SourceFile.committed_at)).scalar()
    sp = [user.salesperson_scope] if user.salesperson_scope else [s.name for s in db.query(Salesperson).order_by(Salesperson.name)]
    return {"regions": [r.name for r in db.query(Region).order_by(Region.name)] + [M.UNASSIGNED], "salespeople": sp,
            "products": [p.name for p in db.query(Product).order_by(Product.name)], "data_from": lo, "data_to": hi,
            "snapshots": M.snapshot_dates(db), "last_refresh": last, "user": {"email": user.email, "role": user.role, "scoped_to": user.salesperson_scope}}


@router.get("/dashboard/executive")
def executive(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.executive(db, f)


@router.get("/sales/summary")
def sales_summary(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.sales_summary(db, f)


@router.get("/sales/trend")
def sales_trend(grain: str = Query("day", pattern="^(day|week|month)$"), f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.sales_trend(db, f, grain)


@router.get("/sales/breakdown")
def sales_breakdown(dimension: str = Query(..., pattern="^(salesperson|region|customer|product)$"), f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.sales_breakdown(db, f, dimension)


@router.get("/sales/prices")
def sales_prices(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.price_analysis(db, f)


@router.get("/sales/lines")
def sales_lines(page: int = 1, size: int = Query(50, le=200), customer_id: int | None = None, f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.drill_sales(db, f, page, size, customer_id)


@router.get("/credit/receivables")
def receivables(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.receivables(db, f)


@router.get("/credit/risk")
def risk(f=Depends(get_filters), db: Session = Depends(get_db)):
    order = {"High": 0, "Elevated": 1, "Watch": 2}
    items = [{"customer_id": k, **v} for k, v in credit_risk(db, f).items() if v["tier"]]
    return {"items": sorted(items, key=lambda x: (order[x["tier"]], -x["overdue"])),
            "note": "Rule-based and explainable: each tier lists the rule that fired. It is a prompt for human follow-up, not a prediction of default."}


@router.get("/credit/collections")
def collections(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.collections(db, f)


@router.get("/expenses/summary")
def expenses(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.expenses_summary(db, f)


@router.get("/expenses/lines")
def expense_lines(page: int = 1, size: int = Query(50, le=200), treatment: str | None = None, f=Depends(get_filters), db: Session = Depends(get_db)):
    rows = [r for r in M.expense_rows(db, f) if not treatment or r["treatment"] == treatment][::-1]
    s = (page - 1) * size
    return {"total": len(rows), "items": [{**{k: v for k, v in r.items() if k != "amount"}, "amount": M.fl(r["amount"]), "expense_date": r["expense_date"].isoformat()} for r in rows[s:s + size]]}


@router.get("/customers")
def customers(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.customers_view(db, f, credit_risk(db, f))


@router.get("/customers/{cid}")
def customer_profile(cid: int, f=Depends(get_filters), db: Session = Depends(get_db)):
    c = db.get(Customer, cid)
    if not c:
        raise HTTPException(404, "Customer not found")
    f_all = M.Filters(date_from=dt.date(2000, 1, 1), date_to=f.date_to, salesperson=f.salesperson, as_of=f.as_of, cfg=f.cfg)
    sales = [r for r in M.sales_rows(db, f_all) if r["cid"] == cid]
    if f.salesperson and not sales:
        raise HTTPException(404, "Customer not found")  # not in this user's portfolio
    pays = [r for r in M.payment_rows(db, f_all) if r["cid"] == cid]
    aging = [{"snapshot": a.snapshot_date, "total": M.fl(a.total), "overdue": M.fl(a.d1_30 + a.d31_60 + a.d61_90 + a.d90_plus), "d90_plus": M.fl(a.d90_plus)}
             for a in db.query(AgingRow).filter_by(customer_id=cid).order_by(AgingRow.snapshot_date)]
    terms = db.query(CreditTerms).filter_by(customer_id=cid).first()
    stats = next((x for x in M.customers_view(db, f, credit_risk(db, f))["items"] if x["customer_id"] == cid), None)
    return {"id": c.id, "name": c.name, "code": c.code, "region": c.region.name if c.region else None, "needs_review": c.needs_review,
            "opening_debt": M.fl(c.opening_debt or 0),
            "terms": None if not terms else {"days": terms.terms_days, "limit": None if terms.credit_limit is None else M.fl(terms.credit_limit), "status": terms.status},
            "stats": stats, "aging_history": aging,
            "sales": [{"date": r["sale_date"].isoformat(), "product": r["product"], "bags": M.fl(r["quantity"]), "price": M.fl(r["unit_price"]),
                       "cashback_coupons": r.get("cashback_coupons") or 0, "cashback_amount": M.fl(r.get("cashback_amount") or 0),
                       "vat_amount": M.fl(r.get("vat_amount") or 0), "net_amount": M.fl(r.get("net_amount") or r["line_total"]),
                       "total": M.fl(r["line_total"]), "previous_debt": M.fl(r.get("previous_debt") or 0),
                       "flagged": r["flagged"]} for r in sales[-100:]],
            "payments": [{"date": r["payment_date"].isoformat(), "amount": M.fl(r["amount"]), "method": r["method"], "allocation": r["allocation"]} for r in pays[-100:]],
            "data_quality": {"open_issues": db.query(Issue).filter(Issue.status == "open", Issue.observed.like(f"%{c.name}%")).count() if c.name else 0}}


@router.get("/regions")
def regions(f=Depends(get_filters), db: Session = Depends(get_db)):
    return M.regional(db, f)


@router.get("/monitoring")
def monitoring(db: Session = Depends(get_db), _: User = Depends(unscoped)):
    cfg = load_cfg(db)
    files = db.query(SourceFile).order_by(SourceFile.id.desc()).limit(50).all()
    sev = {k: n for k, n in db.query(Issue.severity, func.count()).filter(Issue.status.in_(("open", "under_review"))).group_by(Issue.severity)}
    cats = {k: n for k, n in db.query(Issue.category, func.count()).filter(Issue.status.in_(("open", "under_review"))).group_by(Issue.category)}
    today, ages = dt.datetime.now(), Counter()
    for (created,) in db.query(Issue.created_at).filter(Issue.status.in_(("open", "under_review"))):
        d = (today - created).days
        ages["0-7 days" if d <= 7 else "8-30 days" if d <= 30 else "over 30 days"] += 1
    batches = [{"id": b.id, "label": b.label, **batch_status(db, b, cfg)} for b in db.query(UploadBatch).order_by(UploadBatch.id.desc()).limit(10)]
    recon = db.query(Issue).filter(Issue.category.in_(("consolidated_total_mismatch", "consolidated_missing", "row_total_mismatch", "line_total_mismatch", "aging_total_mismatch"))).count()
    dups = db.query(Issue).filter(Issue.category.in_(("possible_duplicate_row", "possible_duplicate_customer", "duplicate_snapshot_row"))).count()
    durations = [(x.finished_at - x.started_at).total_seconds() for x in files if x.finished_at and x.started_at]
    return {"open_by_severity": sev, "open_by_category": cats, "open_age": dict(ages), "batches": batches, "reconciliation_issues_total": recon,
            "duplicate_flags_total": dups, "failed_jobs": sum(1 for x in files if x.status == "failed"),
            "avg_processing_s": round(sum(durations) / len(durations), 2) if durations else None,
            "files": [{"id": x.id, "dataset": x.dataset, "filename": x.filename, "status": x.status, "counts": x.counts, "uploaded_at": x.uploaded_at,
                       "duration_s": (x.finished_at - x.started_at).total_seconds() if x.finished_at and x.started_at else None, "error": x.error_message} for x in files]}


@router.get("/export/{name}.csv")
def export(name: str, f=Depends(get_filters), db: Session = Depends(get_db), user: User = Depends(require(*ANALYSTS))):
    if name == "sales":
        rows = [[r["sale_date"], r["invoice_no"], r["customer"], r["salesperson"], r["region"], r["product"], r["quantity"], r["unit_price"],
                 r.get("discount") or 0, r.get("cashback_coupons") or 0, r.get("cashback_amount") or 0,
                 r.get("vat_amount") or 0, r.get("net_amount") or r["line_total"], r["line_total"], r.get("previous_debt") or 0] for r in M.sales_rows(db, f)]
        head = ["date", "invoice_no", "customer", "salesperson", "region", "product", "bags", "unit_price", "discount", "cashback_coupons", "cashback_amount", "vat_amount", "net_amount", "line_total", "previous_debt"]
    elif name == "payments":
        rows = [[r["payment_date"], r["customer"], r["amount"], r["method"], r["reference_no"], r["invoice_no"], r["allocation"]] for r in M.payment_rows(db, f)]
        head = ["date", "customer", "amount", "method", "reference_no", "invoice_no", "allocation"]
    elif name == "expenses":
        rows = [[r["expense_date"], r["cost_centre"], r["record_type"], r["treatment"], r["category"], r["description"], r["amount"], r["reference_no"]] for r in M.expense_rows(db, f)]
        head = ["date", "cost_centre", "record_type", "treatment", "category", "description", "amount", "reference_no"]
    elif name == "overdue":
        r = M.receivables(db, f)
        head, rows = ["customer", "salesperson", "region", "total", "overdue", "d90_plus", "overdue_share_pct"], [[w["customer"], w["salesperson"], w["region"], w["total"], w["overdue"], w["d90_plus"], w["overdue_share_pct"]] for w in r["worklist"]]
    else:
        raise HTTPException(404, "Unknown export")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for row in rows:
        w.writerow(["" if v is None else (f"{v:.2f}" if hasattr(v, "quantize") else v) for v in row])
    audit(db, user.id, "export", "csv", name, rows=len(rows), date_from=str(f.date_from), date_to=str(f.date_to))
    db.commit()
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="bulwark_{name}.csv"'})
