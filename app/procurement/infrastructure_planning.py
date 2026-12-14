"""Company-scoped, read-only infrastructure planning workflow.

This module creates immutable planning records only. It never provisions cloud resources,
moves company data, changes production routing, or executes generated commands.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.infrastructure import CompanyInfrastructureProfile, _member, ADMIN_ROLES
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_write_permission

router = APIRouter(prefix="/procurement", tags=["NOVA Infrastructure Planning"])


def _now():
    return datetime.now(timezone.utc)


class CompanyInfrastructurePlan(Base):
    __tablename__ = "company_infrastructure_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    environment_name: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_key: Mapped[str] = mapped_column(String(60), nullable=False)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    plan_digest: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    plan_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planned", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class CompanyInfrastructurePlanAudit(Base):
    __tablename__ = "company_infrastructure_plan_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("company_infrastructure_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class InfrastructurePlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment_name: str = Field(default="production", min_length=2, max_length=80, pattern=r"^[A-Za-z0-9 _.-]+$")


def _canonical_digest(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _build_read_only_plan(company: Company, profile: CompanyInfrastructureProfile, environment_name: str) -> tuple[str, dict]:
    mode = profile.deployment_mode
    if mode == "cloud_hosted":
        provider_key = "nova_cloud_readiness"
        scope = "NOVA Cloud readiness checklist only; existing shared hosting is not converted into dedicated infrastructure."
        resources = [
            {"key": "application_runtime", "action": "review_existing", "stateful": False},
            {"key": "relational_database", "action": "review_tenant_isolation_and_backup", "stateful": True},
            {"key": "backup_target", "action": "verify_customer_export_and_encrypted_backup", "stateful": True},
            {"key": "observability", "action": "review_health_and_audit_coverage", "stateful": False},
        ]
    else:
        provider_key = "manual_private_cloud"
        scope = "Manual Private Cloud deployment preparation. No VM, network, database, storage or application is created."
        resources = [
            {"key": "application_runtime", "action": "prepare_compose_service_definition", "stateful": False},
            {"key": "relational_database", "action": "prepare_postgresql_configuration_review", "stateful": True},
            {"key": "object_storage", "action": "define_private_file_storage_requirement", "stateful": True},
            {"key": "network_boundary", "action": "prepare_tls_and_ingress_checklist", "stateful": False},
            {"key": "backup_target", "action": "verify_encrypted_backup_and_restore_plan", "stateful": True},
            {"key": "observability", "action": "prepare_health_monitoring_checklist", "stateful": False},
        ]
        if mode == "hybrid":
            scope += " Hybrid synchronization, automatic data placement and cross-cloud replication are explicitly excluded."
    plan = {
        "schema_version": 1,
        "company": {"id": company.id, "name": company.name},
        "environment": {"name": environment_name},
        "hosting": {
            "deployment_mode": mode,
            "region": profile.data_region,
            "data_classes": sorted(profile.data_classes or []),
            "backup_mode": profile.backup_mode,
            "encryption_mode": profile.encryption_mode,
        },
        "provider_key": provider_key,
        "adapter_mode": "read_only_plan",
        "scope": scope,
        "resources": resources,
        "cost_estimate": {
            "status": "not_available",
            "currency": company.currency or "AED",
            "one_time": None,
            "recurring_monthly": None,
            "notice": "No provider pricing has been queried. This plan authorizes no spending.",
        },
        "policy_checks": {
            "company_scope": "passed",
            "region_selected": bool(profile.data_region),
            "data_classes_selected": bool(profile.data_classes),
            "encryption_policy_selected": bool(profile.encryption_mode),
            "backup_policy_selected": bool(profile.backup_mode),
            "human_approval_required_before_any_apply": True,
            "tenant_migration_included": False,
            "hybrid_sync_enabled": False,
        },
        "limitations": [
            "Planning is read-only and does not call a cloud provider.",
            "Resource sizing and provider-specific pricing are not yet available.",
            "No customer data is exported, copied, migrated or synchronized.",
            "Any future apply operation requires a new implementation and separate approval of an exact immutable plan and cost ceiling.",
        ],
    }
    return provider_key, plan


def _plan_out(row: CompanyInfrastructurePlan):
    return {
        "id": row.id,
        "company_id": row.company_id,
        "environment_name": row.environment_name,
        "provider_key": row.provider_key,
        "region": row.region,
        "plan_digest": row.plan_digest,
        "plan": row.plan_json,
        "status": row.status,
        "expires_at": row.expires_at,
        "created_at": row.created_at,
    }


@router.post("/companies/{company_id}/infrastructure/plans")
def create_infrastructure_plan(
    company_id: str,
    payload: InfrastructurePlanInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES and not has_company_module_write_permission(db, company_id, "infrastructure"):
        raise HTTPException(status_code=403, detail="Only the company owner/admin can create infrastructure plans")
    company = db.get(Company, company_id)
    profile = db.scalar(select(CompanyInfrastructureProfile).where(
        CompanyInfrastructureProfile.company_id == company_id
    ))
    if profile is None:
        raise HTTPException(status_code=409, detail="Save company hosting preferences before creating a plan")
    provider_key, plan = _build_read_only_plan(company, profile, payload.environment_name.strip())
    digest = _canonical_digest(plan)
    row = CompanyInfrastructurePlan(
        company_id=company_id,
        created_by=user.id,
        environment_name=payload.environment_name.strip(),
        provider_key=provider_key,
        region=profile.data_region,
        plan_digest=digest,
        plan_json=plan,
        status="planned",
        expires_at=_now() + timedelta(days=7),
    )
    db.add(row)
    db.flush()
    db.add(CompanyInfrastructurePlanAudit(
        company_id=company_id,
        plan_id=row.id,
        actor_id=user.id,
        action="read_only_plan_created",
        details={"plan_digest": digest, "provider_key": provider_key, "environment_name": row.environment_name},
    ))
    db.commit()
    db.refresh(row)
    return _plan_out(row)


@router.get("/companies/{company_id}/infrastructure/plans")
def list_infrastructure_plans(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user)
    rows = db.scalars(
        select(CompanyInfrastructurePlan)
        .where(CompanyInfrastructurePlan.company_id == company_id)
        .order_by(CompanyInfrastructurePlan.created_at.desc())
        .limit(50)
    ).all()
    return [_plan_out(row) for row in rows]


@router.get("/companies/{company_id}/infrastructure/plans/{plan_id}")
def get_infrastructure_plan(
    company_id: str,
    plan_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _member(db, company_id, user)
    row = db.scalar(select(CompanyInfrastructurePlan).where(
        CompanyInfrastructurePlan.company_id == company_id,
        CompanyInfrastructurePlan.id == plan_id,
    ))
    if row is None:
        raise HTTPException(status_code=404, detail="Infrastructure plan not found")
    return _plan_out(row)


router.dependencies.append(Depends(require_company_module_access("infrastructure")))
