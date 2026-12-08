import io
import zipfile
from decimal import Decimal

from openpyxl import Workbook, load_workbook

from app.ingest.legacy import parse_legacy_expenses, parse_legacy_sales
from app.ingest.parsing import check_safe, read_template
from app.ingest.pipeline import commit_file, process_file, register_upload
from app.models import AgingRow, Customer, Expense, Issue, Payment, SaleLine, SourceFile, StagedRow
from tests.factory import AGING, EXPENSES, FILES, PAYMENTS, SALES, TERMS, D, build, sale, upload


def _ingest(db, dataset, content, name="f.xlsx", include_warnings=False, commit=True, parsed=None, legacy=False):
    f = register_upload(db, content, name, dataset, None, "t", None, legacy=legacy)
    f = process_file(db, f.id, parsed=parsed)
    if commit and f.status == "validated":
        f = commit_file(db, f.id, None, include_warnings=include_warnings, note="test")
    return f


def test_sales_template_imports_exact_totals(db):
    rows = [sale(D(2026, 8, 1), "Alpha", "Boxer", "Economy", 3, "650.10", "Kisii"), sale(D(2026, 8, 1), "Alpha", "Boxer", "Premium", 7, 930, "Kisii")]
    f = _ingest(db, "sales", build("sales", rows))
    assert f.status == "committed" and f.counts["imported"] == 2
    total = sum((s.line_total for s in db.query(SaleLine)), Decimal("0"))
    assert total == Decimal("1950.30") + Decimal("6510.00")
    s = db.query(SaleLine).first()
    assert (s.file_id, s.sheet, s.row_no) == (f.id, "Sales", 2)  # lineage preserved


def test_header_and_sheet_name_variations_tolerated(db):
    def mutate(wb):
        ws = wb["Sales"]
        for c in ws[1]:
            if c.value == "Quantity_Bags":
                c.value = "Qty"
            if c.value == "Unit_Price_KES":
                c.value = "unit price"
            if c.value == "Customer_Name":
                c.value = "CUSTOMER"
        ws.title = "sales"
    f = _ingest(db, "sales", build("sales", SALES[:2], sheet="Sales", mutate=mutate))
    assert f.status == "committed" and db.query(SaleLine).count() == 2


def test_material_schema_change_rejected_safely(db):
    def mutate(wb):
        ws = wb["Sales"]
        for c in ws[1]:
            if c.value == "Unit_Price_KES":
                c.value = "Rate per sack"
    f = _ingest(db, "sales", build("sales", SALES[:2], mutate=mutate))
    assert f.status == "failed" and "Unit_Price_KES" in f.error_message
    assert db.query(SaleLine).count() == 0
    assert db.query(Issue).filter_by(file_id=f.id, severity="Critical", category="missing_column").count() == 1


def test_invalid_rows_rejected_not_silently_dropped(db):
    rows = [sale(D(2026, 8, 1), "Alpha", "Boxer", "Economy", 3, 650), sale("31/02/2026", "Alpha", "Boxer", "Economy", 3, 650),
            sale(D(2026, 8, 2), "Alpha", "Boxer", "Economy", 0, 650), sale(D(2026, 8, 2), "Alpha", "Boxer", "Gold", 1, 650),
            sale(D(2026, 8, 2), None, "Boxer", "Economy", 1, 650), sale(D(2026, 8, 2), "Alpha", "Boxer", "Economy", "many", 650)]
    f = _ingest(db, "sales", build("sales", rows))
    assert f.counts["accepted"] == 1 and f.counts["rejected"] == 5
    cats = {i.category for i in db.query(Issue).filter_by(file_id=f.id)}
    assert {"invalid_date", "nonpositive_quantity", "unmapped_product", "missing_required_field", "invalid_number"} <= cats
    assert db.query(StagedRow).filter_by(file_id=f.id, status="rejected").count() == 5  # preserved for review
    assert db.query(SaleLine).count() == 1


def test_wrong_line_total_flagged_and_needs_approval(db):
    rows = [sale(D(2026, 8, 1), "Alpha", "Boxer", "Economy", 10, 650, Line_Total_KES=7000)]
    f = _ingest(db, "sales", build("sales", rows))
    assert f.counts["warning"] == 1 and db.query(SaleLine).count() == 0           # not imported without approval
    assert db.query(Issue).filter_by(category="line_total_mismatch", severity="High").count() == 1
    f = commit_file(db, f.id, None, include_warnings=True, note="confirmed with finance")
    line = db.query(SaleLine).one()
    assert line.line_total == Decimal("6500.00") and line.stated_total == Decimal("7000.00") and line.flagged   # recomputed + original kept


def test_idempotent_reimport_and_exact_file_dedupe(db, client, admin):
    content = build("sales", SALES)
    f1 = _ingest(db, "sales", content)
    n = db.query(SaleLine).count()
    assert n == len(SALES)
    # exact same bytes -> blocked by hash
    r = upload(client, admin, "sales", content)
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_file"
    # same business rows in a DIFFERENT file (extra remark changes the hash): rows are skipped, not doubled
    rows2 = [dict(s, Remarks="resent") for s in SALES]
    f2 = _ingest(db, "sales", build("sales", rows2))
    assert db.query(SaleLine).count() == n and f2.counts["skipped_existing"] == len(SALES) and f2.counts["imported"] == 0
    # overlapping weekly file: old rows skipped, new row added
    f3 = _ingest(db, "sales", build("sales", SALES + [sale(D(2026, 9, 1), "Alpha Hardware Kisii", "Benjamin", "Economy", 5, 650)]))
    assert db.query(SaleLine).count() == n + 1 and f3.counts["imported"] == 1


def test_in_file_duplicates_flagged_but_kept(db):
    r = sale(D(2026, 8, 1), "Alpha", "Boxer", "Premium", 320, 930)
    f = _ingest(db, "sales", build("sales", [r, dict(r)]), include_warnings=True)
    assert db.query(Issue).filter_by(category="possible_duplicate_row").count() == 1
    assert db.query(SaleLine).count() == 2                                         # never auto-deleted


def test_expense_classification_and_review(db):
    rows = EXPENSES + [{"Expense_Date": D(2026, 8, 21), "Cost_Centre": "Godown", "Record_Type": "Misc stuff", "Category": "Mystery", "Amount_KES": 900}]
    f = _ingest(db, "expenses", build("expenses", rows), include_warnings=True)
    assert db.query(Issue).filter_by(category="unknown_record_type").count() == 1
    assert db.query(Expense).count() == len(rows)
    assert db.query(Issue).filter_by(category="missing_reference").count() == 1     # 12,000 transport without a reference


def test_qty_rate_amount_mismatch_flagged(db):
    rows = [{"Expense_Date": D(2026, 8, 1), "Cost_Centre": "Godown", "Record_Type": "Production labour", "Category": "Labour", "Quantity": 7, "Unit_Rate_KES": 185, "Amount_KES": 1300}]
    _ingest(db, "expenses", build("expenses", rows))
    assert db.query(Issue).filter_by(category="qty_rate_amount_mismatch").count() == 1


def test_payments_and_unallocated(db):
    rows = PAYMENTS + [{"Payment_Date": D(2026, 8, 30), "Amount_KES": 5, "Payment_Method": "Cash"}]    # no customer
    f = _ingest(db, "payments", build("payments", rows))
    assert f.counts["rejected"] == 1 and db.query(Issue).filter_by(category="payment_no_customer").count() == 1
    assert db.query(Payment).count() == len(PAYMENTS)


def test_aging_snapshots_are_not_added_together(db):
    f = _ingest(db, "credit", build("credit", AGING, terms=TERMS))
    assert f.counts["imported"] == len(AGING) + len(TERMS)
    rows = db.query(AgingRow).all()
    assert len(rows) == 6 and sum(r.total for r in rows if r.snapshot_date == D(2026, 8, 31)) == Decimal("207000.00")
    assert db.query(Customer).count() == 3


def test_aging_duplicate_customer_and_total_mismatch(db):
    rows = [dict(AGING[0]), dict(AGING[0]), dict(AGING[1], Reported_Total_KES=70000)]
    f = _ingest(db, "credit", build("credit", rows), include_warnings=True)
    assert db.query(Issue).filter_by(category="duplicate_snapshot_row").count() == 1
    assert db.query(Issue).filter_by(category="aging_total_mismatch").count() == 1
    assert db.query(AgingRow).count() == 2                                        # duplicate not summed or stored


def test_conflicting_snapshot_not_overwritten(db):
    _ingest(db, "credit", build("credit", AGING[:1]))
    changed = [dict(AGING[0], Days_1_30=1)]
    f = _ingest(db, "credit", build("credit", changed))
    assert db.query(Issue).filter_by(category="snapshot_already_loaded", severity="High").count() == 1
    assert db.query(AgingRow).one().d1_30 == Decimal("40000.00")


def test_failed_commit_rolls_back_completely(db, monkeypatch):
    f = register_upload(db, build("sales", SALES), "s.xlsx", "sales", None, "t", None)
    f = process_file(db, f.id)
    from app.ingest import entities
    original, calls = entities.Resolver.customer, {"n": 0}
    def boom(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 4:
            raise RuntimeError("disk full")
        return original(self, *a, **k)
    monkeypatch.setattr(entities.Resolver, "customer", boom)
    try:
        commit_file(db, f.id, None)
        assert False, "expected failure"
    except Exception as e:
        assert getattr(e, "code", "") == "commit_failed"
    db.expire_all()
    assert db.query(SaleLine).count() == 0 and db.query(Customer).count() == 0     # nothing half-committed
    f = db.get(SourceFile, f.id)
    assert f.status == "validated" and "rolled back" in f.error_message
    assert db.query(Issue).filter_by(category="job_failed").count() == 1
    monkeypatch.setattr(entities.Resolver, "customer", original)
    f = commit_file(db, f.id, None)                                                  # safe retry succeeds
    assert db.query(SaleLine).count() == len(SALES)


def test_similar_customer_names_flagged_not_merged(db):
    rows = [sale(D(2026, 8, 1), "Kibosua Glassmart", "Boxer", "Economy", 5, 650), sale(D(2026, 8, 2), "KIBOSUA  GLASS MART", "Boxer", "Economy", 5, 650),
            sale(D(2026, 8, 3), "Kibosua Glassmart", "Boxer", "Economy", 5, 650)]
    _ingest(db, "sales", build("sales", rows))
    assert db.query(Customer).count() == 2                                           # NOT merged automatically
    assert db.query(Issue).filter_by(category="possible_duplicate_customer", severity="High").count() == 1
    assert db.query(Customer).filter_by(needs_review=True).count() == 2


def test_unsafe_workbooks_rejected(db, tmp_path):
    good = build("sales", SALES[:1])
    p = tmp_path / "macro.xlsx"
    with zipfile.ZipFile(io.BytesIO(good)) as zin, zipfile.ZipFile(p, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, zin.read(n))
        zout.writestr("xl/vbaProject.bin", b"x")
    assert check_safe(str(p))[0].category == "unsafe_file"
    from app.ingest.pipeline import UploadError
    for name, content in (("a.xls", good), ("a.xlsx", b"not a zip at all, just text" * 10)):
        try:
            register_upload(db, content, name, "sales", None, "t", None)
            assert False
        except UploadError as e:
            assert e.code in ("bad_extension", "not_xlsx")
    try:
        register_upload(db, p.read_bytes(), "macro.xlsx", "sales", None, "t", None)
        assert False
    except UploadError as e:
        assert e.code == "unsafe_file"


def test_formula_without_value_is_flagged(db):
    def mutate(wb):
        wb["Expenses"]["M2"] = "=600+600"          # typed formula, never calculated by Excel
    rows = [{"Expense_Date": D(2026, 8, 1), "Cost_Centre": "Godown", "Record_Type": "Operating expense", "Category": "Labour"}]
    f = _ingest(db, "expenses", build("expenses", rows, mutate=mutate))
    assert f.counts["rejected"] == 1 and db.query(Issue).filter_by(category="formula_without_value").count() == 1


# ---------------------------------------------------------------- legacy layout (synthetic stand-ins for the August workbooks)
def _legacy_sales(tmp_path):
    wb = Workbook()
    cons = wb.active
    cons.title = "Sales data"
    cons.append(["", "Customer", "", "INTERNAL", "PRICE", "", "PREMIUM", "PRICE", "", "TOTAL", "Date & Time"])
    for name in ("BENJAMIN", "BOXER"):
        wb.create_sheet(name)
    wb["BENJAMIN"].append(["BENJAMIN SALES"])
    wb["BENJAMIN"].append(["", "Customer", "INTERNAL", "PRICE", "TOTAL", "Date & Time"])
    wb["BENJAMIN"].append([1, "Alpha One", 10, 650, 6500, "Mon, Aug 3, 2026 12:00 AM"])
    wb["BOXER"].append(["BOXER SALES"])
    wb["BOXER"].append(["", "Customer", "INTERNAL", "PRICE", "", "PREMIUM", "PRICE", "", "TOTAL", "Date & Time"])
    wb["BOXER"].append([1, "Beta Two", 5, 650, 3250, 0, None, 0, 3250, "Tue, Aug 4, 2026 12:00 AM"])
    wb["BOXER"].append([2, "EXCEL HARDWARE", 54, 650, 35100, 20, 900, 27000, 62100, "Wed, Aug 5, 2026 12:00 AM"])   # stated total is wrong AND absent from consolidated
    cons.append([1, "Alpha One", "BEN", 10, 650, 6500, 0, None, 0, 6500, "Mon, Aug 3, 2026 12:00 AM"])
    cons.append([2, "Beta Two", "BOXER", 5, 650, 3250, 0, None, 0, 3250, "Tue, Aug 4, 2026 12:00 AM"])
    cons.append(["", "", "", "", "", "", "", "", "", 9750, ""])
    p = tmp_path / "legacy_sales.xlsx"
    wb.save(p)
    return str(p)


def test_legacy_consolidated_reconciliation(db, tmp_path):
    path = _legacy_sales(tmp_path)
    parsed = parse_legacy_sales(path)
    assert {i.category for i in parsed.issues} == {"consolidated_total_mismatch"}
    f = _ingest(db, "sales", open(path, "rb").read(), parsed=parsed, legacy=True, include_warnings=True)
    # the consolidated sheet is reconciliation-only: its 2 rows were NOT added as transactions
    assert db.query(SaleLine).count() == 4                                   # 1 + 1 + (Economy + Premium of Excel Hardware)
    cats = {i.category for i in db.query(Issue)}
    assert {"row_total_mismatch", "consolidated_missing", "consolidated_total_mismatch"} <= cats
    issue = db.query(Issue).filter_by(category="consolidated_total_mismatch").one()
    assert "62,100.00" in issue.explanation                                  # 71,850 - 9,750 difference reported
    eh = db.query(SaleLine).join(Customer).filter(Customer.name == "EXCEL HARDWARE").all()
    assert sum(s.line_total for s in eh) == Decimal("53100.00")              # recomputed; the stated 62,100 is flagged, not trusted or silently fixed
    assert db.query(SaleLine).join(Customer).filter(Customer.name == "Alpha One").one().line_total == Decimal("6500.00")


def test_legacy_expense_date_swap_flagged(db, tmp_path):
    import datetime as dt
    wb = Workbook()
    ws = wb.active
    ws.append(["TITLE"])
    ws.append(["Date", "Expence", "", "economy", "quantity", "", "premium", "quantity", ""])
    ws.append([dt.datetime(2026, 4, 8), "loading", 1500])                       # Excel misread typed 4/8 as 8 April
    ws.append(["13/8/2026", "WHITE CEMENT", 70000])
    ws.append(["14/8/2026", "labour production", None, 185, 7, None, 160, 7])
    p = tmp_path / "exp.xlsx"
    wb.save(p)
    f = _ingest(db, "expenses", p.read_bytes(), parsed=parse_legacy_expenses(str(p)), legacy=True, include_warnings=True)
    swapped = db.query(Expense).filter_by(category="Loading").one()
    assert swapped.expense_date == dt.date(2026, 8, 4) and "swapped" in swapped.date_note
    assert db.query(Issue).filter_by(category="date_swap_corrected").count() == 1
    assert db.query(Expense).filter_by(category="White cement").one().record_type == "Raw material purchase"
    prod = db.query(Expense).filter_by(record_type="Production labour").all()
    assert len(prod) == 2 and sum(e.amount for e in prod) == Decimal("2415.00")
    assert db.query(Issue).filter_by(category="amount_derived").count() == 2


def test_sales_vat_cashback_and_backlog_debt_ingestion(db):
    cust_name = "Zeta Hardware Kisii"
    rows = [
        sale(D(2026, 8, 5), cust_name, "Benjamin", "Economy", 10, 650, "Kisii",
             Cashback_Coupons=2, Price_Includes_VAT="Yes", Previous_Debt_KES=25000),
        sale(D(2026, 8, 10), cust_name, "Benjamin", "Economy", 5, 700, "Kisii",
             Cashback_Coupons=0, Price_Includes_VAT="No", Previous_Debt_KES=0),
    ]
    f = _ingest(db, "sales", build("sales", rows))
    assert f.status == "committed"
    lines = db.query(SaleLine).filter(SaleLine.file_id == f.id).order_by(SaleLine.sale_date).all()
    assert len(lines) == 2

    # Row 1: 10 * 650 = 6500 gross. 2 coupons = 100 cashback. Line total = 6400.
    # Price includes VAT -> 16% extracted = 6400 * 16 / 116 = 882.76, net = 5517.24.
    l1 = lines[0]
    assert l1.cashback_coupons == 2
    assert l1.cashback_amount == Decimal("100.00")
    assert l1.line_total == Decimal("6400.00")
    assert l1.vat_amount == Decimal("882.76")
    assert l1.net_amount == Decimal("5517.24")
    assert l1.previous_debt == Decimal("25000.00")

    # Row 2: 5 * 700 = 3500. 0 coupons. Price does not include VAT -> VAT = 0, net = 3500.
    l2 = lines[1]
    assert l2.cashback_coupons == 0
    assert l2.cashback_amount == Decimal("0.00")
    assert l2.line_total == Decimal("3500.00")
    assert l2.vat_amount == Decimal("0.00")
    assert l2.net_amount == Decimal("3500.00")
    assert l2.previous_debt == Decimal("0.00")

    # Customer opening debt was set on first row and debt accrues on second row
    customer = db.query(Customer).filter_by(name=cust_name).one()
    assert customer.opening_debt == Decimal("25000.00")

