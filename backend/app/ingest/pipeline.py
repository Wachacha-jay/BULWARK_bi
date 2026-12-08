"""Upload registration -> staging/validation -> reviewed, transactional commit. Idempotent by (row_key, occurrence)."""
import datetime as dt
import hashlib
import logging
import os
from collections import Counter
from decimal import Decimal

from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..logging_setup import job_ctx_var
from ..models import (AgingRow, CreditTerms, Expense, Issue, Payment, SaleLine, SourceFile, StagedRow, UploadBatch, now)
from ..services.settings import load_cfg
from .common import IssueSpec, mk, norm_key
from .entities import Resolver
from .parsing import ParseResult, check_safe, detect_dataset, read_template
from .validate import VALIDATORS

log = logging.getLogger("ingest")
DATE_FIELDS = {"sales": "Sale_Date", "expense": "Expense_Date", "payment": "Payment_Date", "aging": "Snapshot_Date"}


class UploadError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _digest(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:40]


def row_key(sub: str, d: dict) -> str:
    if sub == "sales":
        return _digest("S", d["Sale_Date"], norm_key(d["Customer_Name"]), norm_key(d["Salesperson"]), d["Product"], d["Quantity_Bags"],
                       d["Unit_Price_KES"], d["Discount_KES"], d.get("Invoice_No") or "")
    if sub == "expense":
        return _digest("E", d["Expense_Date"], d["Cost_Centre"], norm_key(d["Category"]), d["Amount_KES"], d.get("Reference_No") or "",
                       norm_key(d.get("Description") or ""))
    if sub == "payment":
        return _digest("P", d["Payment_Date"], norm_key(d["Customer_Name"]), d["Amount_KES"], d["Payment_Method"], d.get("Reference_No") or "",
                       d.get("Invoice_No") or "")
    if sub == "aging":
        return _digest("A", d["Snapshot_Date"], norm_key(d["Customer_Name"]))
    return _digest("T", norm_key(d["Customer_Name"]))


def register_upload(db: Session, content: bytes, filename: str, dataset: str | None, batch_id: int | None, label: str | None,
                    user_id: int | None, legacy: bool = False) -> SourceFile:
    cfg = get_settings()
    if not filename.lower().endswith(".xlsx"):
        raise UploadError("bad_extension", "Only .xlsx workbooks are accepted (no macros, no .xls/.xlsm).")
    if len(content) > cfg.max_upload_mb * 1024 * 1024:
        raise UploadError("too_large", f"File exceeds {cfg.max_upload_mb} MB.", 413)
    if len(content) < 100 or content[:2] != b"PK":
        raise UploadError("not_xlsx", "File is not a valid .xlsx workbook.")
    sha = hashlib.sha256(content).hexdigest()
    dup = db.query(SourceFile).filter(SourceFile.sha256 == sha, SourceFile.status != "failed").first()
    if dup:
        raise UploadError("duplicate_file", f"This exact file was already uploaded (file #{dup.id}, status {dup.status}).", 409)
    os.makedirs(cfg.upload_dir, exist_ok=True)
    path = os.path.join(cfg.upload_dir, f"{sha}.xlsx")
    with open(path, "wb") as fh:
        fh.write(content)
    problems = check_safe(path)
    if problems:
        os.remove(path)
        raise UploadError("unsafe_file", "; ".join(p.explanation for p in problems))
    try:
        detected = None if legacy else detect_dataset(path)
    except Exception as e:  # unreadable workbook
        os.remove(path)
        raise UploadError("unreadable", "Workbook could not be read.") from e
    if dataset in (None, "", "auto"):
        dataset = detected
    if dataset not in ("sales", "expenses", "payments", "credit"):
        os.remove(path)
        raise UploadError("unknown_dataset", "Could not tell which template this is. Use the official templates.")
    if detected and detected != dataset:
        os.remove(path)
        raise UploadError("dataset_mismatch", f"File looks like a '{detected}' workbook but was uploaded as '{dataset}'.")
    if batch_id:
        batch = db.get(UploadBatch, batch_id)
        if not batch:
            raise UploadError("no_batch", "Batch not found.", 404)
    else:
        batch = UploadBatch(label=label or f"Upload {dt.date.today().isoformat()}", created_by=user_id)
        db.add(batch)
        db.flush()
    f = SourceFile(batch_id=batch.id, dataset=dataset, filename=os.path.basename(filename)[:300], sha256=sha, size_bytes=len(content),
                   stored_path=path, uploaded_by=user_id)
    db.add(f)
    db.flush()
    audit(db, user_id, "upload", "source_file", f.id, dataset=dataset, filename=f.filename, sha256=sha[:12])
    db.commit()
    return f


def _issue_row(f: SourceFile, s: IssueSpec) -> Issue:
    return Issue(file_id=f.id, batch_id=f.batch_id, dataset=f.dataset, sheet=s.sheet, row_no=s.row_no, column=s.column, category=s.category,
                 severity=s.severity, observed=s.observed, expected=s.expected, explanation=s.explanation, impact=s.impact,
                 recommendation=s.recommendation)


def process_file(db: Session, file_id: int, parsed: ParseResult | None = None) -> SourceFile:
    """Parse + validate into staging. Nothing touches the ledger tables."""
    f = db.get(SourceFile, file_id)
    job_ctx_var.set({"file_id": f.id, "batch_id": f.batch_id, "dataset": f.dataset})
    f.status, f.started_at, f.error_message, f.progress = "processing", now(), None, 5
    f.attempts += 1
    db.commit()
    t0 = dt.datetime.now()
    try:
        cfg = load_cfg(db)
        db.query(StagedRow).filter_by(file_id=f.id).delete()
        db.query(Issue).filter_by(file_id=f.id, status="open").delete()
        parsed = parsed or read_template(f.stored_path, f.dataset)
        for s in parsed.issues:
            db.add(_issue_row(f, s))
        if parsed.fatal:
            f.status, f.finished_at = "failed", now()
            f.error_message = "; ".join(s.explanation for s in parsed.issues if s.severity == "Critical")[:1000]
            f.counts = {"total": 0, "accepted": 0, "warning": 0, "rejected": 0}
            db.commit()
            log.warning("file rejected: %s", f.error_message)
            return f
        seen: Counter = Counter()
        counts: Counter = Counter()
        dates, total_value = [], Decimal("0")
        for i, raw in enumerate(parsed.rows):
            res = VALIDATORS[raw.sub](raw, cfg)
            issues, status = list(res.issues) + list(raw.extra), res.status
            if status == "accepted" and any(i.severity in ("Medium", "High", "Critical") for i in raw.extra):
                status = "warning"
            key = row_key(raw.sub, res.clean) if status != "rejected" else None
            occ = 1
            if key:
                seen[key] += 1
                occ = seen[key]
                if occ > 1:
                    if raw.sub in ("aging", "terms"):
                        issues.append(mk("duplicate_snapshot_row", f"Customer '{res.clean['Customer_Name']}' appears more than once; the repeat was not summed.",
                                         row_no=raw.row_no, sheet=raw.sheet))
                        status = "rejected"
                    else:
                        issues.append(mk("possible_duplicate_row", f"Identical to {occ - 1} earlier row(s) in this file (occurrence {occ}).",
                                         row_no=raw.row_no, sheet=raw.sheet))
                        status = "warning" if status == "accepted" else status
            for s in issues:
                db.add(_issue_row(f, s))
            db.add(StagedRow(file_id=f.id, sub=raw.sub, sheet=raw.sheet, row_no=raw.row_no, status=status, data=res.clean,
                             raw={k: (str(v) if v is not None else None) for k, v in raw.values.items()},
                             messages=[s.as_message() for s in issues], row_key=key, occurrence=occ))
            counts[status] += 1
            counts["total"] += 1
            counts[f"sub_{raw.sub}"] += 1
            if status != "rejected":
                df = DATE_FIELDS.get(raw.sub)
                if df and res.clean.get(df):
                    dates.append(res.clean[df])
                amt = res.clean.get("Line_Total_KES") or res.clean.get("Amount_KES") or res.clean.get("Total_Outstanding_KES")
                if amt and raw.sub != "terms":
                    total_value += Decimal(amt)
            if i % 200 == 0:
                f.progress = min(95, 5 + int(90 * i / max(1, len(parsed.rows))))
                db.commit()
        f.counts = {"total": counts["total"], "accepted": counts["accepted"], "warning": counts["warning"], "rejected": counts["rejected"],
                    "total_value": str(total_value), **{k: v for k, v in counts.items() if k.startswith("sub_")}}
        f.period_start = dt.date.fromisoformat(min(dates)) if dates else None
        f.period_end = dt.date.fromisoformat(max(dates)) if dates else None
        f.status, f.progress, f.finished_at = "validated", 100, now()
        db.commit()
        log.info("validated %s rows in %.2fs", counts["total"], (dt.datetime.now() - t0).total_seconds())
    except Exception as e:
        db.rollback()
        f = db.get(SourceFile, file_id)
        f.status, f.finished_at, f.error_message = "failed", now(), f"{type(e).__name__}: {e}"[:1000]
        db.add(_issue_row(f, mk("job_failed", f"Processing failed: {type(e).__name__}.", observed=str(e)[:300])))
        db.commit()
        log.exception("processing failed")
    return f


def _existing_keys(db: Session, model, keys: set[str]) -> set[tuple[str, int]]:
    out: set[tuple[str, int]] = set()
    ks = list(keys)
    for i in range(0, len(ks), 500):
        for k, o in db.query(model.row_key, model.occurrence).filter(model.row_key.in_(ks[i:i + 500])):
            out.add((k, o))
    return out


D = Decimal
fd = dt.date.fromisoformat


def commit_file(db: Session, file_id: int, user_id: int | None, include_warnings: bool = False, replace_snapshot: bool = False,
                note: str | None = None) -> SourceFile:
    f = db.get(SourceFile, file_id)
    if f.status not in ("validated", "committed"):
        raise UploadError("bad_state", f"File is '{f.status}'; only validated files can be committed.", 409)
    # a retry supersedes earlier failure records (kept in history, no longer blocking)
    db.query(Issue).filter(Issue.file_id == f.id, Issue.category == "job_failed", Issue.status == "open").update(
        {"status": "resolved", "resolution_note": "Superseded by a retry of the commit."})
    db.commit()
    crit = db.query(Issue).filter(Issue.file_id == f.id, Issue.severity == "Critical", Issue.status == "open").count()
    if crit:
        raise UploadError("critical_open", f"{crit} critical issue(s) must be resolved before commit.", 409)
    job_ctx_var.set({"file_id": f.id, "batch_id": f.batch_id, "dataset": f.dataset})
    try:
        cfg = load_cfg(db)
        wanted = ["accepted"] + (["warning"] if include_warnings else [])
        rows = db.query(StagedRow).filter(StagedRow.file_id == f.id, StagedRow.status.in_(wanted), StagedRow.imported.is_(False)).order_by(StagedRow.id).all()
        R = Resolver(db, cfg, f.id, f.dataset)
        stats = Counter()
        model_by_sub = {"sales": SaleLine, "expense": Expense, "payment": Payment}
        existing = {}
        for sub, model in model_by_sub.items():
            keys = {r.row_key for r in rows if r.sub == sub and r.row_key}
            if keys:
                existing[sub] = _existing_keys(db, model, keys)
        if replace_snapshot:
            dates = {fd(r.data["Snapshot_Date"]) for r in rows if r.sub == "aging"}
            for d in dates:
                n = db.query(AgingRow).filter(AgingRow.snapshot_date == d).delete()
                audit(db, user_id, "snapshot_replaced", "aging_rows", d.isoformat(), deleted=n, file_id=f.id, note=note)
        for r in rows:
            d = r.data
            flagged = r.status == "warning"
            if r.sub in model_by_sub and (r.row_key, r.occurrence) in existing.get(r.sub, set()):
                r.imported = True
                stats["skipped_existing"] += 1
                continue
            if r.sub == "sales":
                sp = R.salesperson(d["Salesperson"], r.sheet, r.row_no)
                cu = R.customer(d["Customer_Name"], d.get("Customer_Code"), r.sheet, r.row_no)
                rg = R.region(d.get("Region"), r.sheet, r.row_no)
                prev_debt_val = D(d["Previous_Debt_KES"]) if d.get("Previous_Debt_KES") else Decimal("0.00")
                coupons_val = int(d.get("Cashback_Coupons") or 0)
                cashback_val = D(d["Cashback_KES"]) if d.get("Cashback_KES") else Decimal("0.00")
                vat_amt_val = D(d["VAT_Amount_KES"]) if d.get("VAT_Amount_KES") else Decimal("0.00")
                net_amt_val = D(d["Net_Amount_KES"]) if d.get("Net_Amount_KES") else D(d["Line_Total_KES"])
                db.add(SaleLine(file_id=f.id, sheet=r.sheet, row_no=r.row_no, row_key=r.row_key, occurrence=r.occurrence, sale_date=fd(d["Sale_Date"]),
                                invoice_no=d.get("Invoice_No"), salesperson_id=sp.id, customer_id=cu.id, region_id=rg.id if rg else None,
                                town=d.get("Town"), product_id=R.product(d["Product"]).id, quantity=D(d["Quantity_Bags"]), unit_price=D(d["Unit_Price_KES"]),
                                discount=D(d["Discount_KES"]),
                                cashback_coupons=coupons_val,
                                cashback_amount=cashback_val,
                                vat_amount=vat_amt_val,
                                net_amount=net_amt_val,
                                line_total=D(d["Line_Total_KES"]),
                                stated_total=D(d["Stated_Total_KES"]) if d.get("Stated_Total_KES") else None, price_includes_vat=d.get("Price_Includes_VAT"),
                                previous_debt=prev_debt_val,
                                payment_terms=d.get("Payment_Terms"), credit_days=d.get("Credit_Days"), remarks=d.get("Remarks"), flagged=flagged))
                if rg and not cu.region_id:
                    cu.region_id = rg.id
                if not cu.salesperson_id:
                    cu.salesperson_id = sp.id
                if prev_debt_val > 0 and (not cu.opening_debt or cu.opening_debt == 0):
                    cu.opening_debt = prev_debt_val
            elif r.sub == "expense":
                sp = R.salesperson(d.get("Salesperson_or_Employee"), r.sheet, r.row_no)
                rg = R.region(d.get("Region"), r.sheet, r.row_no)
                db.add(Expense(file_id=f.id, sheet=r.sheet, row_no=r.row_no, row_key=r.row_key, occurrence=r.occurrence, expense_date=fd(d["Expense_Date"]),
                               cost_centre=d["Cost_Centre"], salesperson_id=sp.id if sp else None, region_id=rg.id if rg else None,
                               record_type=d["Record_Type"], category=d["Category"], description=d.get("Description"), supplier=d.get("Supplier_or_Payee"),
                               product_line=d.get("Product_Line"), quantity=D(d["Quantity"]) if d.get("Quantity") else None, quantity_unit=d.get("Quantity_Unit"),
                               unit_rate=D(d["Unit_Rate_KES"]) if d.get("Unit_Rate_KES") else None, amount=D(d["Amount_KES"]),
                               payment_status=d.get("Payment_Status"), payment_method=d.get("Payment_Method"), reference_no=d.get("Reference_No"),
                               remarks=d.get("Remarks"), date_note=d.get("Date_Note"), flagged=flagged))
            elif r.sub == "payment":
                cu = R.customer(d["Customer_Name"], d.get("Customer_Code"), r.sheet, r.row_no)
                sp = R.salesperson(d.get("Salesperson"), r.sheet, r.row_no)
                db.add(Payment(file_id=f.id, sheet=r.sheet, row_no=r.row_no, row_key=r.row_key, occurrence=r.occurrence, payment_date=fd(d["Payment_Date"]),
                               customer_id=cu.id, amount=D(d["Amount_KES"]), method=d["Payment_Method"], reference_no=d.get("Reference_No"),
                               invoice_no=d.get("Invoice_No"), salesperson_id=sp.id if sp else None, deposit_account=d.get("Deposit_Account"),
                               remarks=d.get("Remarks"), flagged=flagged))
            elif r.sub == "aging":
                cu = R.customer(d["Customer_Name"], d.get("Customer_Code"), r.sheet, r.row_no)
                sp = R.salesperson(d.get("Salesperson"), r.sheet, r.row_no)
                rg = R.region(d.get("Region"), r.sheet, r.row_no)
                snap = fd(d["Snapshot_Date"])
                new = dict(current_amt=D(d["Current_Not_Due"]), d1_30=D(d["Days_1_30"]), d31_60=D(d["Days_31_60"]), d61_90=D(d["Days_61_90"]),
                           d90_plus=D(d["Days_Over_90"]), total=D(d["Total_Outstanding_KES"]))
                old = db.query(AgingRow).filter_by(snapshot_date=snap, customer_id=cu.id).first()
                if old:
                    if all(getattr(old, k) == v for k, v in new.items()):
                        r.imported = True
                        stats["skipped_existing"] += 1
                    else:
                        R.note(mk("snapshot_already_loaded", f"Snapshot {snap} for '{cu.name}' already stored with different values; not overwritten.",
                                  observed=str(new["total"]), expected=str(old.total), sheet=r.sheet, row_no=r.row_no))
                        stats["conflicts"] += 1
                    continue
                db.add(AgingRow(file_id=f.id, row_no=r.row_no, snapshot_date=snap, customer_id=cu.id, salesperson_id=sp.id if sp else None,
                                region_id=rg.id if rg else None, aging_basis=d["Aging_Basis"],
                                reported_total=D(d["Reported_Total_KES"]) if d.get("Reported_Total_KES") else None,
                                last_payment_date=fd(d["Last_Payment_Date"]) if d.get("Last_Payment_Date") else None,
                                last_payment_amount=D(d["Last_Payment_Amount_KES"]) if d.get("Last_Payment_Amount_KES") else None,
                                promise_date=fd(d["Promise_To_Pay_Date"]) if d.get("Promise_To_Pay_Date") else None,
                                promise_amount=D(d["Promise_Amount_KES"]) if d.get("Promise_Amount_KES") else None, notes=d.get("Follow_Up_Notes"), **new))
                if rg and not cu.region_id:
                    cu.region_id = rg.id
                if sp and not cu.salesperson_id:
                    cu.salesperson_id = sp.id
            elif r.sub == "terms":
                cu = R.customer(d["Customer_Name"], d.get("Customer_Code"), r.sheet, r.row_no)
                sp = R.salesperson(d.get("Salesperson"), r.sheet, r.row_no)
                rg = R.region(d.get("Region"), r.sheet, r.row_no)
                t = db.query(CreditTerms).filter_by(customer_id=cu.id).first() or CreditTerms(customer_id=cu.id, file_id=f.id, terms_days=0)
                t.terms_days, t.file_id = int(d["Credit_Terms_Days"]), f.id
                t.credit_limit = D(d["Credit_Limit_KES"]) if d.get("Credit_Limit_KES") else t.credit_limit
                t.status = d.get("Account_Status") or t.status
                t.effective_from = fd(d["Effective_From"]) if d.get("Effective_From") else t.effective_from
                db.add(t)
                if rg:
                    cu.region_id = cu.region_id or rg.id
                if sp:
                    cu.salesperson_id = cu.salesperson_id or sp.id
            r.imported = True
            stats["imported"] += 1
        for spec, _ in R.issues:
            db.add(_issue_row(f, spec))
        db.flush()
        _anomaly_check(db, f, cfg)
        pending = db.query(StagedRow).filter(StagedRow.file_id == f.id, StagedRow.status == "warning", StagedRow.imported.is_(False)).count()
        f.counts = {**f.counts, "imported": f.counts.get("imported", 0) + stats["imported"],
                    "skipped_existing": f.counts.get("skipped_existing", 0) + stats["skipped_existing"], "pending_warnings": pending,
                    "conflicts": stats["conflicts"]}
        f.status, f.committed_at = "committed", now()
        audit(db, user_id, "commit", "source_file", f.id, imported=stats["imported"], skipped=stats["skipped_existing"],
              include_warnings=include_warnings, note=note)
        db.commit()
        log.info("committed %s rows (%s skipped as already imported)", stats["imported"], stats["skipped_existing"])
    except Exception as e:
        db.rollback()
        f = db.get(SourceFile, file_id)
        f.error_message = f"Commit failed and was rolled back: {type(e).__name__}: {e}"[:1000]
        db.add(_issue_row(f, mk("job_failed", "Commit failed; no rows were imported.", observed=f"{type(e).__name__}: {str(e)[:250]}")))
        audit(db, user_id, "commit_failed", "source_file", f.id, error=type(e).__name__)
        db.commit()
        log.exception("commit failed")
        raise UploadError("commit_failed", "Commit failed and was rolled back; existing data is unchanged.", 500) from e
    return f


def _anomaly_check(db: Session, f: SourceFile, cfg: dict) -> None:
    prev = (db.query(SourceFile).filter(SourceFile.dataset == f.dataset, SourceFile.status == "committed", SourceFile.id != f.id)
            .order_by(SourceFile.committed_at.desc()).first())
    if not prev:
        return
    a, b = Decimal(f.counts.get("total_value", "0")), Decimal(prev.counts.get("total_value", "0"))
    if b > 0:
        pct = (a - b) / b * 100
        if abs(pct) > Decimal(str(cfg["anomaly_pct"])):
            db.add(_issue_row(f, mk("week_on_week_anomaly", f"Upload total {a:,.2f} is {pct:+.0f}% versus previous {f.dataset} upload (#{prev.id}) {b:,.2f}. Periods may differ in length.",
                                    observed=str(a), expected=f"within {cfg['anomaly_pct']}% of {b}")))


def batch_status(db: Session, batch: UploadBatch, cfg: dict) -> dict:
    expected = list(cfg["batch_manifest"])
    done = {x.dataset for x in batch.files if x.status == "committed"}
    missing = [e for e in expected if e not in done]
    return {"expected": expected, "committed": sorted(done), "missing": missing, "complete": not missing}
