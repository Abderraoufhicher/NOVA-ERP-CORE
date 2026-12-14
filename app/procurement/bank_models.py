"""Company-isolated bank accounts and statement reconciliation."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
import sqlalchemy as sa

from app.db import Base


class BankAccount(Base):
    __tablename__ = "bank_accounts"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_bank_account_company_id"),
        UniqueConstraint("company_id", "account_code", name="uq_bank_account_company_code"),
        ForeignKeyConstraint(["company_id", "ledger_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_bank_account_company_ledger", ondelete="RESTRICT"),
        CheckConstraint("status IN ('active','inactive')", name="ck_bank_account_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    account_code: Mapped[str] = mapped_column(String(32), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(120), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_last4: Mapped[str | None] = mapped_column(String(4))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    ledger_account_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class BankStatement(Base):
    __tablename__ = "bank_statements"
    __table_args__ = (
        UniqueConstraint("company_id", "bank_account_id", "statement_number", name="uq_bank_statement_number"),
        UniqueConstraint("company_id", "id", name="uq_bank_statement_company_id"),
        ForeignKeyConstraint(["company_id", "bank_account_id"], ["bank_accounts.company_id", "bank_accounts.id"], name="fk_bank_statement_company_account", ondelete="RESTRICT"),
        CheckConstraint("period_end >= period_start", name="ck_bank_statement_dates"),
        CheckConstraint("status IN ('open','reconciled')", name="ck_bank_statement_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    bank_account_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    statement_number: Mapped[str] = mapped_column(String(80), nullable=False)
    period_start: Mapped[datetime] = mapped_column(Date, nullable=False)
    period_end: Mapped[datetime] = mapped_column(Date, nullable=False)
    opening_balance: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    closing_balance: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconciled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class BankStatementLine(Base):
    __tablename__ = "bank_statement_lines"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "statement_id"], ["bank_statements.company_id", "bank_statements.id"], name="fk_bank_line_company_statement", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "matched_journal_line_id"], ["ledger_journal_lines.company_id", "ledger_journal_lines.id"], name="fk_bank_line_company_journal_line", ondelete="RESTRICT"),
        UniqueConstraint("company_id", "statement_id", "external_reference", name="uq_bank_line_external_reference"),
        UniqueConstraint("company_id", "matched_journal_line_id", name="uq_bank_line_journal_match"),
        CheckConstraint("direction IN ('inflow','outflow')", name="ck_bank_line_direction"),
        CheckConstraint("amount > 0", name="ck_bank_line_amount_positive"),
        CheckConstraint("status IN ('unmatched','matched')", name="ck_bank_line_status"),
        CheckConstraint(
            "((status = 'matched' AND matched_journal_line_id IS NOT NULL) "
            "OR (status = 'unmatched' AND matched_journal_line_id IS NULL))",
            name="ck_bank_line_match_state_consistent",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    statement_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    transaction_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(100))
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    matched_journal_line_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="unmatched")
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    matched_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))



class BankFXRevaluation(Base):
    """Auditable period-end revaluation of one foreign-currency bank ledger."""

    __tablename__ = "bank_fx_revaluations"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_bank_fx_revaluation_company_id"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_bank_fx_revaluation_idempotency"),
        ForeignKeyConstraint(
            ["company_id", "bank_account_id"],
            ["bank_accounts.company_id", "bank_accounts.id"],
            name="fk_bank_fx_revaluation_company_bank",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_bank_fx_revaluation_company_journal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "reversal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_bank_fx_revaluation_company_reversal",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('prepared','posted','reversed','void','no_change')",
            name="ck_bank_fx_revaluation_status",
        ),
        CheckConstraint("closing_rate > 0", name="ck_bank_fx_revaluation_rate_positive"),
        CheckConstraint("foreign_balance >= 0", name="ck_bank_fx_revaluation_balance_nonnegative"),
        Index(
            "uq_bank_fx_revaluation_active_account_date",
            "company_id", "bank_account_id", "valuation_date",
            unique=True,
            postgresql_where=sa.text("status IN ('prepared','posted')"),
            sqlite_where=sa.text("status IN ('prepared','posted')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    bank_account_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    valuation_date: Mapped[datetime] = mapped_column(Date, nullable=False, index=True)
    bank_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    foreign_balance: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    carrying_value_before: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    closing_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False)
    target_carrying_value: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    delta_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    rate_source: Mapped[str] = mapped_column(String(40), nullable=False)
    rate_reference: Mapped[str] = mapped_column(String(160), nullable=False)
    rate_identity: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="prepared")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36))
    reversal_entry_id: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    posted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(String(500))
