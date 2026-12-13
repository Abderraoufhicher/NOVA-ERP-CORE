"""Company-isolated double-entry general ledger models."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_ledger_account_company_code"),
        UniqueConstraint("company_id", "id", name="uq_ledger_account_company_id"),
        UniqueConstraint("company_id", "system_key", name="uq_ledger_account_company_system_key"),
        CheckConstraint("account_type IN ('asset','liability','equity','revenue','expense')", name="ck_ledger_account_type"),
        CheckConstraint("normal_balance IN ('debit','credit')", name="ck_ledger_account_normal_balance"),
        CheckConstraint(
            "((account_type IN ('asset','expense') AND normal_balance='debit') OR "
            "(account_type IN ('liability','equity','revenue') AND normal_balance='credit'))",
            name="ck_ledger_account_normal_side",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    normal_balance: Mapped[str] = mapped_column(String(8), nullable=False)
    system_key: Mapped[str | None] = mapped_column(String(40))
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class FiscalPeriod(Base):
    __tablename__ = "ledger_fiscal_periods"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_ledger_period_company_name"),
        UniqueConstraint("company_id", "id", name="uq_ledger_period_company_id"),
        CheckConstraint("end_date >= start_date", name="ck_ledger_period_dates"),
        CheckConstraint("status IN ('open','closed')", name="ck_ledger_period_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    start_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    end_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class JournalEntry(Base):
    __tablename__ = "ledger_journal_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "entry_number", name="uq_ledger_entry_company_number"),
        UniqueConstraint("company_id", "id", name="uq_ledger_entry_company_id"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_ledger_entry_company_idempotency"),
        ForeignKeyConstraint(["company_id", "period_id"], ["ledger_fiscal_periods.company_id", "ledger_fiscal_periods.id"], name="fk_ledger_entry_company_period", ondelete="RESTRICT"),
        CheckConstraint("status IN ('draft','posted')", name="ck_ledger_entry_status"),
        CheckConstraint("exchange_rate > 0", name="ck_ledger_entry_exchange_rate_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    period_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    entry_number: Mapped[str] = mapped_column(String(40), nullable=False)
    entry_date: Mapped[datetime] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft", index=True)
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[str | None] = mapped_column(String(100))
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    posted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JournalLine(Base):
    __tablename__ = "ledger_journal_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_ledger_line_company_id"),
        ForeignKeyConstraint(["company_id", "entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_ledger_line_company_entry", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ledger_line_company_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_ledger_line_company_project", ondelete="RESTRICT"),
        CheckConstraint("debit >= 0 AND credit >= 0", name="ck_ledger_line_nonnegative"),
        CheckConstraint(
            "(is_base_only_valuation = true AND debit = 0 AND credit = 0) OR "
            "(is_base_only_valuation = false AND ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)))",
            name="ck_ledger_line_transaction_side_mode",
        ),
        CheckConstraint("base_debit >= 0 AND base_credit >= 0", name="ck_ledger_line_base_nonnegative"),
        CheckConstraint("(base_debit > 0 AND base_credit = 0) OR (base_credit > 0 AND base_debit = 0)", name="ck_ledger_line_base_one_side"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    entry_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # Enterprise batch 4: optional project tag for project actuals.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    debit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    credit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_debit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_credit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    # Explicit marker for controlled base-only FX adjustment lines:
    # unrealized bank revaluations and realized AP/AR settlement differences.
    # Such lines never change transaction-currency quantities.
    is_base_only_valuation: Mapped[bool] = mapped_column(default=False, nullable=False)
