"""Writes four filled templates with SYNTHETIC data (known totals) to ../demo so you can try the whole workflow.
Run from backend/:  python -m scripts.make_demo_uploads"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.factory import AGING, EXPENSES, PAYMENTS, SALES, TERMS, build  # noqa: E402

out = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "demo")
os.makedirs(out, exist_ok=True)
for name, content in (("DEMO_1_Sales.xlsx", build("sales", SALES)), ("DEMO_2_Expenses.xlsx", build("expenses", EXPENSES)),
                      ("DEMO_3_Payments.xlsx", build("payments", PAYMENTS)), ("DEMO_4_Credit_Repayment.xlsx", build("credit", AGING, terms=TERMS))):
    open(os.path.join(out, name), "wb").write(content)
print("wrote demo files to", out)
