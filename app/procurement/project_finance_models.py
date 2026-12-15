"""Project Management Batch 3: estimates, budget revisions, project
expenses and labour entries.

No parallel ledger: expenses/labour are source documents whose
accounting goes through the existing GL journal flow (draft journal,
project-tagged expense line); inventory consumption goes through the
existing stock movements + WAC valuation. Cost aggregation lives in
``enterprise_projects.project_costs``.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

COST_CATEGORIES = ("material", "labor", "subcontract", "equipment", "other")
_CAT = "'material','labor','subcontract','equipment','other'"


def _id():
    return str(uuid4())


def _now():
    return datetime.now(timezone.utc)


def _fk(name, table, column, ondelete="RESTRICT"):
    return ForeignKeyConstraint(
        ["company_id", column], [f"{table}.company_id", f"{table}.id"],
        name=name, ondelete=ondelete)


class ProjectCostEstimate(Base):
    """Estimated cost breakdown by category (pre-approval estimate)."""
    __tablename__ = "project_cost_estimates"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_project_estimate_company_id"),
        UniqueConstraint("company_id", "project_id", "category",
                         name="uq_project_estimate_category"),
        _fk("fk_project_estimate_company_project", "projects",
            "project_id", "CASCADE"),
        CheckConstraint(f"category IN ({_CAT})",
                        name="ck_project_estimate_category"),
        CheckConstraint("amount >= 0", name="ck_project_estimate_amount"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectBudgetRevision(Base):
    """One budget version. Lines are a full snapshot of the proposed
    budget (category x optional phase); approval applies the total to
    ``projects.approved_budget`` and supersedes the previous approved
    revision. History is never rewritten."""
    __tablename__ = "project_budget_revisions"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_project_budget_revision_company_id"),
        UniqueConstraint("company_id", "project_id", "revision_number",
                         name="uq_project_budget_revision_number"),
        _fk("fk_project_budget_revision_company_project", "projects",
            "project_id", "CASCADE"),
        CheckConstraint(
            "status IN ('draft','pending','approved','rejected',"
            "'superseded')", name="ck_project_budget_revision_status"),
        CheckConstraint(
            "revision_type IN ('initial','increase','decrease',"
            "'reallocation')", name="ck_project_budget_revision_type"),
        CheckConstraint(
            "total_before >= 0 AND total_after >= 0",
            name="ck_project_budget_revision_totals"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    revision_number: Mapped[int] = mapped_column(nullable=False)
    revision_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    total_before: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    total_after: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    requested_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectBudgetRevisionLine(Base):
    __tablename__ = "project_budget_revision_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_project_budget_line_company_id"),
        _fk("fk_project_budget_line_company_revision",
            "project_budget_revisions", "revision_id", "CASCADE"),
        _fk("fk_project_budget_line_company_project", "projects",
            "project_id", "CASCADE"),
        _fk("fk_project_budget_line_company_phase", "project_phases",
            "phase_id"),
        CheckConstraint(f"category IN ({_CAT})",
                        name="ck_project_budget_line_category"),
        CheckConstraint("amount >= 0", name="ck_project_budget_line_amount"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class ProjectExpense(Base):
    """Direct project expense (site costs, rentals, fees...).

    Distinct from an AP supplier invoice: when ``ap_invoice_id`` is set
    the cost is already in the invoiced stage and this row is excluded
    from actual-cost addition (no double count). Posting creates a
    draft GL journal through the existing ledger flow with a
    project-tagged expense line; once that journal is posted the GL
    basis already contains it and it is again excluded from the
    additive components.
    """
    __tablename__ = "project_expenses"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_project_expense_company_id"),
        UniqueConstraint("company_id", "expense_number",
                         name="uq_project_expense_company_number"),
        _fk("fk_project_expense_company_project", "projects", "project_id"),
        _fk("fk_project_expense_company_phase", "project_phases",
            "phase_id"),
        _fk("fk_project_expense_company_member", "company_memberships",
            "employee_membership_id"),
        _fk("fk_project_expense_company_supplier", "procurement_suppliers",
            "supplier_id"),
        _fk("fk_project_expense_company_document", "project_documents",
            "document_id"),
        _fk("fk_project_expense_company_ap_invoice", "accounts_invoices",
            "ap_invoice_id"),
        _fk("fk_project_expense_company_account", "ledger_accounts",
            "expense_account_id"),
        _fk("fk_project_expense_company_journal",
            "ledger_journal_entries", "journal_entry_id"),
        CheckConstraint(f"category IN ({_CAT})",
                        name="ck_project_expense_category"),
        CheckConstraint(
            "status IN ('draft','submitted','approved','rejected',"
            "'pending_post','posted','void')",
            name="ck_project_expense_status"),
        CheckConstraint(
            "amount > 0 AND tax_amount >= 0 "
            "AND total_amount = amount + tax_amount "
            "AND paid_amount >= 0 AND paid_amount <= total_amount",
            name="ck_project_expense_amounts"),
        CheckConstraint(
            "employee_membership_id IS NULL OR supplier_id IS NULL",
            name="ck_project_expense_payee"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    expense_number: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(120))
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    employee_membership_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    supplier_id: Mapped[str | None] = mapped_column(String(36), index=True)
    document_id: Mapped[str | None] = mapped_column(String(36), index=True)
    document_reference: Mapped[str | None] = mapped_column(String(120))
    ap_invoice_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    expense_account_id: Mapped[str | None] = mapped_column(String(36))
    journal_entry_id: Mapped[str | None] = mapped_column(
        String(36), unique=True)
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    over_budget_override_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    @property
    def payment_status(self):
        if self.paid_amount and Decimal(str(self.paid_amount)) >= Decimal(
                str(self.total_amount)):
            return "paid"
        if self.paid_amount and Decimal(str(self.paid_amount)) > 0:
            return "partially_paid"
        return "unpaid"


class ProjectLaborEntry(Base):
    """Labour cost allocated to a project (timesheet-style source doc).

    Amount = hours x rate. It is an allocation of payroll cost, not a
    second payroll: linking the payroll run is traceability only, and
    the entry joins actual cost once approved. Voiding reverses it
    from actuals; history rows are kept.
    """
    __tablename__ = "project_labor_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_project_labor_company_id"),
        _fk("fk_project_labor_company_project", "projects", "project_id"),
        _fk("fk_project_labor_company_phase", "project_phases", "phase_id"),
        _fk("fk_project_labor_company_member", "company_memberships",
            "membership_id"),
        _fk("fk_project_labor_company_payroll", "payroll_runs",
            "payroll_run_id"),
        CheckConstraint(
            "status IN ('draft','submitted','approved','rejected','void')",
            name="ck_project_labor_status"),
        CheckConstraint(
            "hours > 0 AND hours <= 744 AND hourly_rate >= 0 "
            "AND amount >= 0 AND paid_amount >= 0 "
            "AND paid_amount <= amount",
            name="ck_project_labor_amounts"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    membership_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    department: Mapped[str | None] = mapped_column(String(120))
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    hours: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    payroll_run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    over_budget_override_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
