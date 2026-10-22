"""Configurable business rules, stored in the settings table with code defaults."""
from sqlalchemy.orm import Session

from ..models import Setting

DEFAULTS: dict[str, tuple[object, str]] = {
    "product_aliases": ({"economy": "Economy", "internal": "Economy", "internalskimmingcoat": "Economy", "skimmingcoat": "Economy",
                         "premium": "Premium"}, "Header/product text (alphanumerics only) -> product. INTERNAL = Economy (confirmed by management)."),
    "salesperson_aliases": ({"ben": "Benjamin", "off": "Office", "gre": "Greg"}, "Short codes in legacy files -> salesperson name. CONFIRM with management."),
    "channel_salespeople": (["Office"], "Salespeople that are sales channels, not persons."),
    "cost_centres": (["Godown", "Office", "Salesperson", "Other"], "Allowed cost centres."),
    "record_types": ({"Operating expense": "expense", "Production labour": "expense", "Distribution & transport": "expense",
                      "Raw material purchase": "inventory_purchase", "Staff advance": "non_expense", "Reimbursement": "non_expense",
                      "Other": "review"}, "Record type -> accounting treatment. Finance must confirm treatments."),
    "payment_methods": (["M-Pesa", "Bank transfer", "Cash", "Cheque", "Other"], "Allowed payment methods."),
    "doc_threshold_kes": (10000, "Expenses at/above this amount should have a reference number."),
    "anomaly_pct": (50, "Flag upload totals that move more than this % versus the previous upload of the same dataset."),
    "fuzzy_customer_threshold": (0.86, "Name similarity (0-1) at which a new customer is flagged as a possible duplicate. Never merged automatically."),
    "overdue_alert_kes": (50000, "Overdue balance (KES) at which a customer is flagged."),
    "overdue_share_pct": (50, "Overdue share of balance (%) that raises credit risk to Elevated."),
    "overdue_growth_pct": (20, "Increase in overdue balance vs previous snapshot (%) that raises credit risk."),
    "buying_window_days": (14, "A purchase within this many days counts as 'still buying'."),
    "limit_watch_pct": (80, "Credit-limit utilisation (%) that triggers Watch."),
    "inactive_days": (30, "Minimum days without purchase before a customer is called inactive."),
    "decline_pct": (30, "Volume drop (%) versus the previous comparable period that flags a decline."),
    "expense_spike_pct": (40, "Category spend increase (%) versus baseline period that flags a spike."),
    "price_deviation_pct": (5, "Price deviation (%) from the product's modal price flagged for review."),
    "report_policy": ("provisional", "Incomplete batch / unresolved critical issue: 'provisional' (label) or 'block'."),
    "batch_manifest": (["sales", "expenses", "payments", "credit"], "Datasets expected for a complete upload batch."),
    "expansion_weights": ({"demand": 0.4, "collections": 0.35, "cost": 0.25}, "Weights for the indicative expansion scorecard."),
}


def seed_settings(db: Session) -> None:
    existing = {s.key for s in db.query(Setting).all()}
    for k, (v, d) in DEFAULTS.items():
        if k not in existing:
            db.add(Setting(key=k, value=v, description=d))
    db.commit()


def load_cfg(db: Session) -> dict:
    cfg = {k: v for k, (v, _d) in DEFAULTS.items()}
    for s in db.query(Setting).all():
        cfg[s.key] = s.value
    return cfg
