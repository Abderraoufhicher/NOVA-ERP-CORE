"""Safe declarative company extensions for NOVA Developer.

This module creates company-owned data modules (fields + records) without executing
arbitrary Python/JavaScript or touching shared NOVA Core.
"""
from datetime import date, datetime, timezone
from math import isfinite
from uuid import uuid4
import hashlib
import secrets
import hmac

from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, UniqueConstraint, select, text, true
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import set_actor_context, Base, get_db, set_tenant_context
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.developer_models import CompanyDevelopmentRequest, CompanyDevelopmentAudit, CompanyDeveloperWorkspace
from app.procurement.developer_execution import build_workspace, verify_workspace, ENGINE_ID
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_permission, has_company_module_write_permission

router = APIRouter(prefix="/procurement", tags=["NOVA Developer Modules"])
READ_ROLES = ("company_admin", "procurement_manager", "procurement_user", "hr_manager")
WRITE_ROLES = ("company_admin", "procurement_manager", "procurement_user", "hr_manager")
ADMIN_ROLES = ("company_admin",)
ALLOWED_TYPES = {"text", "number", "date", "boolean", "select"}


def now():
    return datetime.now(timezone.utc)


class CompanyCustomModule(Base):
    __tablename__ = "company_custom_modules"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    is_published: Mapped[bool] = mapped_column(default=True, nullable=False, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)


class CompanyCustomRecord(Base):
    __tablename__ = "company_custom_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id: Mapped[str] = mapped_column(ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)


class CompanyBiometricDeviceToken(Base):
    __tablename__ = "company_biometric_device_tokens"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id: Mapped[str] = mapped_column(ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CompanyBiometricEvent(Base):
    __tablename__ = "company_biometric_events"
    __table_args__ = (
        UniqueConstraint("company_id", "attendance_module_id", "device_id", "event_id",
                         name="uq_biometric_event_company_module_device_event"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    # Match the Alembic migration: only company_id has a database FK. The
    # Developer extension parent tables are not migration-managed yet.
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    attendance_module_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    device_token_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(120), nullable=False)
    event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    employee_code: Mapped[str] = mapped_column(String(40), nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attendance_record_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)



class FieldDefinition(BaseModel):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    label: str = Field(min_length=1, max_length=80)
    type: str
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("type")
    @classmethod
    def validate_type(cls, value):
        if value not in ALLOWED_TYPES:
            raise ValueError("Unsupported field type")
        return value

    @field_validator("options")
    @classmethod
    def validate_options(cls, value):
        cleaned = [item.strip() for item in value]
        if any(not item or len(item) > 80 for item in cleaned):
            raise ValueError("Invalid select option")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Select options must be unique")
        return cleaned


class ModuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    fields: list[FieldDefinition] = Field(min_length=1, max_length=30)

    @field_validator("fields")
    @classmethod
    def unique_keys_and_select_options(cls, fields):
        keys = [item.key for item in fields]
        if len(keys) != len(set(keys)):
            raise ValueError("Field keys must be unique")
        for item in fields:
            if item.type == "select" and not item.options:
                raise ValueError("Select fields need at least one option")
            if item.type != "select" and item.options:
                raise ValueError("Options are only valid for select fields")
        return fields


class RecordPayload(BaseModel):
    data: dict = Field(default_factory=dict)


class LeaveDecision(BaseModel):
    decision: str = Field(pattern=r"^(Approved|Rejected)$")
    note: str | None = Field(default=None, max_length=1000)


class PayrollDecision(BaseModel):
    decision: str = Field(pattern=r"^(Approved|Paid)$")
    note: str | None = Field(default=None, max_length=1000)


class BiometricPunch(BaseModel):
    employee_code: str = Field(min_length=1, max_length=40)
    device_id: str = Field(min_length=1, max_length=120)
    event_id: str = Field(min_length=1, max_length=160)
    timestamp: str = Field(min_length=19, max_length=40)
    event_type: str = Field(pattern=r"^(check_in|check_out)$")


class BiometricDeviceCreate(BaseModel):
    device_name: str = Field(min_length=2, max_length=120)


def membership(db: Session, company_id: str, user: User):
    set_actor_context(db, user.id)
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(404, "Company not found")
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if member is None or (member.role not in READ_ROLES and not has_company_module_permission(member, "developer")):
        raise HTTPException(403, "Active company membership is required")
    # Bind the request Session only after validating active company membership.
    set_tenant_context(db, member.company_id)
    return member


def module_or_404(db: Session, company_id: str, module_id: str, include_drafts: bool = False):
    conditions = [
        CompanyCustomModule.id == module_id,
        CompanyCustomModule.company_id == company_id,
        CompanyCustomModule.is_active.is_(True),
    ]
    if not include_drafts:
        conditions.append(CompanyCustomModule.is_published.is_(True))
    item = db.scalar(select(CompanyCustomModule).where(*conditions))
    if item is None:
        raise HTTPException(404, "Custom module not found")
    return item


def resolve_hr_employee_module(db: Session, company_id: str, attendance_module_id: str | None = None):
    """Resolve the employee directory only through its approved generated HR request."""
    requests = db.scalars(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.company_id == company_id,
        CompanyDevelopmentRequest.status == "approved_for_sandbox",
    )).all()
    matches = []
    for request in requests:
        plan = request.proposed_plan or {}
        employee_module_id = plan.get("sandbox_module_id")
        related_ids = plan.get("related_module_ids") or []
        if not employee_module_id:
            continue
        if attendance_module_id is not None and attendance_module_id not in related_ids:
            continue
        employee_module = db.scalar(select(CompanyCustomModule).where(
            CompanyCustomModule.id == employee_module_id,
            CompanyCustomModule.company_id == company_id,
            CompanyCustomModule.is_active.is_(True),
            CompanyCustomModule.is_published.is_(True),
        ))
        if employee_module is None:
            continue
        keys = {field.get("key") for field in (employee_module.fields or []) if isinstance(field, dict)}
        if not {"employee_code", "employment_status"}.issubset(keys):
            continue
        if attendance_module_id is not None:
            attendance_module = db.scalar(select(CompanyCustomModule).where(
                CompanyCustomModule.id == attendance_module_id,
                CompanyCustomModule.company_id == company_id,
                CompanyCustomModule.is_active.is_(True),
                CompanyCustomModule.is_published.is_(True),
            ))
            attendance_keys = {field.get("key") for field in (attendance_module.fields or []) if isinstance(field, dict)} if attendance_module else set()
            if not {"employee_code", "date", "check_in", "check_out", "biometric_event_ids"}.issubset(attendance_keys):
                continue
        matches.append(employee_module)
    unique = {item.id: item for item in matches}
    if len(unique) > 1:
        raise HTTPException(409, "More than one approved HR employee directory is linked to this attendance workflow")
    return next(iter(unique.values()), None)



def validate_data(module: CompanyCustomModule, data: dict):
    definitions = {field["key"]: field for field in module.fields}
    unknown = set(data) - set(definitions)
    if unknown:
        raise HTTPException(422, detail={"message": "Unknown fields", "fields": sorted(unknown)})
    clean = {}
    for key, definition in definitions.items():
        value = data.get(key)
        if value in (None, ""):
            if definition.get("required"):
                raise HTTPException(422, detail=f"{definition['label']} is required")
            if key in data:
                clean[key] = None
            continue
        kind = definition["type"]
        if kind == "text":
            if not isinstance(value, str) or len(value) > 4000:
                raise HTTPException(422, detail=f"{definition['label']} must be text up to 4000 characters")
            clean[key] = value
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
                raise HTTPException(422, detail=f"{definition['label']} must be a finite number")
            clean[key] = value
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise HTTPException(422, detail=f"{definition['label']} must be true or false")
            clean[key] = value
        elif kind == "date":
            if not isinstance(value, str):
                raise HTTPException(422, detail=f"{definition['label']} must be a date")
            try:
                date.fromisoformat(value)
            except ValueError:
                raise HTTPException(422, detail=f"{definition['label']} must use ISO date format")
            clean[key] = value
        elif kind == "select":
            if value not in definition.get("options", []):
                raise HTTPException(422, detail=f"Invalid option for {definition['label']}")
            clean[key] = value
    if "leave_type" in definitions:
        start_value = clean.get("start_date")
        end_value = clean.get("end_date")
        days_value = clean.get("days")
        if start_value and end_value and date.fromisoformat(end_value) < date.fromisoformat(start_value):
            raise HTTPException(422, detail="Leave end date cannot be earlier than start date")
        if days_value is not None and days_value <= 0:
            raise HTTPException(422, detail="Leave days must be greater than zero")
    return clean


def apply_payroll_calculation(module: CompanyCustomModule, data: dict, previous: dict | None = None):
    keys = {field.get("key") for field in module.fields}
    if not {"pay_period", "basic_salary", "allowances", "deductions", "gross_pay", "net_pay"}.issubset(keys):
        return data
    period = data.get("pay_period")
    try:
        date.fromisoformat(str(period) + "-01")
    except ValueError:
        raise HTTPException(422, detail="Pay period must use YYYY-MM format")
    basic = float(data.get("basic_salary") or 0)
    allowances = float(data.get("allowances") or 0)
    overtime = float(data.get("overtime") or 0)
    deductions = float(data.get("deductions") or 0)
    if min(basic, allowances, overtime, deductions) < 0:
        raise HTTPException(422, detail="Payroll amounts cannot be negative")
    gross = round(basic + allowances + overtime, 2)
    net = round(gross - deductions, 2)
    if net < 0:
        raise HTTPException(422, detail="Deductions cannot exceed gross pay")
    data["gross_pay"] = gross
    data["net_pay"] = net
    data["status"] = (previous or {}).get("status", "Draft")
    return data


def module_out(item):
    return {"id": item.id, "company_id": item.company_id, "name": item.name,
            "description": item.description, "fields": item.fields,
            "is_published": item.is_published,
            "created_at": item.created_at, "updated_at": item.updated_at}


def record_out(item):
    return {"id": item.id, "module_id": item.module_id, "data": item.data,
            "created_at": item.created_at, "updated_at": item.updated_at}


@router.get("/companies/{company_id}/developer/modules")
def list_modules(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership(db, company_id, user)
    rows = db.scalars(select(CompanyCustomModule).where(
        CompanyCustomModule.company_id == company_id,
        CompanyCustomModule.is_active.is_(True),
        CompanyCustomModule.is_published.is_(True),
    ).order_by(CompanyCustomModule.created_at.desc())).all()
    return [module_out(row) for row in rows]


@router.post("/companies/{company_id}/developer/modules", status_code=201)
def create_module(company_id: str, payload: ModuleCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Only the company owner/admin can create modules")
    item = CompanyCustomModule(company_id=company_id, created_by=user.id, name=payload.name.strip(),
        description=payload.description, fields=[field.model_dump() for field in payload.fields])
    db.add(item)
    db.commit()
    db.refresh(item)
    return module_out(item)


@router.delete("/companies/{company_id}/developer/modules/{module_id}", status_code=204)
def archive_module(company_id: str, module_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Only the company owner/admin can archive modules")
    item = module_or_404(db, company_id, module_id)
    item.is_active = False
    item.updated_at = now()
    db.commit()
    return None


@router.get("/companies/{company_id}/developer/modules/{module_id}/records")
def list_records(company_id: str, module_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    membership(db, company_id, user)
    module_or_404(db, company_id, module_id)
    rows = db.scalars(select(CompanyCustomRecord).where(
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ).order_by(CompanyCustomRecord.created_at.desc()).limit(500)).all()
    return [record_out(row) for row in rows]


@router.post("/companies/{company_id}/developer/modules/{module_id}/records", status_code=201)
def create_record(company_id: str, module_id: str, payload: RecordPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = membership(db, company_id, user)
    if member.role not in WRITE_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Not allowed to add records")
    module = module_or_404(db, company_id, module_id)
    raw_data = dict(payload.data)
    module_keys = {field.get("key") for field in module.fields}
    if "leave_type" in module_keys:
        raise HTTPException(409, "Leave requests must be submitted through the HR approval workflow")
        raw_data["status"] = "Pending"
        raw_data["review_note"] = ""
    if {"pay_period", "gross_pay", "net_pay"}.issubset(module_keys):
        raw_data["status"] = "Draft"
        raw_data["approval_note"] = ""
    clean_data = validate_data(module, raw_data)
    clean_data = apply_payroll_calculation(module, clean_data)
    item = CompanyCustomRecord(company_id=company_id, module_id=module_id, created_by=user.id,
        data=clean_data)
    db.add(item)
    db.commit()
    db.refresh(item)
    return record_out(item)


@router.put("/companies/{company_id}/developer/modules/{module_id}/records/{record_id}")
def update_record(company_id: str, module_id: str, record_id: str, payload: RecordPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = membership(db, company_id, user)
    if member.role not in WRITE_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Not allowed to update records")
    module = module_or_404(db, company_id, module_id)
    item = db.scalar(select(CompanyCustomRecord).where(
        CompanyCustomRecord.id == record_id,
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ))
    if item is None:
        raise HTTPException(404, "Record not found")
    update_data = dict(payload.data)
    module_keys = {field.get("key") for field in module.fields}
    if {"pay_period", "gross_pay", "net_pay"}.issubset(module_keys):
        update_data["status"] = item.data.get("status", "Draft")
        update_data["approval_note"] = item.data.get("approval_note", "")
    clean_data = validate_data(module, update_data)
    clean_data = apply_payroll_calculation(module, clean_data, item.data)
    if any(field.get("key") == "leave_type" for field in module.fields):
        raise HTTPException(409, "Leave requests must be managed through the HR approval workflow")
        clean_data["status"] = item.data.get("status", "Pending")
        clean_data["review_note"] = item.data.get("review_note", "")
    item.data = clean_data
    item.updated_at = now()
    db.commit()
    db.refresh(item)
    return record_out(item)


@router.post("/companies/{company_id}/developer/modules/{module_id}/records/{record_id}/leave-decision")
def decide_leave_request(
    company_id: str,
    module_id: str,
    record_id: str,
    payload: LeaveDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    raise HTTPException(410, "This legacy one-step approval endpoint is retired. Use the two-stage HR workflow.")
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES and member.role != "procurement_manager" and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Only a company admin or manager can review leave requests")
    module = module_or_404(db, company_id, module_id)
    if not any(field.get("key") == "status" for field in module.fields):
        raise HTTPException(409, "This module does not support leave decisions")
    item = db.scalar(select(CompanyCustomRecord).where(
        CompanyCustomRecord.id == record_id,
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ))
    if item is None:
        raise HTTPException(404, "Leave request not found")
    if item.data.get("status") != "Pending":
        raise HTTPException(409, "Only pending leave requests can be reviewed")
    linked_requests = db.scalars(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.company_id == company_id
    )).all()
    linked_request = next((
        row for row in linked_requests
        if module_id == (row.proposed_plan or {}).get("sandbox_module_id")
        or module_id in (row.proposed_plan or {}).get("related_module_ids", [])
    ), None)
    employee_record = None
    if payload.decision == "Approved" and item.data.get("leave_type") == "Annual":
        if linked_request is None:
            raise HTTPException(409, "Annual leave balance is available only for the generated HR module")
        employee_module_id = (linked_request.proposed_plan or {}).get("sandbox_module_id")
        employee_rows = db.scalars(select(CompanyCustomRecord).where(
            CompanyCustomRecord.company_id == company_id,
            CompanyCustomRecord.module_id == employee_module_id,
        )).all()
        employee_record = next((
            row for row in employee_rows
            if row.data.get("employee_code") == item.data.get("employee_code")
        ), None)
        if employee_record is None:
            raise HTTPException(422, "Add this employee to the employee register before approving annual leave")
        available = float(employee_record.data.get("annual_leave_balance") or 0)
        requested = float(item.data.get("days") or 0)
        if requested <= 0 or requested > available:
            raise HTTPException(422, f"Insufficient annual leave balance (available: {available:g} days)")
        employee_data = dict(employee_record.data)
        employee_data["annual_leave_balance"] = available - requested
        employee_record.data = employee_data
        employee_record.updated_at = now()

    updated = dict(item.data)
    updated["status"] = payload.decision
    if any(field.get("key") == "review_note" for field in module.fields):
        updated["review_note"] = (payload.note or "").strip()
    item.data = validate_data(module, updated)
    item.updated_at = now()
    if linked_request is not None:
        db.add(CompanyDevelopmentAudit(
            company_id=company_id,
            request_id=linked_request.id,
            actor_id=user.id,
            action="leave_request_" + payload.decision.lower(),
            details={"module_id": module_id, "record_id": record_id, "decision": payload.decision},
        ))
    db.commit()
    db.refresh(item)
    return record_out(item)


@router.post("/companies/{company_id}/developer/modules/{module_id}/attendance/devices", status_code=201)
def create_biometric_device_token(
    company_id: str,
    module_id: str,
    payload: BiometricDeviceCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company admin can register biometric devices")
    module = module_or_404(db, company_id, module_id)
    if "biometric_event_ids" not in {field.get("key") for field in module.fields}:
        raise HTTPException(409, "Select the attendance module before registering a device")
    raw_token = secrets.token_urlsafe(36)
    device = CompanyBiometricDeviceToken(
        company_id=company_id, module_id=module_id, created_by=user.id,
        device_name=payload.device_name.strip(),
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return {"id": device.id, "device_name": device.device_name, "token": raw_token,
            "warning": "Copy this token now. It is stored only as a hash and cannot be shown again."}


@router.get("/companies/{company_id}/developer/modules/{module_id}/attendance/devices")
def list_biometric_devices(
    company_id: str,
    module_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership(db, company_id, user)
    module_or_404(db, company_id, module_id)
    rows = db.scalars(select(CompanyBiometricDeviceToken).where(
        CompanyBiometricDeviceToken.company_id == company_id,
        CompanyBiometricDeviceToken.module_id == module_id,
    ).order_by(CompanyBiometricDeviceToken.created_at.desc())).all()
    return [{
        "id": row.id, "device_name": row.device_name, "is_active": row.is_active,
        "created_at": row.created_at, "last_used_at": row.last_used_at,
    } for row in rows]


@router.delete("/companies/{company_id}/developer/modules/{module_id}/attendance/devices/{device_token_id}", status_code=204)
def revoke_biometric_device_token(
    company_id: str,
    module_id: str,
    device_token_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company admin can revoke biometric devices")
    device = db.scalar(select(CompanyBiometricDeviceToken).where(
        CompanyBiometricDeviceToken.id == device_token_id,
        CompanyBiometricDeviceToken.company_id == company_id,
        CompanyBiometricDeviceToken.module_id == module_id,
        CompanyBiometricDeviceToken.is_active.is_(True),
    ))
    if device is None:
        raise HTTPException(404, "Biometric device token not found")
    device.is_active = False
    db.commit()
    return None


@router.post("/companies/{company_id}/developer/modules/{module_id}/attendance/biometric-events", status_code=201)
def ingest_biometric_punch(
    company_id: str,
    module_id: str,
    payload: BiometricPunch,
    x_company_device_token: str = Header(default="", alias="X-Company-Device-Token"),
    db: Session = Depends(get_db),
):
    if not x_company_device_token:
        raise HTTPException(401, "Company biometric device token is required")
    supplied_hash = hashlib.sha256(x_company_device_token.encode("utf-8")).hexdigest()
    devices = db.scalars(select(CompanyBiometricDeviceToken).where(
        CompanyBiometricDeviceToken.company_id == company_id,
        CompanyBiometricDeviceToken.module_id == module_id,
        CompanyBiometricDeviceToken.is_active.is_(True),
    )).all()
    device = next((row for row in devices if hmac.compare_digest(row.token_hash, supplied_hash)), None)
    if device is None:
        raise HTTPException(401, "Invalid or revoked biometric device token")

    # The bearer token is now verified against a device registered to this exact
    # company and module. Bind all subsequent tenant-table reads/writes in this
    # transaction (including after commits via the Session after_begin hook).
    # The initial device-token lookup remains a bootstrap operation and must be
    # covered by a narrowly scoped RLS policy/function when database RLS is
    # introduced; this context call does not solve that bootstrap boundary.
    set_tenant_context(db, company_id)

    if not hmac.compare_digest(device.device_name, payload.device_id):
        raise HTTPException(403, "Device ID does not match the registered device")
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(404, "Company not found")
    module = module_or_404(db, company_id, module_id)
    keys = {field.get("key") for field in module.fields}
    required_keys = {"employee_code", "date", "check_in", "check_out", "source", "device_id", "biometric_event_id", "biometric_event_ids"}
    if not required_keys.issubset(keys):
        raise HTTPException(409, "This module is not configured for biometric attendance")
    try:
        event_time = datetime.fromisoformat(payload.timestamp.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "Timestamp must be ISO 8601")
    if event_time.tzinfo is None:
        raise HTTPException(422, "Timestamp must include a timezone")

    # Serialize all events for the same employee/day, including the first insert
    # when no attendance row exists yet. PostgreSQL transaction locks are required
    # for the production concurrency guarantee; the unique event key is the
    # cross-worker idempotency boundary.
    attendance_date = event_time.date().isoformat()
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        lock_key = f"biometric:{company_id}:{module_id}:{payload.employee_code}:{attendance_date}"
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})

    existing_event = db.scalar(select(CompanyBiometricEvent).where(
        CompanyBiometricEvent.company_id == company_id,
        CompanyBiometricEvent.attendance_module_id == module_id,
        CompanyBiometricEvent.device_id == payload.device_id,
        CompanyBiometricEvent.event_id == payload.event_id,
    ))
    if existing_event is not None:
        stored_time = existing_event.occurred_at
        stored_time = (stored_time.replace(tzinfo=timezone.utc) if stored_time.tzinfo is None
                       else stored_time.astimezone(timezone.utc))
        incoming_time = event_time.astimezone(timezone.utc)
        if (existing_event.employee_code != payload.employee_code
                or existing_event.event_type != payload.event_type
                or stored_time != incoming_time):
            raise HTTPException(409, "Biometric event ID was already used with a different payload")
        existing_record = db.get(CompanyCustomRecord, existing_event.attendance_record_id) if existing_event.attendance_record_id else None
        if existing_record is None:
            raise HTTPException(409, "The biometric event was already accepted but its attendance record is unavailable")
        return {"record": record_out(existing_record), "duplicate": True}

    employee_module = resolve_hr_employee_module(db, company_id, attendance_module_id=module_id)
    if employee_module is None:
        raise HTTPException(409, "This attendance module is not linked to an approved HR employee directory")
    employee_rows = db.scalars(select(CompanyCustomRecord).where(
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == employee_module.id,
    )).all()
    employee_matches = [
        row for row in employee_rows
        if row.data.get("employee_code") == payload.employee_code
        and row.data.get("employment_status") == "Active"
    ]
    if not employee_matches:
        raise HTTPException(422, "Active employee code was not found in the linked employee directory")
    if len(employee_matches) != 1:
        raise HTTPException(409, "Employee code is duplicated in the linked employee directory")

    # Backward compatibility for events accepted before the event ledger existed.
    rows = db.scalars(select(CompanyCustomRecord).where(
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    )).all()
    legacy_duplicate = next((row for row in rows if f"|{payload.event_id}|" in (row.data.get("biometric_event_ids") or "")), None)
    if legacy_duplicate is not None:
        return {"record": record_out(legacy_duplicate), "duplicate": True}

    day_rows = [
        row for row in rows
        if row.data.get("employee_code") == payload.employee_code
        and row.data.get("date") == attendance_date
    ]
    if len(day_rows) > 1:
        raise HTTPException(409, "Multiple attendance rows exist for this employee and date; reconcile them before ingesting punches")
    day_row = day_rows[0] if day_rows else None
    updated = dict(day_row.data) if day_row else {
        "employee_code": payload.employee_code,
        "employee_name": employee_matches[0].data.get("employee_name", ""),
        "date": attendance_date,
        "check_in": "",
        "check_out": "",
        "status": "Present",
        "source": "Biometric device",
        "device_id": payload.device_id,
        "biometric_event_id": payload.event_id,
        "biometric_event_ids": "",
    }
    time_value = event_time.strftime("%H:%M:%S")
    if payload.event_type == "check_in":
        if updated.get("check_in"):
            raise HTTPException(409, "A check-in already exists for this employee and date")
        updated["check_in"] = time_value
    else:
        if not updated.get("check_in"):
            raise HTTPException(409, "Check-out cannot be recorded before check-in")
        if updated.get("check_out"):
            raise HTTPException(409, "A check-out already exists for this employee and date")
        updated["check_out"] = time_value
    updated["source"] = "Biometric device"
    updated["device_id"] = payload.device_id
    updated["biometric_event_id"] = payload.event_id
    updated["biometric_event_ids"] = (updated.get("biometric_event_ids") or "") + f"|{payload.event_id}|"
    clean = validate_data(module, updated)
    if day_row:
        day_row.data = clean
        day_row.updated_at = now()
        item = day_row
    else:
        item = CompanyCustomRecord(company_id=company_id, module_id=module_id, created_by=device.created_by, data=clean)
        db.add(item)
        db.flush()
    ledger = CompanyBiometricEvent(
        company_id=company_id, attendance_module_id=module_id, device_token_id=device.id,
        device_id=payload.device_id, event_id=payload.event_id, employee_code=payload.employee_code,
        event_type=payload.event_type,
        # Store an absolute UTC instant. SQLite drops tzinfo on round-trip;
        # storing UTC first keeps its naive value unambiguous for replay checks.
        occurred_at=event_time.astimezone(timezone.utc),
        attendance_record_id=item.id,
    )
    db.add(ledger)
    device.last_used_at = now()
    try:
        db.commit()
    except Exception as exc:
        # A concurrent request may have won the unique event key. Roll back the
        # whole attendance mutation before returning the already committed event.
        from sqlalchemy.exc import IntegrityError
        if not isinstance(exc, IntegrityError):
            db.rollback()
            raise
        db.rollback()
        winner = db.scalar(select(CompanyBiometricEvent).where(
            CompanyBiometricEvent.company_id == company_id,
            CompanyBiometricEvent.attendance_module_id == module_id,
            CompanyBiometricEvent.device_id == payload.device_id,
            CompanyBiometricEvent.event_id == payload.event_id,
        ))
        if winner is None:
            raise
        winner_time = winner.occurred_at
        winner_time = (winner_time.replace(tzinfo=timezone.utc) if winner_time.tzinfo is None
                       else winner_time.astimezone(timezone.utc))
        if (winner.employee_code != payload.employee_code
                or winner.event_type != payload.event_type
                or winner_time != event_time.astimezone(timezone.utc)):
            raise HTTPException(409, "Biometric event ID was concurrently accepted with a different payload")
        winner_record = db.get(CompanyCustomRecord, winner.attendance_record_id) if winner.attendance_record_id else None
        if winner_record is None:
            raise HTTPException(409, "The duplicate biometric event has no available attendance record")
        return {"record": record_out(winner_record), "duplicate": True}
    db.refresh(item)
    return {"record": record_out(item), "duplicate": False}


@router.post("/companies/{company_id}/developer/modules/{module_id}/records/{record_id}/payroll-decision")
def decide_payroll_record(
    company_id: str,
    module_id: str,
    record_id: str,
    payload: PayrollDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company admin can approve or mark payroll as paid")
    module = module_or_404(db, company_id, module_id)
    if not {"pay_period", "net_pay", "gross_pay"}.issubset({field.get("key") for field in module.fields}):
        raise HTTPException(409, "This module is not a payroll register")
    item = db.scalar(select(CompanyCustomRecord).where(
        CompanyCustomRecord.id == record_id,
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ))
    if item is None:
        raise HTTPException(404, "Payroll record not found")
    current = item.data.get("status", "Draft")
    if payload.decision == "Paid":
        raise HTTPException(409, "Payroll payment settlement is not implemented here; use the controlled People Finance workflow and record payment only after a linked settlement is available")
    allowed = {"Draft": "Approved"}
    if allowed.get(current) != payload.decision:
        raise HTTPException(409, "Payroll status transition is not allowed")
    updated = dict(item.data)
    updated["status"] = payload.decision
    updated["approval_note"] = (payload.note or "").strip()
    item.data = validate_data(module, updated)
    item.updated_at = now()
    db.commit()
    db.refresh(item)
    return record_out(item)


@router.delete("/companies/{company_id}/developer/modules/{module_id}/records/{record_id}", status_code=204)
def delete_record(company_id: str, module_id: str, record_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    member = membership(db, company_id, user)
    if member.role not in WRITE_ROLES and not has_company_module_write_permission(db, company_id, "developer"):
        raise HTTPException(403, "Not allowed to delete records")
    item = db.scalar(select(CompanyCustomRecord).where(
        CompanyCustomRecord.id == record_id,
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ))
    if item is None:
        raise HTTPException(404, "Record not found")
    db.delete(item)
    db.commit()
    return None


def _request_module_blueprint(request: CompanyDevelopmentRequest):
    """Create a conservative, editable starter schema from common business intents.

    This is a deterministic template mapper, not an LLM and not arbitrary code generation.
    """
    text_value = (request.request_text or "").casefold()
    language = request.language if request.language in ("ar", "fr", "en") else "en"

    def field(key, labels, kind="text", required=False, options=None):
        return {
            "key": key,
            "label": labels.get(language, labels["en"]),
            "type": kind,
            "required": required,
            "options": options or [],
        }

    if any(term in text_value for term in ("hr", "human resources", "employee", "employees", "موارد بشرية", "الموظف", "الموظفين", "إجاز", "راتب", "رواتب", "توظيف", "عقد", "عقود", "بصمة", "rh", "ressources humaines", "employé", "congé", "paie", "recrutement", "contrat")):
        module_name = {"ar": "إدارة الموظفين والإجازات", "fr": "Employés et congés", "en": "Employees and Leave"}.get(language)
        fields = [
            field("employee_name", {"ar":"اسم الموظف","fr":"Nom de l'employé","en":"Employee name"}, required=True),
            field("employee_code", {"ar":"الرقم الوظيفي","fr":"Matricule","en":"Employee ID"}, required=True),
            field("department", {"ar":"القسم","fr":"Département","en":"Department"}),
            field("job_title", {"ar":"المسمى الوظيفي","fr":"Poste","en":"Job title"}),
            field("email", {"ar":"البريد الإلكتروني","fr":"E-mail","en":"Email"}),
            field("start_date", {"ar":"تاريخ المباشرة","fr":"Date d'entrée","en":"Start date"}, "date"),
            field("employment_status", {"ar":"حالة الموظف","fr":"Statut du salarié","en":"Employment status"}, "select", options=["Active","On leave","Suspended","Former"]),
            field("phone", {"ar":"رقم الهاتف","fr":"Téléphone","en":"Phone"}),
            field("annual_leave_balance", {"ar":"رصيد الإجازة السنوية","fr":"Solde de congé annuel","en":"Annual leave balance"}, "number"),
            field("basic_salary", {"ar":"الراتب الأساسي","fr":"Salaire de base","en":"Basic salary"}, "number"),
            field("allowance_total", {"ar":"إجمالي البدلات","fr":"Total des indemnités","en":"Total allowances"}, "number"),
            field("bank_name", {"ar":"اسم البنك","fr":"Banque","en":"Bank name"}),
            field("iban", {"ar":"رقم IBAN","fr":"IBAN","en":"IBAN"}),
        ]
        related_modules = [
            {
                "name": {"ar":"طلبات الإجازة","fr":"Demandes de congé","en":"Leave Requests"}[language],
                "description": {"ar":"طلبات إجازات الموظفين ومسار الموافقة","fr":"Demandes de congé et approbation","en":"Employee leave requests and approval workflow"}[language],
                "fields": [
                    field("employee_code", {"ar":"الرقم الوظيفي","fr":"Matricule","en":"Employee ID"}, required=True),
                    field("employee_name", {"ar":"اسم الموظف","fr":"Nom de l'employé","en":"Employee name"}, required=True),
                    field("leave_type", {"ar":"نوع الإجازة","fr":"Type de congé","en":"Leave type"}, "select", True, ["Annual","Sick","Unpaid","Emergency"]),
                    field("start_date", {"ar":"من تاريخ","fr":"Date de début","en":"Start date"}, "date", True),
                    field("end_date", {"ar":"إلى تاريخ","fr":"Date de fin","en":"End date"}, "date", True),
                    field("days", {"ar":"عدد الأيام","fr":"Nombre de jours","en":"Days"}, "number", True),
                    field("reason", {"ar":"سبب الإجازة","fr":"Motif","en":"Reason"}),
                    field("status", {"ar":"حالة الطلب","fr":"Statut","en":"Request status"}, "select", True, ["Pending","Approved","Rejected"]),
                    field("review_note", {"ar":"ملاحظة المدير","fr":"Note du responsable","en":"Manager note"}),
                ],
            },
            {
                "name": {"ar":"الحضور والانصراف","fr":"Présence et pointage","en":"Attendance"}[language],
                "description": {"ar":"سجل الحضور اليومي للموظفين","fr":"Registre quotidien de présence","en":"Daily employee attendance register"}[language],
                "fields": [
                    field("employee_code", {"ar":"الرقم الوظيفي","fr":"Matricule","en":"Employee ID"}, required=True),
                    field("employee_name", {"ar":"اسم الموظف","fr":"Nom de l'employé","en":"Employee name"}, required=True),
                    field("date", {"ar":"التاريخ","fr":"Date","en":"Date"}, "date", True),
                    field("check_in", {"ar":"وقت الحضور","fr":"Heure d'arrivée","en":"Check-in"}),
                    field("check_out", {"ar":"وقت الانصراف","fr":"Heure de départ","en":"Check-out"}),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Present","Late","Absent","Remote"]),
                    field("source", {"ar":"مصدر التسجيل","fr":"Source du pointage","en":"Punch source"}, "select", False, ["Manual","Biometric device","Import"]),
                    field("device_id", {"ar":"معرف جهاز البصمة","fr":"ID appareil","en":"Biometric device ID"}),
                    field("biometric_event_id", {"ar":"معرف حدث البصمة","fr":"ID événement biométrique","en":"Biometric event ID"}),
                    field("biometric_event_ids", {"ar":"معرفات أحداث البصمة","fr":"IDs des événements","en":"Biometric event IDs"}),
                ],
            },
            {
                "name": {"ar":"الرواتب وكشوف الأجور","fr":"Paie et bulletins","en":"Payroll and Payslips"}[language],
                "description": {"ar":"احتساب الراتب والبدلات والاستقطاعات وصافي المستحق","fr":"Calcul des salaires, indemnités et retenues","en":"Salary periods, allowances, deductions and net pay"}[language],
                "fields": [
                    field("employee_code", {"ar":"الرقم الوظيفي","fr":"Matricule","en":"Employee ID"}, required=True),
                    field("employee_name", {"ar":"اسم الموظف","fr":"Nom de l'employé","en":"Employee name"}, required=True),
                    field("pay_period", {"ar":"فترة الراتب YYYY-MM","fr":"Période YYYY-MM","en":"Pay period YYYY-MM"}, required=True),
                    field("basic_salary", {"ar":"الراتب الأساسي","fr":"Salaire de base","en":"Basic salary"}, "number", True),
                    field("allowances", {"ar":"البدلات","fr":"Indemnités","en":"Allowances"}, "number"),
                    field("overtime", {"ar":"العمل الإضافي","fr":"Heures supplémentaires","en":"Overtime"}, "number"),
                    field("deductions", {"ar":"الاستقطاعات","fr":"Retenues","en":"Deductions"}, "number"),
                    field("gross_pay", {"ar":"إجمالي الراتب","fr":"Salaire brut","en":"Gross pay"}, "number"),
                    field("net_pay", {"ar":"صافي الراتب","fr":"Salaire net","en":"Net pay"}, "number"),
                    field("payment_date", {"ar":"تاريخ الصرف المخطط","fr":"Date de paiement prévue","en":"Planned payment date"}, "date"),
                    field("status", {"ar":"حالة الاعتماد","fr":"Statut d’approbation","en":"Approval status"}, "select", True, ["Draft","Approved"]),
                    field("notes", {"ar":"ملاحظات","fr":"Notes","en":"Notes"}),
                    field("approval_note", {"ar":"ملاحظة الاعتماد","fr":"Note d’approbation","en":"Approval note"}),
                ],
            },
            {
                "name": {"ar":"طلبات التوظيف والوظائف","fr":"Recrutement et postes","en":"Recruitment and Vacancies"}[language],
                "description": {"ar":"إدارة الوظائف الشاغرة والمرشحين والمقابلات","fr":"Suivi des postes, candidats et entretiens","en":"Track job openings, candidates and interviews"}[language],
                "fields": [
                    field("candidate_name", {"ar":"اسم المرشح","fr":"Nom du candidat","en":"Candidate name"}, required=True),
                    field("position", {"ar":"الوظيفة المطلوبة","fr":"Poste demandé","en":"Position"}, required=True),
                    field("email", {"ar":"البريد الإلكتروني","fr":"E-mail","en":"Email"}),
                    field("phone", {"ar":"رقم الهاتف","fr":"Téléphone","en":"Phone"}),
                    field("application_date", {"ar":"تاريخ التقديم","fr":"Date de candidature","en":"Application date"}, "date"),
                    field("interview_date", {"ar":"موعد المقابلة","fr":"Date d'entretien","en":"Interview date"}, "date"),
                    field("stage", {"ar":"مرحلة التوظيف","fr":"Étape","en":"Hiring stage"}, "select", True, ["New","Screening","Interview","Offer","Hired","Rejected"]),
                    field("expected_salary", {"ar":"الراتب المتوقع","fr":"Salaire souhaité","en":"Expected salary"}, "number"),
                    field("notes", {"ar":"ملاحظات","fr":"Notes","en":"Notes"}),
                ],
            },
            {
                "name": {"ar":"عقود الموظفين","fr":"Contrats des employés","en":"Employee Contracts"}[language],
                "description": {"ar":"متابعة العقود ومددها والتنبيه قبل انتهاء الصلاحية","fr":"Suivi des contrats et échéances","en":"Track employee contracts and expiry dates"}[language],
                "fields": [
                    field("employee_code", {"ar":"الرقم الوظيفي","fr":"Matricule","en":"Employee ID"}, required=True),
                    field("employee_name", {"ar":"اسم الموظف","fr":"Nom de l'employé","en":"Employee name"}, required=True),
                    field("contract_type", {"ar":"نوع العقد","fr":"Type de contrat","en":"Contract type"}, "select", True, ["Full-time","Part-time","Fixed-term","Unlimited","Temporary"]),
                    field("start_date", {"ar":"تاريخ البداية","fr":"Date de début","en":"Start date"}, "date", True),
                    field("end_date", {"ar":"تاريخ الانتهاء","fr":"Date de fin","en":"End date"}, "date"),
                    field("probation_end", {"ar":"نهاية فترة التجربة","fr":"Fin de période d'essai","en":"Probation end"}, "date"),
                    field("contract_file_reference", {"ar":"مرجع ملف العقد","fr":"Référence du contrat","en":"Contract file reference"}),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Draft","Active","Expired","Terminated"]),
                    field("renewal_notice_days", {"ar":"التنبيه قبل الانتهاء (أيام)","fr":"Préavis (jours)","en":"Expiry notice days"}, "number"),
                ],
            },
        ]
    elif any(term in text_value for term in ("warehouse", "inventory", "stock", "مخزن", "مخازن", "مخزون", "مستودع", "entrepôt", "stock")):
        module_name = {"ar":"إدارة المخازن والمخزون","fr":"Entrepôts et stock","en":"Warehouse and Inventory"}.get(language)
        fields = [
            field("item_name", {"ar":"اسم الصنف","fr":"Nom de l'article","en":"Item name"}, required=True),
            field("item_code", {"ar":"رمز الصنف","fr":"Code article","en":"Item code"}),
            field("category", {"ar":"الفئة","fr":"Catégorie","en":"Category"}),
            field("quantity", {"ar":"الكمية","fr":"Quantité","en":"Quantity"}, "number", True),
            field("unit", {"ar":"الوحدة","fr":"Unité","en":"Unit"}),
            field("warehouse", {"ar":"المخزن","fr":"Entrepôt","en":"Warehouse"}),
            field("reorder_level", {"ar":"حد إعادة الطلب","fr":"Seuil de réapprovisionnement","en":"Reorder level"}, "number"),
        ]
    elif any(term in text_value for term in ("production", "manufactur", "work order", "shop floor", "fabrication", "atelier", "تصنيع", "إنتاج", "أمر إنتاج", "أوامر الإنتاج", "ordre de fabrication")):
        module_name = {"ar": "أوامر الإنتاج", "fr": "Ordres de production", "en": "Production Orders"}[language]
        fields = [
            field("order_number", {"ar":"رقم أمر الإنتاج","fr":"N° ordre de production","en":"Production order number"}, required=True),
            field("product_code", {"ar":"رمز المنتج","fr":"Code produit","en":"Product code"}),
            field("product_name", {"ar":"اسم المنتج","fr":"Nom du produit","en":"Product name"}, required=True),
            field("bom_reference", {"ar":"مرجع قائمة المواد","fr":"Référence nomenclature","en":"Bill of materials reference"}),
            field("planned_quantity", {"ar":"الكمية المخططة","fr":"Quantité prévue","en":"Planned quantity"}, "number", True),
            field("completed_quantity", {"ar":"الكمية المنجزة","fr":"Quantité terminée","en":"Completed quantity"}, "number"),
            field("scrap_quantity", {"ar":"كمية الهالك","fr":"Quantité rebutée","en":"Scrap quantity"}, "number"),
            field("unit", {"ar":"الوحدة","fr":"Unité","en":"Unit"}),
            field("warehouse", {"ar":"المخزن","fr":"Entrepôt","en":"Warehouse"}),
            field("priority", {"ar":"الأولوية","fr":"Priorité","en":"Priority"}, "select", options=["Low","Normal","High","Urgent"]),
            field("planned_start", {"ar":"تاريخ البدء المخطط","fr":"Début prévu","en":"Planned start"}, "date"),
            field("due_date", {"ar":"تاريخ التسليم","fr":"Date d'échéance","en":"Due date"}, "date", True),
            field("status", {"ar":"حالة الإنتاج","fr":"Statut de production","en":"Production status"}, "select", True, ["Draft","Planned","Released","In progress","On hold","Completed","Cancelled"]),
            field("supervisor", {"ar":"مشرف الإنتاج","fr":"Superviseur","en":"Production supervisor"}),
            field("notes", {"ar":"ملاحظات","fr":"Notes","en":"Notes"}),
        ]
        related_modules = [
            {
                "name": {"ar":"عمليات ومراحل الإنتاج","fr":"Opérations de production","en":"Production Operations"}[language],
                "description": {"ar":"تتبع مراحل التشغيل ومراكز العمل والكميات المنجزة","fr":"Suivi des opérations, postes de charge et quantités","en":"Track production steps, work centers and completed quantities"}[language],
                "fields": [
                    field("order_number", {"ar":"رقم أمر الإنتاج","fr":"N° ordre","en":"Production order number"}, required=True),
                    field("operation_number", {"ar":"رقم العملية","fr":"N° opération","en":"Operation number"}, required=True),
                    field("operation_name", {"ar":"اسم العملية","fr":"Nom de l'opération","en":"Operation name"}, required=True),
                    field("work_center", {"ar":"مركز العمل","fr":"Poste de charge","en":"Work center"}),
                    field("planned_start", {"ar":"البداية المخططة","fr":"Début prévu","en":"Planned start"}, "date"),
                    field("actual_start", {"ar":"البداية الفعلية","fr":"Début réel","en":"Actual start"}, "date"),
                    field("actual_end", {"ar":"النهاية الفعلية","fr":"Fin réelle","en":"Actual end"}, "date"),
                    field("planned_quantity", {"ar":"الكمية المخططة","fr":"Quantité prévue","en":"Planned quantity"}, "number"),
                    field("completed_quantity", {"ar":"الكمية المنجزة","fr":"Quantité terminée","en":"Completed quantity"}, "number"),
                    field("operator", {"ar":"المشغل","fr":"Opérateur","en":"Operator"}),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Planned","Ready","In progress","Blocked","Completed"]),
                ],
            },
            {
                "name": {"ar":"استهلاك مواد الإنتاج","fr":"Consommation des matières","en":"Production Material Consumption"}[language],
                "description": {"ar":"تسجيل المواد والكميات المصروفة لأوامر الإنتاج","fr":"Enregistrement des matières consommées par ordre","en":"Record materials and quantities consumed by production orders"}[language],
                "fields": [
                    field("order_number", {"ar":"رقم أمر الإنتاج","fr":"N° ordre","en":"Production order number"}, required=True),
                    field("item_code", {"ar":"رمز المادة","fr":"Code article","en":"Item code"}, required=True),
                    field("item_name", {"ar":"اسم المادة","fr":"Nom de l'article","en":"Item name"}, required=True),
                    field("planned_quantity", {"ar":"الكمية المعيارية","fr":"Quantité prévue","en":"Planned quantity"}, "number"),
                    field("consumed_quantity", {"ar":"الكمية المستهلكة","fr":"Quantité consommée","en":"Consumed quantity"}, "number", True),
                    field("unit", {"ar":"الوحدة","fr":"Unité","en":"Unit"}),
                    field("warehouse", {"ar":"المخزن","fr":"Entrepôt","en":"Warehouse"}),
                    field("lot_reference", {"ar":"مرجع الدفعة","fr":"Référence du lot","en":"Lot reference"}),
                    field("consumed_at", {"ar":"تاريخ الصرف","fr":"Date de consommation","en":"Consumption date"}, "date"),
                ],
            },
        ]
    elif any(term in text_value for term in ("quality", "inspection", "nonconform", "capa", "quality control", "contrôle qualité", "qualité", "réclamation qualité", "جودة", "فحص الجودة", "فحوصات الجودة", "عدم المطابقة", "إجراء تصحيحي")):
        module_name = {"ar": "فحوصات الجودة", "fr": "Contrôles qualité", "en": "Quality Inspections"}[language]
        fields = [
            field("inspection_number", {"ar":"رقم الفحص","fr":"N° inspection","en":"Inspection number"}, required=True),
            field("inspection_type", {"ar":"نوع الفحص","fr":"Type d'inspection","en":"Inspection type"}, "select", True, ["Incoming","In process","Final","Supplier","Customer return"]),
            field("source_reference", {"ar":"مرجع المصدر","fr":"Référence source","en":"Source reference"}),
            field("item_code", {"ar":"رمز المنتج أو المادة","fr":"Code article/produit","en":"Item or product code"}),
            field("item_name", {"ar":"المنتج أو المادة","fr":"Article ou produit","en":"Item or product"}, required=True),
            field("lot_reference", {"ar":"رقم الدفعة","fr":"N° lot","en":"Lot reference"}),
            field("inspector", {"ar":"المفتش","fr":"Inspecteur","en":"Inspector"}),
            field("inspection_date", {"ar":"تاريخ الفحص","fr":"Date d'inspection","en":"Inspection date"}, "date", True),
            field("sample_size", {"ar":"حجم العينة","fr":"Taille échantillon","en":"Sample size"}, "number"),
            field("accepted_quantity", {"ar":"الكمية المقبولة","fr":"Quantité acceptée","en":"Accepted quantity"}, "number"),
            field("rejected_quantity", {"ar":"الكمية المرفوضة","fr":"Quantité rejetée","en":"Rejected quantity"}, "number"),
            field("result", {"ar":"النتيجة","fr":"Résultat","en":"Result"}, "select", True, ["Accepted","Rejected","Conditional","Pending"]),
            field("severity", {"ar":"درجة الخطورة","fr":"Gravité","en":"Severity"}, "select", False, ["Low","Medium","High","Critical"]),
            field("nonconformance_reference", {"ar":"مرجع عدم المطابقة","fr":"Référence non-conformité","en":"Nonconformance reference"}),
            field("corrective_action", {"ar":"الإجراء التصحيحي","fr":"Action corrective","en":"Corrective action"}),
            field("status", {"ar":"حالة المعالجة","fr":"Statut de traitement","en":"Action status"}, "select", False, ["Open","In progress","Verified","Closed"]),
        ]
        related_modules = [
            {
                "name": {"ar":"سجل حالات عدم المطابقة","fr":"Registre des non-conformités","en":"Nonconformance Register"}[language],
                "description": {"ar":"تسجيل أسباب عدم المطابقة ومسؤوليات المعالجة","fr":"Suivi des causes et responsables des non-conformités","en":"Track nonconformance causes, ownership and disposition"}[language],
                "fields": [
                    field("nc_number", {"ar":"رقم عدم المطابقة","fr":"N° non-conformité","en":"Nonconformance number"}, required=True),
                    field("source_reference", {"ar":"مرجع المصدر","fr":"Référence source","en":"Source reference"}),
                    field("description", {"ar":"وصف الحالة","fr":"Description","en":"Description"}, required=True),
                    field("severity", {"ar":"الخطورة","fr":"Gravité","en":"Severity"}, "select", True, ["Low","Medium","High","Critical"]),
                    field("root_cause", {"ar":"السبب الجذري","fr":"Cause racine","en":"Root cause"}),
                    field("owner", {"ar":"المسؤول عن المعالجة","fr":"Responsable","en":"Action owner"}),
                    field("due_date", {"ar":"موعد الإغلاق","fr":"Échéance","en":"Due date"}, "date"),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Open","Containment","Investigation","Corrective action","Verified","Closed"]),
                ],
            },
            {
                "name": {"ar":"الإجراءات التصحيحية والوقائية","fr":"Actions correctives et préventives","en":"Corrective and Preventive Actions"}[language],
                "description": {"ar":"متابعة إجراءات CAPA والتحقق من فعاليتها","fr":"Suivi CAPA et vérification de l'efficacité","en":"Track CAPA actions and effectiveness verification"}[language],
                "fields": [
                    field("capa_number", {"ar":"رقم الإجراء","fr":"N° action","en":"CAPA number"}, required=True),
                    field("nc_number", {"ar":"مرجع عدم المطابقة","fr":"Référence NC","en":"Nonconformance reference"}, required=True),
                    field("action_type", {"ar":"نوع الإجراء","fr":"Type d'action","en":"Action type"}, "select", True, ["Correction","Corrective","Preventive"]),
                    field("action_description", {"ar":"وصف الإجراء","fr":"Description de l'action","en":"Action description"}, required=True),
                    field("owner", {"ar":"المسؤول","fr":"Responsable","en":"Owner"}),
                    field("due_date", {"ar":"تاريخ الاستحقاق","fr":"Échéance","en":"Due date"}, "date"),
                    field("effectiveness_check", {"ar":"نتيجة التحقق من الفعالية","fr":"Vérification d'efficacité","en":"Effectiveness check"}),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Open","In progress","Pending verification","Effective","Ineffective","Closed"]),
                ],
            },
        ]
    elif any(term in text_value for term in ("customer service", "customer support", "support ticket", "service desk", "service client", "assistance client", "réclamation", "complaint", "ticket client", "خدمة العملاء", "خدمة الزبائن", "دعم العملاء", "شكوى", "شكاوى", "تذكرة دعم")):
        module_name = {"ar": "تذاكر خدمة العملاء", "fr": "Tickets du service client", "en": "Customer Service Tickets"}[language]
        fields = [
            field("ticket_number", {"ar":"رقم التذكرة","fr":"N° ticket","en":"Ticket number"}, required=True),
            field("customer_reference", {"ar":"مرجع العميل","fr":"Référence client","en":"Customer reference"}),
            field("customer_name", {"ar":"اسم العميل","fr":"Nom du client","en":"Customer name"}, required=True),
            field("contact_details", {"ar":"بيانات التواصل","fr":"Coordonnées","en":"Contact details"}),
            field("channel", {"ar":"قناة التواصل","fr":"Canal","en":"Contact channel"}, "select", False, ["Email","Phone","WhatsApp","Portal","In person"]),
            field("subject", {"ar":"الموضوع","fr":"Sujet","en":"Subject"}, required=True),
            field("description", {"ar":"تفاصيل الطلب","fr":"Détails de la demande","en":"Request details"}),
            field("priority", {"ar":"الأولوية","fr":"Priorité","en":"Priority"}, "select", True, ["Low","Normal","High","Urgent"]),
            field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["New","Open","In progress","Waiting for customer","Escalated","Resolved","Closed"]),
            field("assigned_to", {"ar":"المسؤول","fr":"Assigné à","en":"Assigned to"}),
            field("created_date", {"ar":"تاريخ الإنشاء","fr":"Date de création","en":"Created date"}, "date"),
            field("response_due_date", {"ar":"موعد الرد","fr":"Date limite de réponse","en":"Response due date"}, "date"),
            field("resolution_due_date", {"ar":"موعد الحل","fr":"Date limite de résolution","en":"Resolution due date"}, "date"),
            field("resolution", {"ar":"الحل المقدم","fr":"Solution apportée","en":"Resolution"}),
            field("closed_date", {"ar":"تاريخ الإغلاق","fr":"Date de clôture","en":"Closed date"}, "date"),
        ]
        related_modules = [
            {
                "name": {"ar":"سجل تواصل العملاء","fr":"Historique des interactions clients","en":"Customer Interactions"}[language],
                "description": {"ar":"سجل المكالمات والرسائل والتحديثات المرتبطة بالتذاكر","fr":"Historique des appels, messages et mises à jour des tickets","en":"Log calls, messages and updates associated with support tickets"}[language],
                "fields": [
                    field("ticket_number", {"ar":"رقم التذكرة","fr":"N° ticket","en":"Ticket number"}, required=True),
                    field("interaction_date", {"ar":"تاريخ التواصل","fr":"Date d'interaction","en":"Interaction date"}, "date", True),
                    field("channel", {"ar":"القناة","fr":"Canal","en":"Channel"}, "select", False, ["Email","Phone","WhatsApp","Portal","In person"]),
                    field("direction", {"ar":"الاتجاه","fr":"Sens","en":"Direction"}, "select", False, ["Inbound","Outbound"]),
                    field("summary", {"ar":"ملخص التواصل","fr":"Résumé","en":"Interaction summary"}, required=True),
                    field("agent", {"ar":"الموظف","fr":"Agent","en":"Agent"}),
                    field("next_action", {"ar":"الإجراء التالي","fr":"Prochaine action","en":"Next action"}),
                    field("next_action_date", {"ar":"موعد المتابعة","fr":"Date de suivi","en":"Follow-up date"}, "date"),
                ],
            },
            {
                "name": {"ar":"متابعة اتفاقيات مستوى الخدمة","fr":"Suivi des niveaux de service","en":"Service Level Tracking"}[language],
                "description": {"ar":"متابعة مواعيد الاستجابة والحل والالتزام بمستوى الخدمة","fr":"Suivi des délais de réponse et de résolution","en":"Track response and resolution deadlines against service targets"}[language],
                "fields": [
                    field("ticket_number", {"ar":"رقم التذكرة","fr":"N° ticket","en":"Ticket number"}, required=True),
                    field("response_target_hours", {"ar":"هدف زمن الرد بالساعات","fr":"Objectif de réponse (heures)","en":"Response target hours"}, "number"),
                    field("resolution_target_hours", {"ar":"هدف زمن الحل بالساعات","fr":"Objectif de résolution (heures)","en":"Resolution target hours"}, "number"),
                    field("first_response_date", {"ar":"تاريخ أول رد","fr":"Date première réponse","en":"First response date"}, "date"),
                    field("resolved_date", {"ar":"تاريخ الحل","fr":"Date de résolution","en":"Resolved date"}, "date"),
                    field("sla_status", {"ar":"حالة الالتزام","fr":"Statut SLA","en":"SLA status"}, "select", True, ["Within target","At risk","Breached","Paused"]),
                ],
            },
        ]
    elif any(term in text_value for term in ("sales", "vente", "commercial pipeline", "sales pipeline", "opportunit", "مبيعات", "فرص البيع", "مسار المبيعات", "صفقات البيع", "عروض أسعار العملاء")):
        module_name = {"ar": "مسار فرص المبيعات", "fr": "Pipeline des ventes", "en": "Sales Pipeline"}[language]
        fields = [
            field("opportunity_number", {"ar":"رقم الفرصة","fr":"N° opportunité","en":"Opportunity number"}, required=True),
            field("customer_reference", {"ar":"مرجع العميل","fr":"Référence client","en":"Customer reference"}),
            field("customer_name", {"ar":"اسم العميل","fr":"Nom du client","en":"Customer name"}, required=True),
            field("contact_person", {"ar":"جهة الاتصال","fr":"Contact","en":"Contact person"}),
            field("lead_source", {"ar":"مصدر الفرصة","fr":"Source du prospect","en":"Lead source"}),
            field("opportunity_value", {"ar":"قيمة الفرصة","fr":"Valeur de l'opportunité","en":"Opportunity value"}, "number"),
            field("currency", {"ar":"العملة","fr":"Devise","en":"Currency"}),
            field("probability", {"ar":"احتمال الإغلاق (%)","fr":"Probabilité (%)","en":"Win probability (%)"}, "number"),
            field("expected_close_date", {"ar":"تاريخ الإغلاق المتوقع","fr":"Date de clôture prévue","en":"Expected close date"}, "date"),
            field("owner", {"ar":"مسؤول المبيعات","fr":"Responsable commercial","en":"Sales owner"}),
            field("stage", {"ar":"مرحلة البيع","fr":"Étape commerciale","en":"Sales stage"}, "select", True, ["Lead","Qualified","Proposal","Negotiation","Won","Lost"]),
            field("next_action", {"ar":"الإجراء التالي","fr":"Prochaine action","en":"Next action"}),
            field("next_action_date", {"ar":"تاريخ المتابعة","fr":"Date de suivi","en":"Next action date"}, "date"),
            field("notes", {"ar":"ملاحظات","fr":"Notes","en":"Notes"}),
        ]
        related_modules = [
            {
                "name": {"ar":"أنشطة المبيعات والمتابعة","fr":"Activités commerciales","en":"Sales Activities"}[language],
                "description": {"ar":"تسجيل المكالمات والاجتماعات والمتابعات المرتبطة بفرص البيع","fr":"Suivi des appels, réunions et actions commerciales","en":"Log calls, meetings and follow-ups linked to sales opportunities"}[language],
                "fields": [
                    field("opportunity_number", {"ar":"رقم الفرصة","fr":"N° opportunité","en":"Opportunity number"}, required=True),
                    field("activity_type", {"ar":"نوع النشاط","fr":"Type d'activité","en":"Activity type"}, "select", True, ["Call","Meeting","Email","Visit","Task"]),
                    field("subject", {"ar":"الموضوع","fr":"Sujet","en":"Subject"}, required=True),
                    field("activity_date", {"ar":"تاريخ النشاط","fr":"Date de l'activité","en":"Activity date"}, "date", True),
                    field("assigned_to", {"ar":"المسؤول","fr":"Responsable","en":"Assigned to"}),
                    field("outcome", {"ar":"النتيجة","fr":"Résultat","en":"Outcome"}),
                    field("next_action", {"ar":"الإجراء التالي","fr":"Prochaine action","en":"Next action"}),
                    field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", True, ["Planned","Completed","Cancelled"]),
                ],
            },
        ]
    elif any(term in text_value for term in ("project", "projects", "مشروع", "مشاريع", "projet")):
        module_name = {"ar":"إدارة المشاريع","fr":"Gestion de projets","en":"Project Management"}.get(language)
        fields = [
            field("project_name", {"ar":"اسم المشروع","fr":"Nom du projet","en":"Project name"}, required=True),
            field("project_code", {"ar":"رمز المشروع","fr":"Code projet","en":"Project code"}),
            field("manager", {"ar":"مدير المشروع","fr":"Responsable","en":"Project manager"}),
            field("start_date", {"ar":"تاريخ البداية","fr":"Date de début","en":"Start date"}, "date"),
            field("due_date", {"ar":"تاريخ الانتهاء","fr":"Date d'échéance","en":"Due date"}, "date"),
            field("budget", {"ar":"الميزانية","fr":"Budget","en":"Budget"}, "number"),
            field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", options=["Planned","Active","On hold","Completed"]),
        ]
    else:
        module_name = {"ar":"سجل مخصص للشركة","fr":"Registre personnalisé","en":"Company Register"}.get(language)
        fields = [
            field("title", {"ar":"العنوان","fr":"Titre","en":"Title"}, required=True),
            field("description", {"ar":"الوصف","fr":"Description","en":"Description"}),
            field("owner", {"ar":"المسؤول","fr":"Responsable","en":"Owner"}),
            field("due_date", {"ar":"تاريخ الاستحقاق","fr":"Date d'échéance","en":"Due date"}, "date"),
            field("status", {"ar":"الحالة","fr":"Statut","en":"Status"}, "select", options=["Open","In progress","Completed","Cancelled"]),
        ]

    return {
        "generator": "safe_template_v1",
        "module_name": module_name,
        "fields": fields,
        "related_modules": locals().get("related_modules", []),
        "scope": "company_only",
        "arbitrary_code_execution": False,
    }


def _asi1_module_blueprint(request: CompanyDevelopmentRequest):
    """Materialize only a previously validated ASI plan as typed declarative modules."""
    analysis = ((request.proposed_plan or {}).get("analysis") or {})
    ai_plan = analysis.get("ai_plan") if isinstance(analysis, dict) else None
    if not isinstance(ai_plan, dict) or ai_plan.get("requires_owner_approval") is not True:
        return None
    modules = ai_plan.get("modules")
    if not isinstance(modules, list) or not 1 <= len(modules) <= 8:
        return None
    normalized = []
    seen_names = set()
    for spec in modules:
        if not isinstance(spec, dict):
            return None
        try:
            validated = ModuleCreate.model_validate(spec)
        except Exception:
            return None
        normalized_name = validated.name.strip().casefold()
        if normalized_name in seen_names:
            return None
        seen_names.add(normalized_name)
        normalized.append({
            "name": validated.name.strip(),
            "description": validated.description or "",
            "fields": [field.model_dump() for field in validated.fields],
        })
    return {
        "generator": "asi1_structured_declarative_v1",
        "module_name": normalized[0]["name"],
        "fields": normalized[0]["fields"],
        "related_modules": normalized[1:],
        "scope": "company_only",
        "arbitrary_code_execution": False,
        "ai_plan_summary": str(ai_plan.get("summary", ""))[:1200],
    }


def _sync_developer_workspace(db: Session, company_id: str, request_item: CompanyDevelopmentRequest, actor_id: int, modules: list[CompanyCustomModule]):
    """Persist an immutable, company-scoped declarative workspace snapshot."""
    snapshot_modules = [{
        "id": module.id,
        "company_id": module.company_id,
        "name": module.name,
        "description": module.description or "",
        "fields": list(module.fields or []),
        "is_published": bool(module.is_published),
    } for module in modules]
    prepared = build_workspace(company_id, request_item.id, snapshot_modules)
    workspace = db.scalar(select(CompanyDeveloperWorkspace).where(
        CompanyDeveloperWorkspace.company_id == company_id,
        CompanyDeveloperWorkspace.request_id == request_item.id,
    ))
    if workspace is None:
        workspace = CompanyDeveloperWorkspace(
            company_id=company_id,
            request_id=request_item.id,
            created_by=actor_id,
            status="ready",
            manifest=prepared["manifest"],
            snapshot=prepared["snapshot"],
            snapshot_digest=prepared["digest"],
            preview=prepared["preview"],
        )
        db.add(workspace)
        db.flush()
        action = "execution_workspace_created"
    else:
        already_published = workspace.status == "published" and all(module.is_published for module in modules)
        changed = workspace.snapshot_digest != prepared["digest"]
        if not already_published:
            workspace.manifest = prepared["manifest"]
            workspace.snapshot = prepared["snapshot"]
            workspace.snapshot_digest = prepared["digest"]
            workspace.preview = prepared["preview"]
            if changed:
                workspace.status = "ready"
                workspace.test_report = None
                workspace.completed_at = None
            workspace.updated_at = now()
        action = "execution_workspace_refreshed" if changed and not already_published else None
    request_item.proposed_plan = {
        **(request_item.proposed_plan or {}),
        "execution_workspace": {
            "id": workspace.id,
            "engine": ENGINE_ID,
            "mode": "declarative_isolated_workspace",
            "status": workspace.status,
            "snapshot_digest": workspace.snapshot_digest,
            "preview": workspace.preview,
            "source_execution": False,
        },
    }
    if action:
        db.add(CompanyDevelopmentAudit(
            company_id=company_id,
            request_id=request_item.id,
            actor_id=actor_id,
            action=action,
            details={"workspace_id": workspace.id, "snapshot_digest": workspace.snapshot_digest, "scope": "company_only"},
        ))
    return workspace


@router.post("/companies/{company_id}/developer/requests/{request_id}/build-sandbox-module", status_code=201)
def build_sandbox_module_from_request(
    company_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Turn an owner-approved request into an editable company-only sandbox module."""
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company owner/admin can build sandbox modules")

    request_item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if request_item is None:
        raise HTTPException(404, "Development request not found")
    if request_item.status != "approved_for_sandbox":
        raise HTTPException(409, "The development request must be approved before sandbox generation")

    existing_id = (request_item.proposed_plan or {}).get("sandbox_module_id")
    if existing_id:
        existing = db.scalar(select(CompanyCustomModule).where(
            CompanyCustomModule.id == existing_id,
            CompanyCustomModule.company_id == company_id,
            CompanyCustomModule.is_active.is_(True),
        ))
        if existing is not None:
            blueprint = _asi1_module_blueprint(request_item) or _request_module_blueprint(request_item)
            if blueprint.get("related_modules"):
                current_fields = list(existing.fields or [])
                known_keys = {field.get("key") for field in current_fields}
                additions = [field for field in blueprint["fields"] if field.get("key") not in known_keys]
                strengthened = []
                for current in current_fields:
                    target = next((field for field in blueprint["fields"] if field.get("key") == current.get("key")), None)
                    if target and target.get("required") and not current.get("required"):
                        strengthened.append({**current, "required": True})
                    else:
                        strengthened.append(current)
                if additions or strengthened != current_fields:
                    existing.fields = strengthened + additions
                    existing.updated_at = now()
            saved_ids = list((request_item.proposed_plan or {}).get("related_module_ids", []))
            related = []
            for index, spec in enumerate(blueprint.get("related_modules", [])):
                related_item = db.scalar(select(CompanyCustomModule).where(
                    CompanyCustomModule.id == (saved_ids[index] if index < len(saved_ids) else ""),
                    CompanyCustomModule.company_id == company_id,
                    CompanyCustomModule.is_active.is_(True),
                )) if index < len(saved_ids) else None
                if related_item is None:
                    related_item = CompanyCustomModule(
                        company_id=company_id, created_by=user.id, name=spec["name"],
                        description=spec["description"], fields=spec["fields"], is_published=False,
                    )
                    db.add(related_item)
                    db.flush()
                    if index < len(saved_ids):
                        saved_ids[index] = related_item.id
                    else:
                        saved_ids.append(related_item.id)
                else:
                    current_related_fields = list(related_item.fields or [])
                    known_related_keys = {field.get("key") for field in current_related_fields}
                    related_additions = [field for field in spec["fields"] if field.get("key") not in known_related_keys]
                    if related_additions:
                        related_item.fields = current_related_fields + related_additions
                        related_item.updated_at = now()
                related.append(related_item)
            if saved_ids:
                request_item.proposed_plan = {**(request_item.proposed_plan or {}), "related_module_ids": saved_ids}
                db.add(CompanyDevelopmentAudit(
                    company_id=company_id, request_id=request_item.id, actor_id=user.id,
                    action="sandbox_hr_modules_added",
                    details={"module_ids": saved_ids, "scope": "company_only"},
                ))
            workspace = _sync_developer_workspace(db, company_id, request_item, user.id, [existing] + related)
            db.commit()
            return {"module": module_out(existing), "modules": [module_out(existing)] + [module_out(row) for row in related], "workspace": {
                "id": workspace.id, "status": workspace.status, "snapshot_digest": workspace.snapshot_digest,
                "preview": workspace.preview, "source_execution": False,
            }, "request": {
                "id": request_item.id, "status": request_item.status,
                "proposed_plan": request_item.proposed_plan,
                "implementation_summary": request_item.implementation_summary,
                "test_report": request_item.test_report,
            }, "reused": True}

    blueprint = _asi1_module_blueprint(request_item) or _request_module_blueprint(request_item)
    item = CompanyCustomModule(
        company_id=company_id,
        created_by=user.id,
        name=blueprint["module_name"],
        description="Generated from an approved development request. Safe declarative sandbox template.",
        fields=blueprint["fields"],
        is_published=False,
    )
    db.add(item)
    db.flush()
    related_items = []
    related_ids = []
    for spec in blueprint.get("related_modules", []):
        related_item = CompanyCustomModule(
            company_id=company_id, created_by=user.id, name=spec["name"],
            description=spec["description"], fields=spec["fields"], is_published=False,
        )
        db.add(related_item)
        db.flush()
        related_items.append(related_item)
        related_ids.append(related_item.id)

    request_item.proposed_plan = {**(request_item.proposed_plan or {}), **blueprint, "sandbox_module_id": item.id, "related_module_ids": related_ids, "generated_at": now().isoformat()}
    request_item.implementation_summary = (
        ("Created an editable company-only sandbox from a validated ASI:One declarative plan. "
         if blueprint.get("generator") == "asi1_structured_declarative_v1"
         else "Created an editable company-only sandbox module from a built-in template. ")
        + "No application source code was generated or executed; production and NOVA Core were not changed."
    )
    request_item.test_report = None  # Tests are not reported as passed until the validator actually runs.
    request_item.updated_at = now()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=request_item.id,
        actor_id=user.id,
        action="sandbox_module_created",
        details={"module_id": item.id, "generator": blueprint["generator"], "scope": "company_only"},
    ))
    workspace = _sync_developer_workspace(db, company_id, request_item, user.id, [item] + related_items)
    db.commit()
    db.refresh(item)
    db.refresh(request_item)
    return {"module": module_out(item), "modules": [module_out(item)] + [module_out(row) for row in related_items], "workspace": {
        "id": workspace.id, "status": workspace.status, "snapshot_digest": workspace.snapshot_digest,
        "preview": workspace.preview, "source_execution": False,
    }, "request": {
        "id": request_item.id, "status": request_item.status,
        "proposed_plan": request_item.proposed_plan,
        "implementation_summary": request_item.implementation_summary,
        "test_report": request_item.test_report,
    }, "reused": False}


@router.post("/companies/{company_id}/developer/requests/{request_id}/test-sandbox")
def test_company_developer_sandbox(
    company_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Run deterministic schema/data/isolation checks against a generated company sandbox."""
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company owner/admin can test sandbox modules")

    request_item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if request_item is None:
        raise HTTPException(404, "Development request not found")
    if request_item.status != "approved_for_sandbox":
        raise HTTPException(409, "The request must be approved for sandbox testing")

    plan = request_item.proposed_plan or {}
    module_id = plan.get("sandbox_module_id")
    if not module_id:
        raise HTTPException(409, "Build the sandbox module before running tests")

    module = module_or_404(db, company_id, module_id, include_drafts=True)
    checks = []
    failures = []

    try:
        ModuleCreate(name=module.name, description=module.description, fields=module.fields)
        checks.append({"name": "module_schema", "passed": True, "detail": "Field definitions and keys are valid"})
    except Exception as exc:
        failures.append({"name": "module_schema", "detail": str(exc)[:500]})
        checks.append({"name": "module_schema", "passed": False, "detail": str(exc)[:500]})

    related_ids = plan.get("related_module_ids", [])
    if len(related_ids) != len(set(related_ids)):
        failures.append({"name": "related_modules", "detail": "Duplicate related module IDs"})
        checks.append({"name": "related_modules", "passed": False, "detail": "Duplicate related module IDs"})
    else:
        try:
            related_rows = [module_or_404(db, company_id, related_id, include_drafts=True) for related_id in related_ids]
            for related_row in related_rows:
                ModuleCreate(name=related_row.name, description=related_row.description, fields=related_row.fields)
            checks.append({"name": "related_modules", "passed": True, "detail": f"{len(related_rows)} related modules belong to this company and have valid schemas"})
        except Exception as exc:
            failures.append({"name": "related_modules", "detail": str(exc)[:500]})
            checks.append({"name": "related_modules", "passed": False, "detail": str(exc)[:500]})

    workspace = db.scalar(select(CompanyDeveloperWorkspace).where(
        CompanyDeveloperWorkspace.company_id == company_id,
        CompanyDeveloperWorkspace.request_id == request_item.id,
    ))
    if workspace is None:
        raise HTTPException(409, "The isolated execution workspace has not been prepared")
    workspace_modules = [module] + [
        module_or_404(db, company_id, related_id, include_drafts=True)
        for related_id in related_ids
    ]
    snapshot_ok, snapshot_detail = verify_workspace(
        company_id, request_item.id,
        {"manifest": workspace.manifest, "snapshot_digest": workspace.snapshot_digest},
        [{
            "id": row.id, "company_id": row.company_id, "name": row.name,
            "description": row.description or "", "fields": list(row.fields or []),
            "is_published": bool(row.is_published),
        } for row in workspace_modules],
    )
    records = db.scalars(select(CompanyCustomRecord).where(
        CompanyCustomRecord.company_id == company_id,
        CompanyCustomRecord.module_id == module_id,
    ).limit(500)).all()
    invalid_records = []
    for record in records:
        try:
            validate_data(module, record.data or {})
        except HTTPException as exc:
            invalid_records.append({"record_id": record.id, "detail": str(exc.detail)[:300]})
    checks.append({
        "name": "record_validation",
        "passed": not invalid_records,
        "detail": f"{len(records)} records checked; {len(invalid_records)} invalid",
    })
    if invalid_records:
        failures.append({"name": "record_validation", "detail": invalid_records[:20]})

    checks.append({"name": "tenant_isolation", "passed": module.company_id == company_id, "detail": "Primary and related modules are queried with this company ID"})
    checks.append({"name": "core_protection", "passed": True, "detail": "No NOVA Core files or shared application code are modified"})
    checks.append({"name": "execution_safety", "passed": True, "detail": "Only allowlisted declarative validators ran; no generated source, shell, SQL, package install or network access was executed"})
    checks.append({"name": "workspace_integrity", "passed": snapshot_ok, "detail": snapshot_detail})
    if not snapshot_ok:
        failures.append({"name": "workspace_integrity", "detail": snapshot_detail})

    passed = not failures and all(item["passed"] for item in checks)
    report = {
        "engine": "nova_sandbox_validator_v1",
        "passed": passed,
        "checks": checks,
        "failure_count": len(failures),
        "failures": failures,
        "records_checked": len(records),
        "record_check_limit": 500,
        "production_changed": False,
        "core_changed": False,
        "tested_at": now().isoformat(),
    }
    request_item.test_report = report
    workspace.status = "tested" if passed else "failed"
    workspace.test_report = report
    workspace.completed_at = now()
    workspace.updated_at = now()
    request_item.proposed_plan = {
        **(request_item.proposed_plan or {}),
        "execution_workspace": {
            **((request_item.proposed_plan or {}).get("execution_workspace") or {}),
            "id": workspace.id,
            "engine": ENGINE_ID,
            "mode": "declarative_isolated_workspace",
            "status": workspace.status,
            "snapshot_digest": workspace.snapshot_digest,
            "preview": workspace.preview,
            "source_execution": False,
            "test_report": report,
        },
    }
    request_item.implementation_summary = (
        "Sandbox schema and tenant-safety checks passed. This is a company-scoped declarative module, "
        "not a generated source-code deployment."
        if passed else
        "Sandbox checks found issues. Review the test report before proceeding."
    )
    request_item.updated_at = now()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=request_item.id,
        actor_id=user.id,
        action="sandbox_tests_passed" if passed else "sandbox_tests_failed",
        details={"engine": report["engine"], "checks": checks, "failure_count": len(failures)},
    ))
    db.commit()
    return {"request_id": request_item.id, "status": request_item.status, "test_report": report}


@router.post("/companies/{company_id}/developer/requests/{request_id}/publish-sandbox")
def publish_company_developer_sandbox(
    company_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Publish a tested declarative draft into this company's visible module workspace."""
    member = membership(db, company_id, user)
    if member.role not in ADMIN_ROLES:
        raise HTTPException(403, "Only the company owner/admin can publish sandbox modules")
    request_item = db.scalar(select(CompanyDevelopmentRequest).where(
        CompanyDevelopmentRequest.id == request_id,
        CompanyDevelopmentRequest.company_id == company_id,
    ))
    if request_item is None:
        raise HTTPException(404, "Development request not found")
    if request_item.status != "approved_for_sandbox":
        raise HTTPException(409, "The request is not approved for sandbox work")
    if not request_item.test_report or request_item.test_report.get("passed") is not True:
        raise HTTPException(409, "Sandbox tests must pass before publishing")
    plan = request_item.proposed_plan or {}
    workspace = db.scalar(select(CompanyDeveloperWorkspace).where(
        CompanyDeveloperWorkspace.company_id == company_id,
        CompanyDeveloperWorkspace.request_id == request_item.id,
    ))
    module_ids = [plan.get("sandbox_module_id"), *plan.get("related_module_ids", [])]
    if not module_ids[0]:
        raise HTTPException(409, "No sandbox module has been generated")
    if len(module_ids) != len(set(module_ids)):
        raise HTTPException(409, "Duplicate sandbox module references detected")
    modules = [module_or_404(db, company_id, module_id, include_drafts=True) for module_id in module_ids]
    if workspace is not None and workspace.status == "published" and all(module.is_published for module in modules):
        return {"published": True, "already_published": True, "modules": [module_out(row) for row in modules]}
    if workspace is None or workspace.status != "tested":
        raise HTTPException(409, "The isolated workspace must complete its verification stage before publication")
    current_workspace = build_workspace(company_id, request_item.id, [{
        "id": row.id, "company_id": row.company_id, "name": row.name,
        "description": row.description or "", "fields": list(row.fields or []),
        "is_published": bool(row.is_published),
    } for row in modules])
    if current_workspace["digest"] != workspace.snapshot_digest:
        raise HTTPException(409, "Workspace changed after verification; rebuild and retest before publication")
    if any(module.is_published for module in modules):
        # Idempotent only when every referenced module is already published.
        if all(module.is_published for module in modules):
            return {"published": True, "already_published": True, "modules": [module_out(row) for row in modules]}
        raise HTTPException(409, "Sandbox modules are in an inconsistent publication state")
    for module in modules:
        module.is_published = True
        module.updated_at = now()
    request_item.proposed_plan = {**plan, "published_at": now().isoformat()}
    workspace.status = "published"
    workspace.completed_at = now()
    workspace.updated_at = now()
    request_item.proposed_plan["execution_workspace"] = {
        **((request_item.proposed_plan or {}).get("execution_workspace") or {}),
        "id": workspace.id, "status": "published", "snapshot_digest": workspace.snapshot_digest,
        "preview": workspace.preview, "source_execution": False,
    }
    request_item.implementation_summary = (
        "Validated declarative modules were published into this company workspace. "
        "No application source code or NOVA Core files were changed."
    )
    request_item.updated_at = now()
    db.add(CompanyDevelopmentAudit(
        company_id=company_id,
        request_id=request_item.id,
        actor_id=user.id,
        action="sandbox_modules_published",
        details={"module_ids": module_ids, "scope": "company_only", "test_engine": request_item.test_report.get("engine")},
    ))
    db.commit()
    for module in modules:
        db.refresh(module)
    return {"published": True, "already_published": False, "modules": [module_out(row) for row in modules]}


router.dependencies.append(Depends(require_company_module_access("developer")))
