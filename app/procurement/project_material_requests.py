"""Project Management Batch 2: project material purchase requests.

One record end to end: a project material request is a
``PurchaseRequest`` with ``source_type='project_material'``. The
engineer drafts it against an approved/active project (assignment
validated server-side), submits it into a configurable multi-level
approval (project manager first, then the matched company policy's
additional levels, snapshotted per round), and final approval
transfers the SAME row to Procurement -- status ``approved`` +
``transferred_at`` -- preserving id, number, lines, specs,
quantities, UoM, dates, attachments, requester and history. There
is no copy to duplicate; the transfer endpoint is an idempotent
retry that returns the same request.

Segregation of duties: the requester/submitter can never approve
any level, the generic procurement submit/approve/reject endpoints
refuse project-material requests, and RFQs can only be created from
the approved (transferred) row. Every transition writes workflow
history + project event + generic audit and notifies the next
approvers / requester through the existing notification system.
"""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from uuid import uuid4

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query, Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import notify_roles, notify_user
from app.models import User
from app.procurement.accounts_models import (
    AccountsInstallmentPayment, AccountsInvoice,
)
from app.procurement.award_models import ProcurementAwardDecision
from app.procurement.enterprise_projects import (
    PROJECT_MANAGE_ROLES, SCOPED_ROLES, _access, _commit, _d, _event,
    _get_project, _s,
)
from app.procurement.general_ledger_models import JournalEntry, JournalLine
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.inventory_models import (
    InventoryReceipt, ManualInventoryReceipt,
)
from app.procurement.manual_purchase_orders import ManualPurchaseOrder
from app.procurement.materials import MaterialCatalogItem
from app.procurement.models import (
    CompanyMembership, ProcurementQuotation, ProcurementRFQ,
    ProcurementSupplier, PurchaseRequest, PurchaseRequestItem,
)
from app.procurement.project_material_models import (
    APPROVER_ROLES, EDITABLE_STATUSES, ProjectMaterialApprovalPolicy,
    ProjectMaterialApprovalStep, ProjectMaterialRequestAttachment,
    ProjectMaterialRequestHistory,
)
from app.procurement.project_models import (
    Project, ProjectPhase, ProjectTeamAssignment,
)
from app.procurement.purchase_orders import PurchaseOrder
from app.procurement.quotations import READ_ROLES as PROCUREMENT_READ_ROLES
from app.procurement.router import require_membership
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects/{project_id}"
           "/material-requests",
    tags=["Project Material Requests"],
)
policy_router = APIRouter(
    prefix="/procurement/companies/{company_id}"
           "/project-material-approval-policies",
    tags=["Project Material Requests"],
)
inbox_router = APIRouter(
    prefix="/procurement/companies/{company_id}"
           "/project-material-approvals",
    tags=["Project Material Requests"],
)

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
POLICY_WRITE_ROLES = ("company_admin", "general_manager",
                      "operations_manager")
POLICY_READ_ROLES = POLICY_WRITE_ROLES + (
    "project_manager", "finance_manager", "procurement_manager",
    "internal_auditor")
# Roles that may see supplier prices/amounts in the traceability
# chain. Assigned engineers/employees see the chain's documents and
# statuses with amounts redacted.
AMOUNT_ROLES = tuple(set(PROCUREMENT_READ_ROLES) | {
    "operations_manager", "finance_manager"})


def _now():
    return datetime.now(timezone.utc)


def _money(value):
    return _d(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ schemas
class MaterialLineIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    item_description: str = Field(min_length=2, max_length=5000)
    specification: str | None = Field(default=None, max_length=5000)
    category: str | None = Field(default=None, max_length=120)
    catalog_item_id: str | None = Field(default=None, max_length=36)
    item_code: str | None = Field(default=None, max_length=80)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    estimated_unit_price: Decimal = Field(
        ge=0, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    project_phase_id: str | None = Field(default=None, max_length=36)
    preferred_supplier_id: str | None = Field(default=None, max_length=36)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        return value.strip().upper() if value else None


class MaterialRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    description: str | None = Field(default=None, max_length=5000)
    department: str | None = Field(default=None, max_length=120)
    engineer_membership_id: str | None = Field(default=None, max_length=36)
    project_phase_id: str | None = Field(default=None, max_length=36)
    priority: str = Field(
        default="normal", pattern="^(low|normal|high|urgent)$")
    required_date: datetime | None = None
    delivery_location: str | None = Field(default=None, max_length=2000)
    justification: str | None = Field(default=None, max_length=5000)
    preferred_supplier_id: str | None = Field(default=None, max_length=36)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    submit: bool = False
    items: list[MaterialLineIn] = Field(min_length=1, max_length=200)

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        return value.strip().upper() if value else None


class MaterialRequestUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    description: str | None = Field(default=None, max_length=5000)
    department: str | None = Field(default=None, max_length=120)
    engineer_membership_id: str | None = Field(default=None, max_length=36)
    project_phase_id: str | None = Field(default=None, max_length=36)
    priority: str | None = Field(
        default=None, pattern="^(low|normal|high|urgent)$")
    required_date: datetime | None = None
    delivery_location: str | None = Field(default=None, max_length=2000)
    justification: str | None = Field(default=None, max_length=5000)
    preferred_supplier_id: str | None = Field(default=None, max_length=36)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    items: list[MaterialLineIn] | None = Field(
        default=None, min_length=1, max_length=200)

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        return value.strip().upper() if value else None


class DecisionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    comment: str | None = Field(default=None, max_length=5000)
    reason: str | None = Field(default=None, max_length=5000)


class PolicyLevelIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    label: str | None = Field(default=None, max_length=200)
    approver_role: str | None = Field(default=None, max_length=40)
    approver_membership_id: str | None = Field(default=None, max_length=36)


class PolicyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    project_id: str | None = Field(default=None, max_length=36)
    department: str | None = Field(default=None, max_length=120)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    min_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    max_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4)
    levels: list[PolicyLevelIn] = Field(
        default_factory=list, max_length=5)
    allow_over_budget: bool = False
    priority: int = Field(default=0, ge=-1000, le=1000)
    is_active: bool = True

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        return value.strip().upper() if value else None


class PolicyUpdate(PolicyCreate):
    name: str | None = Field(default=None, min_length=2, max_length=200)


# ------------------------------------------------------------------ helpers
def _read(db, company_id, project_id, user, action="read"):
    membership = _access(db, company_id, user, action)
    project = _get_project(db, company_id, project_id, membership, user)
    return membership, project


def _request(db, company_id, project_id, request_id, lock=False):
    stmt = select(PurchaseRequest).where(
        PurchaseRequest.company_id == company_id,
        PurchaseRequest.project_id == project_id,
        PurchaseRequest.id == request_id,
        PurchaseRequest.source_type == "project_material")
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Project material request not found")
    return row


def _items(db, request_id):
    return list(db.scalars(select(PurchaseRequestItem).where(
        PurchaseRequestItem.purchase_request_id == request_id)
        .order_by(PurchaseRequestItem.id)).all())


def _steps(db, company_id, request_id, round_no=None):
    stmt = select(ProjectMaterialApprovalStep).where(
        ProjectMaterialApprovalStep.company_id == company_id,
        ProjectMaterialApprovalStep.purchase_request_id == request_id)
    if round_no is not None:
        stmt = stmt.where(
            ProjectMaterialApprovalStep.round == round_no)
    return list(db.scalars(stmt.order_by(
        ProjectMaterialApprovalStep.round,
        ProjectMaterialApprovalStep.level)).all())


def _attachments(db, company_id, request_id):
    return list(db.scalars(select(ProjectMaterialRequestAttachment).where(
        ProjectMaterialRequestAttachment.company_id == company_id,
        ProjectMaterialRequestAttachment.purchase_request_id == request_id)
        .order_by(ProjectMaterialRequestAttachment.created_at)).all())


def _member_by_id(db, company_id, membership_id):
    return db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.id == membership_id,
        CompanyMembership.is_active.is_(True)))


def _own_membership(db, company_id, user_id):
    return db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user_id,
        CompanyMembership.is_active.is_(True)))


def _is_assigned_engineer(db, company_id, project, membership):
    if membership is None:
        return False
    if project.manager_user_id == membership.user_id:
        return True
    return db.scalar(select(ProjectTeamAssignment.id).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project.id,
        ProjectTeamAssignment.membership_id == membership.id,
        ProjectTeamAssignment.is_active.is_(True))) is not None


def _resolve_engineer(db, company_id, project, membership, user,
                      engineer_membership_id):
    """Engineer must be actively assigned to the project (or its
    manager). Defaults to the caller when the caller is assigned."""
    if engineer_membership_id:
        engineer = _member_by_id(db, company_id, engineer_membership_id)
        if engineer is None:
            raise HTTPException(
                422, "Engineer is not an active member of this company")
    else:
        engineer = membership
    if not _is_assigned_engineer(db, company_id, project, engineer):
        raise HTTPException(
            422, "Engineer is not actively assigned to this project; "
                 "assign them to the project team first")
    return engineer


def _validate_phase(db, company_id, project_id, phase_id):
    if not phase_id:
        return None
    phase = db.scalar(select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project_id,
        ProjectPhase.id == phase_id))
    if phase is None:
        raise HTTPException(422, "Phase not found on this project")
    if phase.status == "cancelled":
        raise HTTPException(422, "Cannot request materials for a "
                                 "cancelled phase")
    return phase


def _validate_supplier(db, company_id, supplier_id):
    if not supplier_id:
        return None
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
        ProcurementSupplier.id == supplier_id,
        ProcurementSupplier.is_active.is_(True),
        ProcurementSupplier.status == "active"))
    if supplier is None:
        raise HTTPException(
            422, "Preferred supplier is not an active supplier "
                 "of this company")
    return supplier


def _build_items(db, company_id, project, request_id, lines, currency,
                 header_phase_id):
    """Validate lines and return (item rows, estimated total)."""
    rows, total = [], Decimal("0")
    for line in lines:
        if line.currency and line.currency != currency:
            raise HTTPException(
                422, "All lines must use the request currency "
                     f"({currency}); multi-currency requests are "
                     "not supported")
        phase_id = line.project_phase_id or header_phase_id
        _validate_phase(db, company_id, project.id, phase_id)
        _validate_supplier(db, company_id, line.preferred_supplier_id)
        description, item_code = line.item_description, line.item_code
        if line.catalog_item_id:
            catalog = db.scalar(select(MaterialCatalogItem).where(
                MaterialCatalogItem.company_id == company_id,
                MaterialCatalogItem.id == line.catalog_item_id,
                MaterialCatalogItem.is_active.is_(True)))
            if catalog is None:
                raise HTTPException(
                    422, "Catalog item is not active in this company")
            if line.unit.strip().casefold() != catalog.unit.casefold():
                raise HTTPException(
                    422, f"Unit does not match catalog item "
                         f"{catalog.item_no}: expected {catalog.unit}")
            item_code = catalog.item_no
        line_total = _money(_d(line.quantity)
                            * _d(line.estimated_unit_price))
        total += line_total
        rows.append(PurchaseRequestItem(
            company_id=company_id, purchase_request_id=request_id,
            project_phase_id=phase_id,
            catalog_item_id=line.catalog_item_id, item_code=item_code,
            preferred_supplier_id=line.preferred_supplier_id,
            item_description=description,
            specification=line.specification, category=line.category,
            quantity=line.quantity, unit=line.unit.strip(),
            estimated_unit_price=line.estimated_unit_price,
            estimated_total=line_total, currency=currency,
            notes=line.notes))
    return rows, _money(total)


def _single_phase(items, header_phase_id):
    phases = {item.project_phase_id for item in items
              if item.project_phase_id}
    if len(phases) == 1:
        return next(iter(phases))
    return header_phase_id if not phases else None


def _record(db, company_id, project, membership, user, request,
            event_type, summary, from_status=None, to_status=None,
            reason=None, level=None, details=None):
    db.add(ProjectMaterialRequestHistory(
        company_id=company_id, purchase_request_id=request.id,
        project_id=project.id, event_type=event_type,
        from_status=from_status, to_status=to_status,
        approval_round=request.approval_round or 0,
        approval_level=level, summary=summary[:500], reason=reason,
        details=details, actor_user_id=user.id,
        actor_role=membership.role))
    db.flush()
    _event(db, company_id, project, membership, user,
           f"material_request_{event_type}", summary,
           from_status=from_status, to_status=to_status,
           details={"purchase_request_id": request.id,
                    "request_number": request.request_number,
                    **(details or {})})


def _notify_step(db, company_id, request, step, exclude_user_id=None):
    title = (f"Material request {request.request_number} needs "
             f"approval (level {step.level}: {step.label})")
    key = (f"pmr:{request.id}:r{step.round}:l{step.level}:pending")
    if step.approver_user_id:
        notify_user(db, company_id=company_id,
                    user_id=step.approver_user_id,
                    type="project_material_approval", title=title,
                    entity_type="purchase_request",
                    entity_id=request.id, dedupe_key=key,
                    exclude_user_id=exclude_user_id)
    elif step.approver_membership_id:
        member = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.id == step.approver_membership_id))
        if member:
            notify_user(db, company_id=company_id, user_id=member.user_id,
                        type="project_material_approval", title=title,
                        entity_type="purchase_request",
                        entity_id=request.id, dedupe_key=key,
                        exclude_user_id=exclude_user_id)
    elif step.approver_role:
        notify_roles(db, company_id=company_id,
                     roles=(step.approver_role,),
                     type="project_material_approval", title=title,
                     entity_type="purchase_request",
                     entity_id=request.id, dedupe_key=key,
                     exclude_user_id=exclude_user_id)


def _notify_requester(db, company_id, request, type_, title, body=None,
                      exclude_user_id=None):
    key = (f"pmr:{request.id}:{type_}:r{request.approval_round}:"
           f"{request.status}")
    for user_id in {request.requested_by, request.engineer_user_id}:
        if user_id:
            notify_user(db, company_id=company_id, user_id=user_id,
                        type=type_, title=title, body=body,
                        entity_type="purchase_request",
                        entity_id=request.id, dedupe_key=key,
                        exclude_user_id=exclude_user_id)


def _match_policy(db, company_id, project, request):
    total = _d(request.estimated_total)
    candidates = []
    for policy in db.scalars(select(ProjectMaterialApprovalPolicy).where(
            ProjectMaterialApprovalPolicy.company_id == company_id,
            ProjectMaterialApprovalPolicy.is_active.is_(True))).all():
        if policy.currency and policy.currency != request.currency:
            continue
        if total < _d(policy.min_amount):
            continue
        if policy.max_amount is not None and total >= _d(policy.max_amount):
            continue
        if policy.project_id and policy.project_id != project.id:
            continue
        if policy.department and (
                (request.department or "").strip().casefold()
                != policy.department.strip().casefold()):
            continue
        specificity = ((4 if policy.project_id else 0)
                       + (2 if policy.department else 0)
                       + (1 if policy.max_amount is not None
                          or _d(policy.min_amount) > 0 else 0))
        candidates.append((specificity, policy.priority,
                           policy.created_at, policy))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1], row[2]),
                    reverse=True)
    return candidates[0][3]


def _over_budget(project, request):
    return bool(
        _d(project.approved_budget) > 0
        and request.currency == project.currency
        and _d(request.estimated_total) > _d(project.approved_budget))


def _submit(db, company_id, project, membership, user, request):
    if request.status not in EDITABLE_STATUSES:
        raise HTTPException(
            409, f"A {request.status} material request cannot be "
                 "submitted")
    if project.status not in ("approved", "active"):
        raise HTTPException(
            422, f"Materials can only be requested for an approved "
                 f"or active project (project is {project.status})")
    engineer = _member_by_id(db, company_id,
                             request.engineer_membership_id)
    if engineer is None or not _is_assigned_engineer(
            db, company_id, project, engineer):
        raise HTTPException(
            422, "The engineer is no longer actively assigned to "
                 "this project")
    if not (request.justification or "").strip():
        raise HTTPException(422, "A justification is required")
    if not (request.delivery_location or "").strip():
        raise HTTPException(422, "A delivery location is required")
    if request.required_date is None:
        raise HTTPException(422, "A required date is required")
    items = _items(db, request.id)
    if not items or _d(request.estimated_total) <= 0:
        raise HTTPException(
            422, "Estimated total must be greater than zero; add "
                 "estimated unit prices")

    policy = _match_policy(db, company_id, project, request)
    levels = []
    if (project.manager_user_id
            and project.manager_user_id not in
            (request.requested_by, user.id)):
        levels.append({
            "label": "Project manager", "approver_role": "project_manager",
            "approver_user_id": project.manager_user_id,
            "approver_membership_id": None})
    else:
        levels.append({
            "label": "General manager (project manager cannot "
                     "approve own request)",
            "approver_role": "general_manager",
            "approver_user_id": None, "approver_membership_id": None})
    for raw in (policy.levels if policy else []):
        role = raw.get("approver_role")
        member_id = raw.get("approver_membership_id")
        approver_user_id = None
        if member_id:
            member = _member_by_id(db, company_id, member_id)
            if member is None:
                raise HTTPException(
                    409, "Approval policy names an approver who is "
                         "no longer an active member; ask an "
                         "administrator to fix the policy")
            approver_user_id = member.user_id
            role = member.role
        levels.append({
            "label": raw.get("label") or f"{role} approval",
            "approver_role": role, "approver_user_id": approver_user_id,
            "approver_membership_id": member_id})
    if _over_budget(project, request) and not (
            policy and policy.allow_over_budget):
        if not any(level["approver_role"] == "general_manager"
                   and not level["approver_user_id"]
                   for level in levels):
            levels.append({
                "label": "General manager (over approved budget)",
                "approver_role": "general_manager",
                "approver_user_id": None,
                "approver_membership_id": None})

    from_status = request.status
    request.approval_round = (request.approval_round or 0) + 1
    request.current_approval_level = 1
    request.approval_policy_id = policy.id if policy else None
    request.status = "pending_approval"
    request.submitted_by = user.id
    request.submitted_at = _now()
    request.rejection_reason = None
    request.reviewed_by = None
    request.reviewed_at = None
    steps = []
    for index, level in enumerate(levels, start=1):
        step = ProjectMaterialApprovalStep(
            company_id=company_id, purchase_request_id=request.id,
            policy_id=policy.id if policy else None,
            round=request.approval_round, level=index,
            label=level["label"], approver_role=level["approver_role"],
            approver_membership_id=level["approver_membership_id"],
            approver_user_id=level["approver_user_id"],
            status="pending")
        db.add(step)
        steps.append(step)
    db.flush()
    _record(db, company_id, project, membership, user, request,
            "submitted",
            f"Material request {request.request_number} submitted "
            f"for approval (round {request.approval_round}, "
            f"{len(steps)} level(s))",
            from_status=from_status, to_status="pending_approval",
            level=1,
            details={"policy_id": policy.id if policy else None,
                     "policy_name": policy.name if policy else None,
                     "levels": [s.label for s in steps],
                     "estimated_total": _s(request.estimated_total),
                     "currency": request.currency,
                     "over_budget": _over_budget(project, request)})
    _notify_step(db, company_id, request, steps[0],
                 exclude_user_id=user.id)
    return steps


def _step_out(step):
    return {
        "id": step.id, "round": step.round, "level": step.level,
        "label": step.label, "approver_role": step.approver_role,
        "approver_membership_id": step.approver_membership_id,
        "approver_user_id": step.approver_user_id,
        "status": step.status, "decided_by": step.decided_by,
        "decided_by_role": step.decided_by_role,
        "decided_at": step.decided_at, "comment": step.comment,
        "policy_id": step.policy_id, "created_at": step.created_at,
    }


def _out(db, company_id, project, request):
    items = _items(db, request.id)
    steps = _steps(db, company_id, request.id)
    attachments = _attachments(db, company_id, request.id)
    engineer = None
    if request.engineer_membership_id:
        member = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.id == request.engineer_membership_id))
        if member:
            engineer = {"membership_id": member.id,
                        "user_id": member.user_id, "role": member.role}
    supplier_name = None
    if request.preferred_supplier_id:
        supplier_name = db.scalar(select(ProcurementSupplier.name).where(
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.id == request.preferred_supplier_id))
    phase = None
    if request.project_phase_id:
        row = db.scalar(select(ProjectPhase).where(
            ProjectPhase.company_id == company_id,
            ProjectPhase.id == request.project_phase_id))
        if row:
            phase = {"id": row.id, "code": row.code, "name": row.name}
    return {
        "id": request.id, "company_id": company_id,
        "project_id": project.id, "project_code": project.project_code,
        "project_name": project.name, "project_status": project.status,
        "project_phase_id": request.project_phase_id, "phase": phase,
        "request_number": request.request_number,
        "source_type": request.source_type, "status": request.status,
        "requested_by": request.requested_by,
        "engineer": engineer,
        "engineer_membership_id": request.engineer_membership_id,
        "engineer_user_id": request.engineer_user_id,
        "department": request.department,
        "description": request.description,
        "justification": request.justification,
        "priority": request.priority,
        "required_date": request.required_date,
        "delivery_location": request.delivery_location,
        "preferred_supplier_id": request.preferred_supplier_id,
        "preferred_supplier_name": supplier_name,
        "currency": request.currency,
        "estimated_total": _s(request.estimated_total),
        "budget": {
            "approved_budget": _s(project.approved_budget),
            "currency": project.currency,
            "over_budget": _over_budget(project, request)},
        "approval_policy_id": request.approval_policy_id,
        "approval_round": request.approval_round,
        "current_approval_level": request.current_approval_level,
        "submitted_by": request.submitted_by,
        "submitted_at": request.submitted_at,
        "reviewed_by": request.reviewed_by,
        "reviewed_at": request.reviewed_at,
        "rejection_reason": request.rejection_reason,
        "final_approved_by": request.final_approved_by,
        "final_approved_at": request.final_approved_at,
        "transferred_at": request.transferred_at,
        "procurement": {
            "transferred": request.transferred_at is not None,
            "purchase_request_id": request.id,
            "request_number": request.request_number},
        "created_at": request.created_at,
        "updated_at": request.updated_at,
        "items": [{
            "id": item.id, "item_description": item.item_description,
            "specification": item.specification,
            "category": item.category,
            "catalog_item_id": item.catalog_item_id,
            "item_code": item.item_code,
            "project_phase_id": item.project_phase_id,
            "preferred_supplier_id": item.preferred_supplier_id,
            "quantity": _s(item.quantity), "unit": item.unit,
            "estimated_unit_price": _s(item.estimated_unit_price),
            "estimated_total": _s(item.estimated_total),
            "currency": item.currency, "notes": item.notes,
        } for item in items],
        "approval_steps": [_step_out(step) for step in steps],
        "attachments": [{
            "id": row.id, "title": row.title,
            "original_filename": row.original_filename,
            "content_type": row.content_type,
            "file_size": row.file_size, "sha256": row.sha256,
            "uploaded_by": row.uploaded_by,
            "created_at": row.created_at,
        } for row in attachments],
    }


def _can_edit(membership, user, request):
    return (request.requested_by == user.id
            or membership.role in PROJECT_MANAGE_ROLES)


# ------------------------------------------------------------------ CRUD
@router.post("", status_code=201)
def create_material_request(company_id: str, project_id: str,
                            payload: MaterialRequestCreate,
                            db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="create")
    if membership.role in SCOPED_ROLES and membership.role not in (
            "project_manager", "project_engineer", "employee"):
        raise HTTPException(403, "You may not create material requests")
    if project.status not in ("approved", "active", "on_hold"):
        raise HTTPException(
            422, f"Materials can only be requested for an approved, "
                 f"active or on-hold project (project is "
                 f"{project.status})")
    engineer = _resolve_engineer(
        db, company_id, project, membership, user,
        payload.engineer_membership_id)
    _validate_phase(db, company_id, project.id, payload.project_phase_id)
    _validate_supplier(db, company_id, payload.preferred_supplier_id)
    currency = payload.currency or project.currency
    department = payload.department
    if not department:
        department = db.scalar(select(EmployeeProfile.department).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id == engineer.id))
    request = PurchaseRequest(
        company_id=company_id, project_id=project.id,
        project_phase_id=payload.project_phase_id,
        request_number=(f"PMR-{_now():%Y%m%d}-"
                        f"{uuid4().hex[:8].upper()}"),
        requested_by=user.id, engineer_membership_id=engineer.id,
        engineer_user_id=engineer.user_id, department=department,
        description=payload.description, priority=payload.priority,
        status="draft", required_date=payload.required_date,
        source_type="project_material",
        justification=payload.justification,
        delivery_location=payload.delivery_location,
        preferred_supplier_id=payload.preferred_supplier_id,
        currency=currency)
    db.add(request)
    try:
        db.flush()
        items, total = _build_items(
            db, company_id, project, request.id, payload.items,
            currency, payload.project_phase_id)
        db.add_all(items)
        request.estimated_total = total
        request.project_phase_id = _single_phase(
            items, payload.project_phase_id)
        db.flush()
        _record(db, company_id, project, membership, user, request,
                "created",
                f"Material request {request.request_number} created "
                f"for project {project.project_code}",
                to_status="draft",
                details={"estimated_total": _s(total),
                         "currency": currency,
                         "line_count": len(items)})
        if payload.submit:
            _submit(db, company_id, project, membership, user, request)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Could not create material request; "
                                 "retry")
    db.refresh(request)
    return _out(db, company_id, project, request)


@router.get("")
def list_material_requests(
        company_id: str, project_id: str,
        status: str | None = Query(default=None),
        phase_id: str | None = Query(default=None),
        requested_by: int | None = Query(default=None),
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user)):
    _membership, project = _read(db, company_id, project_id, user)
    stmt = select(PurchaseRequest).where(
        PurchaseRequest.company_id == company_id,
        PurchaseRequest.project_id == project.id,
        PurchaseRequest.source_type == "project_material")
    if status:
        stmt = stmt.where(PurchaseRequest.status == status)
    if phase_id:
        stmt = stmt.where(PurchaseRequest.project_phase_id == phase_id)
    if requested_by:
        stmt = stmt.where(PurchaseRequest.requested_by == requested_by)
    rows = db.scalars(stmt.order_by(
        PurchaseRequest.created_at.desc())).all()
    return [_out(db, company_id, project, row) for row in rows]


@router.get("/{request_id}")
def get_material_request(company_id: str, project_id: str,
                         request_id: str,
                         db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    _membership, project = _read(db, company_id, project_id, user)
    request = _request(db, company_id, project.id, request_id)
    return _out(db, company_id, project, request)


@router.patch("/{request_id}")
def update_material_request(company_id: str, project_id: str,
                            request_id: str,
                            payload: MaterialRequestUpdate,
                            db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="update")
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if not _can_edit(membership, user, request):
        raise HTTPException(
            403, "Only the requester or project management may edit "
                 "this request")
    if request.status not in EDITABLE_STATUSES:
        raise HTTPException(
            409, f"A {request.status} material request cannot be "
                 "edited; request a revision first")
    if project.status in ("completed", "cancelled", "archived"):
        raise HTTPException(422, f"A {project.status} project is "
                                 "read-only")
    data = payload.model_dump(exclude_unset=True)
    items_payload = data.pop("items", None)
    if data.get("engineer_membership_id"):
        engineer = _resolve_engineer(
            db, company_id, project, membership, user,
            data["engineer_membership_id"])
        request.engineer_membership_id = engineer.id
        request.engineer_user_id = engineer.user_id
        data.pop("engineer_membership_id")
    if "project_phase_id" in data:
        _validate_phase(db, company_id, project.id,
                        data["project_phase_id"])
    if "preferred_supplier_id" in data:
        _validate_supplier(db, company_id, data["preferred_supplier_id"])
    currency = data.get("currency") or request.currency \
        or project.currency
    for field, value in data.items():
        setattr(request, field, value)
    request.currency = currency
    try:
        if items_payload is not None:
            lines = [MaterialLineIn.model_validate(line)
                     for line in items_payload]
            db.query(PurchaseRequestItem).filter(
                PurchaseRequestItem.purchase_request_id == request.id
            ).delete(synchronize_session=False)
            db.flush()
            items, total = _build_items(
                db, company_id, project, request.id, lines, currency,
                request.project_phase_id)
            db.add_all(items)
            request.estimated_total = total
            request.project_phase_id = _single_phase(
                items, request.project_phase_id)
        else:
            # Currency change without new lines: reprice the lines.
            items = _items(db, request.id)
            for item in items:
                item.currency = currency
            request.estimated_total = _money(sum(
                (_d(item.estimated_total) for item in items),
                Decimal("0")))
        db.flush()
        _record(db, company_id, project, membership, user, request,
                "updated",
                f"Material request {request.request_number} updated",
                from_status=request.status, to_status=request.status,
                details={"estimated_total": _s(request.estimated_total),
                         "currency": currency})
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Could not update material request")
    db.refresh(request)
    return _out(db, company_id, project, request)


@router.post("/{request_id}/submit")
def submit_material_request(company_id: str, project_id: str,
                            request_id: str,
                            db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="update")
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if not _can_edit(membership, user, request):
        raise HTTPException(
            403, "Only the requester or project management may "
                 "submit this request")
    try:
        _submit(db, company_id, project, membership, user, request)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(request)
    return _out(db, company_id, project, request)


def _current_step(db, company_id, request):
    return db.scalar(select(ProjectMaterialApprovalStep).where(
        ProjectMaterialApprovalStep.company_id == company_id,
        ProjectMaterialApprovalStep.purchase_request_id == request.id,
        ProjectMaterialApprovalStep.round == request.approval_round,
        ProjectMaterialApprovalStep.level
        == request.current_approval_level,
        ProjectMaterialApprovalStep.status == "pending")
        .with_for_update())


def _decide(db, company_id, project, membership, user, request,
            action, comment):
    """approve / reject / revision on the current level."""
    if request.status == "approved" and action == "approve":
        return request  # idempotent duplicate approval/transfer
    if request.status != "pending_approval":
        raise HTTPException(
            409, f"A {request.status} material request cannot be "
                 "decided")
    if user.id in (request.requested_by, request.submitted_by):
        raise HTTPException(
            403, "You cannot approve your own material request")
    step = _current_step(db, company_id, request)
    if step is None:
        raise HTTPException(409, "No pending approval level")
    eligible = (
        step.approver_user_id == user.id
        or step.approver_membership_id == membership.id
        or (not step.approver_user_id
            and not step.approver_membership_id
            and step.approver_role == membership.role))
    if not eligible:
        raise HTTPException(
            403, f"Level {step.level} ({step.label}) must be decided "
                 f"by {step.approver_role or 'the named approver'}")
    if action in ("reject", "revision") and len(
            (comment or "").strip()) < 3:
        raise HTTPException(
            422, "A reason of at least 3 characters is required")
    step.decided_by = user.id
    step.decided_by_role = membership.role
    step.decided_at = _now()
    step.comment = (comment or "").strip() or None
    from_status = request.status
    if action == "approve":
        step.status = "approved"
        steps = _steps(db, company_id, request.id,
                       request.approval_round)
        pending = [s for s in steps if s.status == "pending"
                   and s.level > step.level]
        if pending:
            nxt = min(pending, key=lambda s: s.level)
            request.current_approval_level = nxt.level
            _record(db, company_id, project, membership, user, request,
                    "level_approved",
                    f"Material request {request.request_number} "
                    f"approved at level {step.level} ({step.label})",
                    from_status=from_status,
                    to_status="pending_approval", level=step.level,
                    reason=step.comment)
            _notify_step(db, company_id, request, nxt,
                         exclude_user_id=user.id)
            _notify_requester(
                db, company_id, request, "project_material_progress",
                f"Material request {request.request_number} approved "
                f"at level {step.level}; awaiting {nxt.label}",
                exclude_user_id=user.id)
        else:
            # Final approval = transfer to Procurement, same row.
            request.status = "approved"
            request.current_approval_level = step.level
            request.reviewed_by = user.id
            request.reviewed_at = _now()
            request.final_approved_by = user.id
            request.final_approved_at = _now()
            request.rejection_reason = None
            if request.transferred_at is None:
                request.transferred_at = _now()
            _record(db, company_id, project, membership, user, request,
                    "approved",
                    f"Material request {request.request_number} "
                    f"finally approved at level {step.level}",
                    from_status=from_status, to_status="approved",
                    level=step.level, reason=step.comment)
            _record(db, company_id, project, membership, user, request,
                    "transferred_to_procurement",
                    f"Material request {request.request_number} "
                    f"transferred to Procurement as purchase request "
                    f"{request.request_number}",
                    from_status="approved", to_status="approved",
                    level=step.level,
                    details={"purchase_request_id": request.id})
            _notify_requester(
                db, company_id, request, "project_material_approved",
                f"Material request {request.request_number} approved "
                f"and transferred to Procurement",
                exclude_user_id=user.id)
            notify_roles(
                db, company_id=company_id,
                roles=("procurement_manager", "procurement_user"),
                type="project_material_transferred",
                title=f"Project material request "
                      f"{request.request_number} ({project.project_code})"
                      f" is ready for procurement",
                entity_type="purchase_request", entity_id=request.id,
                dedupe_key=f"pmr:{request.id}:transferred",
                exclude_user_id=user.id)
    else:
        step.status = ("rejected" if action == "reject"
                       else "revision_requested")
        for other in _steps(db, company_id, request.id,
                            request.approval_round):
            if other.status == "pending" and other.id != step.id:
                other.status = "cancelled"
        request.status = step.status
        request.reviewed_by = user.id
        request.reviewed_at = _now()
        request.rejection_reason = step.comment
        _record(db, company_id, project, membership, user, request,
                step.status,
                f"Material request {request.request_number} "
                f"{'rejected' if action == 'reject' else 'returned for revision'}"
                f" at level {step.level} ({step.label})",
                from_status=from_status, to_status=request.status,
                level=step.level, reason=step.comment)
        _notify_requester(
            db, company_id, request,
            f"project_material_{step.status}",
            f"Material request {request.request_number} "
            f"{step.status.replace('_', ' ')}: {step.comment}",
            body=step.comment, exclude_user_id=user.id)
    db.flush()
    return request


def _decision_endpoint(action):
    def handler(company_id: str, project_id: str, request_id: str,
                payload: DecisionIn | None = None,
                db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
        membership, project = _read(db, company_id, project_id, user)
        request = _request(db, company_id, project.id, request_id,
                           lock=True)
        comment = None
        if payload is not None:
            comment = payload.reason or payload.comment
        try:
            _decide(db, company_id, project, membership, user, request,
                    action, comment)
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        db.refresh(request)
        return _out(db, company_id, project, request)
    return handler


router.post("/{request_id}/approve")(_decision_endpoint("approve"))
router.post("/{request_id}/reject")(_decision_endpoint("reject"))
router.post("/{request_id}/request-revision")(
    _decision_endpoint("revision"))


@router.post("/{request_id}/cancel")
def cancel_material_request(company_id: str, project_id: str,
                            request_id: str,
                            payload: DecisionIn | None = None,
                            db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="update")
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if not _can_edit(membership, user, request):
        raise HTTPException(
            403, "Only the requester or project management may "
                 "cancel this request")
    if request.status in ("approved", "cancelled"):
        raise HTTPException(
            409, f"A {request.status} material request cannot be "
                 "cancelled")
    from_status = request.status
    for step in _steps(db, company_id, request.id,
                       request.approval_round):
        if step.status == "pending":
            step.status = "cancelled"
    request.status = "cancelled"
    reason = (payload.reason or payload.comment) if payload else None
    _record(db, company_id, project, membership, user, request,
            "cancelled",
            f"Material request {request.request_number} cancelled",
            from_status=from_status, to_status="cancelled",
            reason=reason)
    _notify_requester(
        db, company_id, request, "project_material_cancelled",
        f"Material request {request.request_number} cancelled",
        exclude_user_id=user.id)
    db.commit()
    db.refresh(request)
    return _out(db, company_id, project, request)


@router.post("/{request_id}/transfer")
def transfer_material_request(company_id: str, project_id: str,
                              request_id: str,
                              db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    """Idempotent transfer retry. Final approval already transfers;
    calling this again returns the same procurement request and
    never creates a duplicate."""
    membership, project = _read(db, company_id, project_id, user)
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if request.status != "approved":
        raise HTTPException(
            409, "Only a finally approved material request can be "
                 "transferred to Procurement")
    if request.transferred_at is None:
        request.transferred_at = _now()
        _record(db, company_id, project, membership, user, request,
                "transferred_to_procurement",
                f"Material request {request.request_number} "
                f"transferred to Procurement",
                from_status="approved", to_status="approved",
                details={"purchase_request_id": request.id,
                         "retry": True})
        db.commit()
        db.refresh(request)
    return _out(db, company_id, project, request)


# ------------------------------------------------------------------ files
@router.post("/{request_id}/attachments", status_code=201)
async def upload_attachment(company_id: str, project_id: str,
                            request_id: str,
                            title: str | None = Form(default=None),
                            file: UploadFile = File(...),
                            db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="update")
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if not _can_edit(membership, user, request):
        raise HTTPException(
            403, "Only the requester or project management may "
                 "attach files")
    if request.status not in EDITABLE_STATUSES:
        raise HTTPException(
            409, "Attachments can only change while the request is "
                 "editable")
    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            413, "Attachment must be between 1 byte and 10 MB")
    filename = (file.filename or "attachment").replace("\\", "/") \
        .rsplit("/", 1)[-1][:250] or "attachment"
    row = ProjectMaterialRequestAttachment(
        company_id=company_id, purchase_request_id=request.id,
        project_id=project.id, title=(title or "").strip() or None,
        original_filename=filename,
        content_type=(file.content_type or "application/octet-stream")
        [:120],
        file_size=len(data), sha256=sha256(data).hexdigest(),
        file_data=data, uploaded_by=user.id)
    db.add(row)
    db.flush()
    _record(db, company_id, project, membership, user, request,
            "attachment_added",
            f"Attachment {filename} added to material request "
            f"{request.request_number}",
            from_status=request.status, to_status=request.status,
            details={"attachment_id": row.id, "sha256": row.sha256})
    db.commit()
    return {"id": row.id, "title": row.title,
            "original_filename": row.original_filename,
            "content_type": row.content_type,
            "file_size": row.file_size, "sha256": row.sha256,
            "uploaded_by": row.uploaded_by,
            "created_at": row.created_at}


@router.get("/{request_id}/attachments/{attachment_id}/download")
def download_attachment(company_id: str, project_id: str,
                        request_id: str, attachment_id: str,
                        db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    _membership, project = _read(db, company_id, project_id, user)
    request = _request(db, company_id, project.id, request_id)
    row = db.scalar(select(ProjectMaterialRequestAttachment).where(
        ProjectMaterialRequestAttachment.company_id == company_id,
        ProjectMaterialRequestAttachment.purchase_request_id
        == request.id,
        ProjectMaterialRequestAttachment.id == attachment_id))
    if row is None:
        raise HTTPException(404, "Attachment not found")
    return Response(
        content=row.file_data, media_type=row.content_type,
        headers={"Content-Disposition":
                 f'attachment; filename="{row.original_filename}"',
                 "X-Content-SHA256": row.sha256})


@router.delete("/{request_id}/attachments/{attachment_id}")
def delete_attachment(company_id: str, project_id: str,
                      request_id: str, attachment_id: str,
                      db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user,
                                action="update")
    request = _request(db, company_id, project.id, request_id,
                       lock=True)
    if request.status not in EDITABLE_STATUSES:
        raise HTTPException(
            409, "Attachments of a submitted/approved request are "
                 "part of the approval record and cannot be deleted")
    row = db.scalar(select(ProjectMaterialRequestAttachment).where(
        ProjectMaterialRequestAttachment.company_id == company_id,
        ProjectMaterialRequestAttachment.purchase_request_id
        == request.id,
        ProjectMaterialRequestAttachment.id == attachment_id))
    if row is None:
        raise HTTPException(404, "Attachment not found")
    if row.uploaded_by != user.id and membership.role not in \
            PROJECT_MANAGE_ROLES:
        raise HTTPException(403, "Only the uploader or project "
                                 "management may delete this file")
    filename = row.original_filename
    db.delete(row)
    _record(db, company_id, project, membership, user, request,
            "attachment_removed",
            f"Attachment {filename} removed from material request "
            f"{request.request_number}",
            from_status=request.status, to_status=request.status)
    db.commit()
    return {"deleted": True, "id": attachment_id}


@router.get("/{request_id}/history")
def material_request_history(company_id: str, project_id: str,
                             request_id: str,
                             db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    _membership, project = _read(db, company_id, project_id, user)
    request = _request(db, company_id, project.id, request_id)
    rows = db.scalars(select(ProjectMaterialRequestHistory).where(
        ProjectMaterialRequestHistory.company_id == company_id,
        ProjectMaterialRequestHistory.purchase_request_id == request.id)
        .order_by(ProjectMaterialRequestHistory.created_at,
                  ProjectMaterialRequestHistory.id)).all()
    return [{
        "id": row.id, "event_type": row.event_type,
        "from_status": row.from_status, "to_status": row.to_status,
        "approval_round": row.approval_round,
        "approval_level": row.approval_level, "summary": row.summary,
        "reason": row.reason, "details": row.details,
        "actor_user_id": row.actor_user_id,
        "actor_role": row.actor_role, "created_at": row.created_at,
    } for row in rows]


# ------------------------------------------------------------------ trace
def _amount(value, show):
    return _s(value) if show and value is not None else None


def traceability(db, company_id, project, request, membership):
    show = membership.role in AMOUNT_ROLES
    rfqs = list(db.scalars(select(ProcurementRFQ).where(
        ProcurementRFQ.company_id == company_id,
        ProcurementRFQ.purchase_request_id == request.id)
        .order_by(ProcurementRFQ.created_at)).all())
    rfq_ids = [row.id for row in rfqs]
    quotations = list(db.scalars(select(ProcurementQuotation).where(
        ProcurementQuotation.rfq_id.in_(rfq_ids or ["__none__"]))
        .order_by(ProcurementQuotation.created_at)).all())
    awards = list(db.scalars(select(ProcurementAwardDecision).where(
        ProcurementAwardDecision.company_id == company_id,
        ProcurementAwardDecision.rfq_id.in_(rfq_ids or ["__none__"]))
        .order_by(ProcurementAwardDecision.created_at)).all())
    award_pos = list(db.scalars(select(PurchaseOrder).where(
        PurchaseOrder.company_id == company_id,
        or_(PurchaseOrder.purchase_request_id == request.id,
            PurchaseOrder.rfq_id.in_(rfq_ids or ["__none__"])))
        .order_by(PurchaseOrder.created_at)).all())
    manual_pos = list(db.scalars(select(ManualPurchaseOrder).where(
        ManualPurchaseOrder.company_id == company_id,
        ManualPurchaseOrder.source_purchase_request_id == request.id)
        .order_by(ManualPurchaseOrder.created_at)).all())
    award_po_ids = [row.id for row in award_pos]
    manual_po_ids = [row.id for row in manual_pos]
    receipts = []
    for model, kind, po_ids in (
            (InventoryReceipt, "rfq", award_po_ids),
            (ManualInventoryReceipt, "manual", manual_po_ids)):
        for row in db.scalars(select(model).where(
                model.company_id == company_id,
                model.purchase_order_id.in_(po_ids or ["__none__"]))
                .order_by(model.received_at)).all():
            receipts.append({
                "id": row.id, "kind": kind,
                "receipt_number": row.receipt_number,
                "purchase_order_id": row.purchase_order_id,
                "project_id": row.project_id, "status": row.status,
                "received_by": row.received_by,
                "received_at": row.received_at})
    invoices = list(db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        or_(AccountsInvoice.purchase_order_id.in_(
                award_po_ids or ["__none__"]),
            AccountsInvoice.manual_purchase_order_id.in_(
                manual_po_ids or ["__none__"])))
        .order_by(AccountsInvoice.created_at)).all())
    invoice_ids = [row.id for row in invoices]
    payments = list(db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.invoice_id.in_(
            invoice_ids or ["__none__"]))
        .order_by(AccountsInstallmentPayment.created_at)).all())
    journal_refs = [("supplier_invoice", iid) for iid in invoice_ids]
    journal = []
    if invoice_ids:
        entries = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id.in_(invoice_ids))
            .order_by(JournalEntry.created_at)).all()
        for entry in entries:
            lines = db.scalars(select(JournalLine).where(
                JournalLine.company_id == company_id,
                JournalLine.entry_id == entry.id)).all()
            journal.append({
                "id": entry.id, "entry_number": entry.entry_number,
                "status": entry.status,
                "reference_type": entry.reference_type,
                "reference_id": entry.reference_id,
                "entry_date": entry.entry_date,
                "lines": [{
                    "account_id": line.account_id,
                    "project_id": line.project_id,
                    "debit": _amount(line.debit, show),
                    "credit": _amount(line.credit, show),
                } for line in lines]})
    return {
        "project": {"id": project.id, "code": project.project_code,
                    "name": project.name},
        "material_request": _out(db, company_id, project, request),
        "amounts_visible": show,
        "rfqs": [{
            "id": row.id, "rfq_number": row.rfq_number,
            "status": row.status, "project_id": row.project_id,
            "project_phase_id": row.project_phase_id,
            "purchase_request_id": row.purchase_request_id,
            "currency": row.currency, "created_at": row.created_at,
        } for row in rfqs],
        "quotations": [{
            "id": row.id, "rfq_id": row.rfq_id,
            "quotation_number": row.quotation_number,
            "status": row.status, "currency": row.currency,
            "total_amount": _amount(row.total_amount, show),
            "received_at": row.received_at,
        } for row in quotations],
        "awards": [{
            "id": row.id, "rfq_id": row.rfq_id,
            "quotation_id": row.quotation_id,
            "supplier_id": row.supplier_id, "status": row.status,
            "project_id": row.project_id, "currency": row.currency,
            "awarded_amount": _amount(row.awarded_amount, show),
            "created_at": row.created_at,
        } for row in awards],
        "purchase_orders": [{
            "id": row.id, "kind": "award", "po_number": row.po_number,
            "status": row.status, "project_id": row.project_id,
            "purchase_request_id": row.purchase_request_id,
            "rfq_id": row.rfq_id, "supplier_id": row.supplier_id,
            "currency": row.currency,
            "total_amount": _amount(row.total_amount, show),
            "created_at": row.created_at,
        } for row in award_pos] + [{
            "id": row.id, "kind": "manual", "po_number": row.po_number,
            "status": row.status, "project_id": row.project_id,
            "purchase_request_id": row.source_purchase_request_id,
            "rfq_id": None, "supplier_id": row.supplier_id,
            "currency": row.currency,
            "total_amount": _amount(row.total_amount, show),
            "created_at": row.created_at,
        } for row in manual_pos],
        "goods_receipts": receipts,
        "supplier_invoices": [{
            "id": row.id, "invoice_number": row.invoice_number,
            "status": row.status, "project_id": row.project_id,
            "purchase_order_id": row.purchase_order_id,
            "manual_purchase_order_id": row.manual_purchase_order_id,
            "supplier_id": row.supplier_id, "currency": row.currency,
            "total_amount": _amount(row.total_amount, show),
            "invoice_date": row.invoice_date,
        } for row in invoices],
        "payments": [{
            "id": row.id, "invoice_id": row.invoice_id,
            "status": row.status, "currency": row.currency,
            "amount": _amount(row.amount, show),
            "payment_date": row.payment_date,
            "journal_entry_id": row.journal_entry_id,
        } for row in payments],
        "journal_entries": journal,
    }


@router.get("/{request_id}/traceability")
def material_request_traceability(company_id: str, project_id: str,
                                  request_id: str,
                                  db: Session = Depends(get_db),
                                  user: User = Depends(get_current_user)):
    membership, project = _read(db, company_id, project_id, user)
    request = _request(db, company_id, project.id, request_id)
    return traceability(db, company_id, project, request, membership)


# ------------------------------------------------------------------ inbox
@inbox_router.get("/pending")
def pending_approvals(company_id: str, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    membership = require_membership(company_id, db, user)
    steps = db.scalars(select(ProjectMaterialApprovalStep).where(
        ProjectMaterialApprovalStep.company_id == company_id,
        ProjectMaterialApprovalStep.status == "pending")).all()
    out = []
    for step in steps:
        eligible = (
            step.approver_user_id == user.id
            or step.approver_membership_id == membership.id
            or (not step.approver_user_id
                and not step.approver_membership_id
                and step.approver_role == membership.role))
        if not eligible:
            continue
        request = db.scalar(select(PurchaseRequest).where(
            PurchaseRequest.company_id == company_id,
            PurchaseRequest.id == step.purchase_request_id,
            PurchaseRequest.status == "pending_approval",
            PurchaseRequest.current_approval_level == step.level,
            PurchaseRequest.approval_round == step.round))
        if request is None or user.id in (
                request.requested_by, request.submitted_by):
            continue
        project = db.get(Project, request.project_id)
        out.append({
            "step": _step_out(step),
            "request": _out(db, company_id, project, request)
            if project else None})
    return out


# ------------------------------------------------------------------ policy
def _validate_levels(db, company_id, levels):
    cleaned = []
    for level in levels:
        role, member_id = level.approver_role, \
            level.approver_membership_id
        if bool(role) == bool(member_id):
            raise HTTPException(
                422, "Each approval level needs exactly one of "
                     "approver_role or approver_membership_id")
        if role and role not in APPROVER_ROLES:
            raise HTTPException(
                422, f"Role {role} cannot be a material-request "
                     f"approver; allowed: {', '.join(APPROVER_ROLES)}")
        if member_id and _member_by_id(db, company_id, member_id) \
                is None:
            raise HTTPException(
                422, "Approver is not an active member of this company")
        cleaned.append({
            "label": level.label or (
                f"{role} approval" if role else "Named approver"),
            "approver_role": role,
            "approver_membership_id": member_id})
    return cleaned


def _policy_out(policy):
    return {
        "id": policy.id, "company_id": policy.company_id,
        "name": policy.name, "project_id": policy.project_id,
        "department": policy.department, "currency": policy.currency,
        "min_amount": _s(policy.min_amount),
        "max_amount": _s(policy.max_amount)
        if policy.max_amount is not None else None,
        "levels": policy.levels or [],
        "allow_over_budget": policy.allow_over_budget,
        "priority": policy.priority, "is_active": policy.is_active,
        "created_by": policy.created_by,
        "updated_by": policy.updated_by,
        "created_at": policy.created_at,
        "updated_at": policy.updated_at,
    }


def _policy_or_404(db, company_id, policy_id, lock=False):
    stmt = select(ProjectMaterialApprovalPolicy).where(
        ProjectMaterialApprovalPolicy.company_id == company_id,
        ProjectMaterialApprovalPolicy.id == policy_id)
    if lock:
        stmt = stmt.with_for_update()
    policy = db.scalar(stmt)
    if policy is None:
        raise HTTPException(404, "Approval policy not found")
    return policy


def _validate_policy(db, company_id, payload):
    if payload.max_amount is not None and \
            payload.max_amount <= payload.min_amount:
        raise HTTPException(422, "max_amount must exceed min_amount")
    if payload.project_id:
        project = db.scalar(select(Project).where(
            Project.company_id == company_id,
            Project.id == payload.project_id))
        if project is None:
            raise HTTPException(422, "Project not found in this company")
    return _validate_levels(db, company_id, payload.levels)


@policy_router.get("")
def list_policies(company_id: str, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    require_membership(company_id, db, user,
                       allowed_roles=POLICY_READ_ROLES)
    rows = db.scalars(select(ProjectMaterialApprovalPolicy).where(
        ProjectMaterialApprovalPolicy.company_id == company_id)
        .order_by(ProjectMaterialApprovalPolicy.priority.desc(),
                  ProjectMaterialApprovalPolicy.name)).all()
    return [_policy_out(row) for row in rows]


@policy_router.post("", status_code=201)
def create_policy(company_id: str, payload: PolicyCreate,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    require_membership(company_id, db, user,
                       allowed_roles=POLICY_WRITE_ROLES)
    levels = _validate_policy(db, company_id, payload)
    policy = ProjectMaterialApprovalPolicy(
        company_id=company_id, name=payload.name,
        project_id=payload.project_id, department=payload.department,
        currency=payload.currency, min_amount=payload.min_amount,
        max_amount=payload.max_amount, levels=levels,
        allow_over_budget=payload.allow_over_budget,
        priority=payload.priority, is_active=payload.is_active,
        created_by=user.id)
    db.add(policy)
    _commit(db, "An approval policy with this name already exists")
    db.refresh(policy)
    return _policy_out(policy)


@policy_router.patch("/{policy_id}")
def update_policy(company_id: str, policy_id: str,
                  payload: PolicyUpdate,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    require_membership(company_id, db, user,
                       allowed_roles=POLICY_WRITE_ROLES)
    policy = _policy_or_404(db, company_id, policy_id, lock=True)
    data = payload.model_dump(exclude_unset=True)
    merged = PolicyCreate(
        name=data.get("name") or policy.name,
        project_id=data.get("project_id", policy.project_id),
        department=data.get("department", policy.department),
        currency=data.get("currency", policy.currency),
        min_amount=data.get("min_amount", policy.min_amount),
        max_amount=data.get("max_amount", policy.max_amount),
        levels=data.get("levels", policy.levels or []),
        allow_over_budget=data.get(
            "allow_over_budget", policy.allow_over_budget),
        priority=data.get("priority", policy.priority),
        is_active=data.get("is_active", policy.is_active))
    levels = _validate_policy(db, company_id, merged)
    for field in ("name", "project_id", "department", "currency",
                  "min_amount", "max_amount", "allow_over_budget",
                  "priority", "is_active"):
        setattr(policy, field, getattr(merged, field))
    policy.levels = levels
    policy.updated_by = user.id
    _commit(db, "An approval policy with this name already exists")
    db.refresh(policy)
    return _policy_out(policy)


@policy_router.delete("/{policy_id}")
def deactivate_policy(company_id: str, policy_id: str,
                      db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    require_membership(company_id, db, user,
                       allowed_roles=POLICY_WRITE_ROLES)
    policy = _policy_or_404(db, company_id, policy_id, lock=True)
    policy.is_active = False
    policy.updated_by = user.id
    db.commit()
    return _policy_out(policy)
