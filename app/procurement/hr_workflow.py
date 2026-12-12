"""Company-scoped employee reporting lines and two-stage HR leave approvals."""
from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, ForeignKey, ForeignKeyConstraint, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.developer_extensions import CompanyCustomModule, CompanyCustomRecord
from app.security import get_current_user

router = APIRouter(prefix="/procurement/companies/{company_id}/hr", tags=["Human Resources Workflow"])


def utcnow():
    return datetime.now(timezone.utc)


class EmployeeProfile(Base):
    __tablename__ = "company_employee_profiles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_employee_profile_company_membership",
        ),
        ForeignKeyConstraint(
            ["company_id", "direct_manager_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_employee_profile_company_manager",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    department: Mapped[str | None] = mapped_column(String(120))
    direct_manager_membership_id: Mapped[str | None] = mapped_column(ForeignKey("company_memberships.id"))
    annual_leave_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class LeaveWorkflowRequest(Base):
    __tablename__ = "company_hr_leave_requests"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_hr_leave_request_company_id"),
        ForeignKeyConstraint(
            ["company_id", "requester_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_hr_leave_request_company_requester",
        ),
        ForeignKeyConstraint(
            ["company_id", "manager_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_hr_leave_request_company_manager",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    requester_membership_id: Mapped[str] = mapped_column(ForeignKey("company_memberships.id"), nullable=False, index=True)
    manager_membership_id: Mapped[str] = mapped_column(ForeignKey("company_memberships.id"), nullable=False, index=True)
    leave_type: Mapped[str] = mapped_column(String(30), nullable=False)
    start_date: Mapped[date] = mapped_column(nullable=False)
    end_date: Mapped[date] = mapped_column(nullable=False)
    days: Mapped[float] = mapped_column(nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_manager", index=True)
    manager_decision: Mapped[str | None] = mapped_column(String(20))
    manager_note: Mapped[str | None] = mapped_column(Text)
    manager_decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    manager_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hr_decision: Mapped[str | None] = mapped_column(String(20))
    hr_note: Mapped[str | None] = mapped_column(Text)
    hr_decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    hr_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class LeaveWorkflowAudit(Base):
    __tablename__ = "company_hr_leave_audit"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "request_id"],
            ["company_hr_leave_requests.company_id", "company_hr_leave_requests.id"],
            name="fk_hr_leave_audit_company_request",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CompanyHRNotification(Base):
    __tablename__ = "company_hr_notifications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "recipient_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_hr_notification_company_recipient",
        ),
        ForeignKeyConstraint(
            ["company_id", "request_id"],
            ["company_hr_leave_requests.company_id", "company_hr_leave_requests.id"],
            name="fk_hr_notification_company_request",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    recipient_membership_id: Mapped[str] = mapped_column(ForeignKey("company_memberships.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("company_hr_leave_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ProfileUpdate(BaseModel):
    department: str | None = Field(default=None, max_length=120)
    direct_manager_membership_id: str | None = None
    annual_leave_balance: float | None = Field(default=None, ge=0, le=365)


class LeaveCreate(BaseModel):
    leave_type: str = Field(min_length=2, max_length=30, pattern=r"^(Annual|Sick|Unpaid|Emergency)$")
    start_date: date
    end_date: date
    # Accepted for backward compatibility but ignored: the server always
    # computes days from start/end (inclusive) so a client cannot claim
    # e.g. 30 calendar days while deducting 1 from the balance.
    days: float | None = Field(default=None, gt=0, le=365)
    reason: str | None = Field(default=None, max_length=2000)


def computed_leave_days(start_date: date, end_date: date) -> float:
    """Inclusive calendar days: same-day leave = 1, Dec 10-12 = 3."""
    return float((end_date - start_date).days + 1)


class Decision(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    note: str | None = Field(default=None, max_length=2000)


def active_member(db: Session, company_id: str, user: User) -> CompanyMembership:
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(404, "Company not found")
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if member is None:
        raise HTTPException(403, "Active company membership is required")
    return member


def manager_only(member: CompanyMembership):
    if member.role not in ("company_admin", "hr_manager"):
        raise HTTPException(403, "Only authorized company HR or management roles can configure reporting lines")


def out(row: LeaveWorkflowRequest, db: Session):
    requester = db.scalar(select(CompanyMembership).where(
        CompanyMembership.id == row.requester_membership_id,
        CompanyMembership.company_id == row.company_id,
    ))
    manager = db.scalar(select(CompanyMembership).where(
        CompanyMembership.id == row.manager_membership_id,
        CompanyMembership.company_id == row.company_id,
    ))
    requester_user = db.get(User, requester.user_id) if requester else None
    manager_user = db.get(User, manager.user_id) if manager else None
    hr = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == row.company_id,
        CompanyMembership.role == "hr_manager",
        CompanyMembership.is_active.is_(True),
    ))
    hr_user = db.get(User, hr.user_id) if hr else None
    return {
        "id": row.id, "company_id": row.company_id,
        "requester_membership_id": row.requester_membership_id,
        "requester_name": requester_user.full_name if requester_user else None,
        "manager_membership_id": row.manager_membership_id,
        "manager_name": manager_user.full_name if manager_user else None,
        "hr_manager_name": hr_user.full_name if hr_user else None,
        "leave_type": row.leave_type, "start_date": row.start_date,
        "end_date": row.end_date,
        "days": computed_leave_days(row.start_date, row.end_date)
        if row.end_date >= row.start_date else row.days,
        "reason": row.reason,
        "status": row.status, "manager_decision": row.manager_decision,
        "manager_note": row.manager_note, "manager_decided_at": row.manager_decided_at,
        "hr_decision": row.hr_decision, "hr_note": row.hr_note,
        "hr_decided_at": row.hr_decided_at, "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("/employees")
def list_employee_profiles(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    if member.role not in ("company_admin", "hr_manager"):
        raise HTTPException(403, "Not allowed to view the employee directory")
    rows = db.scalars(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id, CompanyMembership.is_active.is_(True)
    ).order_by(CompanyMembership.created_at)).all()
    result = []
    for employee in rows:
        profile = db.scalar(select(EmployeeProfile).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id == employee.id,
        ))
        person = db.get(User, employee.user_id)
        manager = db.scalar(select(CompanyMembership).where(
            CompanyMembership.id == profile.direct_manager_membership_id,
            CompanyMembership.company_id == company_id,
        )) if profile and profile.direct_manager_membership_id else None
        manager_user = db.get(User, manager.user_id) if manager else None
        result.append({"membership_id": employee.id, "user_id": employee.user_id,
            "full_name": person.full_name if person else None, "email": person.email if person else None,
            "role": employee.role, "department": profile.department if profile else None,
            "direct_manager_membership_id": profile.direct_manager_membership_id if profile else None,
            "direct_manager_name": manager_user.full_name if manager_user else None,
            "annual_leave_balance": profile.annual_leave_balance if profile else 0.0})
    return result


@router.put("/employees/{membership_id}")
def set_employee_profile(company_id: str, membership_id: str, payload: ProfileUpdate,
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    actor = active_member(db, company_id, user)
    manager_only(actor)
    employee = db.scalar(select(CompanyMembership).where(
        CompanyMembership.id == membership_id, CompanyMembership.company_id == company_id,
        CompanyMembership.is_active.is_(True)))
    if employee is None:
        raise HTTPException(404, "Employee membership not found")
    manager = None
    if payload.direct_manager_membership_id:
        manager = db.scalar(select(CompanyMembership).where(
            CompanyMembership.id == payload.direct_manager_membership_id,
            CompanyMembership.company_id == company_id, CompanyMembership.is_active.is_(True)))
        if manager is None:
            raise HTTPException(422, "The direct manager must be an active member of this company")
        if manager.id == employee.id:
            raise HTTPException(422, "An employee cannot be their own manager")
        if manager.role == "hr_manager":
            raise HTTPException(422, "The HR manager is the final approver and cannot be assigned as the direct manager")
    profile = db.scalar(select(EmployeeProfile).where(
        EmployeeProfile.company_id == company_id,
        EmployeeProfile.membership_id == membership_id,
    ))
    if profile is None:
        profile = EmployeeProfile(company_id=company_id, membership_id=membership_id)
        db.add(profile)
    profile.department = payload.department.strip() if payload.department else None
    profile.direct_manager_membership_id = manager.id if manager else None
    if payload.annual_leave_balance is not None:
        profile.annual_leave_balance = payload.annual_leave_balance
    profile.updated_at = utcnow()
    db.commit()
    return {"membership_id": membership_id, "department": profile.department,
            "direct_manager_membership_id": profile.direct_manager_membership_id,
            "annual_leave_balance": profile.annual_leave_balance}


@router.get("/notifications")
def list_notifications(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    rows = db.scalars(select(CompanyHRNotification).where(
        CompanyHRNotification.company_id == company_id,
        CompanyHRNotification.recipient_membership_id == member.id
    ).order_by(CompanyHRNotification.created_at.desc()).limit(100)).all()
    return [{"id": row.id, "request_id": row.request_id, "message": row.message,
             "read": row.read_at is not None, "created_at": row.created_at} for row in rows]


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(company_id: str, notification_id: str,
                           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    row = db.scalar(select(CompanyHRNotification).where(
        CompanyHRNotification.id == notification_id,
        CompanyHRNotification.company_id == company_id,
        CompanyHRNotification.recipient_membership_id == member.id))
    if row is None:
        raise HTTPException(404, "Notification not found")
    row.read_at = utcnow()
    db.commit()
    return {"id": row.id, "read": True}


@router.get("/leave-requests")
def list_leave_requests(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    query = select(LeaveWorkflowRequest).where(LeaveWorkflowRequest.company_id == company_id)
    if member.role == "hr_manager":
        query = query.where(LeaveWorkflowRequest.status == "pending_hr")
    elif member.role != "company_admin":
        query = query.where((LeaveWorkflowRequest.requester_membership_id == member.id) | (LeaveWorkflowRequest.manager_membership_id == member.id))
    rows = db.scalars(query.order_by(LeaveWorkflowRequest.created_at.desc()).limit(300)).all()
    return [out(row, db) for row in rows]


@router.post("/leave-requests", status_code=201)
def create_leave_request(company_id: str, payload: LeaveCreate,
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    if payload.end_date < payload.start_date:
        raise HTTPException(422, "End date cannot be earlier than start date")
    days = computed_leave_days(payload.start_date, payload.end_date)
    if days > 365:
        raise HTTPException(422, "Leave request cannot exceed 365 days")
    profile = db.scalar(select(EmployeeProfile).where(
        EmployeeProfile.company_id == company_id, EmployeeProfile.membership_id == member.id))
    if profile is None or not profile.direct_manager_membership_id:
        raise HTTPException(409, "Your direct manager has not been assigned. Contact HR.")
    manager = db.scalar(select(CompanyMembership).where(
        CompanyMembership.id == profile.direct_manager_membership_id,
        CompanyMembership.company_id == company_id, CompanyMembership.is_active.is_(True)))
    if manager is None:
        raise HTTPException(409, "Your assigned direct manager is not active. Contact HR.")
    hr = db.scalar(select(CompanyMembership.id).where(
        CompanyMembership.company_id == company_id, CompanyMembership.role == "hr_manager",
        CompanyMembership.is_active.is_(True)))
    if hr is None:
        raise HTTPException(409, "The company has not assigned an active HR manager yet.")
    row = LeaveWorkflowRequest(company_id=company_id, requester_membership_id=member.id,
        manager_membership_id=manager.id, leave_type=payload.leave_type.strip(),
        start_date=payload.start_date, end_date=payload.end_date, days=days,
        reason=payload.reason, status="pending_manager")
    db.add(row)
    db.flush()
    db.add(LeaveWorkflowAudit(company_id=company_id, request_id=row.id, actor_id=user.id, action="submitted"))
    db.add(CompanyHRNotification(company_id=company_id, recipient_membership_id=manager.id, request_id=row.id, message="A new leave request is awaiting your direct-manager review."))
    db.commit()
    db.refresh(row)
    return out(row, db)


@router.post("/leave-requests/{request_id}/manager-decision")
def manager_decision(company_id: str, request_id: str, payload: Decision,
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    row = db.scalar(select(LeaveWorkflowRequest).where(
        LeaveWorkflowRequest.id == request_id, LeaveWorkflowRequest.company_id == company_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Leave request not found")
    if member.id != row.manager_membership_id:
        raise HTTPException(403, "Only the assigned direct manager can review this request")
    if row.status != "pending_manager":
        raise HTTPException(409, "This request is not awaiting direct-manager review")
    row.manager_decision = payload.decision
    row.manager_note = payload.note
    row.manager_decided_by = user.id
    row.manager_decided_at = utcnow()
    row.updated_at = utcnow()
    row.status = "pending_hr" if payload.decision == "approve" else "rejected"
    db.add(LeaveWorkflowAudit(company_id=company_id, request_id=row.id, actor_id=user.id,
        action="manager_approved" if payload.decision == "approve" else "manager_rejected", note=payload.note))
    if payload.decision == "approve":
        hr_members = db.scalars(select(CompanyMembership).where(CompanyMembership.company_id == company_id, CompanyMembership.role == "hr_manager", CompanyMembership.is_active.is_(True))).all()
        for hr_member in hr_members:
            db.add(CompanyHRNotification(company_id=company_id, recipient_membership_id=hr_member.id, request_id=row.id, message="A leave request was approved by its direct manager and awaits your final HR decision."))
    else:
        db.add(CompanyHRNotification(company_id=company_id, recipient_membership_id=row.requester_membership_id, request_id=row.id, message="Your leave request was rejected by your direct manager."))
    db.commit()
    db.refresh(row)
    return out(row, db)


@router.post("/leave-requests/{request_id}/hr-decision")
def hr_decision(company_id: str, request_id: str, payload: Decision,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    if member.role != "hr_manager":
        raise HTTPException(403, "Only the assigned HR manager can make the final decision")
    row = db.scalar(select(LeaveWorkflowRequest).where(
        LeaveWorkflowRequest.id == request_id, LeaveWorkflowRequest.company_id == company_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Leave request not found")
    if row.status != "pending_hr":
        raise HTTPException(409, "Only requests approved by the direct manager can be finalized by HR")
    if payload.decision == "approve" and row.leave_type.lower() == "annual":
        employee_profile = db.scalar(select(EmployeeProfile).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id == row.requester_membership_id).with_for_update())
        if employee_profile is None:
            raise HTTPException(409, "The employee HR profile is missing. Ask HR to complete the employee profile first.")
        days = computed_leave_days(row.start_date, row.end_date)
        if days > employee_profile.annual_leave_balance:
            raise HTTPException(422, f"Insufficient annual leave balance. Available: {employee_profile.annual_leave_balance:g} days.")
        row.days = days
        employee_profile.annual_leave_balance -= days
        employee_profile.updated_at = utcnow()
        # Keep the generated HR employee register in sync when its employee
        # record is linked by the authenticated company email address.
        requester_membership = db.scalar(select(CompanyMembership).where(
            CompanyMembership.id == row.requester_membership_id,
            CompanyMembership.company_id == company_id,
        ))
        requester_user = db.get(User, requester_membership.user_id) if requester_membership else None
        if requester_user and requester_user.email:
            employee_modules = db.scalars(select(CompanyCustomModule).where(
                CompanyCustomModule.company_id == company_id,
                CompanyCustomModule.is_active.is_(True))).all()
            for employee_module in employee_modules:
                field_keys = {field.get("key") for field in (employee_module.fields or []) if isinstance(field, dict)}
                if not {"email", "annual_leave_balance"}.issubset(field_keys):
                    continue
                records = db.scalars(select(CompanyCustomRecord).where(
                    CompanyCustomRecord.company_id == company_id,
                    CompanyCustomRecord.module_id == employee_module.id)).all()
                for employee_record in records:
                    record_email = str((employee_record.data or {}).get("email") or "").strip().lower()
                    if record_email == requester_user.email.strip().lower():
                        updated_data = dict(employee_record.data or {})
                        updated_data["annual_leave_balance"] = employee_profile.annual_leave_balance
                        employee_record.data = updated_data
                        employee_record.updated_at = utcnow()
    row.hr_decision = payload.decision
    row.hr_note = payload.note
    row.hr_decided_by = user.id
    row.hr_decided_at = utcnow()
    row.updated_at = utcnow()
    row.status = "approved" if payload.decision == "approve" else "rejected"
    db.add(LeaveWorkflowAudit(company_id=company_id, request_id=row.id, actor_id=user.id,
        action="hr_approved" if payload.decision == "approve" else "hr_rejected", note=payload.note))
    db.add(CompanyHRNotification(company_id=company_id, recipient_membership_id=row.requester_membership_id, request_id=row.id, message="Your leave request received its final HR decision: " + ("approved." if payload.decision == "approve" else "rejected.")))
    db.commit()
    db.refresh(row)
    return out(row, db)


@router.get("/leave-requests/{request_id}/history")
def leave_history(company_id: str, request_id: str,
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = active_member(db, company_id, user)
    row = db.scalar(select(LeaveWorkflowRequest).where(
        LeaveWorkflowRequest.id == request_id, LeaveWorkflowRequest.company_id == company_id))
    if row is None:
        raise HTTPException(404, "Leave request not found")
    if member.id not in (row.requester_membership_id, row.manager_membership_id) and member.role not in ("hr_manager", "company_admin"):
        raise HTTPException(403, "Not allowed to view this request history")
    events = db.scalars(select(LeaveWorkflowAudit).where(
        LeaveWorkflowAudit.company_id == company_id, LeaveWorkflowAudit.request_id == request_id
    ).order_by(LeaveWorkflowAudit.created_at)).all()
    return [{"action": e.action, "actor_id": e.actor_id, "note": e.note, "created_at": e.created_at} for e in events]
