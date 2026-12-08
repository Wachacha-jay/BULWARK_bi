"""Row-level validation. Never repairs silently: every deviation becomes an IssueSpec attached to the row."""
from dataclasses import dataclass, field
from decimal import Decimal

from .common import (FORMULA_NO_VALUE, IssueSpec, clean_text, hkey, mk, norm_key, parse_date, parse_decimal)
from .parsing import RawRow


@dataclass
class RowResult:
    status: str
    clean: dict
    issues: list[IssueSpec] = field(default_factory=list)


class RC:
    def __init__(self, raw: RawRow, cfg: dict):
        self.raw, self.cfg, self.issues, self.reject, self.clean = raw, cfg, [], False, {}

    def _add(self, cat, msg, col=None, observed=None, expected=None, reject=False, severity=None):
        self.issues.append(mk(cat, msg, observed=observed, expected=expected, row_no=self.raw.row_no, sheet=self.raw.sheet,
                              column=col, severity=severity))
        if reject:
            self.reject = True

    def val(self, col):
        v = self.raw.values.get(col)
        if v == FORMULA_NO_VALUE:
            return FORMULA_NO_VALUE
        return v

    def text(self, col, required=False):
        v = self.val(col)
        if v == FORMULA_NO_VALUE:
            self._add("formula_without_value", f"{col} holds a formula with no calculated value.", col, reject=required)
            v = None
        t = clean_text(v)
        if required and not t:
            self._add("missing_required_field", f"{col} is required.", col, reject=True)
        self.clean[col] = t
        return t

    def date(self, col, required=True):
        v = self.val(col)
        if v == FORMULA_NO_VALUE:
            self._add("formula_without_value", f"{col} holds a formula with no calculated value.", col, reject=required)
            self.clean[col] = None
            return None
        d, flag, err = parse_date(v)
        if err == "missing":
            if required:
                self._add("missing_required_field", f"{col} is required.", col, reject=True)
        elif err:
            self._add("invalid_date", f"{col}: {err}.", col, observed=v, reject=True)
        elif flag:
            self._add("ambiguous_date", f"{col} '{v}' could be read as day/month or month/day (read as day/month).", col, observed=v,
                      expected="a real Excel date")
        self.clean[col] = d.isoformat() if d else None
        return d

    def dec(self, col, required=False, positive=False, nonneg=False):
        v = self.val(col)
        if v == FORMULA_NO_VALUE:
            self._add("formula_without_value", f"{col} holds a formula with no calculated value.", col, reject=required)
            self.clean[col] = None
            return None
        try:
            d = parse_decimal(v)
        except ValueError as e:
            self._add("invalid_number", f"{col}: {e}.", col, observed=v, reject=True)
            self.clean[col] = None
            return None
        if d is None:
            if required:
                self._add("missing_required_field", f"{col} is required.", col, reject=True)
        elif positive and d <= 0:
            cat = {"Quantity_Bags": "nonpositive_quantity", "Unit_Price_KES": "nonpositive_price"}.get(col, "negative_amount")
            self._add(cat, f"{col} must be greater than zero.", col, observed=d, expected="> 0", reject=True)
        elif nonneg and d < 0:
            self._add("negative_amount", f"{col} must not be negative.", col, observed=d, expected=">= 0", reject=True)
        self.clean[col] = None if d is None else str(d)
        return d

    def result(self) -> RowResult:
        if self.reject:
            status = "rejected"
        elif any(i.severity in ("Medium", "High", "Critical") for i in self.issues):
            status = "warning"
        else:
            status = "accepted"
        return RowResult(status, self.clean, self.issues)


def _alias(cfg, mapping_key, name):
    if not name:
        return name
    return cfg.get(mapping_key, {}).get(norm_key(name), name)


def validate_sales(raw: RawRow, cfg: dict) -> RowResult:
    c = RC(raw, cfg)
    c.date("Sale_Date")
    sp = c.text("Salesperson", True)
    c.clean["Salesperson"] = _alias(cfg, "salesperson_aliases", sp)
    c.text("Customer_Name", True)
    for col in ("Invoice_No", "Customer_Code", "Town", "Region", "Remarks"):
        c.text(col)
    prod = c.text("Product", True)
    if prod:
        mapped = cfg["product_aliases"].get(hkey(prod))
        if mapped:
            c.clean["Product"] = mapped
        else:
            c._add("unmapped_product", f"Product '{prod}' is not Economy or Premium.", "Product", observed=prod, expected="Economy | Premium", reject=True)
    qty = c.dec("Quantity_Bags", True, positive=True)
    price = c.dec("Unit_Price_KES", True, positive=True)
    disc = c.dec("Discount_KES", nonneg=True) or Decimal("0.00")
    c.clean["Discount_KES"] = str(disc)
    coupons = c.dec("Cashback_Coupons", nonneg=True) or Decimal("0")
    coupon_count = int(coupons)
    cashback_kes = (Decimal(coupon_count) * Decimal("50.00")).quantize(Decimal("0.01"))
    c.clean["Cashback_Coupons"] = coupon_count
    c.clean["Cashback_KES"] = str(cashback_kes)

    prev_debt = c.dec("Previous_Debt_KES", nonneg=True) or Decimal("0.00")
    c.clean["Previous_Debt_KES"] = str(prev_debt)

    vat = c.text("Price_Includes_VAT")
    vat_norm = {"yes": "Yes", "y": "Yes", "no": "No", "n": "No"}.get((vat or "").lower())
    c.clean["Price_Includes_VAT"] = vat_norm

    if qty is not None and price is not None:
        gross = (qty * price).quantize(Decimal("0.01"))
        total = (gross - disc - cashback_kes).quantize(Decimal("0.01"))
        if total <= 0:
            c._add("negative_amount", "Discount and cashback coupon deductions exceed or equal the gross line value.", "Discount_KES", observed=str(disc + cashback_kes), expected=f"< {gross}", reject=True)
        c.clean["Line_Total_KES"] = str(total)
        try:
            stated = parse_decimal(raw.values.get("Line_Total_KES"))
        except ValueError:
            stated = None
        if stated is not None:
            c.clean["Stated_Total_KES"] = str(stated)
            if abs(stated - total) > Decimal("0.01"):
                c._add("line_total_mismatch", f"Stated line total {stated} differs from computed total = {total}.",
                       "Line_Total_KES", observed=stated, expected=total)

        if vat_norm == "Yes":
            # Price includes 16% VAT: extract 16% VAT (total * 16 / 116)
            vat_amt = (total * Decimal("16") / Decimal("116")).quantize(Decimal("0.01"))
            net_amt = (total - vat_amt).quantize(Decimal("0.01"))
        else:
            vat_amt = Decimal("0.00")
            net_amt = total
        c.clean["VAT_Amount_KES"] = str(vat_amt)
        c.clean["Net_Amount_KES"] = str(net_amt)

    terms = c.text("Payment_Terms")
    c.clean["Payment_Terms"] = {"cash": "Cash", "credit": "Credit"}.get((terms or "").lower())
    cd = c.dec("Credit_Days", nonneg=True)
    c.clean["Credit_Days"] = None if cd is None else int(cd)
    return c.result()


def validate_expense(raw: RawRow, cfg: dict) -> RowResult:
    c = RC(raw, cfg)
    c.date("Expense_Date")
    cc = c.text("Cost_Centre", True)
    cc_map = {hkey(x): x for x in cfg["cost_centres"]}
    if cc:
        if hkey(cc) in cc_map:
            c.clean["Cost_Centre"] = cc_map[hkey(cc)]
        else:
            c._add("unmapped_value", f"Cost centre '{cc}' is not in the controlled list.", "Cost_Centre", observed=cc, expected=", ".join(cfg["cost_centres"]))
    sp = c.text("Salesperson_or_Employee")
    c.clean["Salesperson_or_Employee"] = _alias(cfg, "salesperson_aliases", sp)
    c.text("Region")
    rt = c.text("Record_Type", True)
    rt_map = {hkey(k): k for k in cfg["record_types"]}
    if rt:
        if hkey(rt) in rt_map:
            c.clean["Record_Type"] = rt_map[hkey(rt)]
        else:
            c._add("unknown_record_type", f"Record type '{rt}' is not configured; it will not count as an expense until classified.",
                   "Record_Type", observed=rt, expected=", ".join(cfg["record_types"]))
    if c.text("Category", True) and c.clean["Record_Type"] == "Other":
        c._add("unknown_record_type", "Record type 'Other' needs classification by Finance.", "Record_Type", observed="Other")
    for col in ("Description", "Supplier_or_Payee", "Quantity_Unit", "Payment_Status", "Payment_Method", "Reference_No", "Remarks", "Date_Note"):
        c.text(col)
    pl = c.text("Product_Line")
    c.clean["Product_Line"] = {"economy": "Economy", "premium": "Premium", "both": "Both", "na": "NA", "n/a": "NA"}.get((pl or "").lower(), pl)
    qty = c.dec("Quantity", nonneg=True)
    rate = c.dec("Unit_Rate_KES", nonneg=True)
    amt = c.dec("Amount_KES", True, positive=True)
    if qty is not None and rate is not None and amt is not None and abs(qty * rate - amt) > Decimal("0.01"):
        c._add("qty_rate_amount_mismatch", f"Quantity {qty} x rate {rate} = {qty * rate}, but amount is {amt}.", "Amount_KES",
               observed=amt, expected=qty * rate)
    if cc and sp is None and c.clean["Cost_Centre"] == "Salesperson":
        c._add("salesperson_missing_for_cost_centre", "Cost centre is Salesperson but no salesperson was entered.", "Salesperson_or_Employee")
    if amt is not None and amt >= Decimal(str(cfg["doc_threshold_kes"])) and not c.clean["Reference_No"]:
        c._add("missing_reference", f"Amount {amt} has no reference/receipt number.", "Reference_No", observed=amt)
    return c.result()


def validate_payment(raw: RawRow, cfg: dict) -> RowResult:
    c = RC(raw, cfg)
    c.date("Payment_Date")
    cust = c.text("Customer_Name")
    if not cust:
        c.issues = [i for i in c.issues if i.category != "missing_required_field" or i.column != "Customer_Name"]
        c._add("payment_no_customer", "Payment has no customer name.", "Customer_Name", reject=True)
    for col in ("Customer_Code", "Reference_No", "Invoice_No", "Deposit_Account", "Remarks"):
        c.text(col)
    c.clean["Salesperson"] = _alias(cfg, "salesperson_aliases", c.text("Salesperson"))
    c.dec("Amount_KES", True, positive=True)
    m = c.text("Payment_Method", True)
    mm = {hkey(x): x for x in cfg["payment_methods"]}
    if m:
        if hkey(m) in mm:
            c.clean["Payment_Method"] = mm[hkey(m)]
        else:
            c._add("unmapped_value", f"Payment method '{m}' is not in the controlled list.", "Payment_Method", observed=m)
    if not c.clean["Reference_No"]:
        c._add("missing_reference", "Payment has no reference (M-Pesa code, cheque no. or receipt).", "Reference_No")
    return c.result()


BASES = {"pastduedate": "Past due date", "duedate": "Past due date", "invoicedate": "Invoice date"}


def validate_aging(raw: RawRow, cfg: dict) -> RowResult:
    c = RC(raw, cfg)
    c.date("Snapshot_Date")
    c.text("Customer_Name", True)
    c.text("Customer_Code")
    c.clean["Salesperson"] = _alias(cfg, "salesperson_aliases", c.text("Salesperson"))
    c.text("Region")
    buckets = {}
    for col in ("Current_Not_Due", "Days_1_30", "Days_31_60", "Days_61_90", "Days_Over_90"):
        d = c.dec(col, True)
        buckets[col] = d
        if d is not None and d < 0:
            c._add("aging_negative_balance", f"{col} is negative ({d}).", col, observed=d)
    if all(v is not None for v in buckets.values()):
        total = sum(buckets.values(), Decimal("0.00"))
        c.clean["Total_Outstanding_KES"] = str(total)
        rep = c.dec("Reported_Total_KES", nonneg=False)
        if rep is not None and abs(rep - total) > Decimal("0.01"):
            c._add("aging_total_mismatch", f"Buckets sum to {total} but reported total is {rep}.", "Reported_Total_KES", observed=rep, expected=total)
    basis = c.text("Aging_Basis", True)
    if basis:
        b = BASES.get(hkey(basis))
        if b:
            c.clean["Aging_Basis"] = b
        else:
            c._add("unmapped_value", f"Aging basis '{basis}' must be 'Past due date' or 'Invoice date'.", "Aging_Basis", observed=basis, reject=True)
    c.date("Last_Payment_Date", False)
    c.dec("Last_Payment_Amount_KES", nonneg=True)
    c.date("Promise_To_Pay_Date", False)
    c.dec("Promise_Amount_KES", nonneg=True)
    c.text("Follow_Up_Notes")
    return c.result()


def validate_terms(raw: RawRow, cfg: dict) -> RowResult:
    c = RC(raw, cfg)
    c.text("Customer_Name", True)
    c.text("Customer_Code")
    c.clean["Salesperson"] = _alias(cfg, "salesperson_aliases", c.text("Salesperson"))
    c.text("Region")
    td = c.dec("Credit_Terms_Days", True, nonneg=True)
    c.clean["Credit_Terms_Days"] = None if td is None else int(td)
    c.dec("Credit_Limit_KES", nonneg=True)
    c.text("Account_Status")
    c.date("Effective_From", False)
    return c.result()


VALIDATORS = {"sales": validate_sales, "expense": validate_expense, "payment": validate_payment, "aging": validate_aging, "terms": validate_terms}
