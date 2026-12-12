"""Company-scoped hosting preferences and a heartbeat-only infrastructure connector.

The connector stores only a hash of its one-time-issued bearer token and accepts a
strict read-only heartbeat schema. It cannot receive or execute remote commands.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import os
import secrets
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, JSON, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db, platform_access_context, set_company_context
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.security import get_current_user

router = APIRouter(prefix="/procurement", tags=["NOVA Infrastructure Manager"])
# Infrastructure posture (hosting mode, data region/classes, connector
# health) is sensitive operational metadata; batch-3 read-role policy
# applies. Previously almost every role incl. viewer/employee could read it.
READ_ROLES = {
    "company_admin", "company_admin_limited",
    "procurement_manager", "accounts_manager",
}
ADMIN_ROLES = {"company_admin"}
DATA_CLASSES = {
    "business_records", "employee_records", "financial_records",
    "supplier_records", "customer_records", "documents", "audit_logs",
}


def _now():
    return datetime.now(timezone.utc)


def _connector_token_ttl() -> timedelta:
    try:
        days = int(os.getenv("INFRASTRUCTURE_CONNECTOR_TOKEN_TTL_DAYS", "") or 365)
    except ValueError:
        days = 365
    return timedelta(days=days if days >= 1 else 365)


def _connector_expires_at(connector: "CompanyInfrastructureConnector") -> datetime:
    """Stored expiry, or created_at + TTL for connectors enrolled before expiry existed.

    Rotation re-issues the token and stamps a fresh expires_at, so the
    created_at fallback only governs never-rotated legacy connectors.
    """
    stored = connector.expires_at
    if stored is not None:
        return stored if stored.tzinfo is not None else stored.replace(tzinfo=timezone.utc)
    created = connector.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created + _connector_token_ttl()


def _connector_expired(connector: "CompanyInfrastructureConnector") -> bool:
    return _connector_expires_at(connector) <= _now()


class CompanyInfrastructureProfile(Base):
    __tablename__ = "company_infrastructure_profiles"
    __table_args__ = (UniqueConstraint("company_id", name="uq_company_infrastructure_profile"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    deployment_mode: Mapped[str] = mapped_column(String(40), nullable=False, default="cloud_hosted")
    data_region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    data_classes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    backup_mode: Mapped[str] = mapped_column(String(40), nullable=False, default="provider_managed")
    encryption_mode: Mapped[str] = mapped_column(String(40), nullable=False, default="provider_managed")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planning")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)


class CompanyInfrastructureAudit(Base):
    __tablename__ = "company_infrastructure_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("company_infrastructure_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class InfrastructureProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deployment_mode: Literal["cloud_hosted", "customer_hosted", "customer_managed_database", "hybrid"]
    data_region: str | None = Field(default=None, max_length=100)
    data_classes: list[str] = Field(default_factory=list, max_length=7)
    backup_mode: Literal["provider_managed", "customer_managed", "encrypted_daily", "hybrid"]
    encryption_mode: Literal["provider_managed", "customer_managed_key", "hybrid"]

def _member(db: Session, company_id: str, user: User):
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(status_code=404, detail="Company not found")
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True),
    ))
    if membership is None or membership.role not in READ_ROLES:
        raise HTTPException(status_code=403, detail="Active company membership is required")
    return membership


def _out(profile: CompanyInfrastructureProfile):
    return {
        "id": profile.id,
        "company_id": profile.company_id,
        "deployment_mode": profile.deployment_mode,
        "data_region": profile.data_region,
        "data_classes": list(profile.data_classes or []),
        "backup_mode": profile.backup_mode,
        "encryption_mode": profile.encryption_mode,
        "status": profile.status,
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


@router.get("/companies/{company_id}/infrastructure/profile")
def get_infrastructure_profile(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    profile = db.scalar(select(CompanyInfrastructureProfile).where(
        CompanyInfrastructureProfile.company_id == company_id
    ))
    if profile is None:
        return {"company_id": company_id, "configured": False, "status": "not_configured",
                "can_manage": membership.role in ADMIN_ROLES}
    return {"configured": True, "can_manage": membership.role in ADMIN_ROLES, **_out(profile)}


@router.put("/companies/{company_id}/infrastructure/profile")
def save_infrastructure_profile(
    company_id: str,
    payload: InfrastructureProfileInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="Only the company owner/admin can change infrastructure preferences")
    invalid_classes = sorted(set(payload.data_classes) - DATA_CLASSES)
    if invalid_classes or len(payload.data_classes) != len(set(payload.data_classes)):
        raise HTTPException(status_code=422, detail="Unsupported or duplicate data class")
    profile = db.scalar(select(CompanyInfrastructureProfile).where(
        CompanyInfrastructureProfile.company_id == company_id
    ))
    creating = profile is None
    if creating:
        profile = CompanyInfrastructureProfile(company_id=company_id, created_by=user.id, updated_by=user.id)
        db.add(profile)
        db.flush()
    previous = {
        "deployment_mode": profile.deployment_mode,
        "data_region": profile.data_region,
        "data_classes": list(profile.data_classes or []),
        "backup_mode": profile.backup_mode,
        "encryption_mode": profile.encryption_mode,
    }
    profile.deployment_mode = payload.deployment_mode
    profile.data_region = payload.data_region.strip() if payload.data_region else None
    profile.data_classes = payload.data_classes
    profile.backup_mode = payload.backup_mode
    profile.encryption_mode = payload.encryption_mode
    profile.updated_by = user.id
    profile.updated_at = _now()
    # This is a desired-state profile, not proof of a connected or deployed customer server.
    profile.status = "planning"
    db.add(CompanyInfrastructureAudit(
        company_id=company_id,
        profile_id=profile.id,
        actor_id=user.id,
        action="profile_created" if creating else "profile_updated",
        details={"previous": previous, "new": {
            "deployment_mode": profile.deployment_mode,
            "data_region": profile.data_region,
            "data_classes": list(profile.data_classes or []),
            "backup_mode": profile.backup_mode,
            "encryption_mode": profile.encryption_mode,
        }},
    ))
    db.commit()
    db.refresh(profile)
    return {"configured": True, **_out(profile),
            "notice": "Preferences saved only. No customer server has been connected or changed."}


class CompanyInfrastructureConnector(Base):
    __tablename__ = "company_infrastructure_connectors"
    __table_args__ = (UniqueConstraint("company_id", name="uq_company_infrastructure_connector"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    connector_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    health_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    backup_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    capabilities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Nullable for pre-expiry rows; effective expiry falls back to
    # created_at + TTL. Migration: add this column.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CompanyInfrastructureConnectorAudit(Base):
    __tablename__ = "company_infrastructure_connector_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    connector_id: Mapped[str] = mapped_column(ForeignKey("company_infrastructure_connectors.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class InfrastructureConnectorHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connector_version: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._+-]+$")
    health_status: Literal["healthy", "degraded", "unavailable"]
    backup_status: Literal["current", "missing", "failed", "unknown"]
    capabilities: list[Literal["api_health", "encrypted_backup_status"]] = Field(min_length=1, max_length=2)


def _connector_out(connector: CompanyInfrastructureConnector):
    return {
        "id": connector.id,
        "status": connector.status,
        "connector_version": connector.connector_version,
        "health_status": connector.health_status,
        "backup_status": connector.backup_status,
        "capabilities": list(connector.capabilities or []),
        "last_heartbeat_at": connector.last_heartbeat_at,
        "expires_at": _connector_expires_at(connector),
        "is_expired": _connector_expired(connector),
        "created_at": connector.created_at,
        "updated_at": connector.updated_at,
        "revoked_at": connector.revoked_at,
    }


@router.post("/companies/{company_id}/infrastructure/connector/enroll")
def enroll_infrastructure_connector(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="Only the company owner/admin can enroll an infrastructure connector")
    profile = db.scalar(select(CompanyInfrastructureProfile).where(
        CompanyInfrastructureProfile.company_id == company_id
    ))
    if profile is None or profile.deployment_mode not in {
        "customer_hosted", "hybrid"
    }:
        raise HTTPException(status_code=409, detail="Save a customer-managed or hybrid hosting preference before enrolling a connector")

    connector = db.scalar(select(CompanyInfrastructureConnector).where(
        CompanyInfrastructureConnector.company_id == company_id
    ))
    creating = connector is None
    raw_token = secrets.token_urlsafe(48)
    if creating:
        connector = CompanyInfrastructureConnector(
            company_id=company_id,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            status="active",
            expires_at=_now() + _connector_token_ttl(),
        )
        db.add(connector)
        db.flush()
    else:
        connector.token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        connector.status = "active"
        connector.connector_version = None
        connector.health_status = "unknown"
        connector.backup_status = "unknown"
        connector.capabilities = []
        connector.last_heartbeat_at = None
        connector.revoked_at = None
        connector.expires_at = _now() + _connector_token_ttl()
        connector.updated_at = _now()

    db.add(CompanyInfrastructureConnectorAudit(
        company_id=company_id,
        connector_id=connector.id,
        actor_id=user.id,
        action="enrolled" if creating else "rotated",
    ))
    db.commit()
    db.refresh(connector)
    return {
        "connector": _connector_out(connector),
        "token": raw_token,
        "notice": "Copy this token now. It is shown once and cannot be retrieved later. It grants heartbeat-only access; no remote commands are enabled.",
    }


@router.get("/companies/{company_id}/infrastructure/connector")
def get_infrastructure_connector(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    connector = db.scalar(select(CompanyInfrastructureConnector).where(
        CompanyInfrastructureConnector.company_id == company_id
    ))
    if connector is None:
        return {"configured": False, "status": "not_enrolled",
                "can_manage": membership.role in ADMIN_ROLES}
    return {"configured": True, "can_manage": membership.role in ADMIN_ROLES,
            **_connector_out(connector)}


@router.delete("/companies/{company_id}/infrastructure/connector")
def revoke_infrastructure_connector(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    membership = _member(db, company_id, user)
    if membership.role not in ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="Only the company owner/admin can revoke an infrastructure connector")
    connector = db.scalar(select(CompanyInfrastructureConnector).where(
        CompanyInfrastructureConnector.company_id == company_id
    ))
    if connector is None or connector.status != "active":
        raise HTTPException(status_code=404, detail="Active infrastructure connector not found")
    connector.status = "revoked"
    connector.token_hash = hashlib.sha256(secrets.token_bytes(48)).hexdigest()
    connector.revoked_at = _now()
    connector.updated_at = _now()
    db.add(CompanyInfrastructureConnectorAudit(
        company_id=company_id,
        connector_id=connector.id,
        actor_id=user.id,
        action="revoked",
    ))
    db.commit()
    db.refresh(connector)
    return {"revoked": True, "connector": _connector_out(connector)}


@router.post("/infrastructure/connector/heartbeat")
def infrastructure_connector_heartbeat(
    payload: InfrastructureConnectorHeartbeat,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Connector bearer token is required")
    raw_token = authorization[7:].strip()
    if len(raw_token) < 48 or len(raw_token) > 256:
        raise HTTPException(status_code=401, detail="Invalid connector credential")
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    # Credential lookup by token hash: company unknown until the row is
    # found. Narrow platform access around this single lookup only;
    # everything after runs under the connector's company context.
    with platform_access_context(
        db, justification="connector heartbeat: credential lookup by token hash"
    ):
        connector = db.scalar(select(CompanyInfrastructureConnector).where(
            CompanyInfrastructureConnector.token_hash == token_hash,
            CompanyInfrastructureConnector.status == "active",
        ))
    if connector is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked connector credential")
    if _connector_expired(connector):
        raise HTTPException(status_code=401, detail="Connector credential has expired; re-enroll the connector")
    set_company_context(db, connector.company_id)
    company = db.get(Company, connector.company_id)
    if company is None or not company.is_active:
        raise HTTPException(status_code=404, detail="Company not found")

    connector.connector_version = payload.connector_version
    connector.health_status = payload.health_status
    connector.backup_status = payload.backup_status
    connector.capabilities = sorted(set(payload.capabilities))
    connector.last_heartbeat_at = _now()
    connector.updated_at = _now()
    db.commit()
    return {"accepted": True, "health_status": connector.health_status, "backup_status": connector.backup_status}
