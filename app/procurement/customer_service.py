"""Customer Service batch M4: tickets, complaints, SLA, returns/warranty.

Reuse, never duplicate: customers/invoices/credit notes are AR,
orders/deliveries/returns are enterprise sales (RMA execution posts
through ``enterprise_sales.post_sales_return`` and the finance refund
step through ``create_credit_note_for_return`` -> AR), quarantine is
the existing quality inspection + inventory quality hold, and every
mutation writes the generic audit trail and deduped notifications.

Permissions go through the central matrix (module
``customer_service``): customer_service_agent operates,
customer_service_manager additionally approves (complaint resolution,
return authorization, SLA reset). Sales/quality/finance/production
roles read; finance alone sees/sets complaint compensation and
approves refunds; customer financials in the unified profile are
finance-gated. Internal notes are visible only to CS/admin/GM/auditor
roles -- other read roles and the customer view never see them.
External email is never sent here: an ``email_record`` communication
is a record only, with ``delivery_status='not_sent_by_system'``.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit, notify, notify_roles
from app.models import User
from app.permissions import require_module_access
from app.procurement import enterprise_sales
from app.procurement.ar_models import (
    ARCreditNote, ARCustomer, ARInvoice, ARPayment, ARPaymentAllocation,
)
from app.procurement.customer_service_models import (
    COMPLAINT_SEVERITIES, COMMUNICATION_KINDS, CSCommunication,
    CSComplaint, CSFeedback, CSFollowupTask, CSReturnRequest, CSSLAEvent,
    CSSLAHoliday, CSSLAPolicy, CSTeam, CSTicket, CSTicketEvent, CSWarranty,
    CUSTOMER_TYPES, RETURN_TYPES, TICKET_CATEGORIES, TICKET_CHANNELS,
    TICKET_PRIORITIES, WARRANTY_COVERAGES,
)
from app.procurement.enterprise_sales import (
    SalesDelivery, SalesOrder, SalesOrderLine,
)
from app.procurement.inventory_models import InventoryItem, InventoryWarehouse
from app.procurement.manufacturing_production_models import (
    ManufacturingProductionOrder,
)
from app.procurement.models import CompanyMembership
from app.procurement.quality_models import (
    InventoryQualityHold, QualityInspection, QualityNcr,
)
from app.procurement.router import require_membership
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/customer-service",
    tags=["Customer Service"])

CS_ROLES = ("customer_service_agent", "customer_service_manager")
MANAGER_ROLES = ("customer_service_manager", "company_admin")
FINANCE_ROLES = ("company_admin", "finance_manager", "accounts_manager")
FINANCE_VIEW_ROLES = FINANCE_ROLES + ("general_manager",)
INTERNAL_NOTE_ROLES = CS_ROLES + (
    "company_admin", "general_manager", "internal_auditor",
    "operations_manager")
OPEN_TICKET_STATUSES = (
    "new", "open", "assigned", "in_progress", "waiting_customer",
    "waiting_internal")
TRANSITIONS = {
    "new": {"open", "assigned"},
    "open": {"assigned", "in_progress", "waiting_customer",
             "waiting_internal", "resolved"},
    "assigned": {"open", "in_progress", "waiting_customer",
                 "waiting_internal", "resolved"},
    "in_progress": {"assigned", "waiting_customer", "waiting_internal",
                    "resolved"},
    "waiting_customer": {"in_progress", "waiting_internal", "resolved"},
    "waiting_internal": {"in_progress", "waiting_customer", "resolved"},
    "resolved": {"closed"},
    "closed": set(),
}
# Fallback SLA targets (business minutes) when no policy matches.
DEFAULT_SLA = {
    "urgent": (60, 480), "high": (240, 1440),
    "normal": (480, 2880), "low": (1440, 5760),
}


def _now():
    return datetime.now(timezone.utc)


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _access(db, company_id, user, action):
    return require_module_access(
        db, company_id, user, "customer_service", action)


def _manager(db, company_id, user):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in MANAGER_ROLES + (
            "general_manager", "operations_manager"):
        raise HTTPException(403, "Customer service manager approval required")
    return membership


def _strict_manager(db, company_id, user):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in MANAGER_ROLES:
        raise HTTPException(
            403, "Only a customer service manager may do this")
    return membership


def _finance(db, company_id, user):
    membership = _access(db, company_id, user, "read")
    if membership.role not in FINANCE_ROLES:
        raise HTTPException(403, "Finance role required")
    return membership


def _audit(db, company_id, membership, user, action, record_type, record_id,
           before=None, after=None, reason=None):
    log_audit(
        db, company_id=company_id, module="customer_service", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id,
        before_state=before, after_state=after, reason=reason)


def _flush_or_409(db, conflict):
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _commit(db, conflict):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _get(db, model, company_id, row_id, label, lock=False):
    stmt = select(model).where(
        model.company_id == company_id, model.id == row_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, f"{label} not found in this company")
    return row


def _customer(db, company_id, customer_id):
    return _get(db, ARCustomer, company_id, customer_id, "Customer")


def _validate_agent(db, company_id, user_id):
    if user_id is None:
        return None
    role = db.scalar(select(CompanyMembership.role).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user_id,
        CompanyMembership.is_active.is_(True)))
    if role not in CS_ROLES + ("company_admin",):
        raise HTTPException(
            422, "Assigned agent must be an active customer service "
                 "member of this company")
    return user_id


def _ticket_write_guard(membership, user, ticket):
    """Agents work their own (or unassigned) tickets only."""
    if membership.role == "customer_service_agent" and \
            ticket.assigned_agent_user_id not in (None, user.id):
        raise HTTPException(
            403, "Ticket is assigned to another agent")


# ---------------------------------------------------------------- SLA
def _parse_hhmm(value):
    try:
        hour, minute = value.split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        raise HTTPException(422, f"Invalid working-hours time: {value!r}")


def add_business_minutes(start, minutes, *, working_days, work_start,
                         work_end, tz_name, holidays=frozenset()):
    """Add business minutes to ``start`` (aware UTC) honouring the
    working calendar in ``tz_name``; returns aware UTC."""
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, f"Unknown timezone: {tz_name!r}")
    start_t, end_t = _parse_hhmm(work_start), _parse_hhmm(work_end)
    if end_t <= start_t:
        raise HTTPException(422, "work_end must be after work_start")
    days = set(working_days or [1, 2, 3, 4, 5])
    cursor = _aware(start).astimezone(tz)
    remaining = int(minutes)
    for _ in range(3660):
        is_workday = cursor.isoweekday() in days \
            and cursor.date() not in holidays
        day_start = datetime.combine(cursor.date(), start_t, tzinfo=tz)
        day_end = datetime.combine(cursor.date(), end_t, tzinfo=tz)
        if is_workday and cursor < day_end:
            if cursor < day_start:
                cursor = day_start
            available = int((day_end - cursor).total_seconds() // 60)
            if remaining <= available:
                return (cursor + timedelta(minutes=remaining)) \
                    .astimezone(timezone.utc)
            remaining -= available
        cursor = datetime.combine(
            cursor.date() + timedelta(days=1), start_t, tzinfo=tz)
    raise HTTPException(422, "SLA deadline is beyond the working calendar")


def _select_policy(db, company_id, priority, category, customer_type):
    rows = db.scalars(select(CSSLAPolicy).where(
        CSSLAPolicy.company_id == company_id,
        CSSLAPolicy.priority == priority,
        CSSLAPolicy.is_active.is_(True),
        CSSLAPolicy.category.in_((category, "*")),
        CSSLAPolicy.customer_type.in_((customer_type, "*")),
    )).all()
    if not rows:
        return None
    return max(rows, key=lambda r: (
        r.category != "*", r.customer_type != "*"))


def _apply_sla(db, company_id, ticket, *, from_time, reason=None,
               actor=None):
    """(Re)compute deadlines from ``from_time`` and record history."""
    policy = _select_policy(
        db, company_id, ticket.priority, ticket.category,
        ticket.customer_type)
    if policy is not None:
        holidays = frozenset(db.scalars(select(CSSLAHoliday.holiday_date).where(
            CSSLAHoliday.company_id == company_id,
            CSSLAHoliday.policy_id == policy.id)).all())
        calendar = dict(
            working_days=policy.working_days, work_start=policy.work_start,
            work_end=policy.work_end, tz_name=policy.timezone,
            holidays=holidays)
        first_minutes = policy.first_response_minutes
        resolution_minutes = policy.resolution_minutes
    else:
        calendar = dict(
            working_days=[1, 2, 3, 4, 5], work_start="09:00",
            work_end="17:00", tz_name="UTC", holidays=frozenset())
        first_minutes, resolution_minutes = DEFAULT_SLA[ticket.priority]
    before = {
        "first_response_due_at": _iso(ticket.first_response_due_at),
        "resolution_due_at": _iso(ticket.resolution_due_at),
        "sla_policy_id": ticket.sla_policy_id,
    }
    ticket.sla_policy_id = policy.id if policy else None
    ticket.first_response_due_at = add_business_minutes(
        from_time, first_minutes, **calendar)
    ticket.resolution_due_at = add_business_minutes(
        from_time, resolution_minutes, **calendar)
    db.add(CSSLAEvent(
        company_id=company_id, ticket_id=ticket.id,
        policy_id=ticket.sla_policy_id,
        event_type="deadlines_set" if reason is None else "deadlines_reset",
        details={"before": before, "after": {
            "first_response_due_at": _iso(ticket.first_response_due_at),
            "resolution_due_at": _iso(ticket.resolution_due_at),
            "sla_policy_id": ticket.sla_policy_id,
            "first_response_minutes": first_minutes,
            "resolution_minutes": resolution_minutes}},
        reason=reason,
        created_by=actor.id if actor else ticket.created_by))
    return policy


def _iso(value):
    return _aware(value).isoformat() if value else None


def _sla_status(ticket, as_of=None):
    as_of = _aware(as_of) or _now()
    if ticket.first_responded_at is None and ticket.first_response_due_at \
            and as_of > _aware(ticket.first_response_due_at):
        return "breached_first_response"
    if ticket.status in OPEN_TICKET_STATUSES and ticket.resolution_due_at \
            and as_of > _aware(ticket.resolution_due_at):
        return "breached_resolution"
    if ticket.status in OPEN_TICKET_STATUSES and ticket.resolution_due_at \
            and _aware(ticket.resolution_due_at) - as_of <= timedelta(hours=4):
        return "at_risk"
    return "met" if ticket.status in ("resolved", "closed") else "on_track"


# ------------------------------------------------------------ serializers
def _ticket_out(ticket):
    return {
        "id": ticket.id, "ticket_number": ticket.ticket_number,
        "customer_id": ticket.customer_id,
        "customer_type": ticket.customer_type, "category": ticket.category,
        "priority": ticket.priority, "channel": ticket.channel,
        "subject": ticket.subject, "description": ticket.description,
        "status": ticket.status, "team_id": ticket.team_id,
        "assigned_agent_user_id": ticket.assigned_agent_user_id,
        "sales_order_id": ticket.sales_order_id, "item_id": ticket.item_id,
        "ar_invoice_id": ticket.ar_invoice_id,
        "sales_delivery_id": ticket.sales_delivery_id,
        "reported_at": _iso(ticket.reported_at),
        "sla_policy_id": ticket.sla_policy_id,
        "first_response_due_at": _iso(ticket.first_response_due_at),
        "resolution_due_at": _iso(ticket.resolution_due_at),
        "first_responded_at": _iso(ticket.first_responded_at),
        "resolved_at": _iso(ticket.resolved_at),
        "closed_at": _iso(ticket.closed_at),
        "resolution_summary": ticket.resolution_summary,
        "reopen_count": ticket.reopen_count,
        "last_reopen_reason": ticket.last_reopen_reason,
        "escalation_level": ticket.escalation_level,
        "first_response_breached": ticket.first_response_breached,
        "resolution_breached": ticket.resolution_breached,
        "sla_status": _sla_status(ticket),
        "created_by": ticket.created_by,
        "created_at": _iso(ticket.created_at),
    }


def _complaint_out(row, role):
    finance = role in FINANCE_VIEW_ROLES
    return {
        "id": row.id, "complaint_number": row.complaint_number,
        "customer_id": row.customer_id, "ticket_id": row.ticket_id,
        "severity": row.severity, "department": row.department,
        "description": row.description, "root_cause": row.root_cause,
        "corrective_action": row.corrective_action,
        "preventive_action": row.preventive_action,
        "resolution": row.resolution, "status": row.status,
        "escalation_level": row.escalation_level,
        "escalation_reason": row.escalation_reason,
        "quality_ncr_id": row.quality_ncr_id,
        "quality_inspection_id": row.quality_inspection_id,
        "production_order_id": row.production_order_id,
        "sales_order_id": row.sales_order_id,
        "ar_invoice_id": row.ar_invoice_id,
        # Finance-restricted: hidden (not merely masked) from CS roles.
        "compensation_amount": str(row.compensation_amount)
        if finance and row.compensation_amount is not None else None,
        "compensation_currency": row.compensation_currency if finance else None,
        "compensation_approved_by": row.compensation_approved_by
        if finance else None,
        "resolution_submitted_by": row.resolution_submitted_by,
        "resolution_approved_by": row.resolution_approved_by,
        "resolution_approved_at": _iso(row.resolution_approved_at),
        "closure_verified_by": row.closure_verified_by,
        "closure_verified_at": _iso(row.closure_verified_at),
        "closed_at": _iso(row.closed_at),
        "created_by": row.created_by, "created_at": _iso(row.created_at),
    }


def _return_out(row):
    return {
        "id": row.id, "request_number": row.request_number,
        "request_type": row.request_type, "customer_id": row.customer_id,
        "ticket_id": row.ticket_id, "sales_order_id": row.sales_order_id,
        "sales_order_line_id": row.sales_order_line_id,
        "item_id": row.item_id, "warranty_id": row.warranty_id,
        "quantity": str(row.quantity), "reason": row.reason,
        "status": row.status, "authorized_by": row.authorized_by,
        "authorized_at": _iso(row.authorized_at),
        "received_at": _iso(row.received_at),
        "warehouse_id": row.warehouse_id,
        "quality_inspection_id": row.quality_inspection_id,
        "quality_hold_id": row.quality_hold_id,
        "inspection_result": row.inspection_result,
        "inspection_notes": row.inspection_notes,
        "verified_by": row.verified_by, "verified_at": _iso(row.verified_at),
        "refund_amount": str(row.refund_amount)
        if row.refund_amount is not None else None,
        "refund_currency": row.refund_currency,
        "finance_approved_by": row.finance_approved_by,
        "finance_approved_at": _iso(row.finance_approved_at),
        "sales_return_id": row.sales_return_id,
        "credit_note_id": row.credit_note_id,
        "replacement_sales_order_id": row.replacement_sales_order_id,
        "resolution_notes": row.resolution_notes,
        "completed_at": _iso(row.completed_at),
        "created_by": row.created_by, "created_at": _iso(row.created_at),
    }


def _warranty_out(row):
    return {
        "id": row.id, "warranty_number": row.warranty_number,
        "customer_id": row.customer_id, "item_id": row.item_id,
        "sales_order_id": row.sales_order_id,
        "sales_delivery_id": row.sales_delivery_id,
        "serial_number": row.serial_number,
        "coverage_type": row.coverage_type,
        "coverage_terms": row.coverage_terms,
        "start_date": row.start_date, "expiry_date": row.expiry_date,
        "status": row.status,
        "is_expired": row.expiry_date < date.today(),
        "is_covered_today": row.status == "active"
        and row.start_date <= date.today() <= row.expiry_date,
        "created_at": _iso(row.created_at),
    }


# ------------------------------------------------------------------ teams
class TeamCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    lead_user_id: int | None = None


@router.post("/teams", status_code=201)
def create_team(company_id: str, payload: TeamCreate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _strict_manager(db, company_id, user)
    _validate_agent(db, company_id, payload.lead_user_id)
    row = CSTeam(company_id=company_id, code=payload.code,
                 name=payload.name, lead_user_id=payload.lead_user_id,
                 created_by=user.id)
    db.add(row)
    _flush_or_409(db, "Team code already exists in this company")
    _audit(db, company_id, membership, user, "team_created", "cs_team", row.id,
           after={"code": row.code, "name": row.name})
    _commit(db, "Team code already exists in this company")
    return {"id": row.id, "code": row.code, "name": row.name,
            "lead_user_id": row.lead_user_id, "is_active": row.is_active}


@router.get("/teams")
def list_teams(company_id: str, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(CSTeam).where(
        CSTeam.company_id == company_id).order_by(CSTeam.code)).all()
    return [{"id": r.id, "code": r.code, "name": r.name,
             "lead_user_id": r.lead_user_id, "is_active": r.is_active}
            for r in rows]


# ------------------------------------------------------------- SLA policy
class SLAPolicyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    priority: str
    category: str = "*"
    customer_type: str = "*"
    first_response_minutes: int = Field(gt=0)
    resolution_minutes: int = Field(gt=0)
    working_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    work_start: str = "09:00"
    work_end: str = "17:00"
    timezone: str = "UTC"
    escalation_threshold_percent: int = Field(default=100, ge=1, le=100)


def _policy_out(row):
    return {
        "id": row.id, "name": row.name, "priority": row.priority,
        "category": row.category, "customer_type": row.customer_type,
        "first_response_minutes": row.first_response_minutes,
        "resolution_minutes": row.resolution_minutes,
        "working_days": list(row.working_days or []),
        "work_start": row.work_start, "work_end": row.work_end,
        "timezone": row.timezone,
        "escalation_threshold_percent": row.escalation_threshold_percent,
        "is_active": row.is_active,
    }


@router.post("/sla-policies", status_code=201)
def create_sla_policy(company_id: str, payload: SLAPolicyCreate,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _strict_manager(db, company_id, user)
    if payload.priority not in TICKET_PRIORITIES:
        raise HTTPException(422, "Unknown priority")
    if payload.category != "*" and payload.category not in TICKET_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    if payload.customer_type != "*" \
            and payload.customer_type not in CUSTOMER_TYPES:
        raise HTTPException(422, "Unknown customer type")
    if payload.resolution_minutes < payload.first_response_minutes:
        raise HTTPException(
            422, "Resolution target cannot be shorter than first response")
    if not payload.working_days or any(
            d < 1 or d > 7 for d in payload.working_days):
        raise HTTPException(422, "working_days must be ISO weekdays 1-7")
    # Validate calendar eagerly (timezone + hours).
    add_business_minutes(
        _now(), 1, working_days=payload.working_days,
        work_start=payload.work_start, work_end=payload.work_end,
        tz_name=payload.timezone)
    row = CSSLAPolicy(company_id=company_id, created_by=user.id,
                      **payload.model_dump())
    db.add(row)
    _flush_or_409(db, "An SLA policy already exists for this "
                      "priority/category/customer type")
    _audit(db, company_id, membership, user, "sla_policy_created",
           "cs_sla_policy", row.id, after=_policy_out(row))
    _commit(db, "An SLA policy already exists for this "
                "priority/category/customer type")
    return _policy_out(row)


@router.get("/sla-policies")
def list_sla_policies(company_id: str,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(CSSLAPolicy).where(
        CSSLAPolicy.company_id == company_id)
        .order_by(CSSLAPolicy.priority, CSSLAPolicy.category)).all()
    return [_policy_out(r) for r in rows]


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=200)


@router.post("/sla-policies/{policy_id}/holidays", status_code=201)
def create_holiday(company_id: str, policy_id: str, payload: HolidayCreate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _strict_manager(db, company_id, user)
    policy = _get(db, CSSLAPolicy, company_id, policy_id, "SLA policy")
    row = CSSLAHoliday(company_id=company_id, policy_id=policy.id,
                       holiday_date=payload.holiday_date, name=payload.name,
                       created_by=user.id)
    db.add(row)
    _flush_or_409(db, "Holiday already exists for this policy and date")
    _audit(db, company_id, membership, user, "sla_holiday_created",
           "cs_sla_policy", policy.id,
           after={"holiday_date": str(payload.holiday_date),
                  "name": payload.name})
    _commit(db, "Holiday already exists for this policy and date")
    return {"id": row.id, "policy_id": policy.id,
            "holiday_date": row.holiday_date, "name": row.name}


@router.get("/sla-policies/{policy_id}/holidays")
def list_holidays(company_id: str, policy_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    policy = _get(db, CSSLAPolicy, company_id, policy_id, "SLA policy")
    rows = db.scalars(select(CSSLAHoliday).where(
        CSSLAHoliday.company_id == company_id,
        CSSLAHoliday.policy_id == policy.id)
        .order_by(CSSLAHoliday.holiday_date)).all()
    return [{"id": r.id, "policy_id": r.policy_id,
             "holiday_date": r.holiday_date, "name": r.name} for r in rows]


# ---------------------------------------------------------------- tickets
class TicketCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ticket_number: str = Field(min_length=1, max_length=60)
    customer_id: str
    customer_type: str = "standard"
    category: str = "general"
    priority: str = "normal"
    channel: str = "phone"
    subject: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=8000)
    team_id: str | None = None
    assigned_agent_user_id: int | None = None
    sales_order_id: str | None = None
    item_id: str | None = None
    ar_invoice_id: str | None = None
    sales_delivery_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=200)
    reported_at: datetime | None = None


def _validate_ticket_links(db, company_id, payload):
    customer = _customer(db, company_id, payload.customer_id)
    if payload.team_id:
        _get(db, CSTeam, company_id, payload.team_id, "Team")
    order = None
    if payload.sales_order_id:
        order = _get(db, SalesOrder, company_id, payload.sales_order_id,
                     "Sales order")
        if order.customer_id != customer.id:
            raise HTTPException(
                422, "Sales order belongs to a different customer")
    if payload.item_id:
        _get(db, InventoryItem, company_id, payload.item_id, "Item")
    if payload.ar_invoice_id:
        invoice = _get(db, ARInvoice, company_id, payload.ar_invoice_id,
                       "Invoice")
        if invoice.customer_id != customer.id:
            raise HTTPException(422, "Invoice belongs to a different customer")
    if payload.sales_delivery_id:
        delivery = _get(db, SalesDelivery, company_id,
                        payload.sales_delivery_id, "Delivery")
        if order is not None and delivery.order_id != order.id:
            raise HTTPException(
                422, "Delivery does not belong to the linked sales order")
    _validate_agent(db, company_id, payload.assigned_agent_user_id)
    return customer


def _event(db, company_id, ticket, event_type, user, *, from_status=None,
           to_status=None, details=None, reason=None):
    db.add(CSTicketEvent(
        company_id=company_id, ticket_id=ticket.id, event_type=event_type,
        from_status=from_status, to_status=to_status,
        details=details or {}, reason=reason, created_by=user.id))


@router.post("/tickets", status_code=201)
def create_ticket(company_id: str, payload: TicketCreate,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if payload.idempotency_key:
        existing = db.scalar(select(CSTicket).where(
            CSTicket.company_id == company_id,
            CSTicket.idempotency_key == payload.idempotency_key))
        if existing is not None:
            # Duplicate submission: return the original, create nothing.
            return JSONResponse(status_code=200,
                                content=_ticket_out(existing))
    if payload.category not in TICKET_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    if payload.priority not in TICKET_PRIORITIES:
        raise HTTPException(422, "Unknown priority")
    if payload.channel not in TICKET_CHANNELS:
        raise HTTPException(422, "Unknown channel")
    if payload.customer_type not in CUSTOMER_TYPES:
        raise HTTPException(422, "Unknown customer type")
    _validate_ticket_links(db, company_id, payload)
    reported_at = _aware(payload.reported_at) or _now()
    if reported_at > _now() + timedelta(minutes=5):
        raise HTTPException(422, "reported_at cannot be in the future")
    ticket = CSTicket(
        company_id=company_id, created_by=user.id, reported_at=reported_at,
        status="assigned" if payload.assigned_agent_user_id else "new",
        **payload.model_dump(exclude={"reported_at"}))
    db.add(ticket)
    _flush_or_409(db, "Ticket number or idempotency key already exists")
    _apply_sla(db, company_id, ticket, from_time=reported_at, actor=user)
    _event(db, company_id, ticket, "created", user, to_status=ticket.status,
           details={"channel": ticket.channel, "category": ticket.category,
                    "priority": ticket.priority})
    _audit(db, company_id, membership, user, "ticket_created", "cs_ticket",
           ticket.id, after={"ticket_number": ticket.ticket_number,
                             "customer_id": ticket.customer_id,
                             "status": ticket.status})
    if ticket.assigned_agent_user_id:
        notify(db, company_id=company_id,
               user_id=ticket.assigned_agent_user_id,
               type="cs_ticket_assigned",
               title=f"Ticket {ticket.ticket_number} assigned to you",
               entity_type="cs_ticket", entity_id=ticket.id,
               dedupe_key=f"cs-assign:{ticket.id}:{ticket.assigned_agent_user_id}")
    _commit(db, "Ticket number or idempotency key already exists")
    return _ticket_out(ticket)


@router.get("/tickets")
def list_tickets(company_id: str, status: str | None = None,
                 priority: str | None = None, category: str | None = None,
                 customer_id: str | None = None,
                 assigned_agent_user_id: int | None = None,
                 team_id: str | None = None,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(CSTicket).where(CSTicket.company_id == company_id)
    for column, value in (
            (CSTicket.status, status), (CSTicket.priority, priority),
            (CSTicket.category, category),
            (CSTicket.customer_id, customer_id),
            (CSTicket.assigned_agent_user_id, assigned_agent_user_id),
            (CSTicket.team_id, team_id)):
        if value is not None:
            stmt = stmt.where(column == value)
    rows = db.scalars(stmt.order_by(CSTicket.created_at.desc())
                      .limit(500)).all()
    return [_ticket_out(r) for r in rows]


@router.get("/tickets/{ticket_id}")
def get_ticket(company_id: str, ticket_id: str,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _ticket_out(_get(db, CSTicket, company_id, ticket_id, "Ticket"))


class TicketUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    subject: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=8000)
    category: str | None = None
    priority: str | None = None
    team_id: str | None = None


@router.patch("/tickets/{ticket_id}")
def update_ticket(company_id: str, ticket_id: str, payload: TicketUpdate,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    _ticket_write_guard(membership, user, ticket)
    if ticket.status in ("resolved", "closed"):
        raise HTTPException(409, "Resolved/closed tickets cannot be edited")
    changes = payload.model_dump(exclude_unset=True)
    if "category" in changes and changes["category"] not in TICKET_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    if "team_id" in changes and changes["team_id"]:
        _get(db, CSTeam, company_id, changes["team_id"], "Team")
    priority_changed = "priority" in changes \
        and changes["priority"] != ticket.priority
    if priority_changed:
        if changes["priority"] not in TICKET_PRIORITIES:
            raise HTTPException(422, "Unknown priority")
        # Priority drives SLA targets: changing it must not silently
        # reset deadlines, so only a manager may, and deadlines are
        # recomputed from the original reported_at with history.
        if membership.role not in MANAGER_ROLES:
            raise HTTPException(
                403, "Only a customer service manager may change priority "
                     "(it affects SLA deadlines)")
    before = {k: getattr(ticket, k) for k in changes}
    for key, value in changes.items():
        setattr(ticket, key, value)
    db.flush()
    if priority_changed:
        _apply_sla(db, company_id, ticket, from_time=_aware(ticket.reported_at),
                   reason="Priority changed by manager; deadlines "
                          "recomputed from reported_at", actor=user)
    _event(db, company_id, ticket, "updated", user,
           details={"changes": {k: str(v) for k, v in changes.items()}})
    _audit(db, company_id, membership, user, "ticket_updated", "cs_ticket",
           ticket.id, before={k: str(v) for k, v in before.items()},
           after={k: str(v) for k, v in changes.items()})
    db.commit()
    return _ticket_out(ticket)


class AssignPayload(BaseModel):
    assigned_agent_user_id: int
    team_id: str | None = None


@router.post("/tickets/{ticket_id}/assign")
def assign_ticket(company_id: str, ticket_id: str, payload: AssignPayload,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    if membership.role == "customer_service_agent" \
            and payload.assigned_agent_user_id != user.id:
        raise HTTPException(403, "Agents may only assign tickets to themselves")
    _ticket_write_guard(membership, user, ticket)
    if ticket.status in ("resolved", "closed"):
        raise HTTPException(409, "Resolved/closed tickets cannot be assigned")
    _validate_agent(db, company_id, payload.assigned_agent_user_id)
    if payload.team_id:
        _get(db, CSTeam, company_id, payload.team_id, "Team")
        ticket.team_id = payload.team_id
    before_agent = ticket.assigned_agent_user_id
    ticket.assigned_agent_user_id = payload.assigned_agent_user_id
    from_status = ticket.status
    if ticket.status in ("new", "open"):
        ticket.status = "assigned"
    db.flush()
    _event(db, company_id, ticket, "assigned", user,
           from_status=from_status, to_status=ticket.status,
           details={"from_agent": before_agent,
                    "to_agent": payload.assigned_agent_user_id})
    _audit(db, company_id, membership, user, "ticket_assigned", "cs_ticket",
           ticket.id, before={"agent": before_agent},
           after={"agent": payload.assigned_agent_user_id})
    notify(db, company_id=company_id, user_id=payload.assigned_agent_user_id,
           type="cs_ticket_assigned",
           title=f"Ticket {ticket.ticket_number} assigned to you",
           entity_type="cs_ticket", entity_id=ticket.id,
           dedupe_key=f"cs-assign:{ticket.id}:{payload.assigned_agent_user_id}"
                      f":{ticket.escalation_level}:{before_agent}")
    db.commit()
    return _ticket_out(ticket)


class TransitionPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    to_status: str
    reason: str | None = Field(default=None, max_length=4000)
    resolution_summary: str | None = Field(default=None, max_length=8000)


@router.post("/tickets/{ticket_id}/transition")
def transition_ticket(company_id: str, ticket_id: str,
                      payload: TransitionPayload,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    _ticket_write_guard(membership, user, ticket)
    target = payload.to_status
    if target not in TRANSITIONS.get(ticket.status, set()):
        raise HTTPException(
            409, f"Ticket cannot move from {ticket.status} to {target}")
    if target == "assigned" and not ticket.assigned_agent_user_id:
        raise HTTPException(
            422, "Assign an agent before moving to assigned")
    if target == "resolved":
        summary = (payload.resolution_summary or "").strip()
        if not summary:
            raise HTTPException(
                422, "resolution_summary is required to resolve")
        ticket.resolution_summary = summary
        ticket.resolved_at = _now()
        if ticket.resolution_due_at \
                and ticket.resolved_at > _aware(ticket.resolution_due_at):
            ticket.resolution_breached = True
    if target == "closed":
        ticket.closed_at = _now()
    from_status = ticket.status
    ticket.status = target
    db.flush()
    _event(db, company_id, ticket, "status_changed", user,
           from_status=from_status, to_status=target, reason=payload.reason)
    _audit(db, company_id, membership, user, "ticket_transition", "cs_ticket",
           ticket.id, before={"status": from_status},
           after={"status": target}, reason=payload.reason)
    db.commit()
    return _ticket_out(ticket)


class ReopenPayload(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


@router.post("/tickets/{ticket_id}/reopen")
def reopen_ticket(company_id: str, ticket_id: str, payload: ReopenPayload,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    _ticket_write_guard(membership, user, ticket)
    if ticket.status not in ("resolved", "closed"):
        raise HTTPException(409, "Only resolved/closed tickets can reopen")
    from_status = ticket.status
    ticket.status = "in_progress" if ticket.assigned_agent_user_id else "open"
    ticket.resolved_at = None
    ticket.closed_at = None
    ticket.reopen_count += 1
    ticket.last_reopen_reason = payload.reason
    ticket.resolution_breached = False
    db.flush()
    # Fresh resolution window from reopen; first-response history and
    # the original deadlines stay in SLA history.
    policy = db.get(CSSLAPolicy, ticket.sla_policy_id) \
        if ticket.sla_policy_id else None
    minutes = policy.resolution_minutes if policy \
        else DEFAULT_SLA[ticket.priority][1]
    if policy:
        holidays = frozenset(db.scalars(select(CSSLAHoliday.holiday_date).where(
            CSSLAHoliday.company_id == company_id,
            CSSLAHoliday.policy_id == policy.id)).all())
        calendar = dict(working_days=policy.working_days,
                        work_start=policy.work_start,
                        work_end=policy.work_end, tz_name=policy.timezone,
                        holidays=holidays)
    else:
        calendar = dict(working_days=[1, 2, 3, 4, 5], work_start="09:00",
                        work_end="17:00", tz_name="UTC", holidays=frozenset())
    before_due = _iso(ticket.resolution_due_at)
    ticket.resolution_due_at = add_business_minutes(_now(), minutes, **calendar)
    db.add(CSSLAEvent(
        company_id=company_id, ticket_id=ticket.id,
        policy_id=ticket.sla_policy_id, event_type="reopened",
        details={"before_resolution_due_at": before_due,
                 "after_resolution_due_at": _iso(ticket.resolution_due_at),
                 "reopen_count": ticket.reopen_count},
        reason=payload.reason, created_by=user.id))
    _event(db, company_id, ticket, "reopened", user,
           from_status=from_status, to_status=ticket.status,
           reason=payload.reason)
    _audit(db, company_id, membership, user, "ticket_reopened", "cs_ticket",
           ticket.id, before={"status": from_status},
           after={"status": ticket.status,
                  "reopen_count": ticket.reopen_count},
           reason=payload.reason)
    db.commit()
    return _ticket_out(ticket)


class SLAResetPayload(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


@router.post("/tickets/{ticket_id}/sla/reset")
def reset_sla(company_id: str, ticket_id: str, payload: SLAResetPayload,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Authorized SLA reset: manager only, reason required, old and new
    deadlines preserved in SLA history. Agents get 403."""
    membership = _strict_manager(db, company_id, user)
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    if ticket.status in ("resolved", "closed"):
        raise HTTPException(409, "SLA of a resolved/closed ticket is final")
    ticket.first_response_breached = False
    ticket.resolution_breached = False
    _apply_sla(db, company_id, ticket, from_time=_now(),
               reason=payload.reason, actor=user)
    _event(db, company_id, ticket, "sla_reset", user, reason=payload.reason)
    _audit(db, company_id, membership, user, "ticket_sla_reset", "cs_ticket",
           ticket.id, reason=payload.reason)
    db.commit()
    return _ticket_out(ticket)


class SLAEvaluatePayload(BaseModel):
    as_of: datetime | None = None


@router.post("/sla/evaluate")
def evaluate_sla(company_id: str, payload: SLAEvaluatePayload,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Mark breaches and escalate (once per breach type per ticket).

    Idempotent: SLA events carry dedupe keys and notifications are
    deduped, so re-running creates no duplicates and never resets
    deadlines.
    """
    membership = _manager(db, company_id, user)
    as_of = _aware(payload.as_of) or _now()
    tickets = db.scalars(select(CSTicket).where(
        CSTicket.company_id == company_id,
        CSTicket.status.in_(OPEN_TICKET_STATUSES)).with_for_update()).all()
    breached, escalated = [], []
    for ticket in tickets:
        checks = []
        if ticket.first_responded_at is None \
                and ticket.first_response_due_at \
                and as_of > _aware(ticket.first_response_due_at):
            checks.append(("first_response_breach", "first_response_breached"))
        if ticket.resolution_due_at \
                and as_of > _aware(ticket.resolution_due_at):
            checks.append(("resolution_breach", "resolution_breached"))
        for event_type, flag in checks:
            dedupe = f"{ticket.id}:{event_type}:{ticket.reopen_count}"
            exists = db.scalar(select(CSSLAEvent.id).where(
                CSSLAEvent.company_id == company_id,
                CSSLAEvent.dedupe_key == dedupe))
            setattr(ticket, flag, True)
            if exists:
                continue
            ticket.escalation_level += 1
            ticket.escalated_at = as_of
            db.add(CSSLAEvent(
                company_id=company_id, ticket_id=ticket.id,
                policy_id=ticket.sla_policy_id, event_type=event_type,
                dedupe_key=dedupe,
                details={"as_of": _iso(as_of),
                         "escalation_level": ticket.escalation_level,
                         "first_response_due_at":
                             _iso(ticket.first_response_due_at),
                         "resolution_due_at": _iso(ticket.resolution_due_at)},
                created_by=user.id))
            _event(db, company_id, ticket, "sla_escalated", user,
                   details={"event_type": event_type,
                            "escalation_level": ticket.escalation_level})
            notify_roles(
                db, company_id=company_id,
                roles=("customer_service_manager", "company_admin"),
                type="cs_sla_breach",
                title=f"SLA breach on ticket {ticket.ticket_number}",
                body=event_type, entity_type="cs_ticket",
                entity_id=ticket.id, dedupe_key=f"cs-sla:{dedupe}")
            breached.append({"ticket_id": ticket.id, "event_type": event_type})
            escalated.append(ticket.id)
    db.flush()
    _audit(db, company_id, membership, user, "sla_evaluated", "cs_sla",
           company_id, after={"as_of": _iso(as_of), "breaches": breached})
    db.commit()
    return {"as_of": _iso(as_of), "breaches": breached,
            "escalated_ticket_ids": sorted(set(escalated))}


# ---------------------------------------------------------- communications
class CommunicationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str
    body: str = Field(min_length=1, max_length=16000)
    subject: str | None = Field(default=None, max_length=300)
    visibility: str | None = None
    occurred_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0)


def _communication_out(row):
    return {
        "id": row.id, "ticket_id": row.ticket_id, "kind": row.kind,
        "visibility": row.visibility, "subject": row.subject,
        "body": row.body, "occurred_at": _iso(row.occurred_at),
        "duration_minutes": row.duration_minutes,
        "delivery_status": row.delivery_status,
        "created_by": row.created_by, "created_at": _iso(row.created_at),
    }


@router.post("/tickets/{ticket_id}/communications", status_code=201)
def create_communication(company_id: str, ticket_id: str,
                         payload: CommunicationCreate,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket", lock=True)
    _ticket_write_guard(membership, user, ticket)
    if payload.kind not in COMMUNICATION_KINDS:
        raise HTTPException(422, "Unknown communication kind")
    visibility = payload.visibility or (
        "internal" if payload.kind == "internal_note" else "customer")
    if visibility not in ("customer", "internal"):
        raise HTTPException(422, "visibility must be customer or internal")
    if payload.kind == "internal_note":
        visibility = "internal"
    row = CSCommunication(
        company_id=company_id, ticket_id=ticket.id, kind=payload.kind,
        visibility=visibility, subject=payload.subject, body=payload.body,
        occurred_at=_aware(payload.occurred_at) or _now(),
        duration_minutes=payload.duration_minutes,
        # Honest delivery state: this system sends no external email.
        delivery_status="not_sent_by_system"
        if payload.kind == "email_record" else "recorded",
        created_by=user.id)
    db.add(row)
    db.flush()
    if visibility == "customer" and ticket.first_responded_at is None:
        ticket.first_responded_at = row.occurred_at
        if ticket.first_response_due_at and _aware(row.occurred_at) \
                > _aware(ticket.first_response_due_at):
            ticket.first_response_breached = True
    _event(db, company_id, ticket, "communication_added", user,
           details={"kind": row.kind, "visibility": visibility})
    _audit(db, company_id, membership, user, "communication_created",
           "cs_ticket", ticket.id,
           after={"kind": row.kind, "visibility": visibility,
                  "delivery_status": row.delivery_status})
    db.commit()
    return _communication_out(row)


@router.get("/tickets/{ticket_id}/communications")
def list_communications(company_id: str, ticket_id: str,
                        customer_view: bool = False,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket")
    stmt = select(CSCommunication).where(
        CSCommunication.company_id == company_id,
        CSCommunication.ticket_id == ticket.id)
    # Internal-note privacy: customer view and non-CS read roles only
    # ever receive customer-visible communications.
    if customer_view or membership.role not in INTERNAL_NOTE_ROLES:
        stmt = stmt.where(CSCommunication.visibility == "customer")
    rows = db.scalars(stmt.order_by(CSCommunication.occurred_at)).all()
    return [_communication_out(r) for r in rows]


@router.get("/tickets/{ticket_id}/timeline")
def ticket_timeline(company_id: str, ticket_id: str,
                    customer_view: bool = False,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket")
    see_internal = not customer_view \
        and membership.role in INTERNAL_NOTE_ROLES
    items = []
    for event in db.scalars(select(CSTicketEvent).where(
            CSTicketEvent.company_id == company_id,
            CSTicketEvent.ticket_id == ticket.id)).all():
        if not see_internal and event.event_type in (
                "sla_reset", "sla_escalated"):
            continue
        items.append({"type": "event", "at": _iso(event.created_at),
                      "event_type": event.event_type,
                      "from_status": event.from_status,
                      "to_status": event.to_status,
                      "details": event.details, "reason": event.reason,
                      "actor_user_id": event.created_by})
    stmt = select(CSCommunication).where(
        CSCommunication.company_id == company_id,
        CSCommunication.ticket_id == ticket.id)
    if not see_internal:
        stmt = stmt.where(CSCommunication.visibility == "customer")
    for row in db.scalars(stmt).all():
        items.append({"type": "communication", "at": _iso(row.occurred_at),
                      **_communication_out(row)})
    for task in db.scalars(select(CSFollowupTask).where(
            CSFollowupTask.company_id == company_id,
            CSFollowupTask.ticket_id == ticket.id)).all():
        if not see_internal:
            continue
        items.append({"type": "followup_task", "at": _iso(task.created_at),
                      "id": task.id, "title": task.title,
                      "status": task.status, "due_at": _iso(task.due_at),
                      "assignee_user_id": task.assignee_user_id})
    items.sort(key=lambda x: x["at"] or "")
    return {"ticket": _ticket_out(ticket), "timeline": items}


# ------------------------------------------------------------ follow-ups
class TaskCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=300)
    notes: str | None = Field(default=None, max_length=4000)
    assignee_user_id: int | None = None
    due_at: datetime | None = None


def _task_out(row):
    return {"id": row.id, "ticket_id": row.ticket_id, "title": row.title,
            "notes": row.notes, "assignee_user_id": row.assignee_user_id,
            "due_at": _iso(row.due_at), "status": row.status,
            "completed_by": row.completed_by,
            "completed_at": _iso(row.completed_at),
            "created_at": _iso(row.created_at)}


@router.post("/tickets/{ticket_id}/tasks", status_code=201)
def create_task(company_id: str, ticket_id: str, payload: TaskCreate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket")
    _ticket_write_guard(membership, user, ticket)
    _validate_agent(db, company_id, payload.assignee_user_id)
    row = CSFollowupTask(
        company_id=company_id, ticket_id=ticket.id, title=payload.title,
        notes=payload.notes, assignee_user_id=payload.assignee_user_id,
        due_at=_aware(payload.due_at), created_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "followup_task_created",
           "cs_ticket", ticket.id, after={"task_id": row.id,
                                         "title": row.title})
    if row.assignee_user_id and row.assignee_user_id != user.id:
        notify(db, company_id=company_id, user_id=row.assignee_user_id,
               type="cs_followup_task", title=f"Follow-up: {row.title}",
               entity_type="cs_ticket", entity_id=ticket.id,
               dedupe_key=f"cs-task:{row.id}")
    db.commit()
    return _task_out(row)


@router.get("/tickets/{ticket_id}/tasks")
def list_tasks(company_id: str, ticket_id: str,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    if membership.role not in INTERNAL_NOTE_ROLES:
        raise HTTPException(403, "Follow-up tasks are internal")
    ticket = _get(db, CSTicket, company_id, ticket_id, "Ticket")
    rows = db.scalars(select(CSFollowupTask).where(
        CSFollowupTask.company_id == company_id,
        CSFollowupTask.ticket_id == ticket.id)
        .order_by(CSFollowupTask.due_at)).all()
    return [_task_out(r) for r in rows]


@router.post("/tasks/{task_id}/complete")
def complete_task(company_id: str, task_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSFollowupTask, company_id, task_id, "Task", lock=True)
    if membership.role == "customer_service_agent" \
            and row.assignee_user_id not in (None, user.id):
        raise HTTPException(403, "Task is assigned to another agent")
    if row.status != "open":
        raise HTTPException(409, "Only open tasks can be completed")
    row.status = "completed"
    row.completed_by = user.id
    row.completed_at = _now()
    _audit(db, company_id, membership, user, "followup_task_completed",
           "cs_ticket", row.ticket_id, after={"task_id": row.id})
    db.commit()
    return _task_out(row)


# -------------------------------------------------------------- complaints
class ComplaintCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    complaint_number: str = Field(min_length=1, max_length=60)
    customer_id: str
    ticket_id: str | None = None
    severity: str = "major"
    department: str | None = Field(default=None, max_length=120)
    description: str = Field(min_length=1, max_length=8000)
    quality_ncr_id: str | None = None
    quality_inspection_id: str | None = None
    production_order_id: str | None = None
    sales_order_id: str | None = None
    ar_invoice_id: str | None = None
    compensation_amount: Decimal | None = Field(default=None, ge=0)
    compensation_currency: str | None = Field(default=None, max_length=3)


@router.post("/complaints", status_code=201)
def create_complaint(company_id: str, payload: ComplaintCreate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if payload.severity not in COMPLAINT_SEVERITIES:
        raise HTTPException(422, "Unknown severity")
    if payload.compensation_amount is not None \
            and membership.role not in FINANCE_ROLES:
        raise HTTPException(
            403, "Only finance roles may set complaint compensation")
    customer = _customer(db, company_id, payload.customer_id)
    if payload.ticket_id:
        ticket = _get(db, CSTicket, company_id, payload.ticket_id, "Ticket")
        if ticket.customer_id != customer.id:
            raise HTTPException(
                422, "Ticket belongs to a different customer")
    if payload.quality_ncr_id:
        _get(db, QualityNcr, company_id, payload.quality_ncr_id, "Quality NCR")
    if payload.quality_inspection_id:
        _get(db, QualityInspection, company_id,
             payload.quality_inspection_id, "Quality inspection")
    if payload.production_order_id:
        _get(db, ManufacturingProductionOrder, company_id,
             payload.production_order_id, "Production order")
    if payload.sales_order_id:
        order = _get(db, SalesOrder, company_id, payload.sales_order_id,
                     "Sales order")
        if order.customer_id != customer.id:
            raise HTTPException(
                422, "Sales order belongs to a different customer")
    if payload.ar_invoice_id:
        invoice = _get(db, ARInvoice, company_id, payload.ar_invoice_id,
                       "Invoice")
        if invoice.customer_id != customer.id:
            raise HTTPException(422, "Invoice belongs to a different customer")
    row = CSComplaint(company_id=company_id, created_by=user.id,
                      **payload.model_dump())
    db.add(row)
    _flush_or_409(db, "Complaint number already exists in this company")
    _audit(db, company_id, membership, user, "complaint_created",
           "cs_complaint", row.id,
           after={"complaint_number": row.complaint_number,
                  "severity": row.severity, "department": row.department})
    if row.severity == "critical":
        notify_roles(
            db, company_id=company_id,
            roles=("customer_service_manager", "company_admin",
                   "general_manager"),
            type="cs_complaint_critical",
            title=f"Critical complaint {row.complaint_number}",
            entity_type="cs_complaint", entity_id=row.id,
            dedupe_key=f"cs-complaint-critical:{row.id}")
    _commit(db, "Complaint number already exists in this company")
    return _complaint_out(row, membership.role)


@router.get("/complaints")
def list_complaints(company_id: str, status: str | None = None,
                    severity: str | None = None,
                    customer_id: str | None = None,
                    department: str | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    stmt = select(CSComplaint).where(CSComplaint.company_id == company_id)
    for column, value in (
            (CSComplaint.status, status), (CSComplaint.severity, severity),
            (CSComplaint.customer_id, customer_id),
            (CSComplaint.department, department)):
        if value is not None:
            stmt = stmt.where(column == value)
    rows = db.scalars(stmt.order_by(CSComplaint.created_at.desc())
                      .limit(500)).all()
    return [_complaint_out(r, membership.role) for r in rows]


@router.get("/complaints/{complaint_id}")
def get_complaint(company_id: str, complaint_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint")
    return _complaint_out(row, membership.role)


class ComplaintUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    department: str | None = Field(default=None, max_length=120)
    root_cause: str | None = Field(default=None, max_length=8000)
    corrective_action: str | None = Field(default=None, max_length=8000)
    preventive_action: str | None = Field(default=None, max_length=8000)
    status: str | None = None


@router.patch("/complaints/{complaint_id}")
def update_complaint(company_id: str, complaint_id: str,
                     payload: ComplaintUpdate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status in ("closed", "rejected", "resolved",
                      "pending_resolution_approval"):
        raise HTTPException(
            409, f"Complaint in {row.status} cannot be edited")
    changes = payload.model_dump(exclude_unset=True)
    if "status" in changes:
        if changes["status"] != "investigating" \
                or row.status not in ("open", "escalated"):
            raise HTTPException(
                409, "Complaint can only move to investigating here; "
                     "use the gated resolution/closure endpoints")
    for key, value in changes.items():
        setattr(row, key, value)
    db.flush()
    _audit(db, company_id, membership, user, "complaint_updated",
           "cs_complaint", row.id,
           after={k: str(v)[:200] for k, v in changes.items()})
    db.commit()
    return _complaint_out(row, membership.role)


class ReasonPayload(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


@router.post("/complaints/{complaint_id}/escalate")
def escalate_complaint(company_id: str, complaint_id: str,
                       payload: ReasonPayload,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status not in ("open", "investigating", "escalated"):
        raise HTTPException(409, "Complaint cannot be escalated now")
    row.status = "escalated"
    row.escalation_level += 1
    row.escalation_reason = payload.reason
    db.flush()
    _audit(db, company_id, membership, user, "complaint_escalated",
           "cs_complaint", row.id,
           after={"escalation_level": row.escalation_level},
           reason=payload.reason)
    notify_roles(
        db, company_id=company_id,
        roles=("customer_service_manager", "company_admin",
               "general_manager"),
        type="cs_complaint_escalated",
        title=f"Complaint {row.complaint_number} escalated "
              f"(level {row.escalation_level})",
        body=payload.reason, entity_type="cs_complaint", entity_id=row.id,
        dedupe_key=f"cs-complaint-escalation:{row.id}:{row.escalation_level}")
    db.commit()
    return _complaint_out(row, membership.role)


class SubmitResolutionPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    resolution: str = Field(min_length=1, max_length=8000)
    root_cause: str | None = Field(default=None, max_length=8000)
    corrective_action: str | None = Field(default=None, max_length=8000)


@router.post("/complaints/{complaint_id}/submit-resolution")
def submit_resolution(company_id: str, complaint_id: str,
                      payload: SubmitResolutionPayload,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status not in ("investigating", "escalated", "open"):
        raise HTTPException(409, "Complaint resolution cannot be submitted now")
    if payload.root_cause:
        row.root_cause = payload.root_cause
    if payload.corrective_action:
        row.corrective_action = payload.corrective_action
    if not (row.root_cause or "").strip() \
            or not (row.corrective_action or "").strip():
        raise HTTPException(
            422, "Root cause and corrective action are required before "
                 "resolution approval")
    row.resolution = payload.resolution
    row.resolution_submitted_by = user.id
    row.status = "pending_resolution_approval"
    db.flush()
    _audit(db, company_id, membership, user, "complaint_resolution_submitted",
           "cs_complaint", row.id)
    notify_roles(
        db, company_id=company_id,
        roles=("customer_service_manager", "company_admin"),
        type="cs_complaint_resolution_approval",
        title=f"Complaint {row.complaint_number} awaits resolution approval",
        entity_type="cs_complaint", entity_id=row.id,
        dedupe_key=f"cs-complaint-resolution:{row.id}:{user.id}")
    db.commit()
    return _complaint_out(row, membership.role)


@router.post("/complaints/{complaint_id}/approve-resolution")
def approve_resolution(company_id: str, complaint_id: str,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _manager(db, company_id, user)
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status != "pending_resolution_approval":
        raise HTTPException(409, "No resolution is awaiting approval")
    if row.resolution_submitted_by == user.id:
        raise HTTPException(
            403, "Resolution must be approved by someone other than "
                 "the submitter")
    row.status = "resolved"
    row.resolution_approved_by = user.id
    row.resolution_approved_at = _now()
    _audit(db, company_id, membership, user, "complaint_resolution_approved",
           "cs_complaint", row.id)
    db.commit()
    return _complaint_out(row, membership.role)


@router.post("/complaints/{complaint_id}/reject-resolution")
def reject_resolution(company_id: str, complaint_id: str,
                      payload: ReasonPayload,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _manager(db, company_id, user)
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status != "pending_resolution_approval":
        raise HTTPException(409, "No resolution is awaiting approval")
    row.status = "investigating"
    row.resolution_submitted_by = None
    _audit(db, company_id, membership, user, "complaint_resolution_rejected",
           "cs_complaint", row.id, reason=payload.reason)
    db.commit()
    return _complaint_out(row, membership.role)


@router.post("/complaints/{complaint_id}/verify-closure")
def verify_closure(company_id: str, complaint_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Closure verification is independent of resolution approval."""
    membership = _manager(db, company_id, user)
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status != "resolved":
        raise HTTPException(
            409, "Only a resolved complaint can be closure-verified")
    if row.resolution_approved_by == user.id:
        raise HTTPException(
            403, "Closure must be verified by someone other than the "
                 "resolution approver")
    row.status = "closed"
    row.closure_verified_by = user.id
    row.closure_verified_at = _now()
    row.closed_at = row.closure_verified_at
    _audit(db, company_id, membership, user, "complaint_closure_verified",
           "cs_complaint", row.id)
    db.commit()
    return _complaint_out(row, membership.role)


class CompensationPayload(BaseModel):
    compensation_amount: Decimal = Field(ge=0)
    compensation_currency: str = Field(min_length=3, max_length=3)


@router.patch("/complaints/{complaint_id}/compensation")
def set_compensation(company_id: str, complaint_id: str,
                     payload: CompensationPayload,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _finance(db, company_id, user)
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.status == "closed":
        raise HTTPException(409, "Closed complaint compensation is final")
    row.compensation_amount = payload.compensation_amount
    row.compensation_currency = payload.compensation_currency.upper()
    row.compensation_approved_by = None
    row.compensation_approved_at = None
    _audit(db, company_id, membership, user, "complaint_compensation_set",
           "cs_complaint", row.id,
           after={"amount": str(payload.compensation_amount),
                  "currency": row.compensation_currency})
    db.commit()
    return _complaint_out(row, membership.role)


@router.post("/complaints/{complaint_id}/approve-compensation")
def approve_compensation(company_id: str, complaint_id: str,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    membership = _finance(db, company_id, user)
    row = _get(db, CSComplaint, company_id, complaint_id, "Complaint",
               lock=True)
    if row.compensation_amount is None:
        raise HTTPException(409, "No compensation has been set")
    if row.compensation_approved_by is not None:
        raise HTTPException(409, "Compensation is already approved")
    row.compensation_approved_by = user.id
    row.compensation_approved_at = _now()
    _audit(db, company_id, membership, user,
           "complaint_compensation_approved", "cs_complaint", row.id)
    db.commit()
    return _complaint_out(row, membership.role)


# -------------------------------------------------------------- warranties
class WarrantyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    warranty_number: str = Field(min_length=1, max_length=60)
    customer_id: str
    item_id: str
    sales_order_id: str | None = None
    sales_delivery_id: str | None = None
    serial_number: str | None = Field(default=None, max_length=120)
    coverage_type: str = "parts_and_labor"
    coverage_terms: str | None = Field(default=None, max_length=8000)
    start_date: date
    expiry_date: date


@router.post("/warranties", status_code=201)
def create_warranty(company_id: str, payload: WarrantyCreate,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if payload.coverage_type not in WARRANTY_COVERAGES:
        raise HTTPException(422, "Unknown coverage type")
    if payload.expiry_date < payload.start_date:
        raise HTTPException(422, "expiry_date cannot precede start_date")
    customer = _customer(db, company_id, payload.customer_id)
    _get(db, InventoryItem, company_id, payload.item_id, "Item")
    order = None
    if payload.sales_order_id:
        order = _get(db, SalesOrder, company_id, payload.sales_order_id,
                     "Sales order")
        if order.customer_id != customer.id:
            raise HTTPException(
                422, "Sales order belongs to a different customer")
    if payload.sales_delivery_id:
        delivery = _get(db, SalesDelivery, company_id,
                        payload.sales_delivery_id, "Delivery")
        if order is not None and delivery.order_id != order.id:
            raise HTTPException(
                422, "Delivery does not belong to the linked sales order")
    row = CSWarranty(company_id=company_id, created_by=user.id,
                     **payload.model_dump())
    db.add(row)
    _flush_or_409(db, "Warranty number already exists in this company")
    _audit(db, company_id, membership, user, "warranty_created", "cs_warranty",
           row.id, after={"warranty_number": row.warranty_number,
                          "expiry_date": str(row.expiry_date)})
    _commit(db, "Warranty number already exists in this company")
    return _warranty_out(row)


@router.get("/warranties")
def list_warranties(company_id: str, customer_id: str | None = None,
                    item_id: str | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(CSWarranty).where(CSWarranty.company_id == company_id)
    if customer_id:
        stmt = stmt.where(CSWarranty.customer_id == customer_id)
    if item_id:
        stmt = stmt.where(CSWarranty.item_id == item_id)
    rows = db.scalars(stmt.order_by(CSWarranty.expiry_date)).all()
    return [_warranty_out(r) for r in rows]


@router.post("/warranties/{warranty_id}/void")
def void_warranty(company_id: str, warranty_id: str, payload: ReasonPayload,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _manager(db, company_id, user)
    row = _get(db, CSWarranty, company_id, warranty_id, "Warranty", lock=True)
    if row.status != "active":
        raise HTTPException(409, "Warranty is not active")
    row.status = "void"
    _audit(db, company_id, membership, user, "warranty_voided", "cs_warranty",
           row.id, reason=payload.reason)
    db.commit()
    return _warranty_out(row)


# ------------------------------------------------------- returns / warranty
class ReturnRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    request_number: str = Field(min_length=1, max_length=60)
    request_type: str
    customer_id: str
    ticket_id: str | None = None
    sales_order_id: str | None = None
    sales_order_line_id: str | None = None
    item_id: str
    warranty_id: str | None = None
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=200)


@router.post("/return-requests", status_code=201)
def create_return_request(company_id: str, payload: ReturnRequestCreate,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if payload.idempotency_key:
        existing = db.scalar(select(CSReturnRequest).where(
            CSReturnRequest.company_id == company_id,
            CSReturnRequest.idempotency_key == payload.idempotency_key))
        if existing is not None:
            return JSONResponse(status_code=200,
                                content=_return_out(existing))
    if payload.request_type not in RETURN_TYPES:
        raise HTTPException(422, "Unknown request type")
    customer = _customer(db, company_id, payload.customer_id)
    _get(db, InventoryItem, company_id, payload.item_id, "Item")
    if payload.ticket_id:
        ticket = _get(db, CSTicket, company_id, payload.ticket_id, "Ticket")
        if ticket.customer_id != customer.id:
            raise HTTPException(422, "Ticket belongs to a different customer")
    order = line = None
    if payload.sales_order_id:
        order = _get(db, SalesOrder, company_id, payload.sales_order_id,
                     "Sales order")
        if order.customer_id != customer.id:
            raise HTTPException(
                422, "Sales order belongs to a different customer")
    if payload.sales_order_line_id:
        line = _get(db, SalesOrderLine, company_id,
                    payload.sales_order_line_id, "Sales order line")
        if order is None or line.order_id != order.id:
            raise HTTPException(
                422, "Order line does not belong to the linked sales order")
        if line.item_id != payload.item_id:
            raise HTTPException(422, "Order line item does not match item_id")
    if payload.request_type in ("return", "refund"):
        if order is None or line is None:
            raise HTTPException(
                422, "Return/refund requests require the sales order "
                     "and order line")
        returnable = Decimal(str(line.delivered_quantity)) \
            - Decimal(str(line.returned_quantity))
        if payload.quantity > returnable:
            raise HTTPException(
                409, "Quantity exceeds delivered minus already returned")
    if payload.request_type.startswith("warranty_"):
        if not payload.warranty_id:
            raise HTTPException(
                422, "Warranty requests require a warranty record")
        warranty = _get(db, CSWarranty, company_id, payload.warranty_id,
                        "Warranty")
        if warranty.customer_id != customer.id \
                or warranty.item_id != payload.item_id:
            raise HTTPException(
                422, "Warranty does not cover this customer/item")
        if warranty.status != "active" \
                or not (warranty.start_date <= date.today()
                        <= warranty.expiry_date):
            raise HTTPException(
                409, "Warranty is void, not yet started, or expired")
    elif payload.warranty_id:
        _get(db, CSWarranty, company_id, payload.warranty_id, "Warranty")
    row = CSReturnRequest(company_id=company_id, created_by=user.id,
                          **payload.model_dump())
    db.add(row)
    _flush_or_409(db, "Request number or idempotency key already exists")
    _audit(db, company_id, membership, user, "return_request_created",
           "cs_return_request", row.id,
           after={"request_number": row.request_number,
                  "request_type": row.request_type})
    notify_roles(
        db, company_id=company_id,
        roles=("customer_service_manager", "company_admin"),
        type="cs_return_authorization",
        title=f"Return request {row.request_number} awaits authorization",
        entity_type="cs_return_request", entity_id=row.id,
        dedupe_key=f"cs-return-auth:{row.id}")
    _commit(db, "Request number or idempotency key already exists")
    return _return_out(row)


@router.get("/return-requests")
def list_return_requests(company_id: str, status: str | None = None,
                         customer_id: str | None = None,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(CSReturnRequest).where(
        CSReturnRequest.company_id == company_id)
    if status:
        stmt = stmt.where(CSReturnRequest.status == status)
    if customer_id:
        stmt = stmt.where(CSReturnRequest.customer_id == customer_id)
    rows = db.scalars(stmt.order_by(CSReturnRequest.created_at.desc())
                      .limit(500)).all()
    return [_return_out(r) for r in rows]


@router.get("/return-requests/{request_id}")
def get_return_request(company_id: str, request_id: str,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _return_out(_get(db, CSReturnRequest, company_id, request_id,
                            "Return request"))


def _return_transition(company_id, request_id, user, db, *, allowed, target,
                       action, manager=False, reason=None):
    membership = _manager(db, company_id, user) if manager \
        else _access(db, company_id, user, "update")
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status not in allowed:
        raise HTTPException(
            409, f"Return request in {row.status} cannot move to {target}")
    row.status = target
    db.flush()
    _audit(db, company_id, membership, user, action, "cs_return_request",
           row.id, after={"status": target}, reason=reason)
    return membership, row


@router.post("/return-requests/{request_id}/authorize")
def authorize_return(company_id: str, request_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db, allowed=("requested",),
        target="authorized", action="return_request_authorized",
        manager=True)
    row.authorized_by = user.id
    row.authorized_at = _now()
    db.commit()
    return _return_out(row)


@router.post("/return-requests/{request_id}/reject")
def reject_return(company_id: str, request_id: str, payload: ReasonPayload,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db, allowed=("requested",),
        target="rejected", action="return_request_rejected", manager=True,
        reason=payload.reason)
    row.resolution_notes = payload.reason
    db.commit()
    return _return_out(row)


class ReceivePayload(BaseModel):
    warehouse_id: str


@router.post("/return-requests/{request_id}/receive")
def receive_return(company_id: str, request_id: str, payload: ReceivePayload,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Goods received into quarantine: creates the quality inspection
    record; the inventory quality hold is placed when the sales
    return restocks the goods (execute-return), so sellable
    availability is never driven negative before restock."""
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status != "authorized":
        raise HTTPException(409, "Only authorized requests can be received")
    warehouse = _get(db, InventoryWarehouse, company_id,
                     payload.warehouse_id, "Warehouse")
    inspection = QualityInspection(
        company_id=company_id,
        inspection_number=f"CS-{row.request_number}",
        inspection_type="product", status="draft", item_id=row.item_id,
        warehouse_id=warehouse.id, inspected_quantity=row.quantity,
        unit=None, notes=f"Customer service return {row.request_number}: "
                         f"{row.reason}",
        created_by=user.id)
    db.add(inspection)
    _flush_or_409(db, "Inspection number already exists in this company")
    row.status = "received"
    row.received_at = _now()
    row.warehouse_id = warehouse.id
    row.quality_inspection_id = inspection.id
    _audit(db, company_id, membership, user, "return_request_received",
           "cs_return_request", row.id,
           after={"warehouse_id": warehouse.id,
                  "quality_inspection_id": inspection.id})
    _commit(db, "Inspection number already exists in this company")
    return _return_out(row)


class InspectPayload(BaseModel):
    result: str
    notes: str | None = Field(default=None, max_length=4000)


@router.post("/return-requests/{request_id}/inspect")
def inspect_return(company_id: str, request_id: str, payload: InspectPayload,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "update")
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status != "received":
        raise HTTPException(409, "Only received requests can be inspected")
    if payload.result not in ("pass", "fail", "partial"):
        raise HTTPException(422, "result must be pass, fail or partial")
    row.status = "inspecting"
    row.inspection_result = payload.result
    row.inspection_notes = payload.notes
    row.inspected_by = user.id
    row.inspected_at = _now()
    if row.quality_inspection_id:
        inspection = _get(db, QualityInspection, company_id,
                          row.quality_inspection_id, "Quality inspection",
                          lock=True)
        inspection.status = {"pass": "passed", "fail": "failed",
                             "partial": "conditional"}[payload.result]
        inspection.inspector_id = user.id
        inspection.inspected_at = row.inspected_at
        inspection.accepted_quantity = row.quantity \
            if payload.result == "pass" else Decimal(0)
        inspection.rejected_quantity = row.quantity \
            if payload.result == "fail" else Decimal(0)
        inspection.disposition_notes = payload.notes
    _audit(db, company_id, membership, user, "return_request_inspected",
           "cs_return_request", row.id, after={"result": payload.result})
    db.commit()
    return _return_out(row)


@router.post("/return-requests/{request_id}/verify")
def verify_return(company_id: str, request_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Verification by CS manager or quality manager (independent of
    the inspector where possible). Failed inspection -> rejected."""
    membership = require_membership(company_id, db, user)
    if membership.role not in MANAGER_ROLES + ("quality_manager",):
        raise HTTPException(
            403, "Verification requires a customer service or quality "
                 "manager")
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status != "inspecting":
        raise HTTPException(409, "Only inspecting requests can be verified")
    row.verified_by = user.id
    row.verified_at = _now()
    row.status = "rejected" if row.inspection_result == "fail" else "verified"
    _audit(db, company_id, membership, user, "return_request_verified",
           "cs_return_request", row.id, after={"status": row.status})
    db.commit()
    return _return_out(row)


@router.post("/return-requests/{request_id}/start-repair")
def start_repair(company_id: str, request_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db, allowed=("verified",),
        target="repair_in_progress", action="return_repair_started")
    if row.request_type != "warranty_repair":
        raise HTTPException(409, "Only warranty repair requests can be repaired")
    db.commit()
    return _return_out(row)


class ReplacementPayload(BaseModel):
    replacement_sales_order_id: str | None = None


@router.post("/return-requests/{request_id}/approve-replacement")
def approve_replacement(company_id: str, request_id: str,
                        payload: ReplacementPayload,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db, allowed=("verified",),
        target="replacement_approved", action="return_replacement_approved",
        manager=True)
    if row.request_type != "warranty_replacement":
        raise HTTPException(
            409, "Only warranty replacement requests can be approved "
                 "for replacement")
    if payload.replacement_sales_order_id:
        order = _get(db, SalesOrder, company_id,
                     payload.replacement_sales_order_id, "Sales order")
        if order.customer_id != row.customer_id:
            raise HTTPException(
                422, "Replacement order belongs to a different customer")
        row.replacement_sales_order_id = order.id
    db.commit()
    return _return_out(row)


class ExecuteReturnPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    return_number: str | None = Field(default=None, max_length=60)
    refund_amount: Decimal | None = Field(default=None, ge=0)
    refund_currency: str | None = Field(default=None, max_length=3)


@router.post("/return-requests/{request_id}/execute-return")
def execute_return(company_id: str, request_id: str,
                   payload: ExecuteReturnPayload,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Restock through the existing sales-return path and quarantine
    the returned goods with a quality hold until quality releases it.
    Refunds then wait for finance approval + AR credit note."""
    membership = _manager(db, company_id, user)
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status != "verified":
        raise HTTPException(
            409, "Only verified requests can execute a sales return")
    if row.request_type not in ("return", "refund"):
        raise HTTPException(
            409, "Only return/refund requests post a sales return")
    order = _get(db, SalesOrder, company_id, row.sales_order_id,
                 "Sales order", lock=True)
    try:
        result = enterprise_sales.post_sales_return(
            db, company_id, order,
            enterprise_sales.ReturnCreate(
                return_number=payload.return_number
                or f"RMA-{row.request_number}",
                reason=f"Customer service {row.request_type} "
                       f"{row.request_number}: {row.reason}",
                lines=[enterprise_sales.ReturnLineInput(
                    order_line_id=row.sales_order_line_id,
                    quantity=row.quantity)]),
            user, membership)
    except HTTPException:
        db.rollback()
        raise
    row.sales_return_id = result["id"]
    if row.quality_inspection_id and row.warehouse_id:
        hold = InventoryQualityHold(
            company_id=company_id,
            inspection_id=row.quality_inspection_id, item_id=row.item_id,
            warehouse_id=row.warehouse_id, quantity=row.quantity,
            status="active",
            reason=f"Quarantine: customer return {row.request_number} "
                   "awaiting quality release",
            created_by=user.id)
        db.add(hold)
        db.flush()
        row.quality_hold_id = hold.id
    if payload.refund_amount is not None:
        row.refund_amount = payload.refund_amount
        row.refund_currency = (payload.refund_currency or "AED").upper()
    row.status = "refund_pending_finance" \
        if row.request_type == "refund" else "completed"
    if row.status == "completed":
        row.completed_at = _now()
    _audit(db, company_id, membership, user, "return_request_executed",
           "cs_return_request", row.id,
           after={"sales_return_id": row.sales_return_id,
                  "quality_hold_id": row.quality_hold_id,
                  "status": row.status})
    if row.status == "refund_pending_finance":
        notify_roles(
            db, company_id=company_id, roles=FINANCE_ROLES,
            type="cs_refund_approval",
            title=f"Refund for {row.request_number} awaits finance approval",
            entity_type="cs_return_request", entity_id=row.id,
            dedupe_key=f"cs-refund:{row.id}")
    _commit(db, "Sales return number already exists in this company")
    return _return_out(row)


class FinanceRefundPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_id: str
    credit_note_number: str = Field(min_length=1, max_length=60)
    refund_amount: Decimal | None = Field(default=None, ge=0)
    refund_currency: str | None = Field(default=None, max_length=3)


@router.post("/return-requests/{request_id}/finance-approve-refund")
def finance_approve_refund(company_id: str, request_id: str,
                           payload: FinanceRefundPayload,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    """Finance approval + AR credit note through the existing sales
    return credit-note path. The credit note is a draft: independent
    finance approval/GL posting remain in AR/GL (not faked here)."""
    membership = _finance(db, company_id, user)
    row = _get(db, CSReturnRequest, company_id, request_id,
               "Return request", lock=True)
    if row.status != "refund_pending_finance" or not row.sales_return_id:
        raise HTTPException(
            409, "Refund is not awaiting finance approval")
    sales_return = _get(db, enterprise_sales.SalesReturn, company_id,
                        row.sales_return_id, "Sales return", lock=True)
    row.finance_approved_by = user.id
    row.finance_approved_at = _now()
    if payload.refund_amount is not None:
        row.refund_amount = payload.refund_amount
        row.refund_currency = (payload.refund_currency or "AED").upper()
    db.flush()
    try:
        result = enterprise_sales.create_credit_note_for_return(
            db, company_id, sales_return,
            enterprise_sales.CreditNoteForReturn(
                invoice_id=payload.invoice_id,
                credit_note_number=payload.credit_note_number,
                reason_note=f"Customer service refund {row.request_number}"),
            user, membership)
    except HTTPException:
        db.rollback()
        raise
    row.credit_note_id = result["credit_note"]["id"]
    row.status = "completed"
    row.completed_at = _now()
    _audit(db, company_id, membership, user, "return_refund_finance_approved",
           "cs_return_request", row.id,
           after={"credit_note_id": row.credit_note_id})
    db.commit()
    out = _return_out(row)
    out["credit_note"] = result["credit_note"]
    return out


@router.post("/return-requests/{request_id}/complete")
def complete_return(company_id: str, request_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db,
        allowed=("repair_in_progress", "replacement_approved"),
        target="completed", action="return_request_completed")
    row.completed_at = _now()
    db.commit()
    return _return_out(row)


@router.post("/return-requests/{request_id}/close")
def close_return(company_id: str, request_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db, allowed=("completed", "rejected"),
        target="closed", action="return_request_closed")
    db.commit()
    return _return_out(row)


@router.post("/return-requests/{request_id}/cancel")
def cancel_return(company_id: str, request_id: str, payload: ReasonPayload,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership, row = _return_transition(
        company_id, request_id, user, db,
        allowed=("requested", "authorized"), target="cancelled",
        action="return_request_cancelled", reason=payload.reason)
    db.commit()
    return _return_out(row)


# ---------------------------------------------------------------- feedback
class FeedbackCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    customer_id: str
    ticket_id: str | None = None
    agent_user_id: int | None = None
    rating: int = Field(ge=1, le=5)
    category: str | None = Field(default=None, max_length=40)
    channel: str | None = Field(default=None, max_length=20)
    comment: str | None = Field(default=None, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=200)


def _feedback_out(row):
    return {"id": row.id, "customer_id": row.customer_id,
            "ticket_id": row.ticket_id, "agent_user_id": row.agent_user_id,
            "rating": row.rating, "category": row.category,
            "channel": row.channel, "comment": row.comment,
            "created_at": _iso(row.created_at)}


@router.post("/feedback", status_code=201)
def create_feedback(company_id: str, payload: FeedbackCreate,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "create")
    if payload.idempotency_key:
        existing = db.scalar(select(CSFeedback).where(
            CSFeedback.company_id == company_id,
            CSFeedback.idempotency_key == payload.idempotency_key))
        if existing is not None:
            return JSONResponse(status_code=200,
                                content=_feedback_out(existing))
    customer = _customer(db, company_id, payload.customer_id)
    agent_id = payload.agent_user_id
    if payload.ticket_id:
        ticket = _get(db, CSTicket, company_id, payload.ticket_id, "Ticket")
        if ticket.customer_id != customer.id:
            raise HTTPException(422, "Ticket belongs to a different customer")
        agent_id = agent_id or ticket.assigned_agent_user_id
    _validate_agent(db, company_id, agent_id)
    row = CSFeedback(company_id=company_id, created_by=user.id,
                     **{**payload.model_dump(), "agent_user_id": agent_id})
    db.add(row)
    _flush_or_409(db, "Feedback idempotency key already exists")
    _audit(db, company_id, membership, user, "feedback_created", "cs_feedback",
           row.id, after={"rating": row.rating,
                          "customer_id": row.customer_id})
    _commit(db, "Feedback idempotency key already exists")
    return _feedback_out(row)


@router.get("/feedback")
def list_feedback(company_id: str, customer_id: str | None = None,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(CSFeedback).where(CSFeedback.company_id == company_id)
    if customer_id:
        stmt = stmt.where(CSFeedback.customer_id == customer_id)
    rows = db.scalars(stmt.order_by(CSFeedback.created_at.desc())
                      .limit(500)).all()
    return [_feedback_out(r) for r in rows]


@router.get("/feedback/trends")
def feedback_trends(company_id: str, group_by: str = "month",
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    if group_by not in ("month", "category", "agent", "rating"):
        raise HTTPException(422, "group_by must be month/category/agent/rating")
    rows = db.scalars(select(CSFeedback).where(
        CSFeedback.company_id == company_id)).all()
    buckets = {}
    for row in rows:
        if group_by == "month":
            key = _aware(row.created_at).strftime("%Y-%m")
        elif group_by == "category":
            key = row.category or "uncategorized"
        elif group_by == "agent":
            key = str(row.agent_user_id) if row.agent_user_id else "unassigned"
        else:
            key = str(row.rating)
        bucket = buckets.setdefault(key, {"count": 0, "total": 0})
        bucket["count"] += 1
        bucket["total"] += row.rating
    return {
        "group_by": group_by,
        "overall_count": len(rows),
        "overall_average": round(
            sum(r.rating for r in rows) / len(rows), 3) if rows else None,
        "buckets": [
            {"key": key, "count": b["count"],
             "average_rating": round(b["total"] / b["count"], 3)}
            for key, b in sorted(buckets.items())],
    }


# ------------------------------------------------- profile and dashboard
@router.get("/customers/{customer_id}/profile")
def customer_profile(company_id: str, customer_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """Unified customer profile. Financial amounts (invoice totals,
    outstanding balance, credit limit) are finance-authorized only;
    CS/sales/quality read roles see documents without amounts."""
    membership = _access(db, company_id, user, "read")
    customer = _customer(db, company_id, customer_id)
    finance = membership.role in FINANCE_VIEW_ROLES

    def rows(model, order_column, limit=20):
        return db.scalars(select(model).where(
            model.company_id == company_id,
            model.customer_id == customer.id)
            .order_by(order_column.desc()).limit(limit)).all()

    def count(model):
        return db.scalar(select(func.count()).select_from(model).where(
            model.company_id == company_id,
            model.customer_id == customer.id)) or 0

    orders = rows(SalesOrder, SalesOrder.created_at)
    invoices = rows(ARInvoice, ARInvoice.created_at)
    tickets = rows(CSTicket, CSTicket.created_at)
    complaints = rows(CSComplaint, CSComplaint.created_at)
    returns = rows(CSReturnRequest, CSReturnRequest.created_at)
    warranties = rows(CSWarranty, CSWarranty.expiry_date)
    feedback = rows(CSFeedback, CSFeedback.created_at)
    deliveries = db.scalars(select(SalesDelivery).join(
        SalesOrder, (SalesOrder.id == SalesDelivery.order_id)
        & (SalesOrder.company_id == SalesDelivery.company_id)).where(
        SalesDelivery.company_id == company_id,
        SalesOrder.customer_id == customer.id)
        .order_by(SalesDelivery.created_at.desc()).limit(20)).all()

    financials = None
    if finance:
        posted = db.scalars(select(ARInvoice).where(
            ARInvoice.company_id == company_id,
            ARInvoice.customer_id == customer.id,
            ARInvoice.status == "posted")).all()
        invoiced = sum((Decimal(str(i.total_amount)) for i in posted),
                       Decimal(0))
        allocated = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(ARPaymentAllocation.amount), 0)).join(
            ARPayment, (ARPayment.id == ARPaymentAllocation.payment_id)
            & (ARPayment.company_id == ARPaymentAllocation.company_id)).where(
            ARPaymentAllocation.company_id == company_id,
            ARPayment.customer_id == customer.id,
            ARPayment.status == "posted")) or 0))
        credited = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(ARCreditNote.total_amount), 0)).where(
            ARCreditNote.company_id == company_id,
            ARCreditNote.customer_id == customer.id,
            ARCreditNote.status == "posted")) or 0))
        financials = {
            "credit_limit": str(customer.credit_limit),
            "posted_invoice_total": str(invoiced),
            "posted_receipt_allocations": str(allocated),
            "posted_credit_notes": str(credited),
            "outstanding_balance": str(invoiced - allocated - credited),
        }
    return {
        "customer": {
            "id": customer.id, "customer_code": customer.customer_code,
            "name": customer.name, "email": customer.email,
            "phone": customer.phone, "status": customer.status,
            "payment_terms_days": customer.payment_terms_days,
            "credit_limit": str(customer.credit_limit) if finance else None,
        },
        "financials": financials,
        "counts": {
            "sales_orders": count(SalesOrder),
            "invoices": count(ARInvoice),
            "tickets": count(CSTicket),
            "open_tickets": db.scalar(select(func.count()).select_from(
                CSTicket).where(
                CSTicket.company_id == company_id,
                CSTicket.customer_id == customer.id,
                CSTicket.status.in_(OPEN_TICKET_STATUSES))) or 0,
            "complaints": count(CSComplaint),
            "return_requests": count(CSReturnRequest),
            "warranties": count(CSWarranty),
            "feedback": count(CSFeedback),
        },
        "feedback_average": round(
            sum(f.rating for f in feedback) / len(feedback), 3)
        if feedback else None,
        "sales_orders": [{
            "id": o.id, "order_number": o.order_number,
            "status": o.status, "order_date": o.order_date,
            "total_amount": str(o.total_amount) if finance else None,
        } for o in orders],
        "deliveries": [{
            "id": d.id, "delivery_number": d.delivery_number,
            "order_id": d.order_id, "delivery_date": d.delivery_date,
            "status": d.status,
        } for d in deliveries],
        "invoices": [{
            "id": i.id, "invoice_number": i.invoice_number,
            "status": i.status, "due_date": i.due_date,
            "total_amount": str(i.total_amount) if finance else None,
        } for i in invoices],
        "tickets": [_ticket_out(t) for t in tickets],
        "complaints": [_complaint_out(c, membership.role)
                       for c in complaints],
        "return_requests": [_return_out(r) for r in returns],
        "warranties": [_warranty_out(w) for w in warranties],
        "feedback": [_feedback_out(f) for f in feedback],
    }


@router.get("/dashboard")
def dashboard(company_id: str, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")

    def grouped(model, column):
        return {str(key): value for key, value in db.execute(
            select(column, func.count()).where(
                model.company_id == company_id).group_by(column)).all()}

    tickets = db.scalars(select(CSTicket).where(
        CSTicket.company_id == company_id)).all()
    open_tickets = [t for t in tickets if t.status in OPEN_TICKET_STATUSES]
    first_minutes = [
        (_aware(t.first_responded_at) - _aware(t.reported_at))
        .total_seconds() / 60
        for t in tickets if t.first_responded_at]
    resolution_minutes = [
        (_aware(t.resolved_at) - _aware(t.reported_at)).total_seconds() / 60
        for t in tickets if t.resolved_at]
    sla_evaluated = [t for t in tickets if t.first_responded_at
                     or t.status in ("resolved", "closed")]
    sla_met = [t for t in sla_evaluated
               if not t.first_response_breached
               and not t.resolution_breached]
    feedback = db.scalars(select(CSFeedback).where(
        CSFeedback.company_id == company_id)).all()
    workload = {}
    for ticket in open_tickets:
        key = str(ticket.assigned_agent_user_id) \
            if ticket.assigned_agent_user_id else "unassigned"
        workload[key] = workload.get(key, 0) + 1
    return {
        "tickets_total": len(tickets),
        "tickets_open": len(open_tickets),
        "tickets_by_status": grouped(CSTicket, CSTicket.status),
        "tickets_by_priority": grouped(CSTicket, CSTicket.priority),
        "tickets_by_category": grouped(CSTicket, CSTicket.category),
        "tickets_breached": sum(
            1 for t in tickets
            if t.first_response_breached or t.resolution_breached),
        "tickets_at_risk_or_breached_now": sum(
            1 for t in open_tickets
            if _sla_status(t) in ("at_risk", "breached_first_response",
                                  "breached_resolution")),
        "average_first_response_minutes": round(
            sum(first_minutes) / len(first_minutes), 2)
        if first_minutes else None,
        "average_resolution_minutes": round(
            sum(resolution_minutes) / len(resolution_minutes), 2)
        if resolution_minutes else None,
        "sla_compliance_percent": round(
            100 * len(sla_met) / len(sla_evaluated), 2)
        if sla_evaluated else None,
        "agent_workload_open": workload,
        "complaints_by_status": grouped(CSComplaint, CSComplaint.status),
        "complaints_by_severity": grouped(
            CSComplaint, CSComplaint.severity),
        "return_requests_by_status": grouped(
            CSReturnRequest, CSReturnRequest.status),
        "feedback_count": len(feedback),
        "feedback_average": round(
            sum(f.rating for f in feedback) / len(feedback), 3)
        if feedback else None,
    }
