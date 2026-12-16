"""Enterprise batch 4: projects + cost control.

Project master (unique code per company, manager, optional AR
customer, contract/tender value, approved budget, currency, physical
completion) linked to a simple cost-center master. Documents link to
a project through the nullable composite-FK ``project_id`` added to
purchase requests, both purchase-order tables, AP invoices, sales
orders and GL journal lines (ent20261213d). The free-text
``project_name``/``project_reference``/``cost_center`` fields are
kept; nothing is backfilled from them.

Cost stages (snapshots of the same money at different points -- they
are NEVER added together):

* ``requested``  approved purchase requests, estimated line value.
* ``committed``  open purchase orders (issued/received, not closed
  or cancelled), header total less cancelled-remaining line value.
* ``received``   posted goods receipts valued at PO line prices.
* ``invoiced``   approved AP invoices linked to the project directly
  or (legacy rows with no direct link) through their PO.
* ``paid``       AP installment payments (cheque settlements are
  payment rows too, so they are counted once) excluding reversed.
* ``actual``     posted GL expense lines tagged with the project when
  any exist (``actual_source="gl_project_tagged"``); otherwise the
  invoiced stage (``actual_source="ap_invoiced"``). The label always
  says which basis was used.
* ``committed_remaining`` = max(committed - invoiced-on-those-POs, 0):
  the still-uninvoiced part of open POs. Budget remaining is
  ``approved_budget - actual - committed_remaining`` so an invoiced
  PO is not counted twice.
* ``revenue``    posted AR invoices linked through project sales
  orders, less posted credit notes on those invoices.

Only documents in the project currency are summed; mismatched
documents are counted in ``currency_mismatch_documents`` and listed
in the detail view, never silently converted.

Permissions (central matrix, module ``projects``): read roles see
projects; ``project_manager`` is scoped to own projects (manager =
caller) for list/dashboard/detail and may create/update only own.
Profitability (revenue vs actual, profit, margin) is restricted to
general_manager / finance_manager / company_admin / board_member /
internal_auditor (auditor/board read-only, consistent with the
matrix; the sensitivity is noted -- they see profit but cannot act).
Other readers (project_manager, sales_manager, procurement_manager,
...) get budget/cost figures with profit fields null, and the
dedicated profitability endpoint returns 403. HR has no projects
access at all. Supplier purchase history is restricted to
company_admin / general_manager / finance_manager / accounts_manager
/ procurement_manager and never includes bank details.
"""

import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, set_tenant_context
from app.enterprise_foundation import log_audit, notify, notify_roles
from app.models import User
from app.permissions import require_module_access, role_has_access
from app.procurement.accounts_models import (
    AccountsInstallmentPayment, AccountsInvoice,
)
from app.procurement.ar_models import ARCreditNote, ARCustomer, ARInvoice
from app.procurement.enterprise_sales import SalesInvoiceLink, SalesOrder
from app.procurement.general_ledger_models import (
    JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.inventory_models import (
    InventoryCostTransaction, InventoryMovement, InventoryReceipt,
    InventoryReceiptLine, ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)
from app.procurement.project_finance_models import (
    COST_CATEGORIES, ProjectBudgetRevision, ProjectBudgetRevisionLine,
    ProjectCostEstimate, ProjectExpense, ProjectLaborEntry,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder, ManualPurchaseOrderItem,
)
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier, PurchaseRequest,
    PurchaseRequestItem,
)
from app.procurement.project_models import (
    PROJECT_STATUSES, PROJECT_TRANSITIONS, CostCenter, Project,
    ProjectCostCenter, ProjectEvent, ProjectMilestone,
    ProjectMilestoneAssignee, ProjectPhase, ProjectPhaseAssignee,
    ProjectTeamAssignment,
)
from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects",
    tags=["Projects"],
)
supplier_router = APIRouter(
    prefix="/procurement/companies/{company_id}/suppliers",
    tags=["Projects"],
)

Q4 = Decimal("0.0001")
PROFIT_ROLES = (
    "company_admin", "general_manager", "finance_manager",
    "board_member", "internal_auditor",
)
SUPPLIER_HISTORY_ROLES = (
    "company_admin", "general_manager", "finance_manager",
    "accounts_manager", "procurement_manager",
)
COST_CENTER_WRITE_ROLES = (
    "company_admin", "general_manager", "finance_manager",
    "operations_manager",
)
OPEN_PO_STATUSES = ("issued", "received")
#: Roles that may see project money. Assigned engineers/employees see
#: quantities and progress, never financials (Batch 3).
FINANCIAL_ROLES = (
    "company_admin", "company_admin_limited", "general_manager",
    "finance_manager", "operations_manager", "project_manager",
    "procurement_manager", "accounts_manager", "accounts_clerk",
    "board_member", "internal_auditor",
)
NO_FINANCIALS_ROLES = (
    "project_engineer", "employee", "warehouse_manager",
    "warehouse_user")


def _cost_category(value):
    v = str(value or "").strip().lower()
    if v in COST_CATEGORIES:
        return v
    if any(k in v for k in ("subcontract", "contractor")):
        return "subcontract"
    if any(k in v for k in ("labour", "labor", "salary", "wage")):
        return "labor"
    if any(k in v for k in ("equipment", "rental", "machinery", "plant")):
        return "equipment"
    if v:
        return "material"
    return "material"


def _by_category():
    return {c: Decimal(0) for c in COST_CATEGORIES}

STAGE_DEFINITIONS = {
    "requested": "Approved purchase requests at estimated line value",
    "committed": "Open (issued/received, not closed/cancelled) PO totals "
                 "less cancelled-remaining line value",
    "received": "Posted goods receipts valued at PO line unit prices",
    "invoiced": "Approved AP invoices linked directly or via their PO",
    "paid": "AP installment payments excluding reversed (cheque "
            "settlements are payment rows, counted once)",
    "actual": "Non-overlapping components: approved AP invoices + "
              "approved project expenses not on an AP invoice + "
              "approved labour + net inventory consumption charged "
              "to the project; when posted project-tagged GL expense "
              "lines exist they replace the invoiced component and "
              "only unposted components are added (see actual_source). "
              "Receipts and issues of already-invoiced material are "
              "physical stages, never added again",
    "committed_remaining": "Open PO value not yet invoiced; budget "
                           "remaining subtracts actual + this, so "
                           "invoiced POs are never double-counted",
    "revenue": "Posted AR invoices via project sales orders less "
               "posted credit notes",
}


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _q4(value: Decimal) -> Decimal:
    return value.quantize(Q4, rounding=ROUND_HALF_UP)


def _s(value) -> str:
    return str(_q4(_d(value)))


def _access(db, company_id, user, action):
    return require_module_access(db, company_id, user, "projects", action)


#: Roles scoped to projects they manage or are actively assigned to.
SCOPED_ROLES = ("project_manager", "project_engineer", "employee")
#: Roles that may manage team/structure regardless of assignment.
PROJECT_MANAGE_ROLES = (
    "company_admin", "general_manager", "operations_manager",
    "project_manager",
)
APPROVER_ROLES = (
    "company_admin", "general_manager", "operations_manager",
    "project_manager",
)


def _assigned_project_ids(db, company_id, user_id):
    """Projects a scoped user may see: active team assignment, or
    assignment to a phase/milestone of the project (so work
    assignment never creates a dead, inaccessible assignment)."""
    ids = set(db.scalars(select(ProjectTeamAssignment.project_id).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.user_id == user_id,
        ProjectTeamAssignment.is_active.is_(True))).all())
    membership_id = db.scalar(select(CompanyMembership.id).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user_id,
        CompanyMembership.is_active.is_(True)))
    if membership_id:
        ids.update(db.scalars(select(ProjectPhase.project_id)
            .join(ProjectPhaseAssignee,
                  ProjectPhaseAssignee.phase_id == ProjectPhase.id)
            .where(ProjectPhase.company_id == company_id,
                   ProjectPhaseAssignee.company_id == company_id,
                   ProjectPhaseAssignee.membership_id == membership_id)
            ).all())
        ids.update(db.scalars(select(ProjectMilestone.project_id)
            .join(ProjectMilestoneAssignee,
                  ProjectMilestoneAssignee.milestone_id
                  == ProjectMilestone.id)
            .where(ProjectMilestone.company_id == company_id,
                   ProjectMilestoneAssignee.company_id == company_id,
                   ProjectMilestoneAssignee.membership_id
                   == membership_id)).all())
    return ids


def _is_assigned(db, company_id, project_id, user_id):
    return project_id in _assigned_project_ids(db, company_id, user_id)


def _scope_stmt(db, stmt, company_id, membership, user):
    if membership.role in SCOPED_ROLES:
        assigned = _assigned_project_ids(db, company_id, user.id)
        stmt = stmt.where(or_(
            Project.manager_user_id == user.id,
            Project.id.in_(assigned or {"__none__"})))
    return stmt


def _event(db, company_id, project, membership, user, event_type,
           summary, from_status=None, to_status=None, details=None):
    """Project-facing history + generic audit, same transaction."""
    event = ProjectEvent(
        company_id=company_id, project_id=project.id,
        event_type=event_type, summary=summary[:500],
        from_status=from_status, to_status=to_status, details=details,
        actor_user_id=user.id, actor_role=membership.role)
    db.add(event)
    db.flush()
    _audit(db, company_id, membership, user, event_type, project.id,
           before={"status": from_status} if from_status else None,
           after={"status": to_status, "summary": summary[:500]}
           if to_status else {"summary": summary[:500]})
    return event


def _notify_project(db, company_id, project, *, type, title, body,
                    dedupe_suffix, exclude_user_id=None):
    """Notify manager + active team (deduped per event)."""
    recipients = set()
    if project.manager_user_id:
        recipients.add(project.manager_user_id)
    recipients.update(db.scalars(select(ProjectTeamAssignment.user_id).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project.id,
        ProjectTeamAssignment.is_active.is_(True))).all())
    recipients.discard(exclude_user_id)
    for user_id in sorted(recipients):
        notify(db, company_id=company_id, user_id=user_id, type=type,
               title=title, body=body, entity_type="project",
               entity_id=project.id,
               dedupe_key=f"project:{project.id}:{dedupe_suffix}:{user_id}")


def _audit(db, company_id, membership, user, action, record_id,
           before=None, after=None):
    log_audit(
        db, company_id=company_id, module="projects", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type="project", record_id=record_id,
        before_state=before, after_state=after,
    )


def _commit(db, conflict):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


# ------------------------------------------------------------- validation
def _validate_manager(db, company_id, manager_user_id):
    if manager_user_id is None:
        return
    member = db.scalar(select(CompanyMembership.id).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == manager_user_id,
        CompanyMembership.is_active.is_(True)))
    if member is None:
        raise HTTPException(
            422, "Project manager is not an active member of this company")


def _validate_customer(db, company_id, customer_id):
    if not customer_id:
        return
    customer = db.scalar(select(ARCustomer.id).where(
        ARCustomer.company_id == company_id, ARCustomer.id == customer_id))
    if customer is None:
        raise HTTPException(422, "Customer not found in this company")


def _validate_cost_centers(db, company_id, cost_center_ids):
    ids = list(dict.fromkeys(cost_center_ids or []))
    if not ids:
        return []
    rows = db.scalars(select(CostCenter).where(
        CostCenter.company_id == company_id,
        CostCenter.id.in_(ids),
        CostCenter.is_active.is_(True))).all()
    if len(rows) != len(ids):
        raise HTTPException(
            422, "One or more cost centers are not active in this company")
    return rows


def _currency(db, company_id, value):
    if value:
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise HTTPException(422, "Currency must be a three-letter ISO code")
        return code
    company = db.get(Company, company_id)
    return (company.currency or "AED").upper() if company else "AED"


def _get_project(db, company_id, project_id, membership, user, lock=False):
    stmt = select(Project).where(
        Project.company_id == company_id, Project.id == project_id)
    if lock:
        stmt = stmt.with_for_update()
    project = db.scalar(stmt)
    # Scoped roles only ever see projects they manage or are actively
    # assigned to; anything else is a 404, not a 403, so existence is
    # not leaked.
    if project is None or (
        membership.role in SCOPED_ROLES
        and project.manager_user_id != user.id
        and not _is_assigned(db, company_id, project.id, user.id)
    ):
        raise HTTPException(404, "Project not found")
    return project


def _cost_center_links(db, company_id, project_id):
    rows = db.execute(
        select(CostCenter)
        .join(ProjectCostCenter,
              ProjectCostCenter.cost_center_id == CostCenter.id)
        .where(
            ProjectCostCenter.company_id == company_id,
            ProjectCostCenter.project_id == project_id,
            CostCenter.company_id == company_id)
        .order_by(CostCenter.code)).scalars().all()
    return [{"id": r.id, "code": r.code, "name": r.name} for r in rows]


def _project_out(db, project):
    return {
        "id": project.id, "company_id": project.company_id,
        "project_code": project.project_code, "name": project.name,
        "description": project.description,
        "manager_user_id": project.manager_user_id,
        "customer_id": project.customer_id, "status": project.status,
        "start_date": project.start_date, "end_date": project.end_date,
        "contract_value": _s(project.contract_value),
        "approved_budget": _s(project.approved_budget),
        "currency": project.currency,
        "completion_percent": _s(project.completion_percent),
        "tender_reference": project.tender_reference,
        "project_type": project.project_type,
        "category": project.category,
        "client_name": project.client_name,
        "location": project.location,
        "estimated_cost": _s(project.estimated_cost),
        "actual_start_date": project.actual_start_date,
        "actual_end_date": project.actual_end_date,
        "approved_by_user_id": project.approved_by_user_id,
        "approved_at": project.approved_at,
        "archived_at": project.archived_at,
        "allowed_transitions": list(
            PROJECT_TRANSITIONS.get(project.status, ())),
        "cost_centers": _cost_center_links(
            db, project.company_id, project.id),
        "created_by": project.created_by,
        "created_at": project.created_at, "updated_at": project.updated_at,
    }


# ------------------------------------------------------- cost aggregation
def _project_pos(db, company_id, project_id):
    """Both PO tables linked to the project: [(kind, order, items)]."""
    result = []
    for kind, model, item_model in (
        ("rfq", PurchaseOrder, PurchaseOrderItem),
        ("manual", ManualPurchaseOrder, ManualPurchaseOrderItem),
    ):
        orders = db.scalars(select(model).where(
            model.company_id == company_id,
            model.project_id == project_id)
            .order_by(model.created_at)).all()
        for order in orders:
            items = db.scalars(select(item_model).where(
                item_model.company_id == company_id,
                item_model.purchase_order_id == order.id)).all()
            result.append((kind, order, items))
    return result


def _po_net_total(order, items) -> Decimal:
    cancelled_value = sum(
        (_d(i.cancelled_quantity) * _d(i.unit_price) for i in items),
        Decimal(0))
    return max(Decimal(0), _d(order.total_amount) - cancelled_value)


def _received_value(db, company_id, pos):
    """Posted receipts for the given POs at PO line unit prices."""
    total = Decimal(0)
    documents = []
    for kind, order, items in pos:
        price = {i.id: _d(i.unit_price) for i in items}
        receipt_model = (ManualInventoryReceipt if kind == "manual"
                         else InventoryReceipt)
        line_model = (ManualInventoryReceiptLine if kind == "manual"
                      else InventoryReceiptLine)
        rows = db.execute(
            select(receipt_model, line_model)
            .join(line_model, line_model.receipt_id == receipt_model.id)
            .where(
                receipt_model.company_id == company_id,
                receipt_model.purchase_order_id == order.id,
                receipt_model.status == "posted",
                line_model.company_id == company_id)).all()
        for receipt, line in rows:
            value = _d(line.quantity) * price.get(
                line.purchase_order_item_id, Decimal(0))
            total += value
            documents.append({
                "id": receipt.id, "receipt_number": receipt.receipt_number,
                "purchase_order_id": order.id, "po_number": order.po_number,
                "kind": kind, "status": receipt.status,
                "received_at": receipt.received_at,
                "value": _s(value), "currency": order.currency,
            })
    return total, documents


def _project_ap_invoices(db, company_id, project_id, pos):
    """Approved AP invoices for the project, deduped by invoice id.

    Direct ``project_id`` wins; legacy invoices without one are picked
    up through their PO's project link. An invoice linked to a
    *different* project directly is never pulled in via its PO.
    """
    po_ids = {order.id for _kind, order, _items in pos}
    rows = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.status == "approved",
        or_(
            AccountsInvoice.project_id == project_id,
            AccountsInvoice.project_id.is_(None),
        )).order_by(AccountsInvoice.created_at)).all()
    result = []
    for invoice in rows:
        if invoice.project_id == project_id:
            result.append(invoice)
        elif (invoice.purchase_order_id in po_ids
              or invoice.manual_purchase_order_id in po_ids):
            result.append(invoice)
    return result


def _paid_for_invoices(db, company_id, invoices, currency):
    if not invoices:
        return Decimal(0), []
    payments = db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.invoice_id.in_([i.id for i in invoices]),
        AccountsInstallmentPayment.status != "reversed")
        .order_by(AccountsInstallmentPayment.payment_date)).all()
    total = sum((_d(p.amount) for p in payments
                 if p.currency == currency), Decimal(0))
    documents = [{
        "id": p.id, "invoice_id": p.invoice_id, "amount": _s(p.amount),
        "currency": p.currency, "payment_date": p.payment_date,
        "status": p.status,
        "external_payment_reference": p.external_payment_reference,
    } for p in payments]
    return total, documents


def project_costs(db, company_id, project):
    """Stage aggregation for one project. See module docstring."""
    currency = project.currency
    mismatch = 0

    # Requested: approved PRs at estimated value.
    prs = db.scalars(select(PurchaseRequest).where(
        PurchaseRequest.company_id == company_id,
        PurchaseRequest.project_id == project.id,
        PurchaseRequest.status == "approved")
        .order_by(PurchaseRequest.created_at)).all()
    requested = Decimal(0)
    missing_estimates = 0
    pr_documents = []
    for pr in prs:
        items = db.scalars(select(PurchaseRequestItem).where(
            PurchaseRequestItem.purchase_request_id == pr.id)).all()
        value = Decimal(0)
        for item in items:
            if item.currency != currency:
                mismatch += 1
                continue
            if item.estimated_unit_price is None:
                missing_estimates += 1
                continue
            value += _d(item.quantity) * _d(item.estimated_unit_price)
        requested += value
        pr_documents.append({
            "id": pr.id, "request_number": pr.request_number,
            "status": pr.status, "estimated_value": _s(value),
            "currency": currency, "created_at": pr.created_at,
        })

    # Committed / received from both PO tables.
    pos = _project_pos(db, company_id, project.id)
    committed = Decimal(0)
    committed_by_category = _by_category()
    po_category = {}
    po_documents = []
    open_po_ids = set()
    for kind, order, items in pos:
        net = _po_net_total(order, items)
        is_open = order.status in OPEN_PO_STATUSES and not order.is_closed
        if order.currency != currency:
            mismatch += 1
        elif is_open:
            committed += net
            open_po_ids.add(order.id)
            allocated = Decimal(0)
            for item in items:
                value = max(Decimal(0), _d(item.quantity)
                            - _d(item.cancelled_quantity)) \
                    * _d(item.unit_price)
                cat = _cost_category(getattr(item, "category", None))
                committed_by_category[cat] += value
                allocated += value
            # Tax/discount difference lands on material so the
            # category split always sums to committed.
            committed_by_category["material"] += net - allocated
        if items:
            po_category[order.id] = _cost_category(
                getattr(items[0], "category", None))
        po_documents.append({
            "id": order.id, "kind": kind, "po_number": order.po_number,
            "supplier_id": order.supplier_id, "status": order.status,
            "is_closed": bool(order.is_closed), "open": is_open,
            "total_amount": _s(order.total_amount), "net_total": _s(net),
            "currency": order.currency,
            "project_reference": order.project_reference,
            "created_at": order.created_at,
        })
    same_currency_pos = [p for p in pos if p[1].currency == currency]
    received, receipt_documents = _received_value(
        db, company_id, same_currency_pos)

    # Invoiced / paid from AP.
    invoices = _project_ap_invoices(db, company_id, project.id, pos)
    invoiced = Decimal(0)
    invoiced_by_category = _by_category()
    invoiced_on_open_pos = Decimal(0)
    invoice_documents = []
    for invoice in invoices:
        if invoice.currency != currency:
            mismatch += 1
        else:
            invoiced += _d(invoice.total_amount)
            invoiced_by_category[po_category.get(
                invoice.purchase_order_id
                or invoice.manual_purchase_order_id, "other")] += \
                _d(invoice.total_amount)
            if (invoice.purchase_order_id in open_po_ids
                    or invoice.manual_purchase_order_id in open_po_ids):
                invoiced_on_open_pos += _d(invoice.total_amount)
        invoice_documents.append({
            "id": invoice.id, "invoice_number": invoice.invoice_number,
            "supplier_id": invoice.supplier_id, "status": invoice.status,
            "total_amount": _s(invoice.total_amount),
            "currency": invoice.currency,
            "purchase_order_id": invoice.purchase_order_id,
            "manual_purchase_order_id": invoice.manual_purchase_order_id,
            "project_id": invoice.project_id,
            "invoice_date": invoice.invoice_date,
        })
    same_currency_invoices = [i for i in invoices if i.currency == currency]
    paid, payment_documents = _paid_for_invoices(
        db, company_id, same_currency_invoices, currency)

    # Actual: project-tagged posted GL expense lines if any exist.
    gl_rows = db.execute(
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .join(LedgerAccount, LedgerAccount.id == JournalLine.account_id)
        .where(
            JournalLine.company_id == company_id,
            JournalLine.project_id == project.id,
            JournalEntry.company_id == company_id,
            JournalEntry.status == "posted",
            LedgerAccount.company_id == company_id,
            LedgerAccount.account_type == "expense")).all()
    gl_actual = Decimal(0)
    gl_counted = 0
    for line, entry in gl_rows:
        if entry.base_currency == currency:
            gl_actual += _d(line.base_debit) - _d(line.base_credit)
            gl_counted += 1
        elif entry.currency == currency:
            gl_actual += _d(line.debit) - _d(line.credit)
            gl_counted += 1
        else:
            mismatch += 1
    # --- Batch 3 additive components (never double-counted) ---
    def _journal_posted(entry_id):
        if not entry_id:
            return False
        return db.scalar(select(JournalEntry.status).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == entry_id)) == "posted"

    expenses = db.scalars(select(ProjectExpense).where(
        ProjectExpense.company_id == company_id,
        ProjectExpense.project_id == project.id,
        ProjectExpense.status.in_(
            ("approved", "pending_post", "posted")))
        .order_by(ProjectExpense.expense_date)).all()
    expense_total = Decimal(0)
    expense_paid = Decimal(0)
    expense_by_category = _by_category()
    expense_documents = []
    for e in expenses:
        counted = (e.currency == currency and not e.ap_invoice_id
                   and not _journal_posted(e.journal_entry_id))
        if e.currency != currency:
            mismatch += 1
        elif counted:
            expense_total += _d(e.total_amount)
            expense_by_category[e.category] += _d(e.total_amount)
        if e.currency == currency and not e.ap_invoice_id:
            expense_paid += _d(e.paid_amount)
        expense_documents.append({
            "id": e.id, "expense_number": e.expense_number,
            "category": e.category, "phase_id": e.phase_id,
            "expense_date": e.expense_date, "status": e.status,
            "total_amount": _s(e.total_amount), "currency": e.currency,
            "supplier_id": e.supplier_id,
            "employee_membership_id": e.employee_membership_id,
            "ap_invoice_id": e.ap_invoice_id,
            "journal_entry_id": e.journal_entry_id,
            "paid_amount": _s(e.paid_amount),
            "payment_status": e.payment_status,
            "counted_in_actual": bool(counted),
        })

    labor_rows = db.scalars(select(ProjectLaborEntry).where(
        ProjectLaborEntry.company_id == company_id,
        ProjectLaborEntry.project_id == project.id,
        ProjectLaborEntry.status == "approved")
        .order_by(ProjectLaborEntry.work_date)).all()
    labor_total = Decimal(0)
    labor_paid = Decimal(0)
    labor_documents = []
    for row in labor_rows:
        if row.currency != currency:
            mismatch += 1
        else:
            labor_total += _d(row.amount)
            labor_paid += _d(row.paid_amount)
        labor_documents.append({
            "id": row.id, "membership_id": row.membership_id,
            "phase_id": row.phase_id, "work_date": row.work_date,
            "hours": _s(row.hours), "amount": _s(row.amount),
            "currency": row.currency, "status": row.status,
            "payroll_run_id": row.payroll_run_id,
        })

    movements = db.scalars(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.project_id == project.id)
        .order_by(InventoryMovement.created_at)).all()
    inventory_consumption = Decimal(0)
    issued_value = Decimal(0)
    movement_documents = []
    for m in movements:
        value = _d(m.total_value)
        if not value:
            tx = db.scalar(select(InventoryCostTransaction).where(
                InventoryCostTransaction.company_id == company_id,
                InventoryCostTransaction.movement_id == m.id))
            value = _d(tx.total_cost) if tx else Decimal(0)
        sign = {"issue": 1, "project_transfer_in": 1,
                "stock_return": -1, "project_transfer_out": -1}.get(
                    m.movement_type, 0)
        if sign:
            issued_value += sign * value
        counted = bool(sign and m.counts_toward_actual)
        if counted:
            tx = db.scalar(select(InventoryCostTransaction).where(
                InventoryCostTransaction.company_id == company_id,
                InventoryCostTransaction.movement_id == m.id))
            if tx and _journal_posted(tx.journal_entry_id):
                counted = False  # already in the GL basis
            else:
                inventory_consumption += sign * value
        movement_documents.append({
            "id": m.id, "movement_type": m.movement_type,
            "item_id": m.item_id, "warehouse_id": m.warehouse_id,
            "phase_id": m.phase_id, "quantity": _s(m.quantity),
            "unit_cost": _s(m.unit_cost) if m.unit_cost is not None
            else None,
            "total_value": _s(value),
            "counts_toward_actual": bool(m.counts_toward_actual),
            "counted_in_actual": counted,
            "reference_type": m.reference_type,
            "reference_id": m.reference_id,
            "created_at": m.created_at,
        })
    # May be negative: transferring invoiced material out credits
    # the source project (destination is charged the same value).

    components = expense_total + labor_total + inventory_consumption
    if gl_counted:
        # GL replaces the invoiced component; only components not yet
        # in posted GL are added on top.
        actual, actual_source = gl_actual + components, "gl_project_tagged"
    elif components:
        actual, actual_source = invoiced + components, "components"
    else:
        actual, actual_source = invoiced, "ap_invoiced"

    actual_by_category = _by_category()
    for cat in COST_CATEGORIES:
        actual_by_category[cat] = (
            invoiced_by_category[cat] + expense_by_category[cat])
    actual_by_category["labor"] += labor_total
    actual_by_category["material"] += inventory_consumption

    # Estimates + approved budget split (latest approved revision).
    estimate_rows = db.scalars(select(ProjectCostEstimate).where(
        ProjectCostEstimate.company_id == company_id,
        ProjectCostEstimate.project_id == project.id)).all()
    estimated_by_category = _by_category()
    for row in estimate_rows:
        estimated_by_category[row.category] += _d(row.amount)
    estimated_total = sum(estimated_by_category.values(), Decimal(0))
    if not estimate_rows:
        estimated_total = _d(project.estimated_cost)
        estimated_by_category["other"] = estimated_total
    revision = db.scalar(select(ProjectBudgetRevision).where(
        ProjectBudgetRevision.company_id == company_id,
        ProjectBudgetRevision.project_id == project.id,
        ProjectBudgetRevision.status == "approved")
        .order_by(ProjectBudgetRevision.revision_number.desc()))
    budget_by_category = _by_category()
    budget_by_phase = {}
    if revision is not None:
        for line in db.scalars(select(ProjectBudgetRevisionLine).where(
                ProjectBudgetRevisionLine.company_id == company_id,
                ProjectBudgetRevisionLine.revision_id == revision.id)
                ).all():
            budget_by_category[line.category] += _d(line.amount)
            key = line.phase_id or "unallocated"
            budget_by_phase[key] = budget_by_phase.get(
                key, Decimal(0)) + _d(line.amount)
    budget_total = _d(project.approved_budget)
    budget_unallocated = budget_total - sum(
        budget_by_category.values(), Decimal(0))

    committed_remaining = max(Decimal(0), committed - invoiced_on_open_pos)

    # Revenue: posted AR invoices via project sales orders, net of
    # posted credit notes.
    orders = db.scalars(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.project_id == project.id)
        .order_by(SalesOrder.order_date)).all()
    revenue = Decimal(0)
    credited = Decimal(0)
    sales_documents = []
    ar_documents = []
    for order in orders:
        sales_documents.append({
            "id": order.id, "order_number": order.order_number,
            "customer_id": order.customer_id, "status": order.status,
            "total_amount": _s(order.total_amount),
            "currency": order.currency, "order_date": order.order_date,
        })
        links = db.scalars(select(SalesInvoiceLink).where(
            SalesInvoiceLink.company_id == company_id,
            SalesInvoiceLink.order_id == order.id)).all()
        for link in links:
            invoice = db.scalar(select(ARInvoice).where(
                ARInvoice.company_id == company_id,
                ARInvoice.id == link.ar_invoice_id))
            if invoice is None:
                continue
            if invoice.currency != currency:
                mismatch += 1
            elif invoice.status == "posted":
                revenue += _d(invoice.total_amount)
                credit = _d(db.scalar(select(func.coalesce(
                    func.sum(ARCreditNote.total_amount), 0)).where(
                    ARCreditNote.company_id == company_id,
                    ARCreditNote.invoice_id == invoice.id,
                    ARCreditNote.status == "posted",
                    ARCreditNote.currency == currency)))
                credited += credit
            ar_documents.append({
                "id": invoice.id, "invoice_number": invoice.invoice_number,
                "sales_order_id": order.id, "status": invoice.status,
                "total_amount": _s(invoice.total_amount),
                "currency": invoice.currency,
                "invoice_date": invoice.invoice_date,
            })
    revenue_net = revenue - credited
    paid_total = paid + expense_paid + labor_paid
    outstanding = max(Decimal(0), invoiced - paid) + max(
        Decimal(0),
        sum((_d(e.total_amount) - _d(e.paid_amount) for e in expenses
             if e.currency == currency and not e.ap_invoice_id),
            Decimal(0))) + max(Decimal(0), labor_total - labor_paid)
    forecast_at_completion = actual + committed_remaining
    budget_utilization = (
        _q4(forecast_at_completion / budget_total * 100)
        if budget_total > 0 else None)
    alerts = []
    if budget_total > 0 and forecast_at_completion > budget_total:
        alerts.append("over_budget_forecast")
    elif budget_utilization is not None and budget_utilization >= 80:
        alerts.append("budget_80_percent")
    if budget_total > 0 and actual > budget_total:
        alerts.append("actual_over_budget")

    return {
        "currency": currency,
        "requested": _q4(requested),
        "committed": _q4(committed),
        "received": _q4(received),
        "invoiced": _q4(invoiced),
        "paid": _q4(paid),
        "actual": _q4(actual),
        "actual_source": actual_source,
        "gl_tagged_expense_lines": gl_counted,
        "committed_remaining": _q4(committed_remaining),
        "revenue": _q4(revenue_net),
        "revenue_gross": _q4(revenue),
        "credit_notes": _q4(credited),
        "currency_mismatch_documents": mismatch,
        "missing_estimate_lines": missing_estimates,
        "estimated_total": _q4(estimated_total),
        "estimated_by_category": {
            k: _s(v) for k, v in estimated_by_category.items()},
        "budget_by_category": {
            k: _s(v) for k, v in budget_by_category.items()},
        "budget_by_phase": {k: _s(v) for k, v in budget_by_phase.items()},
        "budget_unallocated": _q4(budget_unallocated),
        "budget_revision_id": revision.id if revision else None,
        "committed_by_category": {
            k: _s(v) for k, v in committed_by_category.items()},
        "actual_by_category": {
            k: _s(v) for k, v in actual_by_category.items()},
        "actual_components": {
            "supplier_invoices": _s(invoiced),
            "project_expenses": _s(expense_total),
            "labor": _s(labor_total),
            "inventory_consumption": _s(inventory_consumption),
            "gl_tagged": _s(gl_actual),
        },
        "inventory_issued_value": _q4(issued_value),
        "paid_total": _q4(paid_total),
        "outstanding": _q4(outstanding),
        "forecast_at_completion": _q4(forecast_at_completion),
        "budget_variance": _q4(budget_total - forecast_at_completion),
        "budget_utilization_percent": (
            str(budget_utilization)
            if budget_utilization is not None else None),
        "alerts": alerts,
        "documents": {
            "purchase_requests": pr_documents,
            "purchase_orders": po_documents,
            "receipts": receipt_documents,
            "ap_invoices": invoice_documents,
            "ap_payments": payment_documents,
            "sales_orders": sales_documents,
            "sales_invoices": ar_documents,
            "project_expenses": expense_documents,
            "labor_entries": labor_documents,
            "inventory_movements": movement_documents,
        },
    }


def _dashboard_row(db, project, membership):
    costs = project_costs(db, project.company_id, project)
    budget = _d(project.approved_budget)
    contract = _d(project.contract_value)
    actual = costs["actual"]
    committed_remaining = costs["committed_remaining"]
    remaining_budget = budget - actual - committed_remaining
    consumption = (
        _q4((actual + committed_remaining) / budget * 100)
        if budget > 0 else None)
    can_profit = membership.role in PROFIT_ROLES
    no_financials = membership.role in NO_FINANCIALS_ROLES
    revenue = costs["revenue"]
    profit = revenue - actual if can_profit else None
    margin = (
        _q4(profit / revenue * 100)
        if can_profit and revenue > 0 else None)
    row = {
        "id": project.id, "project_code": project.project_code,
        "name": project.name, "status": project.status,
        "project_type": project.project_type,
        "category": project.category,
        "client_name": project.client_name,
        "location": project.location,
        "estimated_cost": _s(project.estimated_cost),
        "manager_user_id": project.manager_user_id,
        "customer_id": project.customer_id,
        "currency": project.currency,
        "start_date": project.start_date, "end_date": project.end_date,
        "contract_value": _s(contract),
        "approved_budget": _s(budget),
        "completion_percent": _s(project.completion_percent),
        "budget_consumption_percent": (
            str(consumption) if consumption is not None else None),
        "requested": _s(costs["requested"]),
        "committed": _s(costs["committed"]),
        "committed_remaining": _s(committed_remaining),
        "received": _s(costs["received"]),
        "invoiced": _s(costs["invoiced"]),
        "paid": _s(costs["paid"]),
        "actual": _s(actual),
        "actual_source": costs["actual_source"],
        "remaining_budget": _s(remaining_budget),
        "over_budget": bool(remaining_budget < 0),
        # Profitability is senior-only; other readers get nulls.
        "revenue": _s(revenue) if can_profit else None,
        "remaining_contract": (
            _s(contract - revenue) if can_profit else None),
        "profit": _s(profit) if profit is not None else None,
        "margin_percent": str(margin) if margin is not None else None,
        "profit_restricted": not can_profit,
        "currency_mismatch_documents": costs["currency_mismatch_documents"],
        "estimated_total": _s(costs["estimated_total"]),
        "outstanding": _s(costs["outstanding"]),
        "paid_total": _s(costs["paid_total"]),
        "forecast_at_completion": _s(costs["forecast_at_completion"]),
        "budget_variance": _s(costs["budget_variance"]),
        "budget_utilization_percent": costs["budget_utilization_percent"],
        "alerts": costs["alerts"],
        "financials_restricted": membership.role in NO_FINANCIALS_ROLES,
        "cost_centers": _cost_center_links(
            db, project.company_id, project.id),
    }
    if no_financials:
        for key in ("contract_value", "approved_budget", "estimated_cost",
                    "estimated_total", "budget_consumption_percent",
                    "requested", "committed", "committed_remaining",
                    "received", "invoiced", "paid", "paid_total",
                    "outstanding", "actual", "remaining_budget",
                    "forecast_at_completion", "budget_variance",
                    "budget_utilization_percent"):
            row[key] = None
        row["over_budget"] = None
        row["alerts"] = []
    return row


def _apply_transition(db, company_id, project, membership, user,
                      to_status, reason=None):
    """Guarded lifecycle transition; caller commits.

    Raises 422 for an illegal/guarded transition and 403 when the
    actor lacks approval authority. Stamps actual/approval/archive
    fields, writes history + audit, and notifies manager/team (and
    approver roles on submit). Returns the ProjectEvent.
    """
    from_status = project.status
    if to_status == from_status:
        return None
    if to_status not in PROJECT_TRANSITIONS.get(from_status, ()):
        raise HTTPException(
            422, f"Project cannot move from '{from_status}' to "
                 f"'{to_status}'; allowed: "
                 f"{', '.join(PROJECT_TRANSITIONS.get(from_status, ())) or 'none'}")
    if to_status == "approved":
        if not role_has_access(membership.role, "projects", "approve"):
            raise HTTPException(
                403, "Approving a project requires the projects "
                     "'approve' permission")
        if (project.created_by == user.id
                and membership.role != "company_admin"):
            raise HTTPException(
                403, "The project creator may not approve their own "
                     "project; another approver is required")
    if to_status in ("pending", "approved", "active") \
            and project.manager_user_id is None:
        raise HTTPException(
            422, "A project manager is required before this transition")
    if to_status == "completed" and _d(project.completion_percent) < 100:
        raise HTTPException(
            422, "Completion requires completion_percent = 100 "
                 f"(currently {_s(project.completion_percent)})")
    if to_status == "cancelled" and not (reason or "").strip():
        raise HTTPException(422, "Cancelling a project requires a reason")
    now = datetime.now(timezone.utc)
    project.status = to_status
    if to_status == "approved":
        project.approved_by_user_id = user.id
        project.approved_at = now
    if to_status == "active" and project.actual_start_date is None:
        project.actual_start_date = date.today()
    if to_status == "completed" and project.actual_end_date is None:
        project.actual_end_date = date.today()
    if to_status == "archived":
        project.archived_at = now
    summary = (f"Status {from_status} -> {to_status}"
               + (f": {reason.strip()}" if (reason or "").strip() else ""))
    event = _event(db, company_id, project, membership, user,
                   "project_status_changed", summary,
                   from_status=from_status, to_status=to_status,
                   details={"reason": (reason or "").strip() or None})
    _notify_project(
        db, company_id, project, type="project_status_changed",
        title=f"Project {project.project_code}: {to_status}",
        body=summary, dedupe_suffix=f"event:{event.id}",
        exclude_user_id=user.id)
    if to_status == "pending":
        notify_roles(
            db, company_id=company_id, roles=APPROVER_ROLES,
            type="project_pending_approval",
            title=f"Project {project.project_code} awaits approval",
            body=f"{project.name} was submitted for approval.",
            entity_type="project", entity_id=project.id,
            dedupe_key=f"project:{project.id}:pending:{event.id}",
            exclude_user_id=user.id)
    return event


# ------------------------------------------------------------------ schemas
class ProjectCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    # Optional: omitted codes are auto-numbered PRJ-0001, PRJ-0002, ...
    project_code: str | None = Field(default=None, min_length=1,
                                     max_length=60)
    name: str = Field(min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    manager_user_id: int | None = Field(default=None, gt=0)
    customer_id: str | None = Field(default=None, max_length=36)
    status: str = Field(
        default="draft",
        pattern="^(draft|pending|approved|active|on_hold|completed|cancelled|archived|tender|planned)$")
    start_date: date | None = None
    end_date: date | None = None
    contract_value: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    approved_budget: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    completion_percent: Decimal = Field(
        default=Decimal("0"), ge=0, le=100, max_digits=9, decimal_places=4)
    tender_reference: str | None = Field(default=None, max_length=120)
    project_type: str | None = Field(default=None, max_length=60)
    category: str | None = Field(default=None, max_length=60)
    client_name: str | None = Field(default=None, max_length=250)
    location: str | None = Field(default=None, max_length=250)
    estimated_cost: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    actual_start_date: date | None = None
    actual_end_date: date | None = None
    cost_center_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("name")
    @classmethod
    def _required_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    project_code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    manager_user_id: int | None = Field(default=None, gt=0)
    customer_id: str | None = Field(default=None, max_length=36)
    status: str | None = Field(
        default=None,
        pattern="^(draft|pending|approved|active|on_hold|completed|cancelled|archived|tender|planned)$")
    start_date: date | None = None
    end_date: date | None = None
    contract_value: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    approved_budget: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    completion_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    tender_reference: str | None = Field(default=None, max_length=120)
    project_type: str | None = Field(default=None, max_length=60)
    category: str | None = Field(default=None, max_length=60)
    client_name: str | None = Field(default=None, max_length=250)
    location: str | None = Field(default=None, max_length=250)
    estimated_cost: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    actual_start_date: date | None = None
    actual_end_date: date | None = None
    # Required when status moves to cancelled via PATCH.
    status_reason: str | None = Field(default=None, max_length=1000)
    cost_center_ids: list[str] | None = Field(default=None, max_length=50)


class CostCenterCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class CostCenterUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class ProjectTransition(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    to_status: str = Field(pattern="^(draft|pending|approved|active|"
                           "on_hold|completed|cancelled|archived|"
                           "tender|planned)$")
    reason: str | None = Field(default=None, max_length=1000)


def _check_dates(start, end):
    if start and end and end < start:
        raise HTTPException(422, "Project end date is before its start date")


def _replace_cost_centers(db, company_id, project, cost_centers):
    db.query(ProjectCostCenter).filter(
        ProjectCostCenter.company_id == company_id,
        ProjectCostCenter.project_id == project.id).delete(
        synchronize_session=False)
    db.flush()
    for center in cost_centers:
        db.add(ProjectCostCenter(
            company_id=company_id, project_id=project.id,
            cost_center_id=center.id))


# ------------------------------------------------------------- cost centers
def _cost_center_out(row):
    return {
        "id": row.id, "company_id": row.company_id, "code": row.code,
        "name": row.name, "description": row.description,
        "is_active": bool(row.is_active),
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


@router.get("/cost-centers")
def list_cost_centers(company_id: str,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(CostCenter).where(
        CostCenter.company_id == company_id)
        .order_by(CostCenter.code)).all()
    return [_cost_center_out(r) for r in rows]


@router.post("/cost-centers", status_code=201)
def create_cost_center(company_id: str, payload: CostCenterCreate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    if membership.role not in COST_CENTER_WRITE_ROLES:
        raise HTTPException(
            403, "Only admin, general/finance manager or operations "
                 "manager may create cost centers")
    row = CostCenter(
        company_id=company_id, code=payload.code.strip(),
        name=payload.name.strip(), description=payload.description,
        created_by=user.id)
    db.add(row)
    _commit(db, "Cost center code already exists in this company")
    db.refresh(row)
    return _cost_center_out(row)


@router.patch("/cost-centers/{cost_center_id}")
def update_cost_center(company_id: str, cost_center_id: str,
                       payload: CostCenterUpdate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    if membership.role not in COST_CENTER_WRITE_ROLES:
        raise HTTPException(
            403, "Only admin, general/finance manager or operations "
                 "manager may update cost centers")
    row = db.scalar(select(CostCenter).where(
        CostCenter.company_id == company_id,
        CostCenter.id == cost_center_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Cost center not found")
    for field in ("code", "name", "description", "is_active"):
        if field in payload.model_fields_set:
            value = getattr(payload, field)
            if isinstance(value, str):
                value = value.strip() or None
                if field in ("code", "name") and not value:
                    raise HTTPException(422, f"{field} cannot be empty")
            setattr(row, field, value)
    _commit(db, "Cost center code already exists in this company")
    db.refresh(row)
    return _cost_center_out(row)


# ------------------------------------------------------------------- CRUD
def _next_project_code(db, company_id):
    codes = db.scalars(select(Project.project_code).where(
        Project.company_id == company_id)).all()
    highest = 0
    for code in codes:
        match = re.fullmatch(r"PRJ-(\d+)", (code or "").strip().upper())
        if match:
            highest = max(highest, int(match.group(1)))
    return f"PRJ-{highest + 1:04d}"


@router.post("", status_code=201)
def create_project(company_id: str, payload: ProjectCreate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if membership.role in (
            "project_engineer", "employee", "finance_manager",
            "accounts_manager", "accounts_clerk"):
        raise HTTPException(
            403, "This role works on existing projects and "
                 "may not create projects")
    if payload.status in ("completed", "cancelled", "archived"):
        raise HTTPException(
            422, "A project cannot be created directly in "
                 f"'{payload.status}'")
    if payload.status in ("approved", "active") and not role_has_access(
            membership.role, "projects", "approve"):
        raise HTTPException(
            403, "Creating a project directly as approved/active "
                 "requires the projects 'approve' permission; "
                 "create it as draft and submit it instead")
    manager_user_id = payload.manager_user_id
    if membership.role == "project_manager":
        if manager_user_id is not None and manager_user_id != user.id:
            raise HTTPException(
                403, "A project manager may only create own projects")
        manager_user_id = user.id
    _validate_manager(db, company_id, manager_user_id)
    _validate_customer(db, company_id, payload.customer_id)
    centers = _validate_cost_centers(db, company_id, payload.cost_center_ids)
    _check_dates(payload.start_date, payload.end_date)
    _check_dates(payload.actual_start_date, payload.actual_end_date)
    explicit_code = (payload.project_code or "").strip().upper() or None
    # Auto-numbering retries on the unique constraint (the arbiter
    # under concurrency); an explicit duplicate code is a 409.
    for _attempt in range(5):
        project = Project(
            company_id=company_id,
            project_code=explicit_code or _next_project_code(db, company_id),
            name=payload.name.strip(), description=payload.description,
            manager_user_id=manager_user_id, customer_id=payload.customer_id,
            status=payload.status, start_date=payload.start_date,
            end_date=payload.end_date, contract_value=payload.contract_value,
            approved_budget=payload.approved_budget,
            currency=_currency(db, company_id, payload.currency),
            completion_percent=payload.completion_percent,
            tender_reference=payload.tender_reference,
            project_type=payload.project_type, category=payload.category,
            client_name=payload.client_name, location=payload.location,
            estimated_cost=payload.estimated_cost,
            actual_start_date=payload.actual_start_date,
            actual_end_date=payload.actual_end_date, created_by=user.id)
        if payload.status == "approved":
            project.approved_by_user_id = user.id
            project.approved_at = datetime.now(timezone.utc)
        if payload.status == "active" and project.actual_start_date is None:
            project.actual_start_date = date.today()
        db.add(project)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
            if explicit_code:
                raise HTTPException(
                    409, "Project code already exists in this company")
    else:
        raise HTTPException(
            409, "Project code already exists in this company")
    _replace_cost_centers(db, company_id, project, centers)
    _event(db, company_id, project, membership, user, "project_created",
           f"Project {project.project_code} created ({project.status})",
           to_status=project.status)
    if manager_user_id and manager_user_id != user.id:
        notify(db, company_id=company_id, user_id=manager_user_id,
               type="project_assigned_manager",
               title=f"You manage project {project.project_code}",
               body=project.name, entity_type="project",
               entity_id=project.id,
               dedupe_key=f"project:{project.id}:manager:{manager_user_id}")
    _commit(db, "Project code already exists in this company")
    db.refresh(project)
    return _project_out(db, project)


@router.get("/purchase-order-options")
def purchase_order_project_options(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Minimal active-project selector for procurement PO creation.

    Procurement users receive only the fields needed to link a PO; this
    does not grant access to project financials, documents, or detail APIs.
    """
    set_tenant_context(db, company_id)
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None:
        raise HTTPException(403, "Active company membership required")
    if membership.role not in (
        "company_admin", "general_manager",
        "procurement_manager", "procurement_user",
    ):
        raise HTTPException(403, "You cannot select projects for purchase orders")
    rows = db.scalars(select(Project).where(
        Project.company_id == company_id,
        Project.status == "active",
    ).order_by(Project.project_code).limit(500)).all()
    return [{
        "id": project.id,
        "code": project.project_code,
        "name": project.name,
        "status": project.status,
    } for project in rows]


@router.get("")
def list_projects(company_id: str, status: str | None = None,
                  manager_user_id: int | None = None,
                  customer_id: str | None = None,
                  project_type: str | None = None,
                  category: str | None = None,
                  q: str | None = Query(default=None, max_length=120),
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    set_tenant_context(db, company_id)
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None:
        raise HTTPException(403, "Active company membership required")
    if membership.role == "procurement_user":
        return []
    membership = _access(db, company_id, user, "read")
    stmt = _scope_stmt(db, select(Project).where(
        Project.company_id == company_id), company_id, membership, user)
    if status in PROJECT_STATUSES:
        stmt = stmt.where(Project.status == status)
    if manager_user_id is not None:
        stmt = stmt.where(Project.manager_user_id == manager_user_id)
    if customer_id:
        stmt = stmt.where(Project.customer_id == customer_id)
    if project_type:
        stmt = stmt.where(Project.project_type == project_type)
    if category:
        stmt = stmt.where(Project.category == category)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Project.project_code.ilike(like),
                              Project.name.ilike(like)))
    rows = db.scalars(stmt.order_by(Project.project_code).limit(500)).all()
    return [_project_out(db, r) for r in rows]


@router.get("/dashboard")
def projects_dashboard(company_id: str, status: str | None = None,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    stmt = _scope_stmt(db, select(Project).where(
        Project.company_id == company_id), company_id, membership, user)
    if status in PROJECT_STATUSES:
        stmt = stmt.where(Project.status == status)
    rows = db.scalars(stmt.order_by(Project.project_code).limit(500)).all()
    return {
        "projects": [_dashboard_row(db, r, membership) for r in rows],
        "stage_definitions": STAGE_DEFINITIONS,
        "profit_restricted": membership.role not in PROFIT_ROLES,
    }


@router.get("/{project_id}")
def get_project(company_id: str, project_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    project = _get_project(db, company_id, project_id, membership, user)
    costs = project_costs(db, company_id, project)
    if membership.role in NO_FINANCIALS_ROLES:
        out = _project_out(db, project)
        for key in ("contract_value", "approved_budget", "estimated_cost"):
            out[key] = None
        return {
            **out,
            "dashboard": _dashboard_row(db, project, membership),
            "costs": None, "documents": {},
            "financials_restricted": True,
            "stage_definitions": STAGE_DEFINITIONS,
        }
    return {
        **_project_out(db, project),
        "dashboard": _dashboard_row(db, project, membership),
        "costs": {
            key: (_s(value) if isinstance(value, Decimal) else value)
            for key, value in costs.items() if key != "documents"
        },
        "documents": costs["documents"],
        "stage_definitions": STAGE_DEFINITIONS,
    }


@router.get("/{project_id}/profitability")
def project_profitability(company_id: str, project_id: str,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    if membership.role not in PROFIT_ROLES:
        raise HTTPException(
            403, "Project profitability is restricted to general "
                 "manager, finance manager, company admin, board "
                 "member and internal auditor")
    project = _get_project(db, company_id, project_id, membership, user)
    costs = project_costs(db, company_id, project)
    revenue, actual = costs["revenue"], costs["actual"]
    profit = revenue - actual
    return {
        "project_id": project.id, "project_code": project.project_code,
        "currency": project.currency,
        "contract_value": _s(project.contract_value),
        "approved_budget": _s(project.approved_budget),
        "revenue": _s(revenue), "revenue_gross": _s(costs["revenue_gross"]),
        "credit_notes": _s(costs["credit_notes"]),
        "actual_cost": _s(actual), "actual_source": costs["actual_source"],
        "invoiced": _s(costs["invoiced"]), "paid": _s(costs["paid"]),
        "committed": _s(costs["committed"]),
        "committed_remaining": _s(costs["committed_remaining"]),
        "profit": _s(profit),
        "margin_percent": (
            str(_q4(profit / revenue * 100)) if revenue > 0 else None),
        "completion_percent": _s(project.completion_percent),
    }


@router.patch("/{project_id}")
def update_project(company_id: str, project_id: str, payload: ProjectUpdate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    if membership.role in (
            "finance_manager", "accounts_manager", "accounts_clerk"):
        raise HTTPException(
            403, "Finance/accounts act through budget revisions and "
                 "expense approvals, not direct project edits")
    project = _get_project(
        db, company_id, project_id, membership, user, lock=True)
    fields = payload.model_fields_set - {"status_reason"}
    if membership.role == "project_engineer":
        # Assigned engineers report progress only; structure, budget
        # and lifecycle stay with manager/admin/operations roles.
        if not fields <= {"completion_percent"}:
            raise HTTPException(
                403, "Engineers may only update completion_percent "
                     "on assigned projects")
        if project.status not in ("active", "on_hold", "approved"):
            raise HTTPException(
                422, "Progress can only be reported on an approved, "
                     "active or on-hold project")
    if membership.role == "project_manager" and (
        "manager_user_id" in fields
        and payload.manager_user_id != user.id
    ):
        raise HTTPException(
            403, "A project manager may not reassign own projects")
    archiving_only = fields == {"status"} and payload.status == "archived"
    if project.status in ("completed", "cancelled", "archived") \
            and not archiving_only:
        raise HTTPException(
            422, f"A {project.status} project is read-only"
                 + (" except archiving"
                    if project.status != "archived" else ""))
    before = {"project_code": project.project_code,
              "status": project.status,
              "approved_budget": _s(project.approved_budget),
              "contract_value": _s(project.contract_value)}
    if "manager_user_id" in fields:
        _validate_manager(db, company_id, payload.manager_user_id)
    if "customer_id" in fields:
        _validate_customer(db, company_id, payload.customer_id)
    centers = None
    if "cost_center_ids" in fields:
        centers = _validate_cost_centers(
            db, company_id, payload.cost_center_ids or [])
    to_status = payload.status if "status" in fields else None
    for field in (
        "project_code", "name", "description", "manager_user_id",
        "customer_id", "start_date", "end_date",
        "contract_value", "approved_budget", "completion_percent",
        "tender_reference", "project_type", "category", "client_name",
        "location", "estimated_cost", "actual_start_date",
        "actual_end_date",
    ):
        if field in fields:
            value = getattr(payload, field)
            if field in ("project_code", "name"):
                value = (value or "").strip()
                if field == "project_code":
                    value = value.upper()
                if not value:
                    raise HTTPException(422, f"{field} cannot be empty")
            if field in ("contract_value", "approved_budget",
                         "completion_percent", "estimated_cost") \
                    and value is None:
                raise HTTPException(422, f"{field} cannot be null")
            setattr(project, field, value)
    if "currency" in fields and payload.currency:
        project.currency = _currency(db, company_id, payload.currency)
    _check_dates(project.start_date, project.end_date)
    _check_dates(project.actual_start_date, project.actual_end_date)
    if centers is not None:
        _replace_cost_centers(db, company_id, project, centers)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Project code already exists in this company")
    if to_status is not None and to_status != before["status"]:
        _apply_transition(db, company_id, project, membership, user,
                          to_status, reason=payload.status_reason)
    elif fields:
        _event(db, company_id, project, membership, user,
               "project_updated",
               f"Project {project.project_code} updated "
               f"({', '.join(sorted(fields))})",
               details={"fields": sorted(fields),
                        "before": before,
                        "approved_budget": _s(project.approved_budget),
                        "contract_value": _s(project.contract_value)})
    _commit(db, "Project code already exists in this company")
    db.refresh(project)
    return _project_out(db, project)


@router.post("/{project_id}/transition")
def transition_project(company_id: str, project_id: str,
                       payload: ProjectTransition,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    # Approvers such as the general manager hold projects
    # read+approve without update; approval must still work, while
    # every other transition requires update.
    membership = _access(db, company_id, user, "read")
    if payload.to_status == "approved":
        if not role_has_access(membership.role, "projects", "approve"):
            raise HTTPException(
                403, "Approving a project requires the projects "
                     "'approve' permission")
    elif not role_has_access(membership.role, "projects", "update"):
        raise HTTPException(
            403, "Changing project lifecycle status requires the "
                 "projects 'update' permission")
    if membership.role == "project_engineer":
        raise HTTPException(
            403, "Engineers may not change project lifecycle status")
    project = _get_project(
        db, company_id, project_id, membership, user, lock=True)
    _apply_transition(db, company_id, project, membership, user,
                      payload.to_status, reason=payload.reason)
    _commit(db, "Project transition conflict")
    db.refresh(project)
    return _project_out(db, project)


@router.delete("/{project_id}")
def delete_project(company_id: str, project_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "delete")
    project = _get_project(
        db, company_id, project_id, membership, user, lock=True)
    linked = (
        db.scalar(select(PurchaseRequest.id).where(
            PurchaseRequest.company_id == company_id,
            PurchaseRequest.project_id == project.id).limit(1))
        or db.scalar(select(PurchaseOrder.id).where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.project_id == project.id).limit(1))
        or db.scalar(select(ManualPurchaseOrder.id).where(
            ManualPurchaseOrder.company_id == company_id,
            ManualPurchaseOrder.project_id == project.id).limit(1))
        or db.scalar(select(AccountsInvoice.id).where(
            AccountsInvoice.company_id == company_id,
            AccountsInvoice.project_id == project.id).limit(1))
        or db.scalar(select(SalesOrder.id).where(
            SalesOrder.company_id == company_id,
            SalesOrder.project_id == project.id).limit(1))
        or db.scalar(select(JournalLine.id).where(
            JournalLine.company_id == company_id,
            JournalLine.project_id == project.id).limit(1))
    )
    if linked:
        raise HTTPException(
            409, "Project has linked documents and cannot be deleted; "
                 "set its status to cancelled instead")
    code = project.project_code
    _audit(db, company_id, membership, user, "project_deleted", project.id,
           before={"project_code": code, "status": project.status})
    db.delete(project)
    db.commit()
    return {"deleted": True, "project_code": code}


# -------------------------------------------------------- supplier history
@supplier_router.get("/{supplier_id}/purchase-history")
def supplier_purchase_history(
    company_id: str, supplier_id: str, project_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Purchase totals for one supplier. Bank details are never
    included; finance/procurement-manager restricted."""
    membership = require_module_access(
        db, company_id, user, "procurement", "read")
    if membership.role not in SUPPLIER_HISTORY_ROLES:
        raise HTTPException(
            403, "Supplier purchase history is restricted to finance "
                 "and procurement-manager roles")
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
        ProcurementSupplier.id == supplier_id))
    if supplier is None:
        raise HTTPException(404, "Supplier not found")
    project = None
    if project_id:
        project = db.scalar(select(Project).where(
            Project.company_id == company_id, Project.id == project_id))
        if project is None:
            raise HTTPException(422, "Project not found in this company")

    pos = []
    for kind, model, item_model in (
        ("rfq", PurchaseOrder, PurchaseOrderItem),
        ("manual", ManualPurchaseOrder, ManualPurchaseOrderItem),
    ):
        stmt = select(model).where(
            model.company_id == company_id,
            model.supplier_id == supplier_id)
        if project is not None:
            stmt = stmt.where(model.project_id == project.id)
        for order in db.scalars(stmt.order_by(model.created_at)).all():
            items = db.scalars(select(item_model).where(
                item_model.company_id == company_id,
                item_model.purchase_order_id == order.id)).all()
            pos.append((kind, order, items))

    invoices_stmt = select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.supplier_id == supplier_id,
        AccountsInvoice.status == "approved")
    if project is not None:
        po_ids = [order.id for _k, order, _i in pos]
        invoices_stmt = invoices_stmt.where(or_(
            AccountsInvoice.project_id == project.id,
            AccountsInvoice.purchase_order_id.in_(po_ids or ["__none__"]),
            AccountsInvoice.manual_purchase_order_id.in_(
                po_ids or ["__none__"]),
        ))
    invoices = db.scalars(
        invoices_stmt.order_by(AccountsInvoice.created_at)).all()
    if project is not None:
        # An invoice directly linked to another project is not pulled
        # in through its PO.
        invoices = [i for i in invoices
                    if i.project_id in (None, project.id)]

    project_codes = {
        p.id: p.project_code for p in db.scalars(select(Project).where(
            Project.company_id == company_id)).all()}

    by_currency = {}

    def bucket(currency):
        return by_currency.setdefault(currency, {
            "currency": currency, "po_count": 0, "open_po_count": 0,
            "po_total": Decimal(0), "open_po_total": Decimal(0),
            "invoiced": Decimal(0), "paid": Decimal(0),
            "outstanding": Decimal(0),
        })

    by_project = {}
    for kind, order, items in pos:
        if order.status == "cancelled":
            continue
        net = _po_net_total(order, items)
        entry = bucket(order.currency)
        entry["po_count"] += 1
        if order.status in OPEN_PO_STATUSES:
            entry["po_total"] += net
            if not order.is_closed:
                entry["open_po_count"] += 1
                entry["open_po_total"] += net
        key = order.project_id or ""
        proj = by_project.setdefault(key, {
            "project_id": order.project_id,
            "project_code": project_codes.get(order.project_id),
            "currency": order.currency, "po_count": 0,
            "po_total": Decimal(0), "invoiced": Decimal(0),
            "paid": Decimal(0), "outstanding": Decimal(0),
        })
        proj["po_count"] += 1
        if order.status in OPEN_PO_STATUSES:
            proj["po_total"] += net

    paid_by_invoice = {}
    if invoices:
        payments = db.scalars(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id.in_(
                [i.id for i in invoices]),
            AccountsInstallmentPayment.status != "reversed")).all()
        for payment in payments:
            paid_by_invoice[payment.invoice_id] = (
                paid_by_invoice.get(payment.invoice_id, Decimal(0))
                + _d(payment.amount))
    po_project = {order.id: order.project_id for _k, order, _i in pos}
    for invoice in invoices:
        paid = paid_by_invoice.get(invoice.id, Decimal(0))
        entry = bucket(invoice.currency)
        entry["invoiced"] += _d(invoice.total_amount)
        entry["paid"] += paid
        entry["outstanding"] += max(
            Decimal(0), _d(invoice.total_amount) - paid)
        inv_project = invoice.project_id or po_project.get(
            invoice.purchase_order_id or invoice.manual_purchase_order_id)
        proj = by_project.setdefault(inv_project or "", {
            "project_id": inv_project,
            "project_code": project_codes.get(inv_project),
            "currency": invoice.currency, "po_count": 0,
            "po_total": Decimal(0), "invoiced": Decimal(0),
            "paid": Decimal(0), "outstanding": Decimal(0),
        })
        proj["invoiced"] += _d(invoice.total_amount)
        proj["paid"] += paid
        proj["outstanding"] += max(
            Decimal(0), _d(invoice.total_amount) - paid)

    def render(entry):
        return {
            key: (_s(value) if isinstance(value, Decimal) else value)
            for key, value in entry.items()
        }

    totals = [render(by_currency[c]) for c in sorted(by_currency)]
    primary = totals[0] if len(totals) == 1 else None
    return {
        "supplier": {
            "id": supplier.id, "supplier_code": supplier.supplier_code,
            "name": supplier.name, "status": supplier.status,
            "classification": supplier.classification,
        },
        "project_id": project.id if project else None,
        "project_code": project.project_code if project else None,
        # Top-level totals only when a single currency is involved;
        # otherwise use by_currency (never mix currencies silently).
        "po_count": sum(e["po_count"] for e in by_currency.values()),
        "open_po_count": sum(
            e["open_po_count"] for e in by_currency.values()),
        "po_total": primary["po_total"] if primary else None,
        "open_po_total": primary["open_po_total"] if primary else None,
        "invoiced": primary["invoiced"] if primary else None,
        "paid": primary["paid"] if primary else None,
        "outstanding": primary["outstanding"] if primary else None,
        "currency": primary["currency"] if primary else None,
        "by_currency": totals,
        "by_project": [render(by_project[k]) for k in sorted(by_project)],
        "purchase_orders": [{
            "id": order.id, "kind": kind, "po_number": order.po_number,
            "status": order.status, "is_closed": bool(order.is_closed),
            "total_amount": _s(order.total_amount),
            "net_total": _s(_po_net_total(order, items)),
            "currency": order.currency, "project_id": order.project_id,
            "project_code": project_codes.get(order.project_id),
            "created_at": order.created_at,
        } for kind, order, items in pos],
        "invoices": [{
            "id": i.id, "invoice_number": i.invoice_number,
            "status": i.status, "total_amount": _s(i.total_amount),
            "paid": _s(paid_by_invoice.get(i.id, Decimal(0))),
            "outstanding": _s(max(
                Decimal(0),
                _d(i.total_amount) - paid_by_invoice.get(i.id, Decimal(0)))),
            "currency": i.currency, "project_id": i.project_id,
            "invoice_date": i.invoice_date,
        } for i in invoices],
    }
