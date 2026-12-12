"""Company-scoped general-ledger opening balance batches."""
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class OpeningBalanceBatch(Base):
    __tablename__ = "opening_balance_batches"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_opening_batch_company_id"),
        UniqueConstraint("company_id", "batch_number", name="uq_opening_batch_company_number"),
        Index("uq_opening_batch_company_date_currency_active", "company_id", "opening_date", "currency", unique=True, postgresql_where=text("status <> 'void'"), sqlite_where=text("status <> 'void'")),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_opening_batch_company_journal", ondelete="RESTRICT"),
        CheckConstraint("status IN ('draft','approved','pending_post','posted','void')", name="ck_opening_batch_status"),
        CheckConstraint("total_debit >= 0 AND total_credit >= 0", name="ck_opening_batch_totals"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_number: Mapped[str] = mapped_column(String(60), nullable=False)
    opening_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False, default=1)
    total_debit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_credit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    # Last user to rewrite the draft; maker-checker excludes creator AND editor.
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)


class OpeningBalanceLine(Base):
    __tablename__ = "opening_balance_lines"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "batch_id"], ["opening_balance_batches.company_id", "opening_balance_batches.id"], name="fk_opening_line_company_batch", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_opening_line_company_account", ondelete="RESTRICT"),
        UniqueConstraint("batch_id", "account_id", name="uq_opening_line_batch_account"),
        CheckConstraint("(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)", name="ck_opening_line_one_side"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    debit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    credit: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
