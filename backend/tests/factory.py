"""Builds upload workbooks by filling the REAL templates (backend/templates/*.xlsx) with synthetic rows."""
import datetime as dt
import io
import os

from openpyxl import load_workbook

TPL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")
FILES = {"sales": ("Bulwark_Template_1_Sales.xlsx", "Sales"), "expenses": ("Bulwark_Template_2_Expenses.xlsx", "Expenses"),
         "payments": ("Bulwark_Template_3_Payments.xlsx", "Payments"), "credit": ("Bulwark_Template_4_Credit_Repayment.xlsx", "Aging_Snapshot")}
D = dt.date


def build(dataset: str, rows: list[dict], sheet: str | None = None, terms: list[dict] | None = None, mutate=None) -> bytes:
    fn, default_sheet = FILES[dataset]
    wb = load_workbook(os.path.join(TPL, fn))
    def fill(ws, rws):
        headers = {c.value: c.column for c in ws[1] if c.value}
        for i, row in enumerate(rws, start=2):
            for k, v in row.items():
                ws.cell(i, headers[k], v)
    fill(wb[sheet or default_sheet], rows)
    if terms is not None:
        fill(wb["Customer_Credit_Terms"], terms)
    if mutate:
        mutate(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def sale(date, cust, sp, product, qty, price, region=None, invoice=None, **kw):
    return {"Sale_Date": date, "Customer_Name": cust, "Salesperson": sp, "Product": product, "Quantity_Bags": qty, "Unit_Price_KES": price,
            "Region": region, "Invoice_No": invoice, **kw}


# ---- one coherent synthetic scenario with known totals (current period = 02-Aug..31-Aug-2026, previous = 03-Jul..01-Aug)
A, B, C, DD = "Alpha Hardware Kisii", "Bravo Traders Kisumu", "Charlie Supplies Nakuru", "Delta Depot Nairobi"
SALES = [
    sale(D(2026, 7, 10), A, "Benjamin", "Economy", 100, 650, "Kisii"), sale(D(2026, 7, 20), B, "Boxer", "Economy", 80, 650, "Kisumu"),
    sale(D(2026, 7, 25), C, "Greg", "Premium", 20, 900, "Nakuru"),
    sale(D(2026, 8, 5), A, "Benjamin", "Economy", 40, 650, "Kisii"), sale(D(2026, 8, 12), B, "Boxer", "Economy", 100, 650, "Kisumu", "INV-B1"),
    sale(D(2026, 8, 14), B, "Boxer", "Premium", 10, 950, "Kisumu", "INV-B1"), sale(D(2026, 8, 20), C, "Greg", "Premium", 30, 900, "Nakuru"),
    sale(D(2026, 8, 25), DD, "Office", "Economy", 50, 700, "Nairobi"), sale(D(2026, 8, 31), A, "Benjamin", "Economy", 60, 650, "Kisii"),
]
CUR_VALUE, CUR_BAGS, PREV_VALUE, PREV_BAGS = 201500.0, 290.0, 135000.0, 200.0
PAYMENTS = [
    {"Payment_Date": D(2026, 7, 22), "Customer_Name": A, "Amount_KES": 20000, "Payment_Method": "M-Pesa", "Reference_No": "P0"},
    {"Payment_Date": D(2026, 8, 10), "Customer_Name": A, "Amount_KES": 30000, "Payment_Method": "M-Pesa", "Reference_No": "M1", "Salesperson": "Benjamin"},
    {"Payment_Date": D(2026, 8, 18), "Customer_Name": B, "Amount_KES": 74500, "Payment_Method": "Bank transfer", "Reference_No": "B1", "Invoice_No": "INV-B1"},
    {"Payment_Date": D(2026, 8, 28), "Customer_Name": C, "Amount_KES": 10000, "Payment_Method": "Cash"},
]
EXPENSES = [
    {"Expense_Date": D(2026, 7, 15), "Cost_Centre": "Godown", "Record_Type": "Operating expense", "Category": "Labour", "Amount_KES": 3000},
    {"Expense_Date": D(2026, 8, 3), "Cost_Centre": "Godown", "Record_Type": "Operating expense", "Category": "Labour", "Amount_KES": 8000},
    {"Expense_Date": D(2026, 8, 10), "Cost_Centre": "Godown", "Record_Type": "Distribution & transport", "Category": "Transport", "Amount_KES": 12000, "Region": "Nairobi"},
    {"Expense_Date": D(2026, 8, 15), "Cost_Centre": "Godown", "Record_Type": "Raw material purchase", "Category": "White cement", "Amount_KES": 70000, "Reference_No": "R1"},
    {"Expense_Date": D(2026, 8, 20), "Cost_Centre": "Godown", "Record_Type": "Production labour", "Category": "Labour", "Amount_KES": 5000},
]


def age(snap, cust, cur=0, d1=0, d31=0, d61=0, d90=0, **kw):
    return {"Snapshot_Date": snap, "Customer_Name": cust, "Current_Not_Due": cur, "Days_1_30": d1, "Days_31_60": d31, "Days_61_90": d61, "Days_Over_90": d90,
            "Aging_Basis": "Past due date", **kw}


SNAP1, SNAP2 = D(2026, 8, 17), D(2026, 8, 31)
AGING = [age(SNAP1, A, d1=40000, d31=20000), age(SNAP1, B, cur=80000), age(SNAP1, C, d1=3000, d90=12000),
         age(SNAP2, A, d1=50000, d31=40000), age(SNAP2, B, cur=100000), age(SNAP2, C, d1=5000, d90=12000)]
TERMS = [{"Customer_Name": A, "Credit_Terms_Days": 30, "Credit_Limit_KES": 100000, "Region": "Kisii", "Salesperson": "Benjamin"},
         {"Customer_Name": B, "Credit_Terms_Days": 30, "Credit_Limit_KES": 150000}, {"Customer_Name": C, "Credit_Terms_Days": 14, "Credit_Limit_KES": 50000}]


def upload(client, headers, dataset, content, name=None, batch_id=None):
    files = {"file": (name or f"{dataset}.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    data = {"dataset": dataset}
    if batch_id:
        data["batch_id"] = str(batch_id)
    return client.post("/api/uploads", files=files, data=data, headers=headers)


def load_scenario(client, headers, commit=True):
    """Uploads and commits all four datasets in one batch. Returns the batch id."""
    batch = None
    for ds, content in (("sales", build("sales", SALES)), ("payments", build("payments", PAYMENTS)), ("expenses", build("expenses", EXPENSES)),
                        ("credit", build("credit", AGING, terms=TERMS))):
        r = upload(client, headers, ds, content, batch_id=batch)
        assert r.status_code == 202, r.text
        batch = r.json()["batch_id"]
        if commit:
            c = client.post(f"/api/uploads/{r.json()['id']}/commit", json={}, headers=headers)
            assert c.status_code == 200, c.text
    return batch
