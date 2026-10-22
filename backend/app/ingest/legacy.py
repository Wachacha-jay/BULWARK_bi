"""One-time importers for the pre-template workbooks (August 2026 layout). They emit the same RawRow objects as the template reader,
so rows pass through identical validation, staging, review and commit. Anything inferred is flagged, never silent."""
import datetime as dt
from collections import Counter
from decimal import Decimal

from openpyxl import load_workbook

from .common import FORMULA_NO_VALUE, hkey, mk, norm_key, parse_date, parse_decimal
from .parsing import ParseResult, RawRow


def _num(v):
    try:
        return parse_decimal(v)
    except ValueError:
        return None


def _col(header_row, *names, start=0):
    for i, v in enumerate(header_row):
        if i >= start and hkey(v) in names:
            return i
    return None


def parse_legacy_sales(path: str) -> ParseResult:
    res = ParseResult()
    wb = load_workbook(path, data_only=True)
    consolidated, details = None, []
    for ws in wb.worksheets:
        if hkey(ws.title) in ("salesdata", "consolidated", "allsales"):
            consolidated = ws
        else:
            details.append(ws)
    if not details:
        res.issues.append(mk("missing_sheet", "No salesperson sheets found in legacy sales workbook."))
        res.fatal = True
        return res
    detail_keys: Counter = Counter()
    detail_rowref: dict = {}
    detail_total = Decimal("0")
    for ws in details:
        hdr_i = next((i for i, r in enumerate(ws.iter_rows(min_row=1, max_row=6, values_only=True), start=1)
                      if _col(r, "customer") is not None and _col(r, "datetime") is not None), None)
        if hdr_i is None:
            res.issues.append(mk("unparsed_row", f"Sheet '{ws.title}' has no recognisable header row; skipped.", sheet=ws.title))
            continue
        hdr = list(next(ws.iter_rows(min_row=hdr_i, max_row=hdr_i, values_only=True)))
        c_cust, c_int, c_prem = _col(hdr, "customer"), _col(hdr, "internal"), _col(hdr, "premium")
        c_tot, c_date = _col(hdr, "total"), _col(hdr, "datetime")
        c_ip = _col(hdr, "price", start=c_int + 1) if c_int is not None else None
        c_pp = _col(hdr, "price", start=c_prem + 1) if c_prem is not None else None
        person = ws.title.strip().title()
        for r_no, row in enumerate(ws.iter_rows(min_row=hdr_i + 1, values_only=True), start=hdr_i + 1):
            cust = row[c_cust] if c_cust is not None else None
            if not cust or not str(cust).strip() or str(cust).strip().lower().startswith("total"):
                continue
            iq = _num(row[c_int]) if c_int is not None else None
            ip = _num(row[c_ip]) if c_ip is not None else None
            pq = _num(row[c_prem]) if c_prem is not None else None
            pp = _num(row[c_pp]) if c_pp is not None else None
            stated = _num(row[c_tot]) if c_tot is not None else None
            date_raw = row[c_date]
            computed = (iq or 0) * (ip or 0) + (pq or 0) * (pp or 0)
            extra = []
            if stated is not None and abs(stated - computed) > Decimal("0.01"):
                extra.append(mk("row_total_mismatch", f"Row total {stated:,.2f} differs from recalculated {computed:,.2f} (difference {stated - computed:,.2f}).",
                                observed=stated, expected=computed, row_no=r_no, sheet=ws.title, column="TOTAL"))
            base = {"Sale_Date": date_raw, "Salesperson": person, "Customer_Name": str(cust)}
            lines = []
            if iq and iq > 0:
                lines.append({**base, "Product": "Economy", "Quantity_Bags": iq, "Unit_Price_KES": ip})
            if pq and pq > 0:
                lines.append({**base, "Product": "Premium", "Quantity_Bags": pq, "Unit_Price_KES": pp})
            if not lines:
                lines.append({**base, "Product": "Economy", "Quantity_Bags": iq or 0, "Unit_Price_KES": ip})
            for ln in lines:
                res.rows.append(RawRow("sales", ws.title, r_no, ln, extra=list(extra)))
            d, _f, _e = parse_date(date_raw)
            k = (norm_key(cust), d, iq or Decimal(0), pq or Decimal(0))
            detail_keys[k] += 1
            detail_rowref.setdefault(k, []).append((ws.title, r_no, stated))
            detail_total += stated if stated is not None else computed
    if consolidated is not None:
        hdr = list(next(consolidated.iter_rows(min_row=1, max_row=1, values_only=True)))
        c_cust, c_int, c_prem = _col(hdr, "customer"), _col(hdr, "internal"), _col(hdr, "premium")
        c_tot, c_date = _col(hdr, "total"), _col(hdr, "datetime")
        cons_keys: Counter = Counter()
        cons_ref: dict = {}
        cons_total = Decimal("0")
        for r_no, row in enumerate(consolidated.iter_rows(min_row=2, values_only=True), start=2):
            cust = row[c_cust]
            if not cust or not str(cust).strip():
                continue  # grand-total row has no customer
            d, _f, _e = parse_date(row[c_date])
            k = (norm_key(cust), d, _num(row[c_int]) or Decimal(0), _num(row[c_prem]) or Decimal(0))
            cons_keys[k] += 1
            cons_ref.setdefault(k, []).append(r_no)
            cons_total += _num(row[c_tot]) or Decimal(0)
        missing = detail_keys - cons_keys
        extra_c = cons_keys - detail_keys
        for k, n in missing.items():
            for sheet, r_no, stated in detail_rowref[k][-n:]:
                for rr in res.rows:
                    if rr.sheet == sheet and rr.row_no == r_no:
                        rr.extra.append(mk("consolidated_missing", f"Row {r_no} of '{sheet}' ({k[0]}, {k[1]}) is not in the consolidated sheet "
                                           f"(value {stated:,.2f}).", observed="absent", expected="present", row_no=r_no, sheet=sheet))
        for k, n in extra_c.items():
            res.issues.append(mk("consolidated_extra", f"Consolidated row(s) {cons_ref[k]} ({k[0]}, {k[1]}) have no matching detail row.", sheet=consolidated.title))
        if abs(cons_total - detail_total) > Decimal("0.01"):
            res.issues.append(mk("consolidated_total_mismatch",
                                 f"Detail sheets total {detail_total:,.2f}; consolidated sheet totals {cons_total:,.2f}; difference {detail_total - cons_total:,.2f}. "
                                 "The consolidated sheet was used for reconciliation only and was not imported.", observed=cons_total, expected=detail_total,
                                 sheet=consolidated.title))
    return res


_CAT = [("whitecement", "Raw material purchase", "White cement"), ("offloading", "Distribution & transport", "Offloading"),
        ("loading", "Distribution & transport", "Loading"), ("driver", "Distribution & transport", "Driver"),
        ("transport", "Distribution & transport", "Transport"), ("fuel", "Distribution & transport", "Fuel"),
        ("water", "Operating expense", "Water & utilities"), ("packing", "Operating expense", "Packing"),
        ("labour", "Operating expense", "Labour")]


def _classify(text: str):
    k = hkey(text)
    for frag, rtype, cat in _CAT:
        if frag in k:
            return rtype, cat
    return "Other", "Other"


def parse_legacy_expenses(path: str, swap_datetime_cells: bool = True) -> ParseResult:
    res = ParseResult()
    wv, wf = load_workbook(path, data_only=True), load_workbook(path)
    ws, wsf = wv.worksheets[0], wf.worksheets[0]
    hdr = [hkey(v) for v in next(ws.iter_rows(min_row=2, max_row=2, values_only=True))]
    if not hdr or hdr[0] != "date" or not hdr[1].startswith("expen"):
        res.issues.append(mk("missing_column", "Legacy expenses sheet must have 'Date' and 'Expence' headers in row 2.", sheet=ws.title))
        res.fatal = True
        return res
    for r_no, (row, frow) in enumerate(zip(ws.iter_rows(min_row=3, values_only=True), wsf.iter_rows(min_row=3, values_only=True)), start=3):
        row, frow = list(row) + [None] * 9, list(frow) + [None] * 9
        if not any(v not in (None, "") for v in row[:9]):
            continue
        date_raw, text = row[0], row[1]
        extra, note = [], None
        if isinstance(date_raw, dt.datetime):
            d = date_raw.date()
            if swap_datetime_cells and d.day <= 12 and d.month != d.day:
                fixed = dt.date(d.year, d.day, d.month)
                note = f"Stored as {d.isoformat()}; day/month assumed swapped -> {fixed.isoformat()}"
                extra.append(mk("date_swap_corrected", f"Date stored as {d:%d-%b-%Y}; treated as {fixed:%d-%b-%Y} because other dates in this file are typed day/month.",
                                observed=d.isoformat(), expected=fixed.isoformat(), row_no=r_no, sheet=ws.title, column="Date"))
                date_raw = fixed
        base = {"Expense_Date": date_raw, "Cost_Centre": "Godown", "Date_Note": note}
        amount = row[2]
        if amount is None and isinstance(frow[2], str) and frow[2].startswith("="):
            amount = FORMULA_NO_VALUE
        rate_lines = [("Economy", _num(row[3]), _num(row[4])), ("Premium", _num(row[6]), _num(row[7]))]
        has_rate = any(r and q for _p, r, q in rate_lines)
        if has_rate and amount is None:
            for prod, rate, qty in rate_lines:
                if rate and qty:
                    res.rows.append(RawRow("expense", ws.title, r_no, {
                        **base, "Record_Type": "Production labour", "Category": "Labour", "Description": f"{str(text).strip()} ({prod})",
                        "Product_Line": prod, "Quantity": qty, "Quantity_Unit": "Unspecified", "Unit_Rate_KES": rate, "Amount_KES": rate * qty},
                        extra=extra + [mk("amount_derived", f"Amount {rate * qty:,.2f} derived as rate {rate} x quantity {qty}; what the quantity counts is unconfirmed.",
                                          row_no=r_no, sheet=ws.title)]))
            continue
        rtype, cat = _classify(str(text))
        res.rows.append(RawRow("expense", ws.title, r_no, {**base, "Record_Type": rtype, "Category": cat, "Description": str(text).strip(),
                                                           "Amount_KES": amount}, extra=extra))
    return res
