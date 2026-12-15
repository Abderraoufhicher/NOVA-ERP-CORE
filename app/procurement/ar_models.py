"""Company-scoped accounts receivable subledger."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ARCustomer(Base):
    __tablename__ = "ar_customers"
    __table_args__ = (
        UniqueConstraint("company_id", "customer_code", name="uq_ar_customer_company_code"),
        UniqueConstraint("company_id", "id", name="uq_ar_customer_company_id"),
        CheckConstraint("status IN ('active','inactive')", name="ck_ar_customer_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(50))
    billing_address: Mapped[str | None] = mapped_column(Text)
    tax_number: Mapped[str | None] = mapped_column(String(80))
    credit_limit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    payment_terms_days: Mapped[int] = mapped_column(nullable=False, default=30)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class ARInvoice(Base):
    __tablename__ = "ar_invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_number", name="uq_ar_invoice_company_number"),
        UniqueConstraint("company_id", "id", name="uq_ar_invoice_company_id"),
        ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_invoice_company_customer", ondelete="RESTRICT"),
        CheckConstraint("status IN ('draft','pending_post','posted','void')", name="ck_ar_invoice_status"),
        CheckConstraint("subtotal >= 0 AND tax_amount >= 0 AND total_amount >= 0", name="ck_ar_invoice_amounts"),
        CheckConstraint("exchange_rate > 0", name="ck_ar_invoice_exchange_rate"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_number: Mapped[str] = mapped_column(String(60), nullable=False)
    invoice_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    due_date: Mapped[datetime] = mapped_column(Date, nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False, default=1)
    subtotal: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class ARInvoiceLine(Base):
    __tablename__ = "ar_invoice_lines"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_invoice_line_company_invoice", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_ar_line_company_tax_code", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_rule_version_id"], ["company_tax_rule_versions.company_id", "company_tax_rule_versions.id"], name="fk_ar_line_company_tax_rule", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ar_line_company_tax_account", ondelete="RESTRICT"),
        CheckConstraint("quantity > 0 AND unit_price >= 0 AND tax_amount >= 0 AND discount_amount >= 0", name="ck_ar_invoice_line_values"),
        UniqueConstraint("company_id", "id", name="uq_ar_invoice_line_company_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    taxable_base: Mapped[float | None] = mapped_column(Numeric(18, 4))
    tax_rate: Mapped[float | None] = mapped_column(Numeric(18, 8))
    tax_treatment: Mapped[str | None] = mapped_column(String(20))
    tax_code_id: Mapped[str | None] = mapped_column(String(36), index=True)
    tax_rule_version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    tax_account_id_snapshot: Mapped[str | None] = mapped_column(String(36), index=True)
    recoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    nonrecoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    withholding_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_snapshot_json: Mapped[str | None] = mapped_column(Text)
    line_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)


class ARPayment(Base):
    __tablename__ = "ar_payments"
    __table_args__ = (
        UniqueConstraint("company_id", "payment_reference", name="uq_ar_payment_company_reference"),
        UniqueConstraint("company_id", "id", name="uq_ar_payment_company_id"),
        ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_payment_company_customer", ondelete="RESTRICT"),
        CheckConstraint("amount > 0 AND exchange_rate > 0", name="ck_ar_payment_amount_rate"),
        CheckConstraint("status IN ('pending_post','posted','void')", name="ck_ar_payment_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    payment_reference: Mapped[str] = mapped_column(String(80), nullable=False)
    payment_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False, default=1)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending_post", index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), unique=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class ARPaymentAllocation(Base):
    __tablename__ = "ar_payment_allocations"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "payment_id"], ["ar_payments.company_id", "ar_payments.id"], name="fk_ar_allocation_company_payment", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_allocation_company_invoice", ondelete="RESTRICT"),
        CheckConstraint("amount > 0", name="ck_ar_allocation_amount_positive"),
        UniqueConstraint("payment_id", "invoice_id", name="uq_ar_allocation_payment_invoice"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    payment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)


class ARCreditNote(Base):
    """Immutable-after-approval customer credit against a posted sales invoice."""
    __tablename__ = "ar_credit_notes"
    __table_args__ = (
        UniqueConstraint("company_id", "credit_note_number", name="uq_ar_credit_note_company_number"),
        UniqueConstraint("company_id", "id", name="uq_ar_credit_note_company_id"),
        ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_credit_note_company_customer", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_credit_note_company_invoice", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_ar_credit_note_company_journal", ondelete="RESTRICT"),
        CheckConstraint("status IN ('draft','pending_post','posted','void')", name="ck_ar_credit_note_status"),
        CheckConstraint("reason = 'sales_return'", name="ck_ar_credit_note_reason"),
        CheckConstraint("subtotal >= 0 AND tax_amount >= 0 AND total_amount > 0", name="ck_ar_credit_note_amounts"),
        CheckConstraint("exchange_rate > 0", name="ck_ar_credit_note_exchange_rate"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    credit_note_number: Mapped[str] = mapped_column(String(60), nullable=False)
    credit_note_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_note: Mapped[str | None] = mapped_column(Text)
    subtotal: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    total_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class ARCreditNoteLine(Base):
    """Source-linked tax and value snapshot for one credited invoice line."""
    __tablename__ = "ar_credit_note_lines"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "credit_note_id"], ["ar_credit_notes.company_id", "ar_credit_notes.id"], name="fk_ar_credit_line_company_note", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "invoice_line_id"], ["ar_invoice_lines.company_id", "ar_invoice_lines.id"], name="fk_ar_credit_line_company_invoice_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_ar_credit_line_company_tax_code", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_rule_version_id"], ["company_tax_rule_versions.company_id", "company_tax_rule_versions.id"], name="fk_ar_credit_line_company_tax_rule", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ar_credit_line_company_tax_account", ondelete="RESTRICT"),
        CheckConstraint("quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 AND taxable_base >= 0 AND tax_amount >= 0 AND line_total > 0", name="ck_ar_credit_note_line_values"),
        UniqueConstraint("credit_note_id", "invoice_line_id", name="uq_ar_credit_note_line_source"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    credit_note_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    taxable_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_rate: Mapped[float | None] = mapped_column(Numeric(18, 8))
    tax_treatment: Mapped[str | None] = mapped_column(String(20))
    tax_code_id: Mapped[str | None] = mapped_column(String(36))
    tax_rule_version_id: Mapped[str | None] = mapped_column(String(36))
    tax_account_id_snapshot: Mapped[str | None] = mapped_column(String(36))
    tax_snapshot_json: Mapped[str | None] = mapped_column(Text)
    line_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
