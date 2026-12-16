"""Finance + fixed-assets models (enterprise batch 5).

Supplier advances are debit balances (an asset) paid before/without a
supplier invoice; applying one debits Accounts Payable and credits the
supplier-advances asset, so the expense is recognised exactly once --
on the invoice journal. Fixed assets carry their own subledger
(accumulated depreciation / impairment / NBV) reconciled to GL through
draft journals posted via the existing General Ledger endpoint.

Every table is company-scoped with composite tenant foreign keys where
the target exposes ``(company_id, id)`` uniqueness, and the migration
(ent20261213e) installs the fail-closed tenant_isolation RLS policy.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


ADVANCE_STATUSES = ("open", "partially_applied", "applied", "cancelled")
ASSET_STATUSES = ("active", "fully_depreciated", "disposed", "sold", "impaired")
DEPRECIATION_METHODS = ("straight_line", "declining_balance")


class SupplierAdvance(Base):
    __tablename__ = "supplier_advances"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_supplier_advance_company_id"),
        UniqueConstraint("company_id", "reference", name="uq_supplier_advance_company_reference"),
        UniqueConstraint("journal_entry_id", name="uq_supplier_advance_journal"),
        UniqueConstraint("reversal_entry_id", name="uq_supplier_advance_reversal"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_supplier_advance_company_supplier", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id",
             "procurement_purchase_orders.id"],
            name="fk_supplier_advance_company_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id",
             "procurement_manual_purchase_orders.id"],
            name="fk_supplier_advance_company_manual_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"], ["projects.company_id", "projects.id"],
            name="fk_supplier_advance_company_project", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "advance_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_supplier_advance_company_advance_account",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "cash_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_supplier_advance_company_cash_account",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_supplier_advance_company_journal", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "reversal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_supplier_advance_company_reversal", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('open','partially_applied','applied','cancelled')",
            name="ck_supplier_advance_status"),
        CheckConstraint("amount > 0", name="ck_supplier_advance_amount_positive"),
        CheckConstraint(
            "applied_amount >= 0 AND applied_amount <= amount",
            name="ck_supplier_advance_applied_range"),
        CheckConstraint(
            "purchase_order_id IS NULL OR manual_purchase_order_id IS NULL",
            name="ck_supplier_advance_single_po"),
        CheckConstraint("length(currency) = 3", name="ck_supplier_advance_currency"),
        Index("ix_supplier_advance_company_supplier_status",
              "company_id", "supplier_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reference: Mapped[str] = mapped_column(String(80), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    applied_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), default=Decimal("1"), server_default="1", nullable=False)
    paid_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open",
        nullable=False, index=True)
    advance_account_id: Mapped[str] = mapped_column(String(36), nullable=False)
    cash_account_id: Mapped[str] = mapped_column(String(36), nullable=False)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36))
    reversal_entry_id: Mapped[str | None] = mapped_column(String(36))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class SupplierAdvanceApplication(Base):
    """One allocation of an advance against an approved AP invoice.

    A single apply request may create several rows (FIFO across open
    installments); they share one journal. ``idempotency_key`` (per
    company) makes a retried apply return the original rows instead of
    applying twice.
    """

    __tablename__ = "supplier_advance_applications"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_advance_application_company_id"),
        UniqueConstraint(
            "company_id", "idempotency_key", "installment_id",
            name="uq_advance_application_idempotency"),
        ForeignKeyConstraint(
            ["company_id", "advance_id"],
            ["supplier_advances.company_id", "supplier_advances.id"],
            name="fk_advance_application_company_advance", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_advance_application_company_invoice", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["invoice_id", "installment_id"],
            ["accounts_installments.invoice_id", "accounts_installments.id"],
            name="fk_advance_application_invoice_installment",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_advance_application_company_journal", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "reversal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_advance_application_company_reversal", ondelete="RESTRICT"),
        CheckConstraint("amount > 0", name="ck_advance_application_amount"),
        CheckConstraint(
            "status IN ('applied','reversed')",
            name="ck_advance_application_status"),
        Index("ix_advance_application_company_invoice",
              "company_id", "invoice_id", "status"),
        Index("ix_advance_application_company_installment",
              "company_id", "installment_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    advance_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    installment_id: Mapped[str | None] = mapped_column(String(36), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    application_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(12), default="applied", server_default="applied",
        nullable=False, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reversal_entry_id: Mapped[str | None] = mapped_column(String(36))
    applied_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reversed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversal_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class FixedAsset(Base):
    __tablename__ = "fixed_assets"
    __table_args__ = (
        UniqueConstraint("company_id", "asset_code", name="uq_fixed_asset_company_code"),
        UniqueConstraint("company_id", "id", name="uq_fixed_asset_company_id"),
        # Duplicate capitalization guards: one asset per AP invoice line
        # and per external source reference, across the whole platform
        # (a line belongs to exactly one company anyway).
        UniqueConstraint(
            "source_ap_invoice_line_id", name="uq_fixed_asset_source_ap_line"),
        UniqueConstraint("company_id", "source_ref", name="uq_fixed_asset_company_source_ref"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_fixed_asset_company_supplier", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id",
             "procurement_purchase_orders.id"],
            name="fk_fixed_asset_company_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id",
             "procurement_manual_purchase_orders.id"],
            name="fk_fixed_asset_company_manual_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "source_ap_invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_fixed_asset_company_ap_invoice", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"], ["projects.company_id", "projects.id"],
            name="fk_fixed_asset_company_project", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "cost_center_id"],
            ["cost_centers.company_id", "cost_centers.id"],
            name="fk_fixed_asset_company_cost_center", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "responsible_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_fixed_asset_company_responsible", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "asset_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_fixed_asset_company_asset_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "accumulated_depreciation_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_fixed_asset_company_accum_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "depreciation_expense_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_fixed_asset_company_expense_account", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('active','fully_depreciated','disposed','sold','impaired')",
            name="ck_fixed_asset_status"),
        CheckConstraint(
            "depreciation_method IN ('straight_line','declining_balance')",
            name="ck_fixed_asset_method"),
        CheckConstraint("acquisition_cost > 0", name="ck_fixed_asset_cost_positive"),
        CheckConstraint(
            "residual_value >= 0 AND residual_value < acquisition_cost",
            name="ck_fixed_asset_residual_range"),
        CheckConstraint("useful_life_months > 0", name="ck_fixed_asset_life_positive"),
        CheckConstraint(
            "accumulated_depreciation >= 0 AND impairment_amount >= 0",
            name="ck_fixed_asset_accumulated_nonnegative"),
        CheckConstraint(
            "purchase_order_id IS NULL OR manual_purchase_order_id IS NULL",
            name="ck_fixed_asset_single_po"),
        Index("ix_fixed_asset_company_status", "company_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    acquisition_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Depreciation starts the month after acquisition by default; an
    # explicit in-service date may move that start.
    in_service_date: Mapped[date | None] = mapped_column(Date)
    acquisition_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), default=Decimal("1"), server_default="1", nullable=False)
    supplier_id: Mapped[str | None] = mapped_column(String(36), index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    source_ap_invoice_id: Mapped[str | None] = mapped_column(String(36), index=True)
    source_ap_invoice_line_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("accounts_invoice_lines.id", ondelete="RESTRICT"))
    source_ref: Mapped[str | None] = mapped_column(String(160))
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    cost_center_id: Mapped[str | None] = mapped_column(String(36), index=True)
    location: Mapped[str | None] = mapped_column(String(250))
    responsible_membership_id: Mapped[str | None] = mapped_column(String(36), index=True)
    depreciation_method: Mapped[str] = mapped_column(
        String(20), default="straight_line", server_default="straight_line",
        nullable=False)
    useful_life_months: Mapped[int] = mapped_column(nullable=False)
    residual_value: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False, index=True)
    accumulated_depreciation: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False)
    impairment_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False)
    asset_account_id: Mapped[str | None] = mapped_column(String(36))
    accumulated_depreciation_account_id: Mapped[str | None] = mapped_column(String(36))
    depreciation_expense_account_id: Mapped[str | None] = mapped_column(String(36))
    disposal_date: Mapped[date | None] = mapped_column(Date)
    disposal_proceeds: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    disposal_gain_loss: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    disposal_journal_entry_id: Mapped[str | None] = mapped_column(String(36))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    @property
    def net_book_value(self) -> Decimal:
        return (
            Decimal(str(self.acquisition_cost))
            - Decimal(str(self.accumulated_depreciation))
            - Decimal(str(self.impairment_amount))
        )


class FixedAssetDepreciationRun(Base):
    """One asset's depreciation for one calendar month (idempotent)."""

    __tablename__ = "fixed_asset_depreciation_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_depreciation_run_company_id"),
        UniqueConstraint(
            "company_id", "asset_id", "period_year", "period_month",
            name="uq_depreciation_run_asset_period"),
        ForeignKeyConstraint(
            ["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_depreciation_run_company_asset", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_depreciation_run_company_journal", ondelete="RESTRICT"),
        CheckConstraint("amount > 0", name="ck_depreciation_run_amount"),
        CheckConstraint(
            "period_month >= 1 AND period_month <= 12",
            name="ck_depreciation_run_month"),
        CheckConstraint(
            "status IN ('prepared','reversed')", name="ck_depreciation_run_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    period_year: Mapped[int] = mapped_column(nullable=False)
    period_month: Mapped[int] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    accumulated_after: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    net_book_value_after: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(12), default="prepared", server_default="prepared", nullable=False)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class FixedAssetEvent(Base):
    """Transfer / impairment / disposal history for an asset."""

    __tablename__ = "fixed_asset_events"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_fixed_asset_event_company_id"),
        ForeignKeyConstraint(
            ["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_fixed_asset_event_company_asset", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_fixed_asset_event_company_journal", ondelete="RESTRICT"),
        CheckConstraint(
            "event_type IN ('transfer','impairment','disposal','sale')",
            name="ck_fixed_asset_event_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    gain_loss: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    from_location: Mapped[str | None] = mapped_column(String(250))
    to_location: Mapped[str | None] = mapped_column(String(250))
    from_cost_center_id: Mapped[str | None] = mapped_column(String(36))
    to_cost_center_id: Mapped[str | None] = mapped_column(String(36))
    from_project_id: Mapped[str | None] = mapped_column(String(36))
    to_project_id: Mapped[str | None] = mapped_column(String(36))
    reason: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class FixedAssetMaintenance(Base):
    __tablename__ = "fixed_asset_maintenance"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_fixed_asset_maintenance_company_id"),
        ForeignKeyConstraint(
            ["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_fixed_asset_maintenance_company_asset", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_fixed_asset_maintenance_company_supplier",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_expense_id"],
            ["project_expenses.company_id", "project_expenses.id"],
            name="fk_fixed_asset_maintenance_company_expense",
            ondelete="RESTRICT"),
        UniqueConstraint(
            "company_id", "project_expense_id",
            name="uq_fixed_asset_maintenance_project_expense"),
        CheckConstraint("cost >= 0", name="ck_fixed_asset_maintenance_cost"),
        CheckConstraint(
            "status IN ('scheduled','completed','cancelled')",
            name="ck_fixed_asset_maintenance_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    maintenance_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    supplier_id: Mapped[str | None] = mapped_column(String(36))
    project_expense_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(12), default="completed", server_default="completed", nullable=False)
    next_due_date: Mapped[date | None] = mapped_column(Date)
    document_ref: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class FixedAssetUsageRecord(Base):
    """Fuel and engine-hour evidence for one equipment operating session."""

    __tablename__ = "fixed_asset_usage_records"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_fixed_asset_usage_company_id"),
        UniqueConstraint("company_id", "project_expense_id",
                         name="uq_fixed_asset_usage_project_expense"),
        ForeignKeyConstraint(
            ["company_id", "asset_id"],
            ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_fixed_asset_usage_company_asset", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_fixed_asset_usage_company_project", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_expense_id"],
            ["project_expenses.company_id", "project_expenses.id"],
            name="fk_fixed_asset_usage_company_expense", ondelete="RESTRICT"),
        CheckConstraint(
            "source IN ('manual','device')",
            name="ck_fixed_asset_usage_source"),
        CheckConstraint(
            "(engine_hours_start IS NULL AND engine_hours_end IS NULL) OR "
            "(engine_hours_start IS NOT NULL AND engine_hours_end IS NOT NULL "
            "AND engine_hours_start >= 0 "
            "AND engine_hours_end >= engine_hours_start)",
            name="ck_fixed_asset_usage_engine_hours"),
        CheckConstraint(
            "fuel_quantity IS NULL OR fuel_quantity > 0",
            name="ck_fixed_asset_usage_fuel_quantity"),
        CheckConstraint(
            "fuel_unit_price IS NULL OR fuel_unit_price >= 0",
            name="ck_fixed_asset_usage_fuel_unit_price"),
        CheckConstraint(
            "fuel_total_cost IS NULL OR fuel_total_cost >= 0",
            name="ck_fixed_asset_usage_fuel_total_cost"),
        CheckConstraint(
            "fuel_quantity IS NULL OR "
            "(fuel_unit_price IS NOT NULL AND fuel_total_cost IS NOT NULL)",
            name="ck_fixed_asset_usage_fuel_cost_complete"),
        CheckConstraint(
            "(source = 'manual' AND provider_code IS NULL AND device_id IS NULL) OR "
            "(source = 'device' AND provider_code IS NOT NULL AND device_id IS NOT NULL)",
            name="ck_fixed_asset_usage_source_identity"),
        CheckConstraint(
            "fuel_quantity IS NOT NULL OR "
            "(engine_hours_start IS NOT NULL AND engine_hours_end IS NOT NULL)",
            name="ck_fixed_asset_usage_has_measurement"),
        CheckConstraint(
            "project_expense_id IS NULL OR project_id IS NOT NULL",
            name="ck_fixed_asset_usage_expense_requires_project"),
        Index("ix_fixed_asset_usage_company_asset_date",
              "company_id", "asset_id", "usage_date"),
        Index("ix_fixed_asset_usage_company_project_date",
              "company_id", "project_id", "usage_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    usage_date: Mapped[date] = mapped_column(Date, nullable=False)
    engine_hours_start: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    engine_hours_end: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    fuel_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    fuel_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    fuel_total_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(
        String(12), default="manual", server_default="manual", nullable=False)
    provider_code: Mapped[str | None] = mapped_column(String(80))
    device_id: Mapped[str | None] = mapped_column(String(120))
    project_expense_id: Mapped[str | None] = mapped_column(String(36), index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)

    @property
    def engine_hours_delta(self) -> Decimal | None:
        if self.engine_hours_start is None or self.engine_hours_end is None:
            return None
        return Decimal(str(self.engine_hours_end)) - Decimal(str(self.engine_hours_start))


class FixedAssetDocument(Base):
    """Document reference (invoice scan, warranty, title...) for an asset."""

    __tablename__ = "fixed_asset_documents"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_fixed_asset_document_company_id"),
        ForeignKeyConstraint(
            ["company_id", "asset_id"], ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_fixed_asset_document_company_asset", ondelete="CASCADE"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    reference: Mapped[str] = mapped_column(String(500), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
