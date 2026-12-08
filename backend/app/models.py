"""Relational schema. Money is NUMERIC(18,2) and handled as Decimal everywhere."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(18, 2)
Qty = Numeric(14, 2)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32))
    salesperson_scope: Mapped[str | None] = mapped_column(String(120), nullable=True)  # restricts data to one salesperson
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class UploadBatch(Base):
    __tablename__ = "upload_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    files: Mapped[list["SourceFile"]] = relationship(back_populates="batch")


class SourceFile(Base):
    __tablename__ = "source_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("upload_batches.id"), index=True)
    dataset: Mapped[str] = mapped_column(String(16))  # sales | expenses | payments | credit
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    stored_path: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="uploaded")  # uploaded|processing|validated|committed|failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    period_start: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    uploaded_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    committed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    batch: Mapped[UploadBatch] = relationship(back_populates="files")


class StagedRow(Base):
    __tablename__ = "staged_rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id", ondelete="CASCADE"), index=True)
    sub: Mapped[str] = mapped_column(String(16))  # sales | expense | payment | aging | terms
    sheet: Mapped[str] = mapped_column(String(120))
    row_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10))  # accepted | warning | rejected
    imported: Mapped[bool] = mapped_column(Boolean, default=False)
    data: Mapped[dict] = mapped_column(JSON)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    messages: Mapped[list] = mapped_column(JSON, default=list)
    row_key: Mapped[str | None] = mapped_column(String(40), nullable=True)
    occurrence: Mapped[int] = mapped_column(Integer, default=1)


class Region(Base):
    __tablename__ = "regions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str] = mapped_column(String(120), unique=True)


class Salesperson(Base):
    __tablename__ = "salespeople"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str] = mapped_column(String(120), unique=True)
    is_channel: Mapped[bool] = mapped_column(Boolean, default=False)  # e.g. "Office" direct sales


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(String(200), default="")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    name_key: Mapped[str] = mapped_column(String(300), unique=True)
    code: Mapped[str | None] = mapped_column(String(60), unique=True, nullable=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    salesperson_id: Mapped[int | None] = mapped_column(ForeignKey("salespeople.id"), nullable=True)
    opening_debt: Mapped[Decimal] = mapped_column(Money, default=0)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    region: Mapped[Region | None] = relationship()
    salesperson: Mapped[Salesperson | None] = relationship()


class CustomerAlias(Base):
    __tablename__ = "customer_aliases"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    alias: Mapped[str] = mapped_column(String(300))
    alias_key: Mapped[str] = mapped_column(String(300), unique=True)


class SaleLine(Base):
    __tablename__ = "sale_lines"
    __table_args__ = (UniqueConstraint("row_key", "occurrence", name="uq_sale_rowkey"),
                      CheckConstraint("quantity > 0", name="ck_sale_qty"), CheckConstraint("unit_price > 0", name="ck_sale_price"),
                      Index("ix_sale_date", "sale_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"), index=True)
    sheet: Mapped[str] = mapped_column(String(120))
    row_no: Mapped[int] = mapped_column(Integer)
    row_key: Mapped[str] = mapped_column(String(40))
    occurrence: Mapped[int] = mapped_column(Integer, default=1)
    sale_date: Mapped[dt.date] = mapped_column(Date)
    invoice_no: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    salesperson_id: Mapped[int] = mapped_column(ForeignKey("salespeople.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    town: Mapped[str | None] = mapped_column(String(120), nullable=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    discount: Mapped[Decimal] = mapped_column(Money, default=0)
    cashback_coupons: Mapped[int] = mapped_column(Integer, default=0)
    cashback_amount: Mapped[Decimal] = mapped_column(Money, default=0)  # coupons * 50
    vat_amount: Mapped[Decimal] = mapped_column(Money, default=0)  # extracted 16% if Price_Includes_VAT == 'Yes'
    net_amount: Mapped[Decimal] = mapped_column(Money, default=0)  # line_total - vat_amount
    line_total: Mapped[Decimal] = mapped_column(Money)  # recomputed: qty*price - discount - cashback_amount
    stated_total: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # as written in source, if any
    price_includes_vat: Mapped[str | None] = mapped_column(String(5), nullable=True)
    previous_debt: Mapped[Decimal] = mapped_column(Money, default=0)  # backlog debt recorded on line (if any)
    payment_terms: Mapped[str | None] = mapped_column(String(10), nullable=True)
    credit_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("row_key", "occurrence", name="uq_pay_rowkey"),
                      CheckConstraint("amount > 0", name="ck_pay_amount"), Index("ix_pay_date", "payment_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"), index=True)
    sheet: Mapped[str] = mapped_column(String(120))
    row_no: Mapped[int] = mapped_column(Integer)
    row_key: Mapped[str] = mapped_column(String(40))
    occurrence: Mapped[int] = mapped_column(Integer, default=1)
    payment_date: Mapped[dt.date] = mapped_column(Date)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(30))
    reference_no: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    invoice_no: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    salesperson_id: Mapped[int | None] = mapped_column(ForeignKey("salespeople.id"), nullable=True)
    deposit_account: Mapped[str | None] = mapped_column(String(120), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)


class CreditTerms(Base):
    __tablename__ = "credit_terms"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), unique=True)
    terms_days: Mapped[int] = mapped_column(Integer)
    credit_limit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    effective_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"))


class AgingRow(Base):
    """One customer's balance at one snapshot date. A snapshot, never a transaction: do not sum across dates."""
    __tablename__ = "aging_rows"
    __table_args__ = (UniqueConstraint("snapshot_date", "customer_id", name="uq_aging_snap_cust"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"), index=True)
    row_no: Mapped[int] = mapped_column(Integer)
    snapshot_date: Mapped[dt.date] = mapped_column(Date, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    salesperson_id: Mapped[int | None] = mapped_column(ForeignKey("salespeople.id"), nullable=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    current_amt: Mapped[Decimal] = mapped_column(Money, default=0)
    d1_30: Mapped[Decimal] = mapped_column(Money, default=0)
    d31_60: Mapped[Decimal] = mapped_column(Money, default=0)
    d61_90: Mapped[Decimal] = mapped_column(Money, default=0)
    d90_plus: Mapped[Decimal] = mapped_column(Money, default=0)
    total: Mapped[Decimal] = mapped_column(Money)
    reported_total: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    aging_basis: Mapped[str] = mapped_column(String(30))
    last_payment_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    last_payment_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    promise_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    promise_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (UniqueConstraint("row_key", "occurrence", name="uq_exp_rowkey"),
                      CheckConstraint("amount > 0", name="ck_exp_amount"), Index("ix_exp_date", "expense_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"), index=True)
    sheet: Mapped[str] = mapped_column(String(120))
    row_no: Mapped[int] = mapped_column(Integer)
    row_key: Mapped[str] = mapped_column(String(40))
    occurrence: Mapped[int] = mapped_column(Integer, default=1)
    expense_date: Mapped[dt.date] = mapped_column(Date)
    cost_centre: Mapped[str] = mapped_column(String(30))
    salesperson_id: Mapped[int | None] = mapped_column(ForeignKey("salespeople.id"), nullable=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    record_type: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(200), nullable=True)
    product_line: Mapped[str | None] = mapped_column(String(20), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Qty, nullable=True)
    quantity_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    unit_rate: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    payment_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reference_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_note: Mapped[str | None] = mapped_column(String(200), nullable=True)  # e.g. day/month swap corrected
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (Index("ix_issue_status", "status", "severity"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int | None] = mapped_column(ForeignKey("source_files.id", ondelete="CASCADE"), nullable=True, index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("upload_batches.id"), nullable=True)
    dataset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sheet: Mapped[str | None] = mapped_column(String(120), nullable=True)
    row_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column: Mapped[str | None] = mapped_column(String(80), nullable=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[str] = mapped_column(String(10))  # Critical | High | Medium | Low
    observed: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text)
    impact: Mapped[str] = mapped_column(Text, default="")
    recommendation: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|under_review|resolved|accepted|rejected
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, onupdate=now)


class IssueEvent(Base):
    __tablename__ = "issue_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (UniqueConstraint("rule_key", "entity_type", "entity_key", "as_of", name="uq_rec"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_key: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(20))
    entity_key: Mapped[str] = mapped_column(String(300))
    entity_name: Mapped[str] = mapped_column(String(300))
    as_of: Mapped[dt.date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(300))
    what_happened: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    why_it_matters: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10))
    impact_kes: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    confidence_note: Mapped[str] = mapped_column(Text, default="")
    metric: Mapped[str] = mapped_column(String(200))
    threshold: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="new")  # new|acknowledged|in_progress|done|dismissed
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, onupdate=now)


class RecommendationEvent(Base):
    __tablename__ = "recommendation_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey("recommendations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str | None] = mapped_column(String(60), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    description: Mapped[str] = mapped_column(String(300), default="")


class ReportRun(Base):
    __tablename__ = "report_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date)
    period_start: Mapped[dt.date] = mapped_column(Date)
    period_end: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12))  # official | provisional
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    xlsx_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
