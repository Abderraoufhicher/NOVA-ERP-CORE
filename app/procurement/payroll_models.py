"""Company-isolated payroll compensation, payroll runs, and employee expense claims."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PayrollCompensation(Base):
    __tablename__ = "payroll_compensations"
    __table_args__ = (
        UniqueConstraint("company_id", "membership_id", name="uq_payroll_comp_company_member"),
        ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_payroll_comp_company_member", ondelete="RESTRICT"),
        CheckConstraint("currency = upper(currency)", name="ck_payroll_comp_currency_upper"),
        CheckConstraint("base_salary >= 0 AND allowances >= 0 AND fixed_deductions >= 0", name="ck_payroll_comp_nonnegative"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    base_salary: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    allowances: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    fixed_deductions: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    effective_from: Mapped[datetime] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_payroll_run_company_id"),
        UniqueConstraint("company_id", "run_number", name="uq_payroll_run_company_number"),
        UniqueConstraint("company_id", "period_start", "period_end", name="uq_payroll_run_company_period"),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_payroll_run_company_journal", ondelete="RESTRICT"),
        CheckConstraint("period_end >= period_start", name="ck_payroll_run_period"),
        CheckConstraint("status IN ('draft','approved','pending_post','posted','void')", name="ck_payroll_run_status"),
        CheckConstraint("gross_total >= 0 AND deductions_total >= 0 AND net_total >= 0", name="ck_payroll_run_totals"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    run_number: Mapped[str] = mapped_column(String(60), nullable=False)
    period_start: Mapped[datetime] = mapped_column(Date, nullable=False)
    period_end: Mapped[datetime] = mapped_column(Date, nullable=False)
    pay_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    gross_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    deductions_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    net_total: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class PayrollRunLine(Base):
    __tablename__ = "payroll_run_lines"
    __table_args__ = (
        ForeignKeyConstraint(["company_id", "run_id"], ["payroll_runs.company_id", "payroll_runs.id"], name="fk_payroll_line_company_run", ondelete="CASCADE"),
        ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_payroll_line_company_member", ondelete="RESTRICT"),
        UniqueConstraint("run_id", "membership_id", name="uq_payroll_line_run_member"),
        CheckConstraint("base_salary >= 0 AND allowances >= 0 AND deductions >= 0 AND net_amount >= 0", name="ck_payroll_line_nonnegative"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    employee_name: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str | None] = mapped_column(String(120))
    base_salary: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    allowances: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    deductions: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    net_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)


class ExpenseClaim(Base):
    __tablename__ = "expense_claims"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_expense_claim_company_id"),
        UniqueConstraint("company_id", "claim_number", name="uq_expense_claim_company_number"),
        ForeignKeyConstraint(["company_id", "membership_id"], ["company_memberships.company_id", "company_memberships.id"], name="fk_expense_claim_company_member", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "expense_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_expense_claim_company_expense_account", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_expense_claim_company_journal", ondelete="RESTRICT"),
        CheckConstraint("amount > 0 AND tax_amount >= 0 AND total_amount = amount + tax_amount", name="ck_expense_claim_amounts"),
        CheckConstraint("status IN ('submitted','approved','rejected','pending_post','posted','void')", name="ck_expense_claim_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    claim_number: Mapped[str] = mapped_column(String(60), nullable=False)
    expense_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    vendor_name: Mapped[str | None] = mapped_column(String(160))
    receipt_reference: Mapped[str | None] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    expense_account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="submitted")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
