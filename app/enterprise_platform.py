"""Enterprise batch 8: platform independence + integrations groundwork.

Implemented here, all server-side and tenant-scoped:

* Duplicate-company prevention (normalized-name unique constraint on
  ``companies``; see app/procurement/models.py) with clear 409s from
  registration and direct creation.
* Company slug/subdomain identity: generation, reserved names,
  uniqueness (including retired slugs), host-header mapping helper,
  admin-only slug change with redirect history. Wildcard DNS/TLS for
  ``*.operation.nova.com`` is external configuration (see
  docs/ENTERPRISE-PLATFORM-INDEPENDENCE.md); routing enforcement is
  opt-in via COMPANY_SUBDOMAIN_ROUTING_ENABLED.
* Per-company infrastructure/developer configuration: hosting model
  (central / own_server / cloud_rented / akash), honest
  deployment/backup status (``unknown``/``not_configured`` until a real
  provider reports otherwise -- never fabricated), Akash SDL manifest
  generation and a cost-approval workflow record. Nothing is ever
  provisioned from here: provisioning needs the company's own funded
  Akash wallet and a provider lease (external, paid) and is refused
  with an explicit not-provisioned status.
* Company-to-platform support tickets, isolated per company. Platform
  support (owner or a delegated admin holding the ``support`` scope)
  sees tickets only -- this grants no access to company business data.
* Outlook/Gmail OAuth groundwork: connection records, authorization
  URL building when a client id is configured (503 ``not_configured``
  otherwise), disconnect/revoke records. Tokens are stored only as
  Fernet ciphertext under a dedicated secret; without that secret
  token storage is refused. No token exchange is performed.
* Data-portability export: admin-only, audit-logged JSON bundle of the
  company's own core entities plus an attachments manifest.
* Non-destructive suspension: status + is_active flip blocks member
  company access everywhere existing guards run, while login for
  support access and platform/support handling remain possible.

RLS: every new table carries company_id with composite tenant FKs and
the fail-closed tenant_isolation policy (migration ent20261213h).
Platform support reads cross-company only after owner/scope
authorization, via grant_platform_access with justification.
"""

import base64
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlencode
from uuid import uuid4

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from jose import JWTError, jwt
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    JSON, Numeric, String, Text, UniqueConstraint, select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.config import settings
from app.db import Base, get_db, grant_platform_access, platform_access_context
from app.enterprise_foundation import log_audit
from app.models import User
from app.platform_admin_models import PlatformAdminGrant
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier,
    is_valid_company_slug, normalize_company_name, slugify_company_name,
)
from app.security import get_current_user

company_router = APIRouter(
    prefix="/procurement/companies/{company_id}",
    tags=["Enterprise Platform"],
)
platform_router = APIRouter(prefix="/platform", tags=["Platform Support"])

ADMIN_ROLES = ("company_admin",)
HOSTING_MODELS = ("central", "own_server", "cloud_rented", "akash")
TICKET_STATUSES = ("open", "in_progress", "waiting_company", "resolved", "closed")
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
EMAIL_PROVIDERS = ("outlook", "gmail")

#: OAuth scopes requested per provider (least privilege: send + profile).
OAUTH_SCOPES = {
    "outlook": [
        "openid", "profile", "email", "offline_access",
        "https://graph.microsoft.com/Mail.Send",
        "https://graph.microsoft.com/User.Read",
    ],
    "gmail": [
        "openid", "email", "profile",
        "https://www.googleapis.com/auth/gmail.send",
    ],
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid4())


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class CompanySlugHistory(Base):
    """Retired slugs: redirect record + permanent anti-hijack reservation."""
    __tablename__ = "company_slug_history"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_slug_history_company_id"),
        UniqueConstraint("old_slug", name="uq_slug_history_old_slug"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    old_slug: Mapped[str] = mapped_column(String(63), nullable=False)
    new_slug: Mapped[str] = mapped_column(String(63), nullable=False)
    changed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)


class CompanyInfrastructureConfig(Base):
    """One row per company: chosen hosting model + honest status fields.

    ``config`` holds NON-SECRET settings only (region, instance size,
    provider name...); secret-looking keys are rejected at the API.
    deployment_status/backup_status stay ``not_configured``/``unknown``
    until a real provider integration reports facts.
    """
    __tablename__ = "company_infrastructure_configs"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_infra_config_company"),
        UniqueConstraint("company_id", "id", name="uq_infra_config_company_id"),
        CheckConstraint(
            "hosting_model IN ('central','own_server','cloud_rented','akash')",
            name="ck_infra_config_hosting_model"),
        CheckConstraint(
            "status IN ('not_configured','configured','provisioning',"
            "'active','suspended','error')",
            name="ck_infra_config_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    hosting_model: Mapped[str] = mapped_column(
        String(20), default="central", server_default="central", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="not_configured",
        server_default="not_configured", nullable=False)
    region: Mapped[str | None] = mapped_column(String(80))
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    deployment_status: Mapped[str] = mapped_column(
        String(30), default="not_configured",
        server_default="not_configured", nullable=False)
    backup_status: Mapped[str] = mapped_column(
        String(30), default="unknown", server_default="unknown", nullable=False)
    last_deployment_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_backup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class CompanyDeploymentRecord(Base):
    """Deployment/cost-approval workflow record (incl. Akash manifests).

    Status lifecycle: awaiting_cost_approval -> approved_not_provisioned
    | rejected. There is deliberately no code path to "provisioned":
    real provisioning is an external, paid operation by the company
    (own wallet/provider) and must be recorded by a future provider
    integration with evidence, never assumed here.
    """
    __tablename__ = "company_deployment_records"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_deployment_company_id"),
        CheckConstraint(
            "hosting_model IN ('central','own_server','cloud_rented','akash')",
            name="ck_deployment_hosting_model"),
        CheckConstraint(
            "status IN ('draft','awaiting_cost_approval',"
            "'approved_not_provisioned','rejected','not_configured')",
            name="ck_deployment_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    hosting_model: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default="awaiting_cost_approval", nullable=False)
    manifest_yaml: Mapped[str | None] = mapped_column(Text)
    estimated_cost_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    estimated_cost_currency: Mapped[str | None] = mapped_column(String(10))
    cost_approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cost_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_reference: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_support_ticket_company_id"),
        ForeignKeyConstraint(
            ["company_id", "created_by_user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_support_ticket_company_creator"),
        CheckConstraint(
            "status IN ('open','in_progress','waiting_company','resolved','closed')",
            name="ck_support_ticket_status"),
        CheckConstraint(
            "priority IN ('low','normal','high','urgent')",
            name="ck_support_ticket_priority"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    subject: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(40), default="general", server_default="general", nullable=False)
    priority: Mapped[str] = mapped_column(
        String(10), default="normal", server_default="normal", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open", nullable=False, index=True)
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    attachment_refs: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class SupportTicketMessage(Base):
    __tablename__ = "support_ticket_messages"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_support_message_company_id"),
        ForeignKeyConstraint(
            ["company_id", "ticket_id"],
            ["support_tickets.company_id", "support_tickets.id"],
            name="fk_support_message_company_ticket", ondelete="CASCADE"),
        CheckConstraint(
            "author_kind IN ('company','platform')",
            name="ck_support_message_author_kind"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    ticket_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    author_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_refs: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Platform-internal notes are never shown to the company.
    is_internal_note: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)


class CompanyEmailConnection(Base):
    """Outlook/Gmail OAuth connection record (one per provider/company).

    ``encrypted_token_blob`` is Fernet ciphertext only; plaintext tokens
    are never stored or returned. Status is honest: not_configured /
    pending_authorization / connected / disconnected / revoked /
    error. ``connected`` is set only after a real token exchange +
    storage, which this groundwork does not perform.
    """
    __tablename__ = "company_email_connections"
    __table_args__ = (
        UniqueConstraint("company_id", "provider",
                         name="uq_email_connection_company_provider"),
        UniqueConstraint("company_id", "id",
                         name="uq_email_connection_company_id"),
        CheckConstraint("provider IN ('outlook','gmail')",
                        name="ck_email_connection_provider"),
        CheckConstraint(
            "status IN ('not_configured','pending_authorization','connected',"
            "'disconnected','revoked','error')",
            name="ck_email_connection_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    account_email: Mapped[str | None] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(
        String(30), default="not_configured",
        server_default="not_configured", nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    encrypted_token_blob: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class CompanyExportJob(Base):
    __tablename__ = "company_export_jobs"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_export_job_company_id"),
        ForeignKeyConstraint(
            ["company_id", "requested_by_user_id"],
            ["company_memberships.company_id", "company_memberships.user_id"],
            name="fk_export_job_company_requester"),
        CheckConstraint(
            "status IN ('completed','failed')", name="ck_export_job_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    format: Mapped[str] = mapped_column(
        String(10), default="json", server_default="json", nullable=False)
    entity_counts: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    bundle_sha256: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Company identity: duplicates, slugs, host mapping, entitlement
# ---------------------------------------------------------------------------

def assert_company_name_available(
    db: Session, name: str, *, exclude_company_id: str | None = None,
) -> str:
    """409 when another company already owns this normalized name.

    The unique constraint is the concurrent-safe arbiter; this check
    exists to return a clear error before insert. Cross-tenant read is
    confined to an existence probe under platform access.
    """
    normalized = normalize_company_name(name)
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Company name must contain letters or digits")
    with platform_access_context(
            db, justification="duplicate-company existence probe"):
        query = select(Company.id).where(
            Company.normalized_name == normalized)
        if exclude_company_id:
            query = query.where(Company.id != exclude_company_id)
        existing = db.scalar(query)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A company with this name is already registered")
    return normalized


def _slug_taken(db: Session, slug: str, exclude_company_id=None) -> bool:
    with platform_access_context(
            db, justification="company slug uniqueness probe"):
        query = select(Company.id).where(Company.slug == slug)
        if exclude_company_id:
            query = query.where(Company.id != exclude_company_id)
        if db.scalar(query) is not None:
            return True
        # Retired slugs stay reserved forever (redirect anti-hijack).
        return db.scalar(select(CompanySlugHistory.id).where(
            CompanySlugHistory.old_slug == slug)) is not None


def allocate_company_slug(
    db: Session, name: str, *, exclude_company_id: str | None = None,
) -> str:
    """First free slug for a name: base, base-2, base-3, ..."""
    base = slugify_company_name(name) or "company"
    candidate, suffix = base, 2
    while _slug_taken(db, candidate, exclude_company_id):
        tail = f"-{suffix}"
        candidate = base[:63 - len(tail)].rstrip("-") + tail
        suffix += 1
    return candidate


def company_hostname(company: Company) -> str | None:
    if not company.slug:
        return None
    return f"{company.slug}.{settings.company_subdomain_base_domain}"


def parse_company_host(host: str | None, base_domain: str | None = None) -> str | None:
    """Slug from ``{slug}.{base}``; None for base/foreign/malformed hosts.

    Rejects ports confusion, multi-level subdomains, uppercase is
    folded, trailing dot tolerated (DNS-equivalent).
    """
    base = (base_domain or settings.company_subdomain_base_domain)
    base = base.strip().lower().rstrip(".")
    value = (host or "").strip().lower().rstrip(".")
    if ":" in value:
        value = value.rsplit(":", 1)[0]
    suffix = f".{base}"
    if not value.endswith(suffix):
        return None
    slug = value[: -len(suffix)]
    if not slug or "." in slug or not is_valid_company_slug(slug):
        return None
    return slug


def assert_host_matches_company(request: Request, company: Company) -> None:
    """Host-header guard, active only when subdomain routing is enabled.

    When enabled, a company-scoped request must arrive on that
    company's own subdomain: unknown slugs, the bare base domain, and
    another company's subdomain are all rejected (403), so a leaked
    session/URL cannot be replayed across tenant hostnames.
    """
    if not settings.company_subdomain_routing_enabled:
        return
    slug = parse_company_host(request.headers.get("host"))
    if slug is None or slug != company.slug:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request host does not match this company's subdomain")


def assert_company_entitled(company: Company, *, allow_suspended=False) -> None:
    """Entitlement gate: suspended companies get no member access.

    Pending companies stay indistinguishable from missing (404), as
    with require_membership. Support paths pass allow_suspended=True.
    """
    if company.status == "suspended":
        if not allow_suspended:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This company is suspended. Contact NOVA support "
                       "through a support ticket.")
        return
    if not company.is_active or company.status != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")


def require_company_member(
    db: Session, company_id: str, user: User, *,
    allowed_roles: tuple[str, ...] | None = None,
    allow_suspended: bool = False,
) -> tuple[Company, CompanyMembership]:
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    assert_company_entitled(company, allow_suspended=allow_suspended)
    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user.id,
        CompanyMembership.is_active.is_(True)))
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not an active member of this company")
    if allowed_roles is not None and membership.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{membership.role}' may not perform this action")
    return company, membership


def is_platform_owner(user: User) -> bool:
    owner = (settings.nova_platform_owner_email or "").strip().lower()
    return bool(owner and (user.email or "").strip().lower() == owner)


def require_platform_support(db: Session, user: User) -> User:
    """Owner, or delegated platform admin holding the ``support`` scope.

    Grants platform access for ticket queries only; it confers no
    company membership and no access to company business data.
    """
    if not is_platform_owner(user):
        grant = db.scalar(select(PlatformAdminGrant).where(
            PlatformAdminGrant.user_id == user.id,
            PlatformAdminGrant.is_active.is_(True)))
        if grant is None or "support" not in (grant.scopes or []):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Platform support access required")
    grant_platform_access(
        db, justification="platform support authorized (owner/support scope)")
    return user


def require_platform_owner(db: Session, user: User) -> User:
    if not is_platform_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform owner access required")
    grant_platform_access(
        db, justification="platform owner authorized (enterprise platform)")
    return user


# ---------------------------------------------------------------------------
# Akash SDL manifest generation (no provisioning, no payment)
# ---------------------------------------------------------------------------

def generate_akash_sdl(
    *, slug: str, image: str, cpu_units: float = 1.0,
    memory_mib: int = 1024, storage_mib: int = 5120,
    price_uact: int = 1000, port: int = 8000,
) -> str:
    """Akash SDL (v2.0) template for a company instance.

    Shape follows the official Akash SDL reference: services /
    profiles.compute / profiles.placement pricing in uact (ACT, the
    USD-pegged compute credit escrow is funded in) / deployment.
    Secrets are referenced as env placeholders the company fills from
    its own wallet-side tooling; no secret value is embedded.
    """
    if not re.fullmatch(r"[A-Za-z0-9._\-/:@]+", image or ""):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid container image reference")
    cpu = max(0.1, min(float(cpu_units), 64.0))
    memory_mib = max(128, min(int(memory_mib), 262144))
    storage_mib = max(128, min(int(storage_mib), 1048576))
    price_uact = max(1, min(int(price_uact), 10_000_000))
    return f"""---
# NOVA ERP company instance for "{slug}" -- Akash SDL v2.0 template.
# Generated by NOVA; NOT deployed. Provisioning requires the company's
# own funded Akash wallet (AKT for gas, ACT escrow for compute), a
# provider bid/lease, and manifest submission via provider-services
# or Akash Console. See docs/ENTERPRISE-PLATFORM-INDEPENDENCE.md.
version: "2.0"

services:
  web:
    image: {image}
    env:
      - NOVA_COMPANY_SLUG={slug}
      # Fill from the company's own secret store at deploy time.
      - SECRET_KEY=${{SECRET_KEY}}
      - DATABASE_URL=${{DATABASE_URL}}
    expose:
      - port: {port}
        as: 80
        to:
          - global: true

profiles:
  compute:
    web:
      resources:
        cpu:
          units: {cpu}
        memory:
          size: {memory_mib}Mi
        storage:
          - size: {storage_mib}Mi
  placement:
    akash:
      pricing:
        web:
          denom: uact
          amount: {price_uact}

deployment:
  web:
    akash:
      profile: web
      count: 1
"""


# ---------------------------------------------------------------------------
# OAuth token encryption (dedicated secret; refuse when unconfigured)
# ---------------------------------------------------------------------------

def _integration_fernet() -> Fernet | None:
    secret = (
        settings.integration_token_encryption_secret
        or os.getenv("INTEGRATION_TOKEN_ENCRYPTION_SECRET", "")
    ).strip()
    if len(secret) < 32:
        return None
    derived = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=b"nova-erp",
        info=b"nova-erp:integration-token-encryption:v1",
    ).derive(secret.encode())
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_integration_token(plaintext: str) -> str:
    fernet = _integration_fernet()
    if fernet is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="not_configured: INTEGRATION_TOKEN_ENCRYPTION_SECRET "
                   "is not set; refusing to store OAuth tokens")
    return fernet.encrypt(plaintext.encode()).decode()


def decrypt_integration_token(ciphertext: str) -> str:
    fernet = _integration_fernet()
    if fernet is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="not_configured: INTEGRATION_TOKEN_ENCRYPTION_SECRET "
                   "is not set")
    return fernet.decrypt(ciphertext.encode()).decode()


def oauth_client_config(provider: str) -> dict | None:
    """Configured OAuth client for a provider, or None (not_configured)."""
    if provider == "outlook":
        client_id = settings.outlook_oauth_client_id or settings.ms_graph_client_id
        secret = settings.outlook_oauth_client_secret or settings.ms_graph_client_secret
        redirect = settings.outlook_oauth_redirect_uri
        tenant = settings.outlook_oauth_tenant_id or settings.ms_graph_tenant_id or "common"
        if not client_id or not redirect:
            return None
        return {
            "client_id": client_id, "client_secret": secret,
            "redirect_uri": redirect,
            "authorize_url":
                f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
        }
    if provider == "gmail":
        if not settings.gmail_oauth_client_id or not settings.gmail_oauth_redirect_uri:
            return None
        return {
            "client_id": settings.gmail_oauth_client_id,
            "client_secret": settings.gmail_oauth_client_secret,
            "redirect_uri": settings.gmail_oauth_redirect_uri,
            "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        }
    return None


def build_oauth_authorize_url(
    provider: str, *, company_id: str, user_id: int,
) -> str:
    """Authorization URL with a signed, expiring, tenant-bound state.

    Raises 503 not_configured when no client id/redirect is set --
    the honest state until the operator registers the OAuth app.
    """
    config = oauth_client_config(provider)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"not_configured: {provider} OAuth client is not "
                   "configured on this deployment")
    state = jwt.encode(
        {
            "sub": str(user_id), "company_id": company_id,
            "provider": provider, "purpose": "email_oauth_state",
            "exp": _utcnow() + timedelta(minutes=10),
            "jti": _new_id(),
        },
        settings.secret_key, algorithm="HS256")
    params = {
        "client_id": config["client_id"],
        "response_type": "code",
        "redirect_uri": config["redirect_uri"],
        "scope": " ".join(OAUTH_SCOPES[provider]),
        "state": state,
    }
    if provider == "gmail":
        params["access_type"] = "offline"
        params["prompt"] = "consent"
    else:
        params["response_mode"] = "query"
    return f"{config['authorize_url']}?{urlencode(params)}"


def verify_oauth_state(state: str, *, provider: str, company_id: str,
                       user_id: int) -> None:
    try:
        payload = jwt.decode(state, settings.secret_key, algorithms=["HS256"])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state")
    if (payload.get("purpose") != "email_oauth_state"
            or payload.get("provider") != provider
            or payload.get("company_id") != company_id
            or payload.get("sub") != str(user_id)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OAuth state does not match this company/provider/user")


# ---------------------------------------------------------------------------
# Company identity + developer section
# ---------------------------------------------------------------------------

class SlugChangeRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=63)

    @field_validator("slug")
    @classmethod
    def clean_slug(cls, value: str) -> str:
        return value.strip().lower()


def _identity_out(company: Company) -> dict:
    return {
        "company_id": company.id,
        "name": company.name,
        "slug": company.slug,
        "hostname": company_hostname(company),
        "status": company.status,
        "subdomain_routing_enabled":
            settings.company_subdomain_routing_enabled,
        "dns_tls_status": "external_configuration_required",
    }


@company_router.get("/platform/identity")
def get_company_identity(
    company_id: str, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    company, _ = require_company_member(db, company_id, user)
    assert_host_matches_company(request, company)
    return _identity_out(company)


@company_router.put("/platform/slug")
def change_company_slug(
    company_id: str, data: SlugChangeRequest, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Admin-only slug change; old slug is retired into history."""
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    new_slug = data.slug
    if not is_valid_company_slug(new_slug):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Slug must be lowercase letters/digits/hyphens, "
                   "not start/end with a hyphen, and not be reserved")
    if new_slug == company.slug:
        return _identity_out(company)
    if _slug_taken(db, new_slug, exclude_company_id=company.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This slug is already in use or retired")
    old_slug = company.slug
    if old_slug:
        db.add(CompanySlugHistory(
            company_id=company.id, old_slug=old_slug, new_slug=new_slug,
            changed_by_user_id=user.id))
    company.slug = new_slug
    log_audit(db, company_id=company.id, module="administration",
              action="company_slug_changed", actor_user_id=user.id,
              actor_role=membership.role, record_type="company",
              record_id=company.id,
              before_state={"slug": old_slug},
              after_state={"slug": new_slug})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This slug is already in use or retired")
    db.refresh(company)
    result = _identity_out(company)
    result["redirect_from"] = (
        f"{old_slug}.{settings.company_subdomain_base_domain}"
        if old_slug else None)
    return result


_SECRET_KEY_RE = re.compile(
    r"(secret|password|passwd|token|api[_-]?key|private|credential|"
    r"mnemonic|seed|wallet)", re.IGNORECASE)


def _reject_secret_config(config: dict) -> None:
    for key, value in (config or {}).items():
        if _SECRET_KEY_RE.search(str(key)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"config key '{key}' looks like a secret; "
                       "infrastructure config stores non-secret values only")
        if isinstance(value, dict):
            _reject_secret_config(value)


def _infra_config(db: Session, company_id: str) -> CompanyInfrastructureConfig:
    row = db.scalar(select(CompanyInfrastructureConfig).where(
        CompanyInfrastructureConfig.company_id == company_id))
    if row is None:
        row = CompanyInfrastructureConfig(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def _infra_out(row: CompanyInfrastructureConfig) -> dict:
    return {
        "hosting_model": row.hosting_model,
        "status": row.status,
        "region": row.region,
        "config": row.config or {},
        "deployment_status": row.deployment_status,
        "backup_status": row.backup_status,
        "last_deployment_at": _iso(row.last_deployment_at),
        "last_backup_at": _iso(row.last_backup_at),
        "updated_at": _iso(row.updated_at),
    }


def _deployment_out(row: CompanyDeploymentRecord) -> dict:
    return {
        "id": row.id,
        "hosting_model": row.hosting_model,
        "status": row.status,
        "manifest_yaml": row.manifest_yaml,
        "estimated_cost_amount": (
            str(row.estimated_cost_amount)
            if row.estimated_cost_amount is not None else None),
        "estimated_cost_currency": row.estimated_cost_currency,
        "cost_approved_by_user_id": row.cost_approved_by_user_id,
        "cost_approved_at": _iso(row.cost_approved_at),
        "provider_reference": row.provider_reference,
        "provisioned": False,
        "notes": row.notes,
        "created_at": _iso(row.created_at),
    }


@company_router.get("/platform/developer")
def get_developer_section(
    company_id: str, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Owner/admin-only developer section: honest infra status."""
    company, _ = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    row = _infra_config(db, company.id)
    deployments = db.scalars(
        select(CompanyDeploymentRecord)
        .where(CompanyDeploymentRecord.company_id == company.id)
        .order_by(CompanyDeploymentRecord.created_at.desc())
        .limit(50)).all()
    db.commit()
    return {
        "identity": _identity_out(company),
        "infrastructure": _infra_out(row),
        "deployment_history": [_deployment_out(d) for d in deployments],
        "external_configuration_required": [
            "wildcard DNS + TLS for "
            f"*.{settings.company_subdomain_base_domain}",
            "Akash: company-funded wallet (AKT gas + ACT escrow), "
            "provider bid/lease, manifest submission",
            "own_server/cloud_rented: provider account + credentials "
            "held by the company, deployment pipeline",
            "backups: provider backup schedule + restore test evidence",
        ],
    }


class InfrastructureUpdateRequest(BaseModel):
    hosting_model: str
    region: str | None = Field(default=None, max_length=80)
    config: dict = Field(default_factory=dict)

    @field_validator("hosting_model")
    @classmethod
    def check_model(cls, value: str) -> str:
        if value not in HOSTING_MODELS:
            raise ValueError(f"hosting_model must be one of {HOSTING_MODELS}")
        return value


@company_router.put("/platform/developer/infrastructure")
def update_infrastructure(
    company_id: str, data: InfrastructureUpdateRequest, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    _reject_secret_config(data.config)
    row = _infra_config(db, company.id)
    before = _infra_out(row)
    row.hosting_model = data.hosting_model
    row.region = data.region
    row.config = data.config
    # Choosing a model configures intent only; nothing is provisioned
    # and deployment/backup status remain honestly unknown.
    row.status = "configured" if data.hosting_model != "central" else "active"
    if data.hosting_model != "central":
        row.deployment_status = "not_configured"
    row.updated_by_user_id = user.id
    log_audit(db, company_id=company.id, module="administration",
              action="infrastructure_config_updated",
              actor_user_id=user.id, actor_role=membership.role,
              record_type="company_infrastructure_config",
              record_id=row.id, before_state=before,
              after_state=_infra_out(row))
    db.commit()
    db.refresh(row)
    return _infra_out(row)


class AkashManifestRequest(BaseModel):
    image: str = Field(min_length=3, max_length=300)
    cpu_units: float = Field(default=1.0, gt=0, le=64)
    memory_mib: int = Field(default=1024, ge=128, le=262144)
    storage_mib: int = Field(default=5120, ge=128, le=1048576)
    price_uact: int = Field(default=1000, ge=1, le=10_000_000)
    estimated_cost_amount: Decimal | None = Field(default=None, ge=0)
    estimated_cost_currency: str | None = Field(default="ACT", max_length=10)


@company_router.post("/platform/developer/akash-manifest",
                     status_code=status.HTTP_201_CREATED)
def create_akash_manifest(
    company_id: str, data: AkashManifestRequest, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Generate an SDL manifest + cost-approval record. Never deploys."""
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    if not company.slug:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Company has no slug yet; set one before generating "
                   "a deployment manifest")
    manifest = generate_akash_sdl(
        slug=company.slug, image=data.image, cpu_units=data.cpu_units,
        memory_mib=data.memory_mib, storage_mib=data.storage_mib,
        price_uact=data.price_uact)
    record = CompanyDeploymentRecord(
        company_id=company.id, hosting_model="akash",
        status="awaiting_cost_approval", manifest_yaml=manifest,
        estimated_cost_amount=data.estimated_cost_amount,
        estimated_cost_currency=data.estimated_cost_currency,
        notes="Manifest generated only. Provisioning requires the "
              "company's funded Akash wallet and a provider lease; "
              "no paid provisioning was performed.",
        created_by_user_id=user.id)
    db.add(record)
    log_audit(db, company_id=company.id, module="administration",
              action="akash_manifest_generated", actor_user_id=user.id,
              actor_role=membership.role,
              record_type="company_deployment_record",
              after_state={"hosting_model": "akash",
                           "status": "awaiting_cost_approval"})
    db.commit()
    db.refresh(record)
    return _deployment_out(record)


class CostDecisionRequest(BaseModel):
    approve: bool
    notes: str | None = Field(default=None, max_length=1000)


@company_router.post(
    "/platform/developer/deployments/{deployment_id}/cost-decision")
def decide_deployment_cost(
    company_id: str, deployment_id: str, data: CostDecisionRequest,
    request: Request, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Explicit company-admin cost approval. Approval != provisioning."""
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    record = db.scalar(select(CompanyDeploymentRecord).where(
        CompanyDeploymentRecord.id == deployment_id,
        CompanyDeploymentRecord.company_id == company.id))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deployment record not found")
    if record.status != "awaiting_cost_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Deployment is '{record.status}', not awaiting "
                   "cost approval")
    if data.approve:
        record.status = "approved_not_provisioned"
        record.cost_approved_by_user_id = user.id
        record.cost_approved_at = _utcnow()
        record.notes = (
            (record.notes or "") + " Cost approved by company admin; "
            "still NOT provisioned -- external wallet/provider steps "
            "remain.").strip()
    else:
        record.status = "rejected"
    if data.notes:
        record.notes = ((record.notes or "") + f" {data.notes}").strip()
    log_audit(db, company_id=company.id, module="administration",
              action="deployment_cost_decision", actor_user_id=user.id,
              actor_role=membership.role,
              record_type="company_deployment_record",
              record_id=record.id,
              after_state={"status": record.status,
                           "provisioned": False})
    db.commit()
    db.refresh(record)
    return _deployment_out(record)


# ---------------------------------------------------------------------------
# Support tickets (company side + platform side)
# ---------------------------------------------------------------------------

def _clean_attachment_refs(refs: list[str]) -> list[str]:
    cleaned = []
    for ref in refs or []:
        ref = str(ref).strip()
        if not ref or len(ref) > 500 or ".." in ref or ref.startswith("/"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Attachment references must be opaque storage "
                       "references, not filesystem paths")
        cleaned.append(ref)
    return cleaned[:20]


class TicketCreateRequest(BaseModel):
    subject: str = Field(min_length=3, max_length=250)
    description: str = Field(min_length=3, max_length=10000)
    category: str = Field(default="general", max_length=40)
    priority: str = "normal"
    attachment_refs: list[str] = Field(default_factory=list)

    @field_validator("priority")
    @classmethod
    def check_priority(cls, value: str) -> str:
        if value not in TICKET_PRIORITIES:
            raise ValueError(f"priority must be one of {TICKET_PRIORITIES}")
        return value


class TicketMessageRequest(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    attachment_refs: list[str] = Field(default_factory=list)
    is_internal_note: bool = False


def _ticket_out(ticket: SupportTicket, *, include_company=False) -> dict:
    result = {
        "id": ticket.id,
        "subject": ticket.subject,
        "description": ticket.description,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "created_by_user_id": ticket.created_by_user_id,
        "assigned_to_user_id": ticket.assigned_to_user_id,
        "attachment_refs": ticket.attachment_refs or [],
        "created_at": _iso(ticket.created_at),
        "updated_at": _iso(ticket.updated_at),
        "closed_at": _iso(ticket.closed_at),
    }
    if include_company:
        result["company_id"] = ticket.company_id
    return result


def _message_out(message: SupportTicketMessage) -> dict:
    return {
        "id": message.id,
        "ticket_id": message.ticket_id,
        "author_user_id": message.author_user_id,
        "author_kind": message.author_kind,
        "body": message.body,
        "attachment_refs": message.attachment_refs or [],
        "is_internal_note": message.is_internal_note,
        "created_at": _iso(message.created_at),
    }


def _company_ticket(db, company_id, ticket_id) -> SupportTicket:
    ticket = db.scalar(select(SupportTicket).where(
        SupportTicket.id == ticket_id,
        SupportTicket.company_id == company_id))
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support ticket not found")
    return ticket


@company_router.post("/support/tickets", status_code=status.HTTP_201_CREATED)
def create_support_ticket(
    company_id: str, data: TicketCreateRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    # Suspended companies keep support access (appeal path); pending
    # companies do not exist yet for this purpose.
    company, _ = require_company_member(db, company_id, user,
                                        allow_suspended=True)
    ticket = SupportTicket(
        company_id=company.id, created_by_user_id=user.id,
        subject=data.subject.strip(), description=data.description.strip(),
        category=data.category.strip() or "general",
        priority=data.priority,
        attachment_refs=_clean_attachment_refs(data.attachment_refs))
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return _ticket_out(ticket)


@company_router.get("/support/tickets")
def list_company_tickets(
    company_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company, _ = require_company_member(db, company_id, user,
                                        allow_suspended=True)
    tickets = db.scalars(
        select(SupportTicket)
        .where(SupportTicket.company_id == company.id)
        .order_by(SupportTicket.created_at.desc()).limit(200)).all()
    return [_ticket_out(t) for t in tickets]


@company_router.get("/support/tickets/{ticket_id}")
def get_company_ticket(
    company_id: str, ticket_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company, _ = require_company_member(db, company_id, user,
                                        allow_suspended=True)
    ticket = _company_ticket(db, company.id, ticket_id)
    messages = db.scalars(
        select(SupportTicketMessage)
        .where(SupportTicketMessage.company_id == company.id,
               SupportTicketMessage.ticket_id == ticket.id,
               SupportTicketMessage.is_internal_note.is_(False))
        .order_by(SupportTicketMessage.created_at)).all()
    result = _ticket_out(ticket)
    result["messages"] = [_message_out(m) for m in messages]
    return result


@company_router.post("/support/tickets/{ticket_id}/messages",
                     status_code=status.HTTP_201_CREATED)
def reply_company_ticket(
    company_id: str, ticket_id: str, data: TicketMessageRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    company, _ = require_company_member(db, company_id, user,
                                        allow_suspended=True)
    ticket = _company_ticket(db, company.id, ticket_id)
    if ticket.status == "closed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket is closed")
    message = SupportTicketMessage(
        company_id=company.id, ticket_id=ticket.id,
        author_user_id=user.id, author_kind="company",
        body=data.body.strip(),
        attachment_refs=_clean_attachment_refs(data.attachment_refs),
        is_internal_note=False)
    db.add(message)
    if ticket.status == "waiting_company":
        ticket.status = "in_progress"
    ticket.updated_at = _utcnow()
    db.commit()
    db.refresh(message)
    return _message_out(message)


@company_router.post("/support/tickets/{ticket_id}/close")
def close_company_ticket(
    company_id: str, ticket_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company, membership = require_company_member(
        db, company_id, user, allow_suspended=True)
    ticket = _company_ticket(db, company.id, ticket_id)
    if (ticket.created_by_user_id != user.id
            and membership.role not in ADMIN_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the ticket creator or a company admin may close it")
    ticket.status = "closed"
    ticket.closed_at = _utcnow()
    db.commit()
    return _ticket_out(ticket)


class PlatformTicketUpdateRequest(BaseModel):
    status: str | None = None
    priority: str | None = None
    assigned_to_user_id: int | None = None

    @field_validator("status")
    @classmethod
    def check_status(cls, value):
        if value is not None and value not in TICKET_STATUSES:
            raise ValueError(f"status must be one of {TICKET_STATUSES}")
        return value

    @field_validator("priority")
    @classmethod
    def check_priority(cls, value):
        if value is not None and value not in TICKET_PRIORITIES:
            raise ValueError(f"priority must be one of {TICKET_PRIORITIES}")
        return value


def _platform_ticket(db, ticket_id) -> SupportTicket:
    ticket = db.scalar(select(SupportTicket).where(
        SupportTicket.id == ticket_id))
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support ticket not found")
    return ticket


@platform_router.get("/support/tickets")
def list_platform_tickets(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    require_platform_support(db, user)
    query = select(SupportTicket).order_by(
        SupportTicket.created_at.desc()).limit(500)
    if status_filter:
        if status_filter not in TICKET_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"status must be one of {TICKET_STATUSES}")
        query = query.where(SupportTicket.status == status_filter)
    return [_ticket_out(t, include_company=True)
            for t in db.scalars(query).all()]


@platform_router.get("/support/tickets/{ticket_id}")
def get_platform_ticket(
    ticket_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_platform_support(db, user)
    ticket = _platform_ticket(db, ticket_id)
    messages = db.scalars(
        select(SupportTicketMessage)
        .where(SupportTicketMessage.ticket_id == ticket.id)
        .order_by(SupportTicketMessage.created_at)).all()
    result = _ticket_out(ticket, include_company=True)
    result["messages"] = [_message_out(m) for m in messages]
    return result


@platform_router.patch("/support/tickets/{ticket_id}")
def update_platform_ticket(
    ticket_id: str, data: PlatformTicketUpdateRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    require_platform_support(db, user)
    ticket = _platform_ticket(db, ticket_id)
    if data.status is not None:
        ticket.status = data.status
        ticket.closed_at = _utcnow() if data.status == "closed" else None
    if data.priority is not None:
        ticket.priority = data.priority
    if data.assigned_to_user_id is not None:
        assignee = db.get(User, data.assigned_to_user_id)
        if assignee is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Assignee user not found")
        # Assignees must themselves be platform support (owner or
        # support-scoped delegate), never an arbitrary company user.
        grant = db.scalar(select(PlatformAdminGrant).where(
            PlatformAdminGrant.user_id == assignee.id,
            PlatformAdminGrant.is_active.is_(True)))
        if not is_platform_owner(assignee) and (
                grant is None or "support" not in (grant.scopes or [])):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Assignee must hold platform support access")
        ticket.assigned_to_user_id = data.assigned_to_user_id
    ticket.updated_at = _utcnow()
    db.commit()
    return _ticket_out(ticket, include_company=True)


@platform_router.post("/support/tickets/{ticket_id}/messages",
                      status_code=status.HTTP_201_CREATED)
def reply_platform_ticket(
    ticket_id: str, data: TicketMessageRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    require_platform_support(db, user)
    ticket = _platform_ticket(db, ticket_id)
    if ticket.status == "closed" and not data.is_internal_note:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket is closed")
    message = SupportTicketMessage(
        company_id=ticket.company_id, ticket_id=ticket.id,
        author_user_id=user.id, author_kind="platform",
        body=data.body.strip(),
        attachment_refs=_clean_attachment_refs(data.attachment_refs),
        is_internal_note=data.is_internal_note)
    db.add(message)
    if not data.is_internal_note and ticket.status in ("open", "in_progress"):
        ticket.status = "waiting_company"
    ticket.updated_at = _utcnow()
    db.commit()
    db.refresh(message)
    return _message_out(message)


# ---------------------------------------------------------------------------
# Email integrations (Outlook / Gmail OAuth groundwork)
# ---------------------------------------------------------------------------

def _check_provider(provider: str) -> str:
    if provider not in EMAIL_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unknown email provider")
    return provider


def _email_connection(db, company_id, provider) -> CompanyEmailConnection:
    row = db.scalar(select(CompanyEmailConnection).where(
        CompanyEmailConnection.company_id == company_id,
        CompanyEmailConnection.provider == provider))
    if row is None:
        row = CompanyEmailConnection(
            company_id=company_id, provider=provider,
            scopes=OAUTH_SCOPES[provider])
        db.add(row)
        db.flush()
    return row


def _email_connection_out(row: CompanyEmailConnection) -> dict:
    # Never returns token material (ciphertext included) or secrets.
    return {
        "provider": row.provider,
        "account_email": row.account_email,
        "status": row.status,
        "scopes": row.scopes or [],
        "oauth_client_configured": oauth_client_config(row.provider) is not None,
        "token_storage_configured": _integration_fernet() is not None,
        "has_stored_token": bool(row.encrypted_token_blob),
        "token_expires_at": _iso(row.token_expires_at),
        "disconnected_at": _iso(row.disconnected_at),
        "last_error": row.last_error,
        "updated_at": _iso(row.updated_at),
    }


@company_router.get("/integrations/email")
def list_email_connections(
    company_id: str, request: Request, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company, _ = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    rows = [_email_connection(db, company.id, provider)
            for provider in EMAIL_PROVIDERS]
    db.commit()
    return [_email_connection_out(row) for row in rows]


@company_router.post("/integrations/email/{provider}/connect")
def connect_email_provider(
    company_id: str, provider: str, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Start OAuth: returns authorize URL, or 503 not_configured."""
    _check_provider(provider)
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    url = build_oauth_authorize_url(
        provider, company_id=company.id, user_id=user.id)
    row = _email_connection(db, company.id, provider)
    row.status = "pending_authorization"
    row.scopes = OAUTH_SCOPES[provider]
    row.connected_by_user_id = user.id
    row.last_error = None
    log_audit(db, company_id=company.id, module="administration",
              action="email_oauth_connect_started", actor_user_id=user.id,
              actor_role=membership.role,
              record_type="company_email_connection", record_id=row.id,
              after_state={"provider": provider,
                           "status": "pending_authorization"})
    db.commit()
    return {"provider": provider, "status": "pending_authorization",
            "authorize_url": url}


class OAuthCallbackRequest(BaseModel):
    code: str = Field(min_length=1, max_length=4000)
    state: str = Field(min_length=1, max_length=4000)


@company_router.post("/integrations/email/{provider}/callback")
def email_oauth_callback(
    company_id: str, provider: str, data: OAuthCallbackRequest,
    request: Request, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Validate the OAuth return; token exchange is external config.

    Honest groundwork: state is verified (tenant/provider/user-bound),
    then exchange is refused until the operator configures the client
    secret AND the token-encryption secret. No connection is ever
    marked connected without a real exchange + encrypted storage.
    """
    _check_provider(provider)
    company, _ = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    verify_oauth_state(data.state, provider=provider,
                       company_id=company.id, user_id=user.id)
    config = oauth_client_config(provider)
    if config is None or not config.get("client_secret"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"not_configured: {provider} OAuth client secret is "
                   "not configured; token exchange cannot run")
    if _integration_fernet() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="not_configured: INTEGRATION_TOKEN_ENCRYPTION_SECRET "
                   "is not set; refusing to store OAuth tokens")
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="OAuth token exchange is not enabled on this deployment; "
               "no connection was created")


@company_router.post("/integrations/email/{provider}/disconnect")
def disconnect_email_provider(
    company_id: str, provider: str, request: Request,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Disconnect/revoke record: token blob destroyed immediately."""
    _check_provider(provider)
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    row = _email_connection(db, company.id, provider)
    was_connected = row.status == "connected"
    row.encrypted_token_blob = None
    row.token_expires_at = None
    row.account_email = None
    row.status = "revoked" if was_connected else "disconnected"
    row.disconnected_at = _utcnow()
    log_audit(db, company_id=company.id, module="administration",
              action="email_oauth_disconnected", actor_user_id=user.id,
              actor_role=membership.role,
              record_type="company_email_connection", record_id=row.id,
              after_state={"provider": provider, "status": row.status})
    db.commit()
    db.refresh(row)
    result = _email_connection_out(row)
    result["provider_revocation"] = (
        "not_performed: no live provider token existed to revoke"
        if not was_connected else
        "local token destroyed; provider-side revocation requires the "
        "configured OAuth client")
    return result


# ---------------------------------------------------------------------------
# Data portability export
# ---------------------------------------------------------------------------

def _serialize_rows(rows, fields) -> list[dict]:
    out = []
    for row in rows:
        item = {}
        for field in fields:
            value = getattr(row, field, None)
            if isinstance(value, Decimal):
                value = str(value)
            elif isinstance(value, datetime):
                value = value.isoformat()
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            item[field] = value
        out.append(item)
    return out


def build_company_export(db: Session, company: Company) -> dict:
    """JSON bundle of the company's OWN core entities only.

    Every query is company_id-scoped; supplier bank account numbers
    and attachment file bytes are excluded (manifest references only).
    """
    from app.procurement.accounts_models import (
        AccountsInvoice, ChequeRequestAttachment)
    from app.procurement.ar_models import ARCustomer, ARInvoice
    from app.procurement.enterprise_sales import SalesOrder
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder
    from app.procurement.project_models import Project
    from app.procurement.purchase_orders import PurchaseOrder

    cid = company.id

    def rows(model):
        return db.scalars(select(model).where(
            model.company_id == cid)).all()

    attachments = [{
        "kind": "cheque_request_attachment",
        "id": a.id, "parent_id": a.cheque_request_id,
        "filename": a.original_filename,
        "content_type": a.content_type, "file_size": a.file_size,
    } for a in rows(ChequeRequestAttachment)]
    for ticket in rows(SupportTicket):
        for ref in ticket.attachment_refs or []:
            attachments.append({
                "kind": "support_ticket_attachment",
                "parent_id": ticket.id, "reference": ref})

    bundle = {
        "export_format": "nova-company-export/v1",
        "exported_at": _utcnow().isoformat(),
        "company": {
            "id": company.id, "name": company.name,
            "legal_name": company.legal_name, "slug": company.slug,
            "country": company.country, "currency": company.currency,
            "status": company.status,
        },
        "suppliers": _serialize_rows(rows(ProcurementSupplier), [
            "id", "supplier_code", "name", "classification", "status",
            "country", "email", "phone", "tax_registration_number"]),
        "customers": _serialize_rows(rows(ARCustomer), [
            "id", "customer_code", "name", "email", "phone",
            "tax_number", "status"]),
        "manual_purchase_orders": _serialize_rows(
            rows(ManualPurchaseOrder), [
                "id", "po_number", "supplier_id", "status", "currency",
                "project_id"]),
        "purchase_orders": _serialize_rows(rows(PurchaseOrder), [
            "id", "po_number", "supplier_id", "status", "currency",
            "project_id"]),
        "sales_orders": _serialize_rows(rows(SalesOrder), [
            "id", "order_number", "customer_id", "status", "currency",
            "subtotal", "tax_total", "total_amount", "project_id"]),
        "projects": _serialize_rows(rows(Project), [
            "id", "project_code", "name", "status", "currency",
            "contract_value", "approved_budget", "customer_id"]),
        "receivable_invoices": _serialize_rows(rows(ARInvoice), [
            "id", "invoice_number", "customer_id", "status", "currency",
            "subtotal", "tax_amount", "total_amount"]),
        "payable_invoices": _serialize_rows(rows(AccountsInvoice), [
            "id", "invoice_number", "supplier_id", "currency",
            "subtotal", "tax_amount"]),
        "attachments_manifest": attachments,
        "excluded": [
            "supplier bank account numbers/IBAN (finance export by "
            "bank-read roles)",
            "attachment file bytes (manifest references only)",
            "passwords, tokens, and other credentials",
            "other companies' data (all queries company-scoped)",
        ],
    }
    bundle["entity_counts"] = {
        key: len(value) for key, value in bundle.items()
        if isinstance(value, list)}
    return bundle


@company_router.post("/platform/export", status_code=status.HTTP_201_CREATED)
def create_company_export(
    company_id: str, request: Request, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Admin-only, audit-logged portability bundle for this company."""
    company, membership = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    bundle = build_company_export(db, company)
    digest = hashlib.sha256(
        json.dumps(bundle, sort_keys=True, default=str).encode()
    ).hexdigest()
    job = CompanyExportJob(
        company_id=company.id, requested_by_user_id=user.id,
        status="completed", entity_counts=bundle["entity_counts"],
        bundle_sha256=digest, completed_at=_utcnow())
    db.add(job)
    log_audit(db, company_id=company.id, module="administration",
              action="company_data_export", actor_user_id=user.id,
              actor_role=membership.role,
              record_type="company_export_job",
              after_state={"entity_counts": bundle["entity_counts"],
                           "bundle_sha256": digest})
    db.commit()
    db.refresh(job)
    return {"job_id": job.id, "status": job.status,
            "bundle_sha256": digest, "bundle": bundle}


@company_router.get("/platform/export/jobs")
def list_export_jobs(
    company_id: str, request: Request, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    company, _ = require_company_member(
        db, company_id, user, allowed_roles=ADMIN_ROLES)
    assert_host_matches_company(request, company)
    jobs = db.scalars(
        select(CompanyExportJob)
        .where(CompanyExportJob.company_id == company.id)
        .order_by(CompanyExportJob.created_at.desc()).limit(100)).all()
    return [{
        "id": job.id, "status": job.status, "format": job.format,
        "entity_counts": job.entity_counts,
        "bundle_sha256": job.bundle_sha256,
        "requested_by_user_id": job.requested_by_user_id,
        "created_at": _iso(job.created_at),
        "completed_at": _iso(job.completed_at),
    } for job in jobs]


# ---------------------------------------------------------------------------
# Platform: suspension + host resolution
# ---------------------------------------------------------------------------

class SuspensionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


@platform_router.post("/companies/{company_id}/suspend")
def suspend_company(
    company_id: str, data: SuspensionRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Owner-only, non-destructive suspension.

    Data and memberships are untouched; status/is_active flip blocks
    member company access through every existing guard, while login
    (for support) and platform/support handling remain available.
    """
    require_platform_owner(db, user)
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    if company.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Company is '{company.status}', not active")
    company.status = "suspended"
    company.is_active = False
    company.suspended_at = _utcnow()
    company.suspension_reason = data.reason
    log_audit(db, company_id=company.id, module="administration",
              action="company_suspended", actor_user_id=user.id,
              actor_role="platform_owner", record_type="company",
              record_id=company.id, reason=data.reason,
              after_state={"status": "suspended"})
    db.commit()
    return {"company_id": company.id, "status": company.status,
            "suspended_at": _iso(company.suspended_at),
            "reason": company.suspension_reason, "data_deleted": False}


@platform_router.post("/companies/{company_id}/reactivate")
def reactivate_company(
    company_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_platform_owner(db, user)
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    if company.status != "suspended":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Company is '{company.status}', not suspended")
    company.status = "active"
    company.is_active = True
    company.suspended_at = None
    company.suspension_reason = None
    log_audit(db, company_id=company.id, module="administration",
              action="company_reactivated", actor_user_id=user.id,
              actor_role="platform_owner", record_type="company",
              record_id=company.id, after_state={"status": "active"})
    db.commit()
    return {"company_id": company.id, "status": company.status}


@platform_router.get("/company-by-host")
def resolve_company_by_host(
    host: str = Query(min_length=1, max_length=300),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    """Resolve {slug}.operation.nova.com for an authenticated member.

    Unknown slugs, retired slugs (returns redirect target slug for
    members), and companies the caller does not belong to are
    indistinguishable 404s -- no tenant enumeration.
    """
    slug = parse_company_host(host)
    if slug is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    with platform_access_context(
            db, justification="host resolution: slug lookup for member check"):
        company = db.scalar(select(Company).where(Company.slug == slug))
        redirect_to = None
        if company is None:
            history = db.scalar(select(CompanySlugHistory).where(
                CompanySlugHistory.old_slug == slug))
            if history is not None:
                company = db.get(Company, history.company_id)
                redirect_to = history.new_slug
        if company is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Company not found")
        membership = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company.id,
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True)))
    if membership is None and not is_platform_owner(user):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    result = _identity_out(company)
    result["redirect_to_slug"] = redirect_to
    return result
