"""Company-scoped accounts invoices with durable database file storage."""

from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, LargeBinary, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class AccountsInvoice(Base):
    __tablename__ = "accounts_invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "supplier_id", "invoice_number", name="uq_accounts_invoice_company_supplier_number"),
        UniqueConstraint("company_id", "id", name="uq_accounts_invoice_company_id"),
        UniqueConstraint("company_id", "id", "purchase_order_id", name="uq_accounts_invoice_company_po_source"),
        UniqueConstraint("company_id", "id", "manual_purchase_order_id", name="uq_accounts_invoice_company_manual_po_source"),
        UniqueConstraint("company_id", "id", "project_id", name="uq_accounts_invoice_company_project_source"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_ap_invoice_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"],
            name="fk_ap_invoice_company_purchase_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"],
            name="fk_ap_invoice_company_manual_purchase_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_ap_invoice_company_project",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(ForeignKey("procurement_purchase_orders.id"), index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(ForeignKey("procurement_manual_purchase_orders.id"), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("procurement_suppliers.id"), nullable=False, index=True)
    # Enterprise batch 4: project link (defaults to the PO's project
    # at upload when not supplied explicitly).
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    invoice_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_review", index=True)
    match_status: Mapped[str] = mapped_column(String(30), nullable=False, default="not_matched")
    match_notes: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    # Enterprise batch 5: explicit approval staging. ``status`` keeps
    # its legacy values (pending_review/approved/rejected/reversed) so
    # every existing workflow is unchanged; the API exposes
    # approval_state registered -> pending_approval -> approved/rejected
    # derived from these stamps. Over-PO exception approval (only
    # finance_manager / general_manager, with a recorded reason) is
    # stamped here with the eligible/cumulative amounts it approved.
    submitted_for_approval_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_for_approval_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    over_po_exception_approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    over_po_exception_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    over_po_exception_reason: Mapped[str | None] = mapped_column(Text)
    over_po_eligible_amount: Mapped[float | None] = mapped_column(Numeric(18, 4))
    over_po_cumulative_amount: Mapped[float | None] = mapped_column(Numeric(18, 4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class AccountsInvoiceLine(Base):
    """Invoice detail line tied to exactly one line on its purchase order."""

    __tablename__ = "accounts_invoice_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_accounts_invoice_line_company_invoice",
            ondelete="CASCADE",
        ),
        # Batch 2: single-project allocation. The line project must
        # equal the invoice header project (composite FK; skipped
        # only when the header has no project). Multi-project
        # invoices are not supported and cannot be represented.
        ForeignKeyConstraint(
            ["company_id", "invoice_id", "project_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id",
             "accounts_invoices.project_id"],
            name="fk_accounts_invoice_line_company_invoice_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_ap_line_company_tax_code", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_rule_version_id"], ["company_tax_rule_versions.company_id", "company_tax_rule_versions.id"], name="fk_ap_line_company_tax_rule", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "tax_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ap_line_company_tax_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "withholding_payable_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ap_line_company_withholding_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "output_tax_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ap_line_company_output_tax_account", ondelete="RESTRICT"),
        Index("ix_ap_line_wht_account", "withholding_payable_account_id_snapshot"),
        Index("ix_ap_line_rc_output", "output_tax_account_id_snapshot"),

        CheckConstraint("quantity > 0", name="ck_accounts_invoice_line_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_accounts_invoice_line_unit_price_nonnegative"),
        CheckConstraint(
            "(purchase_order_item_id IS NOT NULL AND manual_purchase_order_item_id IS NULL) "
            "OR (purchase_order_item_id IS NULL AND manual_purchase_order_item_id IS NOT NULL)",
            name="ck_accounts_invoice_line_exactly_one_po_line",
        ),
        UniqueConstraint("invoice_id", "purchase_order_item_id", name="uq_invoice_line_award_po_line"),
        UniqueConstraint("invoice_id", "manual_purchase_order_item_id", name="uq_invoice_line_manual_po_line"),
        UniqueConstraint("company_id", "invoice_id", "id", name="uq_accounts_invoice_line_company_invoice_id"),
        CheckConstraint(
            "((purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL "
            "AND manual_purchase_order_id IS NULL AND manual_purchase_order_item_id IS NULL) "
            "OR (purchase_order_id IS NULL AND purchase_order_item_id IS NULL "
            "AND manual_purchase_order_id IS NOT NULL AND manual_purchase_order_item_id IS NOT NULL))",
            name="ck_accounts_invoice_line_exactly_one_po_source",
        ),
        ForeignKeyConstraint(
            ["company_id", "invoice_id", "purchase_order_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id", "accounts_invoices.purchase_order_id"],
            name="fk_accounts_invoice_line_company_invoice_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "invoice_id", "manual_purchase_order_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id", "accounts_invoices.manual_purchase_order_id"],
            name="fk_accounts_invoice_line_company_invoice_manual_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id", "purchase_order_item_id"],
            ["procurement_purchase_order_items.company_id", "procurement_purchase_order_items.purchase_order_id", "procurement_purchase_order_items.id"],
            name="fk_accounts_invoice_line_company_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"],
            ["procurement_manual_purchase_order_items.company_id", "procurement_manual_purchase_order_items.purchase_order_id", "procurement_manual_purchase_order_items.id"],
            name="fk_accounts_invoice_line_company_manual_po_line",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    purchase_order_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("procurement_purchase_order_items.id"), nullable=True, index=True
    )
    manual_purchase_order_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("procurement_manual_purchase_order_items.id"), nullable=True, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    line_subtotal: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    discount_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    taxable_base: Mapped[float | None] = mapped_column(Numeric(18, 4))
    tax_rate: Mapped[float | None] = mapped_column(Numeric(18, 8))
    tax_treatment: Mapped[str | None] = mapped_column(String(20))
    tax_code_id: Mapped[str | None] = mapped_column(String(36), index=True)
    tax_rule_version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    tax_account_id_snapshot: Mapped[str | None] = mapped_column(String(36), index=True)
    withholding_payable_account_id_snapshot: Mapped[str | None] = mapped_column(String(36))
    output_tax_account_id_snapshot: Mapped[str | None] = mapped_column(String(36))
    recoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    nonrecoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    withholding_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_snapshot_json: Mapped[str | None] = mapped_column(Text)
    line_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)


class AccountsInstallment(Base):
    __tablename__ = "accounts_installments"
    __table_args__ = (
        UniqueConstraint("invoice_id", "id", name="uq_accounts_installment_invoice_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    invoice_id: Mapped[str] = mapped_column(ForeignKey("accounts_invoices.id"), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    due_date: Mapped[date] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")
    external_payment_reference: Mapped[str | None] = mapped_column(String(150))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class AccountsInstallmentPayment(Base):
    """One externally executed supplier payment, independently journaled and reversible."""

    __tablename__ = "accounts_installment_payments"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_ap_payment_company_id"),
        UniqueConstraint("company_id", "invoice_id", "external_payment_reference", name="uq_ap_payment_invoice_external_reference"),
        UniqueConstraint("journal_entry_id", name="uq_ap_payment_journal_entry"),
        UniqueConstraint("reversal_entry_id", name="uq_ap_payment_reversal_entry"),
        ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_ap_payment_company_invoice",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "installment_id"],
            ["accounts_installments.invoice_id", "accounts_installments.id"],
            name="fk_ap_payment_invoice_installment",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "cash_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_ap_payment_company_cash_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "bank_account_id"],
            ["bank_accounts.company_id", "bank_accounts.id"],
            name="fk_ap_payment_company_bank_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_ap_payment_company_journal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "reversal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_ap_payment_company_reversal",
            ondelete="RESTRICT",
        ),
        CheckConstraint("amount > 0", name="ck_ap_payment_amount_positive"),
        CheckConstraint(
            "status IN ('recorded_external','draft_journal','posted','reversed')",
            name="ck_ap_payment_status",
        ),
        CheckConstraint("exchange_rate IS NULL OR exchange_rate > 0", name="ck_ap_payment_exchange_rate_positive"),
        CheckConstraint("carrying_base_amount IS NULL OR carrying_base_amount > 0", name="ck_ap_payment_carrying_base_positive"),
        CheckConstraint("length(currency) = 3", name="ck_ap_payment_currency_length"),
        CheckConstraint("length(trim(external_payment_reference)) > 0", name="ck_ap_payment_reference_nonempty"),
        CheckConstraint(
            "(status = 'recorded_external' AND journal_entry_id IS NULL AND reversal_entry_id IS NULL "
            "AND exchange_rate IS NULL AND carrying_base_amount IS NULL AND cash_account_id IS NULL AND bank_account_id IS NULL) "
            "OR (status IN ('draft_journal','posted') AND journal_entry_id IS NOT NULL AND reversal_entry_id IS NULL "
            "AND exchange_rate IS NOT NULL AND carrying_base_amount IS NOT NULL AND cash_account_id IS NOT NULL) "
            "OR (status = 'reversed' AND journal_entry_id IS NOT NULL AND reversal_entry_id IS NOT NULL "
            "AND exchange_rate IS NOT NULL AND carrying_base_amount IS NOT NULL AND cash_account_id IS NOT NULL)",
            name="ck_ap_payment_journal_lifecycle",
        ),
        Index("ix_ap_payment_company_installment_status", "company_id", "installment_id", "status"),
        Index("ix_ap_payment_company_invoice_date", "company_id", "invoice_id", "payment_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    installment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    external_payment_reference: Mapped[str] = mapped_column(String(150), nullable=False)
    memo: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="recorded_external", index=True)
    exchange_rate: Mapped[float | None] = mapped_column(Numeric(18, 8))
    carrying_base_amount: Mapped[float | None] = mapped_column(Numeric(18, 4))
    cash_account_id: Mapped[str | None] = mapped_column(String(36))
    bank_account_id: Mapped[str | None] = mapped_column(String(36))
    journal_entry_id: Mapped[str | None] = mapped_column(String(36))
    reversal_entry_id: Mapped[str | None] = mapped_column(String(36))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)


class ChequeRequest(Base):
    """Company-scoped cheque request routed from procurement approval to accounts execution."""
    __tablename__ = "accounts_cheque_requests"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_cheque_request_company_id"),
        UniqueConstraint("company_id", "request_number", name="uq_cheque_request_company_number"),
        UniqueConstraint("company_id", "cheque_number", name="uq_cheque_request_company_cheque_number"),
        ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_cheque_request_company_invoice",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "installment_id"],
            ["accounts_installments.invoice_id", "accounts_installments.id"],
            name="fk_cheque_request_invoice_installment",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("accounts_invoices.id"), nullable=False, index=True)
    installment_id: Mapped[str | None] = mapped_column(ForeignKey("accounts_installments.id"), index=True)
    request_number: Mapped[str] = mapped_column(String(40), nullable=False)
    supplier_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    invoice_number_snapshot: Mapped[str] = mapped_column(String(100), nullable=False)
    purchase_order_number_snapshot: Mapped[str | None] = mapped_column(String(80))
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="pending_procurement_approval", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    executed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cheque_number: Mapped[str | None] = mapped_column(String(100))
    execution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class ChequeRequestAttachment(Base):
    """A single company-scoped PDF/image attachment for a cheque request."""
    __tablename__ = "accounts_cheque_request_attachments"
    __table_args__ = (
        UniqueConstraint("company_id", "cheque_request_id", name="uq_cheque_attachment_company_request"),
        ForeignKeyConstraint(
            ["company_id", "cheque_request_id"],
            ["accounts_cheque_requests.company_id", "accounts_cheque_requests.id"],
            name="fk_cheque_attachment_company_request",
            ondelete="CASCADE",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    cheque_request_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
