"""Template-driven workbook reading. Schemas are configuration (TEMPLATES), not hard-coded column positions."""
import zipfile
from dataclasses import dataclass, field

from openpyxl import load_workbook

from .common import FORMULA_NO_VALUE, IssueSpec, hkey, mk

# (canonical header, kind, required, synonyms)
S = lambda name, kind="text", req=False, syn=(): (name, kind, req, tuple(hkey(x) for x in syn))  # noqa: E731

TEMPLATES: dict[str, list[dict]] = {
    "sales": [{"sub": "sales", "sheet": "Sales", "columns": [
        S("Sale_Date", "date", True, ("date", "saledate", "dateofsale")), S("Invoice_No", syn=("invoice", "invoiceno", "invoicenumber")),
        S("Salesperson", "text", True, ("salesman", "salesrep", "seller")), S("Customer_Name", "text", True, ("customer", "customername")),
        S("Customer_Code", syn=("customercode", "custcode")), S("Town"), S("Region"), S("Product", "text", True),
        S("Quantity_Bags", "decimal", True, ("quantity", "qty", "bags", "quantitybags")),
        S("Unit_Price_KES", "decimal", True, ("price", "unitprice", "unitpricekes")), S("Discount_KES", "decimal"),
        S("Cashback_Coupons", "decimal", False, ("cashbackcoupons", "coupons", "couponcount", "cashback", "coupons50", "cashbackcouponcount")),
        S("Line_Total_KES", "computed", False, ("total", "linetotal")),
        S("Price_Includes_VAT", syn=("priceincludesvat", "vat", "includevat", "hasvat")),
        S("VAT_Amount_KES", "computed", False, ("vatamount", "vatamountkes")),
        S("Previous_Debt_KES", "decimal", False, ("previousdebt", "prevdebt", "openingbalance", "priorbalance", "initialdebt", "previousdebtkes")),
        S("Payment_Terms"),
        S("Credit_Days", "decimal"), S("Remarks")]}],
    "expenses": [{"sub": "expense", "sheet": "Expenses", "columns": [
        S("Expense_Date", "date", True, ("date",)), S("Cost_Centre", "text", True, ("costcenter", "department")),
        S("Salesperson_or_Employee", syn=("salesperson", "employee")), S("Region"), S("Record_Type", "text", True),
        S("Category", "text", True), S("Description"), S("Supplier_or_Payee", syn=("supplier", "payee")),
        S("Product_Line"), S("Quantity", "decimal"), S("Quantity_Unit"), S("Unit_Rate_KES", "decimal", False, ("rate", "unitrate")),
        S("Amount_KES", "decimal", True, ("amount",)), S("Check", "computed"), S("Payment_Status"), S("Payment_Method"),
        S("Reference_No", syn=("reference", "ref")), S("Remarks")]}],
    "payments": [{"sub": "payment", "sheet": "Payments", "columns": [
        S("Payment_Date", "date", True, ("date",)), S("Customer_Name", "text", True, ("customer",)), S("Customer_Code"),
        S("Amount_KES", "decimal", True, ("amount",)), S("Payment_Method", "text", True, ("method",)),
        S("Reference_No", syn=("reference", "ref", "mpesacode")), S("Invoice_No", syn=("invoice",)), S("Salesperson"),
        S("Deposit_Account"), S("Remarks")]}],
    "credit": [
        {"sub": "aging", "sheet": "Aging_Snapshot", "columns": [
            S("Snapshot_Date", "date", True, ("date", "asat", "reportdate")), S("Customer_Name", "text", True, ("customer",)),
            S("Customer_Code"), S("Salesperson"), S("Region"), S("Current_Not_Due", "decimal", True, ("current", "notdue")),
            S("Days_1_30", "decimal", True, ("1to30", "d1_30")), S("Days_31_60", "decimal", True, ("31to60",)),
            S("Days_61_90", "decimal", True, ("61to90",)), S("Days_Over_90", "decimal", True, ("over90", "90plus")),
            S("Total_Outstanding_KES", "computed", False, ("total", "totaloutstanding")), S("Reported_Total_KES", "decimal"),
            S("Aging_Basis", "text", True), S("Last_Payment_Date", "date"), S("Last_Payment_Amount_KES", "decimal"),
            S("Promise_To_Pay_Date", "date"), S("Promise_Amount_KES", "decimal"), S("Follow_Up_Notes", syn=("notes",))]},
        {"sub": "terms", "sheet": "Customer_Credit_Terms", "columns": [
            S("Customer_Name", "text", True, ("customer",)), S("Customer_Code"), S("Salesperson"), S("Region"),
            S("Credit_Terms_Days", "decimal", True, ("terms", "creditdays")), S("Credit_Limit_KES", "decimal", False, ("creditlimit", "limit")),
            S("Account_Status"), S("Effective_From", "date")]}],
}

SKIP_SHEETS = {"readme", "lists", "example", "examples", "examplesales", "exampleaging"}


@dataclass
class RawRow:
    sub: str
    sheet: str
    row_no: int
    values: dict
    extra: list = field(default_factory=list)  # IssueSpecs attached by a parser (e.g. legacy reconciliation)


@dataclass
class ParseResult:
    rows: list[RawRow] = field(default_factory=list)
    issues: list[IssueSpec] = field(default_factory=list)
    fatal: bool = False


def detect_dataset(path: str) -> str | None:
    wb = load_workbook(path, read_only=True)
    names = {hkey(n) for n in wb.sheetnames}
    wb.close()
    for ds, specs in TEMPLATES.items():
        if any(hkey(s["sheet"]) in names for s in specs):
            return ds
    return None


def check_safe(path: str) -> list[IssueSpec]:
    """Reject macro-enabled or externally linked workbooks; verify zip integrity."""
    out = []
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            names = z.namelist()
            if bad:
                out.append(mk("unsafe_file", f"Corrupt member '{bad}' in workbook."))
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                out.append(mk("unsafe_file", "Workbook contains a VBA macro project."))
            if any("externallinks/" in n.lower() for n in names):
                out.append(mk("unsafe_file", "Workbook contains links to external workbooks."))
    except zipfile.BadZipFile:
        out.append(mk("unsafe_file", "File is not a valid .xlsx archive."))
    return out


def _find_sheet(wb, expected: str):
    exp = hkey(expected)
    for ws in wb.worksheets:
        if hkey(ws.title) == exp:
            return ws
    for ws in wb.worksheets:
        if hkey(ws.title) not in SKIP_SHEETS and exp in hkey(ws.title):
            return ws
    return None


def _map_headers(ws, columns):
    """Find the header row (within first 10 rows) matching the most columns. Returns (row_idx, {canonical: col_idx}, unknown_headers)."""
    lookup = {}
    for name, _k, _r, syn in columns:
        lookup[hkey(name)] = name
        for s in syn:
            lookup.setdefault(s, name)
    best = (0, 0, {}, [])
    for r_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=10, values_only=True), start=1):
        mapping, unknown = {}, []
        for c_idx, v in enumerate(row):
            if v is None or str(v).strip() == "":
                continue
            canon = lookup.get(hkey(v))
            if canon and canon not in mapping:
                mapping[canon] = c_idx
            elif not canon:
                unknown.append(str(v))
        if len(mapping) > best[0]:
            best = (len(mapping), r_idx, mapping, unknown)
    return best[1], best[2], best[3]


def read_template(path: str, dataset: str) -> ParseResult:
    res = ParseResult()
    res.issues += check_safe(path)
    if res.issues:
        res.fatal = True
        return res
    wb_v = load_workbook(path, data_only=True)
    wb_f = load_workbook(path)
    found_any = False
    for spec in TEMPLATES[dataset]:
        ws_v = _find_sheet(wb_v, spec["sheet"])
        if ws_v is None:
            if dataset != "credit":
                res.issues.append(mk("missing_sheet", f"Sheet '{spec['sheet']}' not found (found: {', '.join(wb_v.sheetnames)})."))
                res.fatal = True
            continue
        found_any = True
        ws_f = wb_f[ws_v.title]
        columns = spec["columns"]
        header_row, mapping, unknown = _map_headers(ws_v, columns)
        required = [c[0] for c in columns if c[2]]
        missing = [c for c in required if c not in mapping]
        if missing:
            res.issues.append(mk("missing_column", f"Sheet '{ws_v.title}' lacks required column(s): {', '.join(missing)}.",
                                 observed=", ".join(mapping) or "none recognised", expected=", ".join(required), sheet=ws_v.title))
            res.fatal = True
            continue
        if unknown:
            res.issues.append(mk("unexpected_column", f"Ignored unrecognised column(s): {', '.join(unknown[:8])}.", sheet=ws_v.title))
        kinds = {c[0]: c[1] for c in columns}
        rows_v = list(ws_v.iter_rows(min_row=header_row + 1, values_only=True))
        rows_f = list(ws_f.iter_rows(min_row=header_row + 1, values_only=True))
        for i, row in enumerate(rows_v):
            row_no = header_row + 1 + i
            vals = {}
            for canon, ci in mapping.items():
                v = row[ci] if ci < len(row) else None
                if v is None and kinds[canon] != "computed":
                    f = rows_f[i][ci] if ci < len(rows_f[i]) else None
                    if isinstance(f, str) and f.startswith("="):
                        v = FORMULA_NO_VALUE
                vals[canon] = v
            meaningful = {k: v for k, v in vals.items() if kinds[k] != "computed" and v not in (None, "")}
            if not meaningful:
                continue
            first_text = next((str(v) for v in vals.values() if isinstance(v, str) and v.strip()), "")
            if first_text.strip().lower().startswith(("total", "grand total", "subtotal")):
                res.issues.append(mk("total_row_ignored", f"Row {row_no} looks like a totals row and was skipped.", row_no=row_no, sheet=ws_v.title))
                continue
            res.rows.append(RawRow(spec["sub"], ws_v.title, row_no, vals))
    if dataset == "credit" and not found_any:
        res.issues.append(mk("missing_sheet", "Neither 'Aging_Snapshot' nor 'Customer_Credit_Terms' found."))
        res.fatal = True
    return res
