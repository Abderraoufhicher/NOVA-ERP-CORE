"""Approval-gated, company-scoped infrastructure execution preparation.

This first engine intentionally performs local deterministic validation and produces a
deployment checklist only. It does not call providers, execute shell/SQL, connect to a
customer host, create resources, move data, or incur costs.
"""
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, JSON, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.infrastructure import _member, ADMIN_ROLES
from app.procurement.infrastructure_planning import CompanyInfrastructurePlan, _canonical_digest
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_write_permission

router = APIRouter(prefix="/procurement", tags=["NOVA Infrastructure Execution"])

_ALLOWED_PROVIDER_ADAPTERS = {"manual_private_cloud"}
_ALLOWED_RESOURCE_ACTIONS = {
    "prepare_compose_service_definition",
    "prepare_postgresql_configuration_review",
    "define_private_file_storage_requirement",
    "prepare_tls_and_ingress_checklist",
    "verify_encrypted_backup_and_restore_plan",
    "prepare_health_monitoring_checklist",
}
_RESOURCE_CHECKS = {
    "application_runtime": "Review the NOVA API and frontend Compose service definitions.",
    "relational_database": "Review PostgreSQL version, private access, storage, backup and restore settings.",
    "object_storage": "Select private company-controlled object storage and access policy.",
    "network_boundary": "Review TLS termination, ingress restrictions and firewall policy.",
    "backup_target": "Verify encrypted backup destination, retention and a tested restore procedure.",
    "observability": "Configure health checks, monitoring and audit-log retention.",
}


def _now():
    return datetime.now(timezone.utc)


class CompanyInfrastructureExecution(Base):
    __tablename__ = "company_infrastructure_executions"
    __table_args__ = (UniqueConstraint("company_id", "plan_id", name="uq_company_infrastructure_execution_plan"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("company_infrastructure_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    plan_digest: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operation_key: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="awaiting_approval", index=True)
    approval_acknowledgement: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CompanyInfrastructureExecutionAudit(Base):
    __tablename__ = "company_infrastructure_execution_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id: Mapped[str] = mapped_column(ForeignKey("company_infrastructure_executions.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class ExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_digest: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    acknowledge_zero_spend: bool


def _out(row: CompanyInfrastructureExecution):
    return {
        "id": row.id,
        "company_id": row.company_id,
        "plan_id": row.plan_id,
        "requested_by": row.requested_by,
        "approved_by": row.approved_by,
        "plan_digest": row.plan_digest,
        "operation_key": row.operation_key,
        "status": row.status,
        "approval_acknowledgement": row.approval_acknowledgement,
        "result": row.result_json,
        "created_at": row.created_at,
        "approved_at": row.approved_at,
        "completed_at": row.completed_at,
    }


def _plan_for_company(db: Session, company_id: str, plan_id: str):
    plan = db.scalar(select(CompanyInfrastructurePlan).where(
        CompanyInfrastructurePlan.company_id == company_id,
        CompanyInfrastructurePlan.id == plan_id,
    ))
    if plan is None:
        raise HTTPException(status_code=404, detail="Infrastructure plan not found")
    expiry = plan.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= _now():
        raise HTTPException(status_code=409, detail="Infrastructure plan has expired; create a new plan")
    if _canonical_digest(plan.plan_json) != plan.plan_digest:
        raise HTTPException(status_code=409, detail="Plan integrity check failed; create a new plan")
    return plan


def _audit(db: Session, row: CompanyInfrastructureExecution, actor_id: int, action: str, details=None):
    db.add(CompanyInfrastructureExecutionAudit(
        company_id=row.company_id,
        execution_id=row.id,
        actor_id=actor_id,
        action=action,
        details=details or {},
    ))


@router.post("/companies/{company_id}/infrastructure/plans/{plan_id}/executions")
def request_infrastructure_execution(
    company_id: str,
    plan_id: str,
    payload: ExecutionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "infrastructure"):
        raise HTTPException(status_code=403, detail="Only the company admin can request infrastructure execution")
    if payload.acknowledge_zero_spend is not True:
        raise HTTPException(status_code=422, detail="This preparation workflow must explicitly acknowledge zero spending")
    plan = _plan_for_company(db, company_id, plan_id)
    if payload.plan_digest != plan.plan_digest:
        raise HTTPException(status_code=409, detail="Approved plan digest does not match the immutable plan")
    if plan.provider_key not in _ALLOWED_PROVIDER_ADAPTERS:
        raise HTTPException(status_code=409, detail="No execution adapter is enabled for this hosting plan")
    existing = db.scalar(select(CompanyInfrastructureExecution).where(
        CompanyInfrastructureExecution.company_id == company_id,
        CompanyInfrastructureExecution.plan_id == plan_id,
        CompanyInfrastructureExecution.status.in_(["awaiting_approval", "approved", "prepared"]),
    ))
    if existing:
        return _out(existing)
    row = CompanyInfrastructureExecution(
        company_id=company_id,
        plan_id=plan_id,
        requested_by=user.id,
        plan_digest=plan.plan_digest,
        operation_key="prepare_private_cloud_checklist",
        status="awaiting_approval",
    )
    db.add(row)
    db.flush()
    _audit(db, row, user.id, "execution_requested", {
        "plan_digest": plan.plan_digest,
        "operation_key": row.operation_key,
        "spend_ceiling": 0,
        "provider_calls": False,
    })
    db.commit()
    db.refresh(row)
    return _out(row)


@router.get("/companies/{company_id}/infrastructure/executions")
def list_infrastructure_executions(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user)
    rows = db.scalars(select(CompanyInfrastructureExecution).where(
        CompanyInfrastructureExecution.company_id == company_id
    ).order_by(CompanyInfrastructureExecution.created_at.desc()).limit(50)).all()
    return [_out(row) for row in rows]


@router.post("/companies/{company_id}/infrastructure/executions/{execution_id}/approve")
def approve_infrastructure_execution(
    company_id: str,
    execution_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "infrastructure"):
        raise HTTPException(status_code=403, detail="Only the company admin can approve infrastructure execution")
    row = db.scalar(select(CompanyInfrastructureExecution).where(
        CompanyInfrastructureExecution.company_id == company_id,
        CompanyInfrastructureExecution.id == execution_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Infrastructure execution not found")
    if row.requested_by == user.id:
        raise HTTPException(status_code=409, detail="A different company admin must approve this request")
    if row.status != "awaiting_approval":
        raise HTTPException(status_code=409, detail="Execution is not awaiting approval")
    plan = _plan_for_company(db, company_id, row.plan_id)
    if plan.plan_digest != row.plan_digest:
        raise HTTPException(status_code=409, detail="Plan changed; this approval request is invalid")
    row.approved_by = user.id
    row.approved_at = _now()
    row.approval_acknowledgement = {
        "plan_digest": row.plan_digest,
        "spend_ceiling": 0,
        "region": plan.region,
        "provider_key": plan.provider_key,
        "acknowledged_no_provider_calls": True,
        "acknowledged_no_data_migration": True,
    }
    row.status = "approved"
    _audit(db, row, user.id, "execution_approved", row.approval_acknowledgement)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/companies/{company_id}/infrastructure/executions/{execution_id}/run")
def run_infrastructure_preparation(
    company_id: str,
    execution_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "infrastructure"):
        raise HTTPException(status_code=403, detail="Only the company admin can run infrastructure preparation")
    row = db.scalar(select(CompanyInfrastructureExecution).where(
        CompanyInfrastructureExecution.company_id == company_id,
        CompanyInfrastructureExecution.id == execution_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Infrastructure execution not found")
    if row.status == "prepared":
        return _out(row)
    if row.status != "approved" or row.approved_by is None:
        raise HTTPException(status_code=409, detail="A separate company-admin approval is required before execution")
    plan = _plan_for_company(db, company_id, row.plan_id)
    if plan.plan_digest != row.plan_digest or row.approval_acknowledgement.get("plan_digest") != row.plan_digest:
        raise HTTPException(status_code=409, detail="Approved plan digest no longer matches")
    if row.approval_acknowledgement.get("spend_ceiling") != 0:
        raise HTTPException(status_code=409, detail="This engine only supports zero-spend preparation")
    resources = plan.plan_json.get("resources", [])
    checklist = []
    for resource in resources:
        key = resource.get("key")
        action = resource.get("action")
        if key not in _RESOURCE_CHECKS or action not in _ALLOWED_RESOURCE_ACTIONS:
            raise HTTPException(status_code=422, detail="Plan contains an unsupported resource or action")
        checklist.append({"resource": key, "check": _RESOURCE_CHECKS[key], "status": "pending"})
    if not checklist:
        raise HTTPException(status_code=422, detail="Plan has no supported preparation steps")
    row.result_json = {
        "adapter": "manual_private_cloud",
        "result_type": "deployment_preparation_checklist",
        "checklist": checklist,
        "remote_host_contacted": False,
        "provider_api_called": False,
        "shell_or_sql_executed": False,
        "resources_created_or_changed": False,
        "company_data_moved": False,
        "spend": 0,
        "next_step": "Company administrator reviews the checklist and performs any server-side deployment manually. Automated host execution is not enabled.",
    }
    row.status = "prepared"
    row.completed_at = _now()
    _audit(db, row, user.id, "preparation_completed", {
        "checklist_items": len(checklist),
        "remote_host_contacted": False,
        "spend": 0,
    })
    db.commit()
    db.refresh(row)
    return _out(row)


router.dependencies.append(Depends(require_company_module_access("infrastructure")))
