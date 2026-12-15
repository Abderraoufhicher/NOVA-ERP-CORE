"""Project Management Batch 3: cost tracking, budgets, project
inventory, expenses/labour, portfolio dashboard and reports.

Reuses existing systems only: POs/receipts/AP/GL for procurement
cost, stock movements + WAC valuation for materials, GL draft
journals for expense posting, existing notifications/audit/project
events. No parallel ledger; see assessment doc section 7 for the
no-double-counting rules. Engineers/employees get quantities and
progress only -- every money endpoint here is financial-role gated
and material values are redacted for them.
"""

import csv
import io
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import notify_roles
from app.models import User
from app.procurement.accounts_models import (
    AccountsInstallmentPayment, AccountsInvoice,
)
from app.procurement.enterprise_projects import (
    FINANCIAL_ROLES, NO_FINANCIALS_ROLES, PROFIT_ROLES, _access,
    _commit, _d, _dashboard_row, _event, _get_project,
    _notify_project, _project_ap_invoices, _project_pos, _s,
    _scope_stmt, project_costs,
)
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.inventory import get_warehouse
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin
from app.procurement.inventory_costing import issue_cost, return_cost
from app.procurement.inventory_models import (
    InventoryBalance, InventoryItem, InventoryMovement,
    InventoryReceipt, InventoryReceiptLine, InventoryValuationBalance,
    ManualInventoryReceipt, ManualInventoryReceiptLine,
)
from app.procurement.inventory_operations import get_reserved_quantity
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier, PurchaseRequest,
)
from app.procurement.payroll_models import PayrollRun
from app.procurement.project_finance_models import (
    COST_CATEGORIES, ProjectBudgetRevision, ProjectBudgetRevisionLine,
    ProjectCostEstimate, ProjectExpense, ProjectLaborEntry,
)
from app.procurement.project_models import (
    Project, ProjectDocument, ProjectPhase,
)
from app.procurement.quality_models import get_held_quantity
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects",
    tags=["Projects"],
)
# Literal /portfolio and /reports/... must be registered before
# /{project_id}/... routes (e.g. /reports/expenses would otherwise
# match /{project_id}/expenses).
reports_router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects",
    tags=["Projects"],
)

BUDGET_APPROVER_ROLES = (
    "company_admin", "general_manager", "finance_manager")
EXPENSE_APPROVER_ROLES = (
    "company_admin", "general_manager", "finance_manager",
    "operations_manager", "project_manager", "accounts_manager")
MATERIAL_WRITE_ROLES = (
    "company_admin", "general_manager", "operations_manager",
    "project_manager", "warehouse_manager", "warehouse_user",
    "procurement_manager")


# ---------------------------------------------------------------- helpers
def _financial(db, company_id, user, action="read"):
    membership = _access(db, company_id, user, action)
    if membership.role not in FINANCIAL_ROLES:
        raise HTTPException(
            403, "Project financials are restricted to finance, "
                 "management and project-manager roles")
    return membership


def _project(db, company_id, project_id, user, financial=True,
             action="read"):
    membership = (_financial(db, company_id, user, action) if financial
                  else _access(db, company_id, user, action))
    project = _get_project(db, company_id, project_id, membership, user)
    return membership, project


def _phase(db, company_id, project_id, phase_id):
    if not phase_id:
        return None
    row = db.scalar(select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project_id,
        ProjectPhase.id == phase_id))
    if row is None:
        raise HTTPException(422, "Phase not found on this project")
    return row


def _member(db, company_id, membership_id):
    row = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.id == membership_id,
        CompanyMembership.is_active.is_(True)))
    if row is None:
        raise HTTPException(
            422, "Member is not an active member of this company")
    return row


def _budget_alerts(db, company_id, project, membership, user, suffix):
    """Notify manager/team + finance when forecast crosses 80/100%."""
    costs = project_costs(db, company_id, project)
    for alert in costs["alerts"]:
        _notify_project(
            db, company_id, project, type="project_budget_alert",
            title=f"Budget alert on {project.project_code}: {alert}",
            body=(f"Forecast {_s(costs['forecast_at_completion'])} "
                  f"vs budget {_s(project.approved_budget)} "
                  f"{project.currency}"),
            dedupe_suffix=f"budget:{alert}:{suffix}")
        notify_roles(
            db, company_id=company_id,
            roles=("general_manager", "finance_manager"),
            type="project_budget_alert",
            title=f"Budget alert on {project.project_code}: {alert}",
            body=project.name, entity_type="project",
            entity_id=project.id,
            dedupe_key=f"project:{project.id}:budget:{alert}:{suffix}:roles")
    return costs


def _check_budget_gate(db, company_id, project, amount, membership,
                       override_reason):
    """Approval gate vs remaining budget (budget - actual -
    committed_remaining). Over-remaining approvals need a GM/finance
    approver with a recorded override reason."""
    costs = project_costs(db, company_id, project)
    remaining = (_d(project.approved_budget) - costs["actual"]
                 - costs["committed_remaining"])
    if _d(project.approved_budget) > 0 and amount > remaining:
        if membership.role not in BUDGET_APPROVER_ROLES or not (
                override_reason or "").strip():
            raise HTTPException(
                422, "Amount exceeds remaining project budget "
                     f"({_s(remaining)} {project.currency}); a general "
                     "or finance manager must approve with an "
                     "over-budget override reason")
    return remaining


def _costs_out(costs):
    return {
        key: (_s(value) if isinstance(value, Decimal) else value)
        for key, value in costs.items() if key != "documents"
    }


# ---------------------------------------------------------------- estimates
class EstimateLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(pattern=r"^(material|labor|subcontract|equipment|other)$")
    amount: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    notes: str | None = Field(default=None, max_length=1000)


class EstimatesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[EstimateLine] = Field(min_length=1, max_length=5)


@router.get("/{project_id}/estimates")
def get_estimates(company_id: str, project_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _m, project = _project(db, company_id, project_id, user)
    rows = db.scalars(select(ProjectCostEstimate).where(
        ProjectCostEstimate.company_id == company_id,
        ProjectCostEstimate.project_id == project_id)).all()
    by_cat = {c: "0.0000" for c in COST_CATEGORIES}
    for row in rows:
        by_cat[row.category] = _s(row.amount)
    total = sum((_d(r.amount) for r in rows), Decimal(0))
    return {"project_id": project_id, "currency": project.currency,
            "by_category": by_cat, "total": _s(total),
            "project_estimated_cost": _s(project.estimated_cost)}


@router.put("/{project_id}/estimates")
def put_estimates(company_id: str, project_id: str, payload: EstimatesIn,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(403, "Only management/finance may set estimates")
    if len({line.category for line in payload.lines}) != len(payload.lines):
        raise HTTPException(422, "Each category may appear once")
    for line in payload.lines:
        row = db.scalar(select(ProjectCostEstimate).where(
            ProjectCostEstimate.company_id == company_id,
            ProjectCostEstimate.project_id == project_id,
            ProjectCostEstimate.category == line.category))
        if row is None:
            row = ProjectCostEstimate(
                company_id=company_id, project_id=project_id,
                category=line.category, updated_by=user.id)
            db.add(row)
        row.amount = line.amount
        row.notes = line.notes
        row.updated_by = user.id
    db.flush()
    total = sum((_d(r.amount) for r in db.scalars(
        select(ProjectCostEstimate).where(
            ProjectCostEstimate.company_id == company_id,
            ProjectCostEstimate.project_id == project_id)).all()),
        Decimal(0))
    project.estimated_cost = total
    _event(db, company_id, project, membership, user,
           "project_estimates_updated",
           f"Estimated cost breakdown updated, total {_s(total)}",
           details={"total": _s(total)})
    _commit(db, "Estimate conflict")
    return get_estimates(company_id, project_id, user, db)


# ---------------------------------------------------------------- budget
class BudgetLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(pattern=r"^(material|labor|subcontract|equipment|other)$")
    phase_id: str | None = None
    amount: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    notes: str | None = Field(default=None, max_length=1000)


class BudgetRevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=2000)
    effective_date: date | None = None
    lines: list[BudgetLineIn] = Field(min_length=1, max_length=100)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)
    over_budget_override_reason: str | None = Field(
        default=None, max_length=1000)


def _revision_out(db, row):
    lines = db.scalars(select(ProjectBudgetRevisionLine).where(
        ProjectBudgetRevisionLine.company_id == row.company_id,
        ProjectBudgetRevisionLine.revision_id == row.id)
        .order_by(ProjectBudgetRevisionLine.category)).all()
    return {
        "id": row.id, "project_id": row.project_id,
        "revision_number": row.revision_number,
        "revision_type": row.revision_type, "status": row.status,
        "reason": row.reason, "total_before": _s(row.total_before),
        "total_after": _s(row.total_after),
        "change": _s(_d(row.total_after) - _d(row.total_before)),
        "currency": row.currency, "effective_date": row.effective_date,
        "requested_by": row.requested_by,
        "submitted_at": row.submitted_at,
        "decided_by": row.decided_by, "decided_at": row.decided_at,
        "decision_note": row.decision_note,
        "lines": [{"id": line.id, "category": line.category,
                   "phase_id": line.phase_id, "amount": _s(line.amount),
                   "notes": line.notes} for line in lines],
        "created_at": row.created_at,
    }


@router.get("/{project_id}/budget")
def budget_status(company_id: str, project_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership, project = _project(db, company_id, project_id, user)
    costs = project_costs(db, company_id, project)
    budget = _d(project.approved_budget)
    remaining = budget - costs["actual"] - costs["committed_remaining"]
    revisions = db.scalars(select(ProjectBudgetRevision).where(
        ProjectBudgetRevision.company_id == company_id,
        ProjectBudgetRevision.project_id == project_id)
        .order_by(ProjectBudgetRevision.revision_number)).all()
    return {
        "project_id": project_id, "currency": project.currency,
        "approved_budget": _s(budget),
        "estimated_total": _s(costs["estimated_total"]),
        "estimated_by_category": costs["estimated_by_category"],
        "budget_by_category": costs["budget_by_category"],
        "budget_by_phase": costs["budget_by_phase"],
        "budget_unallocated": _s(costs["budget_unallocated"]),
        "committed": _s(costs["committed"]),
        "committed_remaining": _s(costs["committed_remaining"]),
        "committed_by_category": costs["committed_by_category"],
        "actual": _s(costs["actual"]),
        "actual_source": costs["actual_source"],
        "actual_by_category": costs["actual_by_category"],
        "actual_components": costs["actual_components"],
        "remaining": _s(remaining),
        "forecast_at_completion": _s(costs["forecast_at_completion"]),
        "variance": _s(costs["budget_variance"]),
        "utilization_percent": costs["budget_utilization_percent"],
        "over_budget": bool(remaining < 0),
        "alerts": costs["alerts"],
        "revisions": [_revision_out(db, r) for r in revisions],
    }


@router.post("/{project_id}/budget-revisions", status_code=201)
def create_budget_revision(company_id: str, project_id: str,
                           payload: BudgetRevisionIn,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(
            403, "Only management/finance/project manager may propose "
                 "budget revisions")
    keys = [(line.category, line.phase_id) for line in payload.lines]
    if len(set(keys)) != len(keys):
        raise HTTPException(
            422, "Duplicate category/phase budget line")
    for line in payload.lines:
        _phase(db, company_id, project_id, line.phase_id)
    total_after = sum((line.amount for line in payload.lines), Decimal(0))
    total_before = _d(project.approved_budget)
    has_approved = db.scalar(select(ProjectBudgetRevision.id).where(
        ProjectBudgetRevision.company_id == company_id,
        ProjectBudgetRevision.project_id == project_id,
        ProjectBudgetRevision.status.in_(("approved", "superseded")))
        .limit(1)) is not None
    if not has_approved and total_before == 0:
        revision_type = "initial"
    elif total_after > total_before:
        revision_type = "increase"
    elif total_after < total_before:
        revision_type = "decrease"
    else:
        revision_type = "reallocation"
    number = int(db.scalar(select(func.coalesce(
        func.max(ProjectBudgetRevision.revision_number), 0)).where(
        ProjectBudgetRevision.company_id == company_id,
        ProjectBudgetRevision.project_id == project_id)) or 0) + 1
    row = ProjectBudgetRevision(
        company_id=company_id, project_id=project_id,
        revision_number=number, revision_type=revision_type,
        status="draft", reason=payload.reason.strip(),
        total_before=total_before, total_after=total_after,
        currency=project.currency,
        effective_date=payload.effective_date, requested_by=user.id)
    db.add(row)
    db.flush()
    for line in payload.lines:
        db.add(ProjectBudgetRevisionLine(
            company_id=company_id, revision_id=row.id,
            project_id=project_id, category=line.category,
            phase_id=line.phase_id, amount=line.amount,
            notes=line.notes))
    _event(db, company_id, project, membership, user,
           "project_budget_revision_created",
           f"Budget revision {number} ({revision_type}) drafted: "
           f"{_s(total_before)} -> {_s(total_after)}",
           details={"revision_id": row.id})
    _commit(db, "Budget revision conflict")
    db.refresh(row)
    return _revision_out(db, row)


def _revision(db, company_id, project_id, revision_id):
    row = db.scalar(select(ProjectBudgetRevision).where(
        ProjectBudgetRevision.company_id == company_id,
        ProjectBudgetRevision.project_id == project_id,
        ProjectBudgetRevision.id == revision_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Budget revision not found")
    return row


@router.post("/{project_id}/budget-revisions/{revision_id}/submit")
def submit_budget_revision(company_id: str, project_id: str,
                           revision_id: str,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    row = _revision(db, company_id, project_id, revision_id)
    if row.status != "draft":
        raise HTTPException(409, "Only draft revisions can be submitted")
    row.status = "pending"
    row.submitted_at = datetime.now(timezone.utc)
    _event(db, company_id, project, membership, user,
           "project_budget_revision_submitted",
           f"Budget revision {row.revision_number} submitted",
           details={"revision_id": row.id})
    notify_roles(
        db, company_id=company_id, roles=BUDGET_APPROVER_ROLES,
        type="project_budget_revision_pending",
        title=f"Budget revision pending on {project.project_code}",
        body=f"{_s(row.total_before)} -> {_s(row.total_after)} "
             f"{row.currency}: {row.reason}",
        entity_type="project", entity_id=project.id,
        dedupe_key=f"project:{project.id}:budget-rev:{row.id}:pending",
        exclude_user_id=user.id)
    _commit(db, "Budget revision conflict")
    return _revision_out(db, row)


@router.post("/{project_id}/budget-revisions/{revision_id}/approve")
def approve_budget_revision(company_id: str, project_id: str,
                            revision_id: str, payload: DecisionIn,
                            user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in BUDGET_APPROVER_ROLES:
        raise HTTPException(
            403, "Budget revisions are approved by company admin, "
                 "general manager or finance manager")
    row = _revision(db, company_id, project_id, revision_id)
    if row.status == "approved":
        return _revision_out(db, row)
    if row.status != "pending":
        raise HTTPException(409, "Only pending revisions can be approved")
    if row.requested_by == user.id and membership.role != "company_admin":
        raise HTTPException(
            409, "The requester cannot approve their own budget revision")
    # Stale-base guard: budget moved since the draft was made.
    if _d(project.approved_budget) != _d(row.total_before):
        raise HTTPException(
            409, "Approved budget changed since this revision was "
                 "drafted; create a fresh revision")
    for old in db.scalars(select(ProjectBudgetRevision).where(
            ProjectBudgetRevision.company_id == company_id,
            ProjectBudgetRevision.project_id == project_id,
            ProjectBudgetRevision.status == "approved")).all():
        old.status = "superseded"
    row.status = "approved"
    row.decided_by = user.id
    row.decided_at = datetime.now(timezone.utc)
    row.decision_note = payload.note
    project.approved_budget = row.total_after
    # Phase allocations follow the approved phase lines.
    phase_totals = {}
    for line in db.scalars(select(ProjectBudgetRevisionLine).where(
            ProjectBudgetRevisionLine.company_id == company_id,
            ProjectBudgetRevisionLine.revision_id == row.id)).all():
        if line.phase_id:
            phase_totals[line.phase_id] = phase_totals.get(
                line.phase_id, Decimal(0)) + _d(line.amount)
    for phase_id, amount in phase_totals.items():
        phase = db.get(ProjectPhase, phase_id)
        if phase is not None and phase.company_id == company_id:
            phase.budget_amount = amount
    _event(db, company_id, project, membership, user,
           "project_budget_revision_approved",
           f"Budget revision {row.revision_number} approved: "
           f"{_s(row.total_before)} -> {_s(row.total_after)}",
           details={"revision_id": row.id})
    _notify_project(
        db, company_id, project, type="project_budget_revision",
        title=f"Budget revised on {project.project_code}",
        body=f"{_s(row.total_before)} -> {_s(row.total_after)} "
             f"{row.currency}",
        dedupe_suffix=f"budget-rev:{row.id}:approved",
        exclude_user_id=user.id)
    _budget_alerts(db, company_id, project, membership, user,
                   f"rev{row.revision_number}")
    _commit(db, "Budget revision conflict")
    return _revision_out(db, row)


@router.post("/{project_id}/budget-revisions/{revision_id}/reject")
def reject_budget_revision(company_id: str, project_id: str,
                           revision_id: str, payload: DecisionIn,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in BUDGET_APPROVER_ROLES:
        raise HTTPException(403, "Only budget approvers may reject")
    row = _revision(db, company_id, project_id, revision_id)
    if row.status != "pending":
        raise HTTPException(409, "Only pending revisions can be rejected")
    row.status = "rejected"
    row.decided_by = user.id
    row.decided_at = datetime.now(timezone.utc)
    row.decision_note = payload.note
    _event(db, company_id, project, membership, user,
           "project_budget_revision_rejected",
           f"Budget revision {row.revision_number} rejected",
           details={"revision_id": row.id})
    _commit(db, "Budget revision conflict")
    return _revision_out(db, row)


# ---------------------------------------------------------------- expenses
class ExpenseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expense_number: str = Field(min_length=2, max_length=60)
    category: str = Field(pattern=r"^(material|labor|subcontract|equipment|other)$")
    subcategory: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=120)
    phase_id: str | None = None
    expense_date: date
    description: str = Field(min_length=3, max_length=2000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    tax_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    employee_membership_id: str | None = None
    supplier_id: str | None = None
    document_id: str | None = None
    document_reference: str | None = Field(default=None, max_length=120)
    ap_invoice_id: str | None = None


class ExpenseApproveIn(DecisionIn):
    expense_account_id: str | None = None


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class PrepareJournalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_id: str


def _expense_out(row):
    return {
        "id": row.id, "project_id": row.project_id,
        "phase_id": row.phase_id, "expense_number": row.expense_number,
        "category": row.category, "subcategory": row.subcategory,
        "department": row.department, "expense_date": row.expense_date,
        "description": row.description, "currency": row.currency,
        "amount": _s(row.amount), "tax_amount": _s(row.tax_amount),
        "total_amount": _s(row.total_amount),
        "employee_membership_id": row.employee_membership_id,
        "supplier_id": row.supplier_id, "document_id": row.document_id,
        "document_reference": row.document_reference,
        "ap_invoice_id": row.ap_invoice_id, "status": row.status,
        "expense_account_id": row.expense_account_id,
        "journal_entry_id": row.journal_entry_id,
        "paid_amount": _s(row.paid_amount),
        "outstanding": _s(_d(row.total_amount) - _d(row.paid_amount)),
        "payment_status": row.payment_status,
        "created_by": row.created_by, "approved_by": row.approved_by,
        "approved_at": row.approved_at,
    }


def _expense(db, company_id, project_id, expense_id):
    row = db.scalar(select(ProjectExpense).where(
        ProjectExpense.company_id == company_id,
        ProjectExpense.project_id == project_id,
        ProjectExpense.id == expense_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Project expense not found")
    return row


@router.get("/{project_id}/expenses")
def list_expenses(company_id: str, project_id: str,
                  status: str | None = None, category: str | None = None,
                  supplier_id: str | None = None,
                  phase_id: str | None = None,
                  date_from: date | None = None,
                  date_to: date | None = None,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _project(db, company_id, project_id, user)
    stmt = select(ProjectExpense).where(
        ProjectExpense.company_id == company_id,
        ProjectExpense.project_id == project_id)
    if status:
        stmt = stmt.where(ProjectExpense.status == status)
    if category:
        stmt = stmt.where(ProjectExpense.category == category)
    if supplier_id:
        stmt = stmt.where(ProjectExpense.supplier_id == supplier_id)
    if phase_id:
        stmt = stmt.where(ProjectExpense.phase_id == phase_id)
    if date_from:
        stmt = stmt.where(ProjectExpense.expense_date >= date_from)
    if date_to:
        stmt = stmt.where(ProjectExpense.expense_date <= date_to)
    rows = db.scalars(stmt.order_by(
        ProjectExpense.expense_date.desc()).limit(500)).all()
    return [_expense_out(r) for r in rows]


@router.post("/{project_id}/expenses", status_code=201)
def create_expense(company_id: str, project_id: str, payload: ExpenseIn,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="create")
    _phase(db, company_id, project_id, payload.phase_id)
    if payload.employee_membership_id and payload.supplier_id:
        raise HTTPException(
            422, "An expense is payable to an employee or a supplier, "
                 "not both")
    if payload.employee_membership_id:
        _member(db, company_id, payload.employee_membership_id)
    if payload.supplier_id and db.scalar(select(ProcurementSupplier.id)
            .where(ProcurementSupplier.company_id == company_id,
                   ProcurementSupplier.id == payload.supplier_id)) is None:
        raise HTTPException(422, "Supplier not found in this company")
    if payload.document_id and db.scalar(select(ProjectDocument.id).where(
            ProjectDocument.company_id == company_id,
            ProjectDocument.project_id == project_id,
            ProjectDocument.id == payload.document_id)) is None:
        raise HTTPException(422, "Document not found on this project")
    if payload.ap_invoice_id:
        invoice = db.scalar(select(AccountsInvoice).where(
            AccountsInvoice.company_id == company_id,
            AccountsInvoice.id == payload.ap_invoice_id))
        if invoice is None or invoice.project_id not in (None, project_id):
            raise HTTPException(
                422, "AP invoice not found for this project")
    currency = (payload.currency or project.currency).upper()
    row = ProjectExpense(
        company_id=company_id, project_id=project_id,
        phase_id=payload.phase_id,
        expense_number=payload.expense_number,
        category=payload.category, subcategory=payload.subcategory,
        department=payload.department,
        expense_date=payload.expense_date,
        description=payload.description, currency=currency,
        amount=payload.amount, tax_amount=payload.tax_amount,
        total_amount=payload.amount + payload.tax_amount,
        employee_membership_id=payload.employee_membership_id,
        supplier_id=payload.supplier_id,
        document_id=payload.document_id,
        document_reference=payload.document_reference,
        ap_invoice_id=payload.ap_invoice_id, status="draft",
        created_by=user.id)
    db.add(row)
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_expense_created",
           f"Expense {row.expense_number} created "
           f"({_s(row.total_amount)} {currency})",
           details={"expense_id": row.id})
    _commit(db, "Expense number already exists in this company")
    db.refresh(row)
    return _expense_out(row)


@router.post("/{project_id}/expenses/{expense_id}/submit")
def submit_expense(company_id: str, project_id: str, expense_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status not in ("draft", "rejected"):
        raise HTTPException(409, "Only draft/rejected expenses submit")
    row.status = "submitted"
    row.submitted_by = user.id
    _event(db, company_id, project, membership, user,
           "project_expense_submitted",
           f"Expense {row.expense_number} submitted",
           details={"expense_id": row.id})
    notify_roles(
        db, company_id=company_id, roles=EXPENSE_APPROVER_ROLES,
        type="project_expense_pending",
        title=f"Project expense pending on {project.project_code}",
        body=f"{row.expense_number}: {_s(row.total_amount)} "
             f"{row.currency}",
        entity_type="project", entity_id=project.id,
        dedupe_key=f"project:{project.id}:expense:{row.id}:pending",
        exclude_user_id=user.id)
    _commit(db, "Expense conflict")
    return _expense_out(row)


@router.post("/{project_id}/expenses/{expense_id}/approve")
def approve_expense(company_id: str, project_id: str, expense_id: str,
                    payload: ExpenseApproveIn,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(403, "Only expense approvers may approve")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status != "submitted":
        raise HTTPException(409, "Only submitted expenses can be approved")
    if row.created_by == user.id and membership.role != "company_admin":
        raise HTTPException(
            409, "The creator cannot approve their own project expense")
    if payload.expense_account_id:
        account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.id == payload.expense_account_id,
            LedgerAccount.is_active.is_(True),
            LedgerAccount.account_type == "expense"))
        if account is None:
            raise HTTPException(
                422, "Select an active expense account in this company")
        row.expense_account_id = account.id
    if not row.ap_invoice_id and row.currency == project.currency:
        _check_budget_gate(
            db, company_id, project, _d(row.total_amount), membership,
            payload.over_budget_override_reason)
        row.over_budget_override_reason = (
            payload.over_budget_override_reason)
    row.status = "approved"
    row.approved_by = user.id
    row.approved_at = datetime.now(timezone.utc)
    _event(db, company_id, project, membership, user,
           "project_expense_approved",
           f"Expense {row.expense_number} approved",
           details={"expense_id": row.id})
    _budget_alerts(db, company_id, project, membership, user,
                   f"expense:{row.id}")
    _commit(db, "Expense conflict")
    return _expense_out(row)


@router.post("/{project_id}/expenses/{expense_id}/reject")
def reject_expense(company_id: str, project_id: str, expense_id: str,
                   payload: DecisionIn,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(403, "Only expense approvers may reject")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status != "submitted":
        raise HTTPException(409, "Only submitted expenses can be rejected")
    row.status = "rejected"
    row.approved_by = user.id
    row.approved_at = datetime.now(timezone.utc)
    _event(db, company_id, project, membership, user,
           "project_expense_rejected",
           f"Expense {row.expense_number} rejected",
           details={"expense_id": row.id, "note": payload.note})
    _commit(db, "Expense conflict")
    return _expense_out(row)


@router.post("/{project_id}/expenses/{expense_id}/void")
def void_expense(company_id: str, project_id: str, expense_id: str,
                 payload: DecisionIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Reversal: voiding removes the expense from actuals; a posted
    journal must be reversed in GL first (never silently deleted)."""
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in BUDGET_APPROVER_ROLES + ("accounts_manager",):
        raise HTTPException(403, "Only finance may void project expenses")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status == "void":
        return _expense_out(row)
    if row.journal_entry_id:
        journal = db.get(JournalEntry, row.journal_entry_id)
        if journal is not None and journal.status == "posted":
            raise HTTPException(
                409, "Expense journal is posted; reverse it in the "
                     "general ledger before voiding")
    if _d(row.paid_amount) > 0:
        raise HTTPException(
            409, "Expense has payments recorded; reverse payments first")
    row.status = "void"
    row.void_reason = payload.note
    _event(db, company_id, project, membership, user,
           "project_expense_voided",
           f"Expense {row.expense_number} voided",
           details={"expense_id": row.id, "note": payload.note})
    _commit(db, "Expense conflict")
    return _expense_out(row)


@router.post("/{project_id}/expenses/{expense_id}/prepare-journal",
             status_code=201)
def prepare_expense_journal(company_id: str, project_id: str,
                            expense_id: str, payload: PrepareJournalIn,
                            user: User = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """Draft GL journal via the existing ledger: debit the coded
    expense account (project-tagged), credit employee/supplier
    payable system account. Posting stays in GL maker-checker."""
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    if membership.role not in (
            "company_admin", "finance_manager", "accounts_manager",
            "accounts_clerk"):
        raise HTTPException(403, "Only accounts/finance prepare journals")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status == "pending_post" and row.journal_entry_id:
        return {"expense": _expense_out(row),
                "journal_entry_id": row.journal_entry_id}
    if row.status != "approved" or not row.expense_account_id:
        raise HTTPException(
            409, "Approve and code the expense before preparing its journal")
    company = db.get(Company, company_id)
    base = (company.currency or "").upper()
    if row.currency != base:
        raise HTTPException(
            422, "Expense currency must equal company base currency "
                 "for GL posting in this release")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id).with_for_update())
    if period is None or period.status != "open" or not (
            period.start_date <= row.expense_date <= period.end_date):
        raise HTTPException(
            409, "Choose an open fiscal period containing the expense date")
    expense_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == row.expense_account_id,
        LedgerAccount.is_active.is_(True),
        LedgerAccount.account_type == "expense"))
    if expense_account is None:
        raise HTTPException(409, "Coded expense account is not active")
    payable_key = ("employee_reimbursements_payable"
                   if row.employee_membership_id else "accounts_payable")
    payable = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == payable_key,
        LedgerAccount.is_active.is_(True)))
    if payable is None:
        # Fall back to any active liability account mapped by code
        # conventions used elsewhere; never invent silently.
        raise HTTPException(
            409, f"No active {payable_key} system account is mapped; "
                 "configure it in the chart of accounts first")
    total = _d(row.total_amount)
    entry_id = str(uuid4())
    request_hash = sha256(
        f"project-expense:{row.id}:{total}:{expense_account.id}:"
        f"{payable.id}".encode()).hexdigest()
    journal = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{row.expense_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=row.expense_date,
        description=f"Project expense {row.expense_number} — "
                    f"{project.project_code} {row.category}"[:500],
        currency=base, base_currency=base, exchange_rate=Decimal("1"),
        status="draft", reference_type="project_expense",
        reference_id=row.id,
        idempotency_key=f"project_expense:{row.id}",
        request_hash=request_hash, created_by=user.id)
    db.add(journal)
    db.flush()
    db.add_all([
        JournalLine(
            company_id=company_id, entry_id=journal.id,
            account_id=expense_account.id, project_id=project_id,
            description=f"Project expense {row.expense_number}"[:300],
            debit=total, credit=Decimal(0),
            base_debit=total, base_credit=Decimal(0)),
        JournalLine(
            company_id=company_id, entry_id=journal.id,
            account_id=payable.id,
            description=f"Payable {row.expense_number}"[:300],
            debit=Decimal(0), credit=total,
            base_debit=Decimal(0), base_credit=total),
    ])
    row.status = "pending_post"
    row.journal_entry_id = journal.id
    _event(db, company_id, project, membership, user,
           "project_expense_journal_prepared",
           f"Expense {row.expense_number} journal prepared",
           details={"expense_id": row.id, "journal_entry_id": journal.id})
    _commit(db, "Expense journal conflict")
    return {"expense": _expense_out(row), "journal_entry_id": journal.id,
            "journal_status": journal.status,
            "posting_reference": journal.entry_number}


@router.post("/{project_id}/expenses/{expense_id}/record-payment")
def record_expense_payment(company_id: str, project_id: str,
                           expense_id: str, payload: PaymentIn,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    if membership.role not in (
            "company_admin", "finance_manager", "accounts_manager",
            "accounts_clerk"):
        raise HTTPException(403, "Only accounts/finance record payments")
    row = _expense(db, company_id, project_id, expense_id)
    if row.status not in ("approved", "pending_post", "posted"):
        raise HTTPException(409, "Only approved expenses can be paid")
    if _d(row.paid_amount) + payload.amount > _d(row.total_amount):
        raise HTTPException(422, "Payment exceeds outstanding amount")
    row.paid_amount = _d(row.paid_amount) + payload.amount
    _event(db, company_id, project, membership, user,
           "project_expense_payment",
           f"Expense {row.expense_number} payment {_s(payload.amount)}",
           details={"expense_id": row.id})
    _commit(db, "Expense conflict")
    return _expense_out(row)


# ---------------------------------------------------------------- labour
class LaborIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    membership_id: str
    phase_id: str | None = None
    department: str | None = Field(default=None, max_length=120)
    work_date: date
    hours: Decimal = Field(gt=0, le=744, max_digits=9, decimal_places=4)
    hourly_rate: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=2000)
    payroll_run_id: str | None = None


def _labor_out(db, row):
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == row.company_id,
        CompanyMembership.id == row.membership_id))
    person = db.get(User, member.user_id) if member else None
    return {
        "id": row.id, "project_id": row.project_id,
        "phase_id": row.phase_id, "membership_id": row.membership_id,
        "employee_name": person.full_name if person else None,
        "department": row.department, "work_date": row.work_date,
        "hours": _s(row.hours), "hourly_rate": _s(row.hourly_rate),
        "amount": _s(row.amount), "currency": row.currency,
        "description": row.description,
        "payroll_run_id": row.payroll_run_id, "status": row.status,
        "paid_amount": _s(row.paid_amount),
        "outstanding": _s(_d(row.amount) - _d(row.paid_amount)),
        "created_by": row.created_by, "approved_by": row.approved_by,
    }


def _labor(db, company_id, project_id, entry_id):
    row = db.scalar(select(ProjectLaborEntry).where(
        ProjectLaborEntry.company_id == company_id,
        ProjectLaborEntry.project_id == project_id,
        ProjectLaborEntry.id == entry_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Labour entry not found")
    return row


@router.get("/{project_id}/labor-entries")
def list_labor(company_id: str, project_id: str,
               status: str | None = None, phase_id: str | None = None,
               date_from: date | None = None, date_to: date | None = None,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _project(db, company_id, project_id, user)
    stmt = select(ProjectLaborEntry).where(
        ProjectLaborEntry.company_id == company_id,
        ProjectLaborEntry.project_id == project_id)
    if status:
        stmt = stmt.where(ProjectLaborEntry.status == status)
    if phase_id:
        stmt = stmt.where(ProjectLaborEntry.phase_id == phase_id)
    if date_from:
        stmt = stmt.where(ProjectLaborEntry.work_date >= date_from)
    if date_to:
        stmt = stmt.where(ProjectLaborEntry.work_date <= date_to)
    rows = db.scalars(stmt.order_by(
        ProjectLaborEntry.work_date.desc()).limit(500)).all()
    return [_labor_out(db, r) for r in rows]


@router.post("/{project_id}/labor-entries", status_code=201)
def create_labor(company_id: str, project_id: str, payload: LaborIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="create")
    _member(db, company_id, payload.membership_id)
    _phase(db, company_id, project_id, payload.phase_id)
    if payload.payroll_run_id and db.scalar(select(PayrollRun.id).where(
            PayrollRun.company_id == company_id,
            PayrollRun.id == payload.payroll_run_id)) is None:
        raise HTTPException(422, "Payroll run not found in this company")
    department = payload.department
    if department is None:
        profile = db.scalar(select(EmployeeProfile).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id == payload.membership_id))
        department = profile.department if profile else None
    row = ProjectLaborEntry(
        company_id=company_id, project_id=project_id,
        phase_id=payload.phase_id, membership_id=payload.membership_id,
        department=department, work_date=payload.work_date,
        hours=payload.hours, hourly_rate=payload.hourly_rate,
        amount=(payload.hours * payload.hourly_rate).quantize(
            Decimal("0.0001")),
        currency=(payload.currency or project.currency).upper(),
        description=payload.description,
        payroll_run_id=payload.payroll_run_id, status="submitted",
        created_by=user.id)
    db.add(row)
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_labor_created",
           f"Labour entry {_s(row.amount)} {row.currency} submitted",
           details={"labor_entry_id": row.id})
    _commit(db, "Labour entry conflict")
    db.refresh(row)
    return _labor_out(db, row)


@router.post("/{project_id}/labor-entries/{entry_id}/approve")
def approve_labor(company_id: str, project_id: str, entry_id: str,
                  payload: DecisionIn,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(403, "Only labour approvers may approve")
    row = _labor(db, company_id, project_id, entry_id)
    if row.status != "submitted":
        raise HTTPException(409, "Only submitted labour can be approved")
    if row.created_by == user.id and membership.role != "company_admin":
        raise HTTPException(
            409, "The creator cannot approve their own labour entry")
    if row.currency == project.currency:
        _check_budget_gate(db, company_id, project, _d(row.amount),
                           membership,
                           payload.over_budget_override_reason)
        row.over_budget_override_reason = (
            payload.over_budget_override_reason)
    row.status = "approved"
    row.approved_by = user.id
    row.approved_at = datetime.now(timezone.utc)
    _event(db, company_id, project, membership, user,
           "project_labor_approved",
           f"Labour entry {_s(row.amount)} approved",
           details={"labor_entry_id": row.id})
    _budget_alerts(db, company_id, project, membership, user,
                   f"labor:{row.id}")
    _commit(db, "Labour entry conflict")
    return _labor_out(db, row)


@router.post("/{project_id}/labor-entries/{entry_id}/reject")
def reject_labor(company_id: str, project_id: str, entry_id: str,
                 payload: DecisionIn,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in EXPENSE_APPROVER_ROLES:
        raise HTTPException(403, "Only labour approvers may reject")
    row = _labor(db, company_id, project_id, entry_id)
    if row.status != "submitted":
        raise HTTPException(409, "Only submitted labour can be rejected")
    row.status = "rejected"
    _event(db, company_id, project, membership, user,
           "project_labor_rejected", "Labour entry rejected",
           details={"labor_entry_id": row.id, "note": payload.note})
    _commit(db, "Labour entry conflict")
    return _labor_out(db, row)


@router.post("/{project_id}/labor-entries/{entry_id}/void")
def void_labor(company_id: str, project_id: str, entry_id: str,
               payload: DecisionIn,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="approve")
    if membership.role not in BUDGET_APPROVER_ROLES + ("accounts_manager",):
        raise HTTPException(403, "Only finance may void labour entries")
    row = _labor(db, company_id, project_id, entry_id)
    if _d(row.paid_amount) > 0:
        raise HTTPException(409, "Labour entry has payments recorded")
    row.status = "void"
    row.void_reason = payload.note
    _event(db, company_id, project, membership, user,
           "project_labor_voided", "Labour entry voided",
           details={"labor_entry_id": row.id, "note": payload.note})
    _commit(db, "Labour entry conflict")
    return _labor_out(db, row)


@router.post("/{project_id}/labor-entries/{entry_id}/record-payment")
def record_labor_payment(company_id: str, project_id: str, entry_id: str,
                         payload: PaymentIn,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership, project = _project(
        db, company_id, project_id, user, action="update")
    if membership.role not in (
            "company_admin", "finance_manager", "accounts_manager",
            "accounts_clerk"):
        raise HTTPException(403, "Only accounts/finance record payments")
    row = _labor(db, company_id, project_id, entry_id)
    if row.status != "approved":
        raise HTTPException(409, "Only approved labour can be paid")
    if _d(row.paid_amount) + payload.amount > _d(row.amount):
        raise HTTPException(422, "Payment exceeds outstanding amount")
    row.paid_amount = _d(row.paid_amount) + payload.amount
    _commit(db, "Labour entry conflict")
    return _labor_out(db, row)


# ---------------------------------------------------------------- materials
from app.procurement.inventory_tracking import (  # noqa: E402
    TrackingLotAllocationInput, apply_issue_tracking,
    apply_reservation_release_tracking, apply_reservation_tracking,
    apply_return_tracking,
)


class MaterialMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    phase_id: str | None = None
    # Explicit no-double-count flag: set False when the material was
    # already invoiced to this project through AP.
    counts_toward_actual: bool = True
    reservation_id: str | None = None
    lot_allocations: list[TrackingLotAllocationInput] = Field(
        default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=1000)


class MaterialReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    issue_movement_id: str
    warehouse_id: str
    bin_id: str | None = None
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(
        default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=1000)


class MaterialTransferIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    destination_project_id: str
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    phase_id: str | None = None
    destination_phase_id: str | None = None
    counts_toward_actual: bool = True
    notes: str | None = Field(default=None, max_length=1000)


def _material_project(db, company_id, project_id, user, write=False):
    membership = _access(db, company_id, user, "read")
    project = _get_project(db, company_id, project_id, membership, user)
    if write and membership.role not in MATERIAL_WRITE_ROLES:
        raise HTTPException(
            403, "Only warehouse/project/procurement management may "
                 "move project materials")
    return membership, project


def _stock(db, company_id, warehouse_id, bin_id, item_id):
    warehouse = get_warehouse(db, company_id, warehouse_id, lock=True)
    bin_record = (get_inventory_bin(db, company_id, warehouse.id, bin_id)
                  if bin_id else get_default_bin(
                      db, company_id, warehouse.id))
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == item_id,
        InventoryItem.company_id == company_id,
        InventoryItem.is_active.is_(True)))
    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")
    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == bin_record.id).with_for_update())
    return warehouse, bin_record, item, balance


def _available(db, company_id, warehouse_id, item_id, bin_id, balance):
    on_hand = _d(balance.quantity) if balance else Decimal(0)
    reserved = get_reserved_quantity(
        db, company_id, warehouse_id, item_id, bin_id)
    held = get_held_quantity(db, company_id, warehouse_id, item_id, bin_id)
    return on_hand, reserved, on_hand - reserved - held


def _movement_out(m, financial=True):
    return {
        "id": m.id, "movement_type": m.movement_type,
        "project_id": m.project_id, "phase_id": m.phase_id,
        "warehouse_id": m.warehouse_id, "bin_id": m.bin_id,
        "item_id": m.item_id, "quantity": _s(m.quantity),
        "unit_cost": (_s(m.unit_cost)
                      if financial and m.unit_cost is not None else None),
        "total_value": (_s(m.total_value)
                        if financial and m.total_value is not None
                        else None),
        "counts_toward_actual": bool(m.counts_toward_actual),
        "reference_type": m.reference_type,
        "reference_id": m.reference_id, "notes": m.notes,
        "created_by": m.created_by, "created_at": m.created_at,
    }


@router.post("/{project_id}/materials/reserve", status_code=201)
def reserve_material(company_id: str, project_id: str,
                     payload: MaterialMoveIn,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership, project = _material_project(
        db, company_id, project_id, user, write=True)
    _phase(db, company_id, project_id, payload.phase_id)
    warehouse, bin_record, item, balance = _stock(
        db, company_id, payload.warehouse_id, payload.bin_id,
        payload.item_id)
    on_hand, reserved, available = _available(
        db, company_id, warehouse.id, item.id, bin_record.id, balance)
    if payload.quantity > available:
        raise HTTPException(
            409, f"Insufficient available stock. On hand: {on_hand}, "
                 f"reserved: {reserved}, available: {available}")
    movement = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_record.id,
        movement_type="stock_reservation", quantity=payload.quantity,
        project_id=project_id, phase_id=payload.phase_id,
        reference_type="project_material_reservation",
        notes=payload.notes, created_by=user.id)
    db.add(movement)
    db.flush()
    movement.reference_id = movement.id
    apply_reservation_tracking(
        db=db, company_id=company_id, item=item,
        warehouse_id=warehouse.id, bin_id=bin_record.id,
        quantity=payload.quantity, movement=movement,
        lot_allocations=payload.lot_allocations,
        serial_ids=payload.serial_ids)
    _event(db, company_id, project, membership, user,
           "project_material_reserved",
           f"Reserved {_s(payload.quantity)} {item.unit} of {item.name}",
           details={"movement_id": movement.id, "item_id": item.id})
    _commit(db, "Reservation conflict")
    db.refresh(movement)
    return _movement_out(
        movement, membership.role not in NO_FINANCIALS_ROLES)


@router.post("/{project_id}/materials/reservations/{movement_id}/release")
def release_material_reservation(company_id: str, project_id: str,
                                 movement_id: str,
                                 payload: PaymentIn | None = None,
                                 user: User = Depends(get_current_user),
                                 db: Session = Depends(get_db)):
    membership, project = _material_project(
        db, company_id, project_id, user, write=True)
    reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.project_id == project_id,
        InventoryMovement.id == movement_id,
        InventoryMovement.movement_type == "stock_reservation")
        .with_for_update())
    if reservation is None:
        raise HTTPException(404, "Project reservation not found")
    released = _d(db.scalar(select(func.coalesce(
        func.sum(InventoryMovement.quantity), 0)).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation.id)))
    remaining = _d(reservation.quantity) - released
    quantity = payload.amount if payload else remaining
    if quantity <= 0 or quantity > remaining:
        raise HTTPException(
            409, "Release quantity exceeds remaining reservation")
    item = db.get(InventoryItem, reservation.item_id)
    release = InventoryMovement(
        company_id=company_id, warehouse_id=reservation.warehouse_id,
        item_id=reservation.item_id, bin_id=reservation.bin_id,
        movement_type="stock_reservation_release", quantity=quantity,
        project_id=project_id, phase_id=reservation.phase_id,
        reference_type="stock_reservation",
        reference_id=reservation.id, created_by=user.id)
    db.add(release)
    db.flush()
    apply_reservation_release_tracking(
        db=db, company_id=company_id, item=item,
        reservation=reservation, release_movement=release,
        lot_allocations=None, serial_ids=None)
    _event(db, company_id, project, membership, user,
           "project_material_reservation_released",
           f"Released reservation {_s(quantity)}",
           details={"movement_id": release.id})
    _commit(db, "Reservation release conflict")
    return _movement_out(release)


@router.post("/{project_id}/materials/issue", status_code=201)
def issue_material(company_id: str, project_id: str,
                   payload: MaterialMoveIn,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Partial/full issue to the project through existing stock +
    WAC valuation (issue_cost)."""
    membership, project = _material_project(
        db, company_id, project_id, user, write=True)
    _phase(db, company_id, project_id, payload.phase_id)
    warehouse, bin_record, item, balance = _stock(
        db, company_id, payload.warehouse_id, payload.bin_id,
        payload.item_id)
    on_hand, reserved, available = _available(
        db, company_id, warehouse.id, item.id, bin_record.id, balance)
    reservation = None
    if payload.reservation_id:
        reservation = db.scalar(select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.project_id == project_id,
            InventoryMovement.id == payload.reservation_id,
            InventoryMovement.movement_type == "stock_reservation")
            .with_for_update())
        if reservation is None or reservation.item_id != item.id \
                or reservation.warehouse_id != warehouse.id:
            raise HTTPException(422, "Reservation not found for this issue")
        released = _d(db.scalar(select(func.coalesce(
            func.sum(InventoryMovement.quantity), 0)).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type
            == "stock_reservation_release",
            InventoryMovement.reference_id == reservation.id)))
        if payload.quantity > _d(reservation.quantity) - released:
            raise HTTPException(
                409, "Issue quantity exceeds remaining reservation")
        available += payload.quantity  # own reservation is issuable
    if balance is None or payload.quantity > available \
            or payload.quantity > on_hand:
        raise HTTPException(
            409, f"Insufficient available stock. On hand: {on_hand}, "
                 f"reserved: {reserved}, available: {available}")
    balance.quantity = on_hand - payload.quantity
    movement = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_record.id, movement_type="issue",
        quantity=payload.quantity, project_id=project_id,
        phase_id=payload.phase_id,
        counts_toward_actual=payload.counts_toward_actual,
        reference_type="stock_issue", notes=payload.notes,
        created_by=user.id)
    db.add(movement)
    db.flush()
    movement.reference_id = movement.id
    apply_issue_tracking(
        db=db, company_id=company_id, item=item,
        warehouse_id=warehouse.id, bin_id=bin_record.id,
        quantity=payload.quantity, movement=movement,
        lot_allocations=payload.lot_allocations,
        serial_ids=payload.serial_ids)
    tx = issue_cost(
        db, company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, movement=movement,
        quantity=payload.quantity, user_id=user.id)
    movement.unit_cost = tx.unit_cost
    movement.total_value = tx.total_cost
    if reservation is not None:
        db.add(InventoryMovement(
            company_id=company_id, warehouse_id=warehouse.id,
            item_id=item.id, bin_id=bin_record.id,
            movement_type="stock_reservation_release",
            quantity=payload.quantity, project_id=project_id,
            phase_id=payload.phase_id,
            reference_type="stock_reservation",
            reference_id=reservation.id,
            notes=f"Fulfilled by project issue {movement.id}",
            created_by=user.id))
    _event(db, company_id, project, membership, user,
           "project_material_issued",
           f"Issued {_s(payload.quantity)} {item.unit} of {item.name} "
           f"({_s(tx.total_cost)})",
           details={"movement_id": movement.id, "item_id": item.id,
                    "total_value": _s(tx.total_cost)})
    if payload.counts_toward_actual:
        _budget_alerts(db, company_id, project, membership, user,
                       f"issue:{movement.id}")
    _commit(db, "Material issue conflict")
    db.refresh(movement)
    return {**_movement_out(movement),
            "balance_after": _s(balance.quantity),
            "cost_transaction_id": tx.id,
            "journal_entry_id": tx.journal_entry_id}


@router.post("/{project_id}/materials/return", status_code=201)
def return_material(company_id: str, project_id: str,
                    payload: MaterialReturnIn,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership, project = _material_project(
        db, company_id, project_id, user, write=True)
    issue = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.project_id == project_id,
        InventoryMovement.id == payload.issue_movement_id,
        InventoryMovement.movement_type == "issue").with_for_update())
    if issue is None:
        raise HTTPException(404, "Project issue movement not found")
    warehouse, bin_record, item, balance = _stock(
        db, company_id, payload.warehouse_id, payload.bin_id,
        issue.item_id)
    if balance is None:
        balance = InventoryBalance(
            company_id=company_id, warehouse_id=warehouse.id,
            item_id=item.id, bin_id=bin_record.id,
            quantity=Decimal(0))
        db.add(balance)
        db.flush()
    balance.quantity = _d(balance.quantity) + payload.quantity
    movement = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_record.id,
        movement_type="stock_return", quantity=payload.quantity,
        project_id=project_id, phase_id=issue.phase_id,
        counts_toward_actual=bool(issue.counts_toward_actual),
        reference_type="stock_issue", reference_id=issue.id,
        notes=payload.notes, created_by=user.id)
    db.add(movement)
    db.flush()
    apply_return_tracking(
        db=db, company_id=company_id, item=item,
        issue_movement_id=issue.id, warehouse_id=warehouse.id,
        bin_id=bin_record.id, quantity=payload.quantity,
        movement=movement, lot_allocations=payload.lot_allocations,
        serial_ids=payload.serial_ids)
    tx = return_cost(
        db, company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, movement=movement,
        issue_movement_id=issue.id, quantity=payload.quantity,
        user_id=user.id)
    movement.unit_cost = tx.unit_cost
    movement.total_value = tx.total_cost
    _event(db, company_id, project, membership, user,
           "project_material_returned",
           f"Returned {_s(payload.quantity)} {item.unit} of {item.name}",
           details={"movement_id": movement.id,
                    "issue_movement_id": issue.id})
    _commit(db, "Material return conflict")
    db.refresh(movement)
    return {**_movement_out(movement),
            "balance_after": _s(balance.quantity),
            "cost_transaction_id": tx.id}


def _site_quantity(db, company_id, project_id, item_id):
    received = Decimal(0)
    for receipt_model, line_model in (
            (InventoryReceipt, InventoryReceiptLine),
            (ManualInventoryReceipt, ManualInventoryReceiptLine)):
        received += _d(db.scalar(select(func.coalesce(
            func.sum(line_model.quantity), 0))
            .join(receipt_model,
                  line_model.receipt_id == receipt_model.id)
            .where(receipt_model.company_id == company_id,
                   receipt_model.project_id == project_id,
                   receipt_model.status == "posted",
                   line_model.company_id == company_id,
                   line_model.item_id == item_id)))
    net = received
    for m in db.scalars(select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.project_id == project_id,
            InventoryMovement.item_id == item_id)).all():
        if m.movement_type in ("project_transfer_in", "stock_return"):
            net += _d(m.quantity)
        elif m.movement_type in ("project_transfer_out", "issue"):
            net -= _d(m.quantity)
    return received, net


@router.post("/{project_id}/materials/transfer", status_code=201)
def transfer_material(company_id: str, project_id: str,
                      payload: MaterialTransferIn,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """Project-to-project transfer of site material. Physical stock
    and the WAC pool do not change (same warehouse); allocation and
    cost move between projects at current WAC, both sides recorded."""
    membership, project = _material_project(
        db, company_id, project_id, user, write=True)
    if payload.destination_project_id == project_id:
        raise HTTPException(422, "Destination project must differ")
    destination = _get_project(
        db, company_id, payload.destination_project_id, membership, user)
    _phase(db, company_id, project_id, payload.phase_id)
    _phase(db, company_id, destination.id, payload.destination_phase_id)
    warehouse, bin_record, item, balance = _stock(
        db, company_id, payload.warehouse_id, payload.bin_id,
        payload.item_id)
    _received, site_qty = _site_quantity(
        db, company_id, project_id, item.id)
    if payload.quantity > site_qty:
        raise HTTPException(
            409, f"Insufficient project site quantity: {site_qty} "
                 f"{item.unit} available to transfer")
    pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse.id,
        InventoryValuationBalance.item_id == item.id))
    unit_cost = _d(pool.average_unit_cost) if pool else Decimal(0)
    total_value = (unit_cost * payload.quantity).quantize(
        Decimal("0.0001"))
    transfer_id = str(uuid4())
    outgoing = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_record.id,
        movement_type="project_transfer_out",
        quantity=payload.quantity, project_id=project_id,
        phase_id=payload.phase_id, unit_cost=unit_cost,
        total_value=total_value,
        counts_toward_actual=payload.counts_toward_actual,
        reference_type="project_material_transfer",
        reference_id=transfer_id, notes=payload.notes,
        created_by=user.id)
    incoming = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id,
        item_id=item.id, bin_id=bin_record.id,
        movement_type="project_transfer_in",
        quantity=payload.quantity, project_id=destination.id,
        phase_id=payload.destination_phase_id, unit_cost=unit_cost,
        total_value=total_value,
        counts_toward_actual=payload.counts_toward_actual,
        reference_type="project_material_transfer",
        reference_id=transfer_id, notes=payload.notes,
        created_by=user.id)
    db.add_all([outgoing, incoming])
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_material_transferred_out",
           f"Transferred {_s(payload.quantity)} {item.unit} of "
           f"{item.name} to {destination.project_code}",
           details={"transfer_id": transfer_id,
                    "destination_project_id": destination.id,
                    "total_value": _s(total_value)})
    _event(db, company_id, destination, membership, user,
           "project_material_transferred_in",
           f"Received {_s(payload.quantity)} {item.unit} of "
           f"{item.name} from {project.project_code}",
           details={"transfer_id": transfer_id,
                    "source_project_id": project_id,
                    "total_value": _s(total_value)})
    _commit(db, "Material transfer conflict")
    return {"transfer_id": transfer_id,
            "outgoing": _movement_out(outgoing),
            "incoming": _movement_out(incoming)}


@router.get("/{project_id}/materials")
def project_materials(company_id: str, project_id: str,
                      phase_id: str | None = None,
                      date_from: date | None = None,
                      date_to: date | None = None,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership, project = _material_project(
        db, company_id, project_id, user)
    financial = membership.role not in NO_FINANCIALS_ROLES
    # Purchased (open+closed PO lines) vs received quantities.
    purchased = {}
    for _kind, order, items in _project_pos(db, company_id, project_id):
        if order.status == "cancelled":
            continue
        for item in items:
            key = getattr(item, "catalog_item_id", None) \
                or item.item_description
            entry = purchased.setdefault(key, {
                "item_key": key, "description": item.item_description,
                "purchased_quantity": Decimal(0),
                "purchased_value": Decimal(0)})
            qty = max(Decimal(0), _d(item.quantity)
                      - _d(item.cancelled_quantity))
            entry["purchased_quantity"] += qty
            entry["purchased_value"] += qty * _d(item.unit_price)
    received_by_item = {}
    for receipt_model, line_model in (
            (InventoryReceipt, InventoryReceiptLine),
            (ManualInventoryReceipt, ManualInventoryReceiptLine)):
        for line in db.scalars(select(line_model).join(
                receipt_model, line_model.receipt_id == receipt_model.id)
                .where(receipt_model.company_id == company_id,
                       receipt_model.project_id == project_id,
                       receipt_model.status == "posted",
                       line_model.company_id == company_id)).all():
            received_by_item[line.item_id] = received_by_item.get(
                line.item_id, Decimal(0)) + _d(line.quantity)
    movements = db.scalars(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.project_id == project_id)
        .order_by(InventoryMovement.created_at.desc()).limit(1000)).all()
    if phase_id:
        movements = [m for m in movements if m.phase_id == phase_id]
    if date_from:
        movements = [m for m in movements
                     if m.created_at and m.created_at.date() >= date_from]
    if date_to:
        movements = [m for m in movements
                     if m.created_at and m.created_at.date() <= date_to]
    by_item = {}
    for m in movements:
        entry = by_item.setdefault(m.item_id, {
            "item_id": m.item_id, "reserved_quantity": Decimal(0),
            "issued_quantity": Decimal(0),
            "returned_quantity": Decimal(0),
            "transferred_in_quantity": Decimal(0),
            "transferred_out_quantity": Decimal(0),
            "consumed_value": Decimal(0)})
        if m.movement_type == "stock_reservation":
            entry["reserved_quantity"] += _d(m.quantity)
        elif m.movement_type == "stock_reservation_release":
            entry["reserved_quantity"] -= _d(m.quantity)
        elif m.movement_type == "issue":
            entry["issued_quantity"] += _d(m.quantity)
            if m.counts_toward_actual:
                entry["consumed_value"] += _d(m.total_value)
        elif m.movement_type == "stock_return":
            entry["returned_quantity"] += _d(m.quantity)
            if m.counts_toward_actual:
                entry["consumed_value"] -= _d(m.total_value)
        elif m.movement_type == "project_transfer_in":
            entry["transferred_in_quantity"] += _d(m.quantity)
        elif m.movement_type == "project_transfer_out":
            entry["transferred_out_quantity"] += _d(m.quantity)
    items_out = []
    item_ids = set(by_item) | set(received_by_item)
    names = {i.id: i for i in db.scalars(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id.in_(item_ids or {"__none__"}))).all()}
    for item_id in sorted(item_ids):
        entry = by_item.get(item_id, {
            "reserved_quantity": Decimal(0), "issued_quantity": Decimal(0),
            "returned_quantity": Decimal(0),
            "transferred_in_quantity": Decimal(0),
            "transferred_out_quantity": Decimal(0),
            "consumed_value": Decimal(0)})
        received = received_by_item.get(item_id, Decimal(0))
        site = (received + entry["transferred_in_quantity"]
                + entry["returned_quantity"]
                - entry["transferred_out_quantity"]
                - entry["issued_quantity"])
        item = names.get(item_id)
        items_out.append({
            "item_id": item_id,
            "item_name": item.name if item else None,
            "sku": item.sku if item else None,
            "unit": item.unit if item else None,
            "received_quantity": _s(received),
            "reserved_quantity": _s(max(
                Decimal(0), entry["reserved_quantity"])),
            "issued_quantity": _s(entry["issued_quantity"]),
            "returned_quantity": _s(entry["returned_quantity"]),
            "net_issued_quantity": _s(
                entry["issued_quantity"] - entry["returned_quantity"]),
            "transferred_in_quantity": _s(
                entry["transferred_in_quantity"]),
            "transferred_out_quantity": _s(
                entry["transferred_out_quantity"]),
            "site_balance_quantity": _s(site),
            "consumed_value": (_s(entry["consumed_value"])
                               if financial else None),
        })
    return {
        "project_id": project_id,
        "purchased": [{
            "item_key": e["item_key"], "description": e["description"],
            "purchased_quantity": _s(e["purchased_quantity"]),
            "purchased_value": (_s(e["purchased_value"])
                                if financial else None),
        } for e in purchased.values()],
        "items": items_out,
        "movements": [_movement_out(m, financial) for m in movements],
        "financials_restricted": not financial,
    }


# ---------------------------------------------------------------- portfolio
@reports_router.get("/portfolio")
def portfolio(company_id: str, status: str | None = None,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    membership = _financial(db, company_id, user)
    stmt = _scope_stmt(db, select(Project).where(
        Project.company_id == company_id), company_id, membership, user)
    if status:
        stmt = stmt.where(Project.status == status)
    projects = db.scalars(stmt.order_by(Project.project_code)
                          .limit(500)).all()
    rows = [_dashboard_row(db, p, membership) for p in projects]
    by_currency = {}
    by_status = {}
    for project, row in zip(projects, rows):
        by_status[project.status] = by_status.get(project.status, 0) + 1
        bucket = by_currency.setdefault(project.currency, {
            "currency": project.currency, "projects": 0,
            "approved_budget": Decimal(0), "actual": Decimal(0),
            "committed_remaining": Decimal(0),
            "forecast_at_completion": Decimal(0),
            "outstanding": Decimal(0), "paid_total": Decimal(0),
            "contract_value": Decimal(0)})
        bucket["projects"] += 1
        for key in ("approved_budget", "actual", "committed_remaining",
                    "forecast_at_completion", "outstanding",
                    "paid_total", "contract_value"):
            bucket[key] += _d(row[key])
    from app.procurement.project_models import ProjectMilestone
    today = date.today()
    milestones = db.scalars(select(ProjectMilestone).where(
        ProjectMilestone.company_id == company_id,
        ProjectMilestone.project_id.in_(
            [p.id for p in projects] or ["__none__"]),
        ProjectMilestone.status == "pending")
        .order_by(ProjectMilestone.due_date).limit(100)).all()
    return {
        "projects": rows,
        "totals_by_currency": [{
            **{k: (_s(v) if isinstance(v, Decimal) else v)
               for k, v in bucket.items()},
        } for bucket in by_currency.values()],
        "count_by_status": by_status,
        "over_budget_projects": [
            {"id": r["id"], "project_code": r["project_code"],
             "alerts": r["alerts"],
             "budget_variance": r["budget_variance"]}
            for r in rows if r["alerts"]],
        "upcoming_milestones": [{
            "id": m.id, "project_id": m.project_id, "name": m.name,
            "due_date": m.due_date,
            "overdue": bool(m.due_date and m.due_date < today),
            "progress_percent": _s(m.progress_percent),
        } for m in milestones],
        "profit_restricted": membership.role not in PROFIT_ROLES,
    }


@router.get("/{project_id}/financials")
def project_financials(company_id: str, project_id: str,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership, project = _project(db, company_id, project_id, user)
    costs = project_costs(db, company_id, project)
    row = _dashboard_row(db, project, membership)
    return {
        "project": row, "costs": _costs_out(costs),
        "documents": costs["documents"],
        "budget": budget_status(company_id, project_id, user, db),
    }


@router.get("/{project_id}/timeline")
def project_timeline(company_id: str, project_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    from app.procurement.project_models import (
        ProjectEvent, ProjectMilestone,
    )
    membership, project = _project(
        db, company_id, project_id, user, financial=False)
    events = db.scalars(select(ProjectEvent).where(
        ProjectEvent.company_id == company_id,
        ProjectEvent.project_id == project_id)
        .order_by(ProjectEvent.created_at.desc()).limit(500)).all()
    milestones = db.scalars(select(ProjectMilestone).where(
        ProjectMilestone.company_id == company_id,
        ProjectMilestone.project_id == project_id)
        .order_by(ProjectMilestone.due_date)).all()
    financial = membership.role not in NO_FINANCIALS_ROLES
    return {
        "project_id": project_id, "status": project.status,
        "completion_percent": _s(project.completion_percent),
        "events": [{
            "id": e.id, "event_type": e.event_type,
            "summary": e.summary, "from_status": e.from_status,
            "to_status": e.to_status,
            "details": e.details if financial else None,
            "actor_user_id": e.actor_user_id,
            "actor_role": e.actor_role, "created_at": e.created_at,
        } for e in events],
        "milestones": [{
            "id": m.id, "name": m.name, "phase_id": m.phase_id,
            "due_date": m.due_date, "status": m.status,
            "progress_percent": _s(m.progress_percent),
            "budget_amount": _s(m.budget_amount) if financial else None,
        } for m in milestones],
    }


# ---------------------------------------------------------------- reports
REPORT_NAMES = (
    "budget_vs_actual", "budget_vs_committed", "procurement",
    "material_consumption", "supplier_invoices", "expenses",
    "payments_outstanding", "cost_by_category", "cost_by_phase",
    "profitability",
)


@reports_router.get("/reports")
def list_reports(company_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _financial(db, company_id, user)
    return {"reports": list(REPORT_NAMES),
            "filters": ["project_id", "status", "date_from", "date_to",
                        "supplier_id", "category", "phase_id",
                        "department"],
            "export": "Append ?format=csv"}


def _report_projects(db, company_id, membership, user, project_id,
                     status):
    stmt = _scope_stmt(db, select(Project).where(
        Project.company_id == company_id), company_id, membership, user)
    if project_id:
        stmt = stmt.where(Project.id == project_id)
    if status:
        stmt = stmt.where(Project.status == status)
    return db.scalars(stmt.order_by(Project.project_code)
                      .limit(500)).all()


def _in_range(value, date_from, date_to):
    if value is None:
        return date_from is None and date_to is None
    day = value.date() if isinstance(value, datetime) else value
    return (date_from is None or day >= date_from) and (
        date_to is None or day <= date_to)


@reports_router.get("/reports/{report_name}")
def project_report(company_id: str, report_name: str,
                   project_id: str | None = None,
                   status: str | None = None,
                   date_from: date | None = None,
                   date_to: date | None = None,
                   supplier_id: str | None = None,
                   category: str | None = None,
                   phase_id: str | None = None,
                   department: str | None = None,
                   format: str = Query(default="json"),
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _financial(db, company_id, user)
    if report_name not in REPORT_NAMES:
        raise HTTPException(404, "Report not found")
    if report_name == "profitability" \
            and membership.role not in PROFIT_ROLES:
        raise HTTPException(
            403, "Profitability is restricted to senior finance roles")
    projects = _report_projects(
        db, company_id, membership, user, project_id, status)
    rows = []
    for project in projects:
        costs = project_costs(db, company_id, project)
        base = {"project_id": project.id,
                "project_code": project.project_code,
                "project_name": project.name, "status": project.status,
                "currency": project.currency}
        if report_name == "budget_vs_actual":
            if category:
                rows.append({**base, "category": category,
                             "budget": costs["budget_by_category"].get(
                                 category),
                             "actual": costs["actual_by_category"].get(
                                 category)})
            else:
                rows.append({**base,
                             "approved_budget": _s(project.approved_budget),
                             "estimated_total": _s(costs["estimated_total"]),
                             "actual": _s(costs["actual"]),
                             "actual_source": costs["actual_source"],
                             "forecast_at_completion": _s(
                                 costs["forecast_at_completion"]),
                             "variance": _s(costs["budget_variance"]),
                             "utilization_percent": costs[
                                 "budget_utilization_percent"],
                             "alerts": ",".join(costs["alerts"])})
        elif report_name == "budget_vs_committed":
            rows.append({**base,
                         "approved_budget": _s(project.approved_budget),
                         "committed": _s(costs["committed"]),
                         "committed_remaining": _s(
                             costs["committed_remaining"]),
                         "actual": _s(costs["actual"]),
                         "remaining": _s(
                             _d(project.approved_budget)
                             - costs["actual"]
                             - costs["committed_remaining"])})
        elif report_name == "procurement":
            for doc in costs["documents"]["purchase_orders"]:
                if supplier_id and doc["supplier_id"] != supplier_id:
                    continue
                if not _in_range(doc["created_at"], date_from, date_to):
                    continue
                rows.append({**base, "po_id": doc["id"],
                             "po_number": doc["po_number"],
                             "kind": doc["kind"],
                             "supplier_id": doc["supplier_id"],
                             "po_status": doc["status"],
                             "open": doc["open"],
                             "net_total": doc["net_total"],
                             "po_currency": doc["currency"]})
        elif report_name == "material_consumption":
            materials = project_materials(
                company_id, project.id, phase_id, date_from, date_to,
                user, db)
            for item in materials["items"]:
                rows.append({**base, **item})
        elif report_name == "supplier_invoices":
            pos = _project_pos(db, company_id, project.id)
            for invoice in _project_ap_invoices(
                    db, company_id, project.id, pos):
                if supplier_id and invoice.supplier_id != supplier_id:
                    continue
                if not _in_range(invoice.invoice_date, date_from, date_to):
                    continue
                paid = sum((_d(p.amount) for p in db.scalars(select(
                    AccountsInstallmentPayment).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.invoice_id == invoice.id,
                    AccountsInstallmentPayment.status != "reversed")
                    ).all()), Decimal(0))
                rows.append({**base, "invoice_id": invoice.id,
                             "invoice_number": invoice.invoice_number,
                             "supplier_id": invoice.supplier_id,
                             "invoice_date": invoice.invoice_date,
                             "invoice_status": invoice.status,
                             "total_amount": _s(invoice.total_amount),
                             "paid": _s(paid),
                             "outstanding": _s(
                                 _d(invoice.total_amount) - paid),
                             "invoice_currency": invoice.currency})
        elif report_name == "expenses":
            for e in list_expenses(
                    company_id, project.id, None, category, supplier_id,
                    phase_id, date_from, date_to, user, db):
                if department and e["department"] != department:
                    continue
                rows.append({**base, "source": "project_expense", **e})
            if category in (None, "labor"):
                for entry in list_labor(
                        company_id, project.id, None, phase_id,
                        date_from, date_to, user, db):
                    if department and entry["department"] != department:
                        continue
                    rows.append({**base, "source": "labor", **entry})
        elif report_name == "payments_outstanding":
            rows.append({**base, "invoiced": _s(costs["invoiced"]),
                         "paid": _s(costs["paid"]),
                         "paid_total": _s(costs["paid_total"]),
                         "outstanding": _s(costs["outstanding"]),
                         "actual": _s(costs["actual"])})
        elif report_name == "cost_by_category":
            for cat in COST_CATEGORIES:
                if category and cat != category:
                    continue
                rows.append({**base, "category": cat,
                             "estimated": costs[
                                 "estimated_by_category"][cat],
                             "budget": costs["budget_by_category"][cat],
                             "committed": costs[
                                 "committed_by_category"][cat],
                             "actual": costs["actual_by_category"][cat],
                             "variance": _s(
                                 _d(costs["budget_by_category"][cat])
                                 - _d(costs["actual_by_category"][cat]))})
        elif report_name == "cost_by_phase":
            phases = db.scalars(select(ProjectPhase).where(
                ProjectPhase.company_id == company_id,
                ProjectPhase.project_id == project.id)
                .order_by(ProjectPhase.sequence)).all()
            for phase in phases:
                if phase_id and phase.id != phase_id:
                    continue
                expense_actual = sum((_d(e.total_amount) for e in
                    db.scalars(select(ProjectExpense).where(
                        ProjectExpense.company_id == company_id,
                        ProjectExpense.project_id == project.id,
                        ProjectExpense.phase_id == phase.id,
                        ProjectExpense.status.in_(
                            ("approved", "pending_post", "posted")),
                        ProjectExpense.ap_invoice_id.is_(None))).all()
                    if e.currency == project.currency), Decimal(0))
                labor_actual = sum((_d(r.amount) for r in db.scalars(
                    select(ProjectLaborEntry).where(
                        ProjectLaborEntry.company_id == company_id,
                        ProjectLaborEntry.project_id == project.id,
                        ProjectLaborEntry.phase_id == phase.id,
                        ProjectLaborEntry.status == "approved")).all()
                    if r.currency == project.currency), Decimal(0))
                material_actual = Decimal(0)
                for m in db.scalars(select(InventoryMovement).where(
                        InventoryMovement.company_id == company_id,
                        InventoryMovement.project_id == project.id,
                        InventoryMovement.phase_id == phase.id)).all():
                    if m.counts_toward_actual:
                        sign = {"issue": 1, "project_transfer_in": 1,
                                "stock_return": -1,
                                "project_transfer_out": -1}.get(
                                    m.movement_type, 0)
                        material_actual += sign * _d(m.total_value)
                actual = expense_actual + labor_actual + max(
                    Decimal(0), material_actual)
                rows.append({**base, "phase_id": phase.id,
                             "phase_code": phase.code,
                             "phase_name": phase.name,
                             "phase_status": phase.status,
                             "progress_percent": _s(
                                 phase.progress_percent),
                             "budget": _s(phase.budget_amount),
                             "actual": _s(actual),
                             "expense_actual": _s(expense_actual),
                             "labor_actual": _s(labor_actual),
                             "material_actual": _s(max(
                                 Decimal(0), material_actual)),
                             "variance": _s(
                                 _d(phase.budget_amount) - actual)})
        elif report_name == "profitability":
            revenue = costs["revenue"]
            profit = revenue - costs["actual"]
            rows.append({**base,
                         "contract_value": _s(project.contract_value),
                         "revenue": _s(revenue),
                         "actual": _s(costs["actual"]),
                         "profit": _s(profit),
                         "margin_percent": (
                             str((profit / revenue * 100).quantize(
                                 Decimal("0.0001")))
                             if revenue > 0 else None),
                         "forecast_profit": _s(
                             revenue - costs["forecast_at_completion"])})
    if format == "csv":
        buffer = io.StringIO()
        fields = list(rows[0].keys()) if rows else ["project_id"]
        writer = csv.DictWriter(buffer, fieldnames=fields,
                                extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                k: (v.isoformat() if isinstance(v, (date, datetime))
                    else v) for k, v in row.items()})
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="{report_name}.csv"'})
    if format != "json":
        raise HTTPException(422, "format must be json or csv")
    return {"report": report_name, "rows": rows, "count": len(rows),
            "filters": {"project_id": project_id, "status": status,
                        "date_from": date_from, "date_to": date_to,
                        "supplier_id": supplier_id, "category": category,
                        "phase_id": phase_id, "department": department}}
