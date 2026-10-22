"""Shared helpers: name normalisation, value parsers, issue catalogue."""
import datetime as dt
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

FORMULA_NO_VALUE = "__FORMULA_NO_VALUE__"
MIN_YEAR, MAX_YEAR = 2020, 2040


def hkey(s) -> str:
    """Header key: lower-case alphanumerics only (tolerates spacing/underscore/case differences)."""
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def norm_key(s) -> str:
    """Entity matching key: casefold, '&'->and, punctuation removed, whitespace collapsed."""
    t = str(s or "").casefold().replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def clean_text(v) -> str | None:
    if v is None:
        return None
    t = re.sub(r"\s+", " ", str(v)).strip()
    return t or None


def parse_decimal(v) -> Decimal | None:
    """Returns Decimal (2dp) or None when blank. Raises ValueError on non-numeric text. Never uses float arithmetic."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise ValueError("boolean is not a number")
    if isinstance(v, Decimal):
        d = v
    elif isinstance(v, int):
        d = Decimal(v)
    elif isinstance(v, float):
        d = Decimal(repr(round(v, 6)))
    else:
        s = str(v).strip().upper().replace("KES", "").replace("KSH", "").replace(",", "").replace(" ", "")
        try:
            d = Decimal(s)
        except InvalidOperation as e:
            raise ValueError(f"'{v}' is not a number") from e
    if not d.is_finite():
        raise ValueError("not a finite number")
    return d.quantize(Decimal("0.01"), ROUND_HALF_UP)


_TEXT_FORMATS = ["%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d %b %Y", "%d %B %Y", "%a, %b %d, %Y %I:%M %p", "%b %d, %Y"]


def parse_date(v, dmy: bool = True):
    """Returns (date|None, flag|None, error|None).
    flag: 'ambiguous' when a text date like 04/08/2026 could be read two ways; 'interpreted_mdy' when only M/D is valid."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, None, "missing"
    d = None
    flag = None
    if isinstance(v, dt.datetime):
        d = v.date()
    elif isinstance(v, dt.date):
        d = v
    elif isinstance(v, (int, float)):
        return None, None, f"'{v}' is a bare number, not a date"
    else:
        s = str(v).strip()
        for fmt in _TEXT_FORMATS:
            try:
                d = dt.datetime.strptime(s, fmt).date()
                break
            except ValueError:
                pass
        if d is None:
            m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", s)
            if m:
                a, b, y = int(m[1]), int(m[2]), int(m[3])
                y = y + 2000 if y < 100 else y
                day, mon = (a, b) if dmy else (b, a)
                try:
                    d = dt.date(y, mon, day)
                    if a <= 12 and b <= 12 and a != b:
                        flag = "ambiguous"
                except ValueError:
                    try:
                        d = dt.date(y, day, mon)
                        flag = "interpreted_mdy"
                    except ValueError:
                        d = None
        if d is None:
            return None, None, f"'{s}' is not a recognised date"
    if not (MIN_YEAR <= d.year <= MAX_YEAR):
        return None, None, f"{d.isoformat()} is outside the plausible range {MIN_YEAR}-{MAX_YEAR}"
    return d, flag, None


@dataclass
class IssueSpec:
    category: str
    severity: str
    explanation: str
    observed: str | None = None
    expected: str | None = None
    impact: str = ""
    recommendation: str = ""
    row_no: int | None = None
    sheet: str | None = None
    column: str | None = None

    def as_message(self) -> dict:
        return {"category": self.category, "severity": self.severity, "text": self.explanation, "column": self.column}


# category -> (default severity, impact, recommendation)
CATALOG: dict[str, tuple[str, str, str]] = {
    "unsafe_file": ("Critical", "File could contain macros or external links.", "Re-save as a plain .xlsx without macros or links."),
    "missing_sheet": ("Critical", "No data can be read.", "Use the official template and keep sheet names unchanged."),
    "missing_column": ("Critical", "Required data absent; file cannot be mapped safely.", "Use the official template and keep headers unchanged."),
    "unexpected_column": ("Low", "Extra data is ignored.", "Remove the column or tell the administrator if it should be captured."),
    "missing_required_field": ("High", "Row cannot be imported.", "Fill the missing value in the source file and re-upload."),
    "invalid_date": ("High", "Row cannot be dated, so it cannot be reported.", "Enter a real Excel date (dd-mmm-yyyy)."),
    "ambiguous_date": ("Medium", "Day and month may be swapped, shifting the row to the wrong period.", "Confirm the intended date; use real Excel dates."),
    "date_swap_corrected": ("Medium", "Row was assigned a corrected date by rule; period totals depend on it.", "Confirm the corrected date."),
    "invalid_number": ("High", "Row cannot be imported.", "Enter a plain number in the cell."),
    "nonpositive_quantity": ("High", "Row cannot be imported.", "Check the quantity; send returns/credit notes separately."),
    "nonpositive_price": ("High", "Row cannot be imported.", "Check the unit price."),
    "negative_amount": ("High", "Row cannot be imported.", "Amounts must be positive; refunds/reversals need separate handling."),
    "line_total_mismatch": ("High", "Stated total differs from quantity x price - discount; sales value may be misstated.", "Confirm which figure is correct and correct the source."),
    "row_total_mismatch": ("High", "Stated total differs from the recalculated total.", "Confirm the correct quantity, price and total."),
    "unmapped_product": ("High", "Row cannot be attributed to a product.", "Use Economy or Premium."),
    "unmapped_value": ("Medium", "Value not in the controlled list.", "Use the dropdown values."),
    "unknown_record_type": ("Medium", "Row cannot be treated as expense or purchase until classified.", "Finance to classify the record type/category."),
    "possible_duplicate_row": ("Medium", "Identical rows may double-count value.", "Confirm whether both rows are genuine."),
    "possible_duplicate_customer": ("High", "One customer may be split across two records, distorting history and exposure.", "Confirm whether the customers are the same and merge if so."),
    "new_entity_created": ("Low", "A new salesperson/region/product value was added.", "Confirm the spelling is intended."),
    "payment_no_customer": ("High", "Payment cannot be attributed to a customer.", "Add the customer name."),
    "unallocated_payment": ("Medium", "Payment is held at customer level, not matched to an invoice.", "Add Invoice_No where known."),
    "aging_total_mismatch": ("High", "Buckets do not add up to the reported total.", "Check the aging report against the buckets."),
    "aging_negative_balance": ("Medium", "Negative balance suggests credit or unapplied cash.", "Confirm the credit is genuine."),
    "duplicate_snapshot_row": ("High", "Customer appears twice for one snapshot date; rows are never summed.", "Remove the duplicate row."),
    "snapshot_already_loaded": ("High", "A snapshot for this date already exists with different values.", "Confirm whether to replace the stored snapshot."),
    "qty_rate_amount_mismatch": ("Medium", "Quantity x rate does not equal the amount.", "Confirm the amount."),
    "amount_derived": ("Medium", "Amount was derived from rate x quantity, not stated.", "Confirm the derivation and meaning of the quantity."),
    "salesperson_missing_for_cost_centre": ("Medium", "Cost cannot be attributed to a salesperson.", "Enter the salesperson."),
    "missing_reference": ("Low", "Spending without a reference is hard to audit.", "Record a receipt or reference number."),
    "formula_without_value": ("High", "Cell holds a formula with no calculated value; the amount is unknown.", "Open in Excel, save, and re-upload (or type the value)."),
    "total_row_ignored": ("Low", "A totals row was skipped, not imported.", "Keep totals out of the data area."),
    "consolidated_missing": ("High", "A detail row is absent from the consolidated sheet; totals differ.", "Confirm whether the consolidated sheet is incomplete."),
    "consolidated_extra": ("High", "A consolidated row has no matching detail row.", "Confirm the source of the row."),
    "consolidated_total_mismatch": ("High", "Consolidated total differs from the sum of detail sheets.", "Investigate the listed rows."),
    "week_on_week_anomaly": ("Medium", "Unusual movement versus the previous upload.", "Confirm the data is complete and correct."),
    "partial_batch": ("Medium", "Batch lacks expected datasets; period figures are incomplete.", "Upload the missing workbooks."),
    "job_failed": ("Critical", "Processing failed; nothing was imported.", "Review the error and retry."),
    "unparsed_row": ("Medium", "Row structure not recognised.", "Check the source row."),
}


def mk(category: str, explanation: str, observed=None, expected=None, row_no=None, sheet=None, column=None,
       severity: str | None = None) -> IssueSpec:
    sev, impact, rec = CATALOG[category]
    return IssueSpec(category=category, severity=severity or sev, explanation=explanation,
                     observed=None if observed is None else str(observed), expected=None if expected is None else str(expected),
                     impact=impact, recommendation=rec, row_no=row_no, sheet=sheet, column=column)
