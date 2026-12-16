
"""Core procurement database models for NOVA."""

import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    JSON,
    LargeBinary,
    Index,
    Date,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import event
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def generate_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --- Company identity (enterprise batch 8) ---------------------------------
# Duplicate-company prevention and subdomain slugs. Normalization is
# case/whitespace/punctuation-insensitive but keeps distinct scripts
# distinct (Arabic vs Latin names never collapse into each other).

#: Slugs that may never belong to a company (platform/infra names).
RESERVED_COMPANY_SLUGS = frozenset({
    "www", "api", "app", "admin", "platform", "support", "help", "mail",
    "smtp", "ftp", "dns", "ns1", "ns2", "static", "assets", "cdn",
    "auth", "login", "register", "account", "accounts", "billing",
    "nova", "operation", "operations", "status", "health", "docs",
    "developer", "developers", "console", "dashboard", "internal",
    "system", "root", "test", "staging", "dev", "prod", "production",
    "localhost", "example", "null", "undefined",
})

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def normalize_company_name(name: str) -> str:
    """Canonical form for duplicate detection.

    NFKC + casefold, every run of non-alphanumeric characters becomes
    one space, trimmed. "Acme  LLC", "acme-llc" and "ACME, LLC!" all
    normalize to "acme llc".
    """
    folded = unicodedata.normalize("NFKC", name or "").casefold()
    cleaned = "".join(ch if ch.isalnum() else " " for ch in folded)
    return " ".join(cleaned.split())


def slugify_company_name(name: str) -> str:
    """ASCII subdomain slug from a company name (may be empty)."""
    folded = unicodedata.normalize("NFKD", name or "")
    ascii_only = folded.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")[:63].strip("-")
    if slug and slug in RESERVED_COMPANY_SLUGS:
        slug = f"{slug}-company"
    return slug


def is_valid_company_slug(slug: str) -> bool:
    return bool(slug) and slug not in RESERVED_COMPANY_SLUGS and bool(
        _SLUG_RE.match(slug))


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        # Concurrent-safe duplicate prevention: the database, not a
        # check-then-insert in application code, is the arbiter.
        UniqueConstraint(
            "normalized_name", name="uq_companies_normalized_name"),
        UniqueConstraint("slug", name="uq_companies_slug"),
        CheckConstraint(
            "status IN ('pending_approval', 'active', 'suspended')",
            name="ck_companies_status",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Derived from name by the event listener below; unique so two
    # companies cannot register the same name modulo case/punctuation.
    normalized_name: Mapped[str | None] = mapped_column(String(220))
    # Subdomain slug ({slug}.operation.nova.com); unique, admin-changeable
    # with history (company_slug_history). Nullable only for legacy rows
    # the migration could not slugify (non-Latin names) until an admin
    # sets one explicitly.
    slug: Mapped[str | None] = mapped_column(String(63))
    legal_name: Mapped[str | None] = mapped_column(String(250))
    country: Mapped[str] = mapped_column(
        String(2), default="AE", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    # Lifecycle: pending_approval -> active <-> suspended. Suspension is
    # non-destructive: data/memberships stay, is_active flips False so
    # every existing company guard (require_membership, login gate)
    # blocks member access; only platform/support paths remain.
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False,
    )
    suspended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    suspension_reason: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


@event.listens_for(Company, "before_insert")
@event.listens_for(Company, "before_update")
def _company_identity_defaults(_mapper, _connection, company: Company):
    # normalized_name always tracks name (renames cannot evade the
    # duplicate check); slug is only filled when unset so an explicit
    # admin slug change is never overwritten by a later rename.
    company.normalized_name = normalize_company_name(company.name) or None
    if not company.slug:
        company.slug = slugify_company_name(company.name) or None


class CompanyMembership(Base):
    __tablename__ = "company_memberships"

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "user_id",
            name="uq_company_membership_user",
        ),
        UniqueConstraint("company_id", "id", name="uq_company_membership_company_id"),
        CheckConstraint(
            "invite_status IN ('pending', 'accepted', 'declined', 'revoked')",
            name="ck_company_membership_invite_status",
        ),
        # Role allowlist at DB level. KNOWN_ROLES (member_schemas,
        # assignable via API; enterprise roles added by ent20261213a,
        # production roles by mfg20261213a, customer-service roles
        # by cs20261213a) plus legacy roles
        # roles present in existing data/fixtures; project_engineer
        # added by pm20261215a.
        CheckConstraint(
            "role IN ('company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator', 'customer_service_manager', 'customer_service_agent', 'project_engineer')",
            name="ck_company_membership_role",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(
        String(40), default="viewer", server_default="viewer", nullable=False
    )
    can_approve_awards: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Invite consent state. Existing/founder/directly-created rows are
    # 'accepted'; invited members start 'pending' with is_active=False
    # (no company access) until they accept with the emailed token.
    # Declined/revoked rows are kept (audit FK references them) and can
    # be re-invited. Only the SHA-256 hash of the token is stored.
    invite_status: Mapped[str] = mapped_column(
        String(20), default="accepted", server_default="accepted",
        nullable=False,
    )
    invite_token_hash: Mapped[str | None] = mapped_column(String(64))
    invite_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class EmailSenderProfile(Base):
    """Company-scoped verified sender identities; provider credentials stay server-side."""
    __tablename__ = "email_sender_profiles"
    __table_args__ = (
        UniqueConstraint("company_id", "email", name="uq_email_sender_company_email"),
        # Target for composite FKs that bind child rows to this company.
        UniqueConstraint("company_id", "id", name="uq_email_sender_profile_company_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    sender_name: Mapped[str] = mapped_column(String(120), nullable=False, default="NOVA Platform")
    assignment_key: Mapped[str | None] = mapped_column(String(100))
    verification_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    provider_sender_id: Mapped[int | None] = mapped_column()
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class EmailSenderAudit(Base):
    """Immutable record of sender identity used for each RFQ email attempt."""
    __tablename__ = "email_sender_audits"
    __table_args__ = (
        # Composite FKs: an audit row can never reference another
        # company's RFQ or sender profile, even if application code
        # forgets a company_id filter. sender_profile_id is nullable;
        # MATCH SIMPLE skips the check when it is NULL.
        ForeignKeyConstraint(
            ["company_id", "rfq_id"],
            ["procurement_rfqs.company_id", "procurement_rfqs.id"],
            name="fk_email_sender_audit_company_rfq",
            ondelete="RESTRICT",
        ),
        # RESTRICT (not SET NULL): audit rows are immutable, and a
        # composite SET NULL would also null company_id. Deleting a
        # sender profile that has audit history is therefore blocked;
        # deactivate it instead.
        ForeignKeyConstraint(
            ["company_id", "sender_profile_id"],
            ["email_sender_profiles.company_id", "email_sender_profiles.id"],
            name="fk_email_sender_audit_company_sender",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement_rfqs.id"), nullable=False, index=True)
    sender_profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sender_email: Mapped[str] = mapped_column(String(254), nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(254), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProcurementSupplier(Base):
    __tablename__ = "procurement_suppliers"

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "supplier_code",
            name="uq_supplier_company_code",
        ),
        UniqueConstraint("company_id", "id", name="uq_supplier_company_id"),
        CheckConstraint(
            "classification IN ('supplier', 'subcontractor', "
            "'service_provider')",
            name="ck_supplier_classification",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="ck_supplier_status",
        ),
        CheckConstraint(
            "approval_status IN ('pending', 'approved', 'rejected')",
            name="ck_supplier_approval_status",
        ),
        # Payment-term link can never point at another company's term.
        ForeignKeyConstraint(
            ["company_id", "payment_term_id"],
            ["company_payment_terms.company_id", "company_payment_terms.id"],
            name="fk_supplier_company_payment_term",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    supplier_code: Mapped[str | None] = mapped_column(String(60))
    organization_number: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Enterprise batch 2 profile extension (ent20261213b).
    classification: Mapped[str] = mapped_column(
        String(30), default="supplier", server_default="supplier",
        nullable=False,
    )
    contact_person: Mapped[str | None] = mapped_column(String(150))
    country: Mapped[str | None] = mapped_column(String(2))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(40))
    whatsapp: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    legal_name: Mapped[str | None] = mapped_column(String(250))
    default_currency: Mapped[str | None] = mapped_column(String(3))
    payment_terms_days: Mapped[int | None] = mapped_column(Integer)
    bank_account_holder: Mapped[str | None] = mapped_column(String(200))
    bank_iban_last4: Mapped[str | None] = mapped_column(String(4))
    bank_swift_bic: Mapped[str | None] = mapped_column(String(11))
    bank_verification_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unverified")
    bank_details_updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    bank_details_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bank_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bank_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    bank_verification_note: Mapped[str | None] = mapped_column(String(500))
    certification_reference: Mapped[str | None] = mapped_column(String(150))
    certification_expiry_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tax_registration_number: Mapped[str | None] = mapped_column(String(100))
    payment_term_id: Mapped[str | None] = mapped_column(String(36))
    payment_terms_text: Mapped[str | None] = mapped_column(Text)
    # Bank details are restricted: full values are only returned to
    # finance/admin roles; everyone else sees a masked tail.
    bank_name: Mapped[str | None] = mapped_column(String(200))
    bank_account_name: Mapped[str | None] = mapped_column(String(200))
    bank_account_number: Mapped[str | None] = mapped_column(String(80))
    bank_iban: Mapped[str | None] = mapped_column(String(80))
    bank_swift: Mapped[str | None] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False,
    )
    approval_status: Mapped[str] = mapped_column(
        String(20), default="approved", server_default="approved",
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    # Attribution: which staff member entered/last changed this record.
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class SupplierContact(Base):
    __tablename__ = "supplier_contacts"

    __table_args__ = (
        UniqueConstraint(
            "id", "supplier_id",
            name="uq_supplier_contact_id_supplier",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_suppliers.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    job_title: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(40))
    whatsapp: Mapped[str | None] = mapped_column(String(40))
    is_primary: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class PurchaseRequest(Base):
    __tablename__ = "purchase_requests"

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "request_number",
            name="uq_purchase_request_company_number",
        ),
        UniqueConstraint("company_id", "id", name="uq_purchase_request_company_id"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_purchase_request_company_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_phase_id"],
            ["project_phases.company_id", "project_phases.id"],
            name="fk_purchase_request_company_phase",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "engineer_membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_purchase_request_company_engineer",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "preferred_supplier_id"],
            ["procurement_suppliers.company_id",
             "procurement_suppliers.id"],
            name="fk_purchase_request_company_preferred_supplier",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "source_type IN ('procurement','project_material',"
            "'sales_replenishment','mrp','manual')",
            name="ck_purchase_request_source_type"),
        CheckConstraint(
            "source_type <> 'project_material' OR project_id IS NOT NULL",
            name="ck_purchase_request_project_material_project"),
        CheckConstraint(
            "estimated_total IS NULL OR estimated_total >= 0",
            name="ck_purchase_request_estimated_total"),
        CheckConstraint(
            "approval_round >= 0 AND current_approval_level >= 0",
            name="ck_purchase_request_approval_round"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    request_number: Mapped[str] = mapped_column(
        String(60), nullable=False, index=True
    )
    requested_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    # Enterprise batch 4: structured project link (no backfill).
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    department: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(
        String(20), default="normal", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), default="draft", nullable=False
    )
    required_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    # Project Management Batch 2. A project material request IS this
    # purchase request (source_type='project_material'): one record,
    # one id/number, from engineer draft through project approval to
    # procurement. Final approval "transfers" it by stamping
    # transferred_at and flipping status to approved; no parallel
    # procurement copy is ever created.
    source_type: Mapped[str] = mapped_column(
        String(30), default="procurement", server_default="procurement",
        nullable=False, index=True)
    project_phase_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    engineer_membership_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    engineer_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    justification: Mapped[str | None] = mapped_column(Text)
    delivery_location: Mapped[str | None] = mapped_column(Text)
    preferred_supplier_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    currency: Mapped[str | None] = mapped_column(String(3))
    estimated_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    approval_policy_id: Mapped[str | None] = mapped_column(String(36))
    approval_round: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    current_approval_level: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    final_approved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"))
    final_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    transferred_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class PurchaseRequestItem(Base):
    __tablename__ = "purchase_request_items"

    __table_args__ = (
        UniqueConstraint("id", "purchase_request_id", name="uq_purchase_request_item_id_request"),
        UniqueConstraint("company_id", "id", name="uq_purchase_request_item_company_id"),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_purchase_request_item_company_request",
            ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "project_phase_id"],
            ["project_phases.company_id", "project_phases.id"],
            name="fk_purchase_request_item_company_phase",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "preferred_supplier_id"],
            ["procurement_suppliers.company_id",
             "procurement_suppliers.id"],
            name="fk_purchase_request_item_company_preferred_supplier",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "catalog_item_id"],
            ["material_catalog_items.company_id",
             "material_catalog_items.id"],
            name="fk_purchase_request_item_company_catalog",
            ondelete="RESTRICT"),
        CheckConstraint(
            "quantity > 0 AND (estimated_unit_price IS NULL "
            "OR estimated_unit_price >= 0) AND (estimated_total IS NULL "
            "OR estimated_total >= 0)",
            name="ck_purchase_request_item_amounts"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    purchase_request_id: Mapped[str] = mapped_column(
        ForeignKey("purchase_requests.id"), nullable=False, index=True
    )
    # Tenant column (Batch 2): backfilled from the parent request by
    # pm20261215b; NOT NULL + fail-closed RLS from that migration.
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    project_phase_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    catalog_item_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    item_code: Mapped[str | None] = mapped_column(String(80))
    preferred_supplier_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    estimated_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    item_description: Mapped[str] = mapped_column(Text, nullable=False)
    specification: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    estimated_unit_price: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4)
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text)


class ProcurementRFQ(Base):
    __tablename__ = "procurement_rfqs"

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "rfq_number",
            name="uq_procurement_rfq_company_number",
        ),
        UniqueConstraint("company_id", "id", name="uq_procurement_rfq_company_id"),
        UniqueConstraint("id", "purchase_request_id", name="uq_procurement_rfq_id_purchase_request"),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_procurement_rfq_company_purchase_request",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_procurement_rfq_company_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_phase_id"],
            ["project_phases.company_id", "project_phases.id"],
            name="fk_procurement_rfq_company_phase",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    purchase_request_id: Mapped[str] = mapped_column(
        ForeignKey("purchase_requests.id"), nullable=False, index=True
    )
    rfq_number: Mapped[str] = mapped_column(
        String(60), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Batch 2: structured project provenance inherited from the
    # source purchase request (project_name stays free-text history).
    # project_phase_id is set only when every request line shares
    # one phase; multi-phase requests trace phase per RFQ line.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_phase_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    project_name: Mapped[str | None] = mapped_column(String(250))
    cost_center: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(
        String(30), default="draft", nullable=False
    )
    workflow_mode: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    delivery_location: Mapped[str | None] = mapped_column(Text)
    delivery_terms: Mapped[str | None] = mapped_column(Text)
    payment_terms: Mapped[str | None] = mapped_column(Text)
    closing_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    # Last staff member to issue/close/modify the RFQ.
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ProcurementRFQItem(Base):
    __tablename__ = "procurement_rfq_items"
    __table_args__ = (
        UniqueConstraint(
            "id", "rfq_id",
            name="uq_procurement_rfq_item_id_rfq",
        ),
        CheckConstraint(
            "source_purchase_request_item_id IS NULL OR source_purchase_request_id IS NOT NULL",
            name="ck_rfq_item_source_request_required",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "source_purchase_request_id"],
            ["procurement_rfqs.id", "procurement_rfqs.purchase_request_id"],
            name="fk_rfq_item_source_request_matches_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_purchase_request_item_id", "source_purchase_request_id"],
            ["purchase_request_items.id", "purchase_request_items.purchase_request_id"],
            name="fk_rfq_item_source_item_matches_request",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    source_purchase_request_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("purchase_request_items.id"), nullable=True
    )
    source_purchase_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    project_phase_id: Mapped[str | None] = mapped_column(
        ForeignKey("project_phases.id"), nullable=True, index=True)
    item_description: Mapped[str] = mapped_column(Text, nullable=False)
    specification: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text)


class ProcurementRFQSupplier(Base):
    __tablename__ = "procurement_rfq_suppliers"

    __table_args__ = (
        UniqueConstraint(
            "rfq_id", "supplier_id", "communication_channel",
            name="uq_procurement_rfq_supplier_channel",
        ),
        UniqueConstraint(
            "rfq_id", "id",
            name="uq_procurement_rfq_supplier_rfq_id",
        ),
        ForeignKeyConstraint(
            ["company_id", "rfq_id"],
            ["procurement_rfqs.company_id", "procurement_rfqs.id"],
            name="fk_rfq_supplier_company_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_rfq_supplier_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["contact_id", "supplier_id"],
            ["supplier_contacts.id", "supplier_contacts.supplier_id"],
            name="fk_rfq_supplier_contact_same_supplier",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_suppliers.id"), nullable=False, index=True
    )
    contact_id: Mapped[str | None] = mapped_column(
        ForeignKey("supplier_contacts.id"), nullable=True
    )
    invitation_status: Mapped[str] = mapped_column(
        String(30), default="pending", nullable=False
    )
    communication_channel: Mapped[str] = mapped_column(
        String(30), default="email", nullable=False
    )
    invited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ProcurementQuotation(Base):
    __tablename__ = "procurement_quotations"

    __table_args__ = (
        UniqueConstraint(
            "rfq_supplier_id",
            name="uq_procurement_quotation_rfq_supplier",
        ),
        UniqueConstraint(
            "id", "rfq_id",
            name="uq_procurement_quotation_id_rfq",
        ),
        UniqueConstraint(
            "rfq_id", "id",
            name="uq_procurement_quotation_rfq_id",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "rfq_supplier_id"],
            ["procurement_rfq_suppliers.rfq_id", "procurement_rfq_suppliers.id"],
            name="fk_procurement_quotation_matching_invitation_rfq",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    rfq_supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfq_suppliers.id"),
        nullable=False,
        index=True,
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    quotation_number: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(
        String(30), default="submitted", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    discount_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4)
    )
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    delivery_days: Mapped[int | None] = mapped_column()
    payment_terms: Mapped[str | None] = mapped_column(Text)
    delivery_terms: Mapped[str | None] = mapped_column(Text)
    validity_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    supplier_notes: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    # Staff member who entered this supplier quotation into the system.
    entered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ProcurementQuotationItem(Base):
    __tablename__ = "procurement_quotation_items"
    __table_args__ = (
        UniqueConstraint(
            "id", "rfq_id",
            name="uq_procurement_quotation_item_id_rfq",
        ),
        UniqueConstraint(
            "rfq_id", "id",
            name="uq_procurement_quotation_item_rfq_id",
        ),
        ForeignKeyConstraint(
            ["quotation_id", "rfq_id"],
            ["procurement_quotations.id", "procurement_quotations.rfq_id"],
            name="fk_procurement_quotation_item_matching_quotation_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rfq_item_id", "rfq_id"],
            ["procurement_rfq_items.id", "procurement_rfq_items.rfq_id"],
            name="fk_procurement_quotation_item_matching_rfq_item",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    quotation_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_quotations.id"), nullable=False, index=True
    )
    rfq_item_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfq_items.id"), nullable=False, index=True
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    quoted_description: Mapped[str | None] = mapped_column(Text)
    quoted_specification: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    line_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="AED", nullable=False
    )
    lead_time_days: Mapped[int | None] = mapped_column()
    notes: Mapped[str | None] = mapped_column(Text)


class SupplierCategory(Base):
    __tablename__ = "supplier_categories"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_supplier_category_company_name"),
        UniqueConstraint("company_id", "id", name="uq_supplier_category_company_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SupplierCategoryLink(Base):
    __tablename__ = "supplier_category_links"
    __table_args__ = (
        UniqueConstraint("supplier_id", "category_id", name="uq_supplier_category_link"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_supplier_category_link_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "category_id"],
            ["supplier_categories.company_id", "supplier_categories.id"],
            name="fk_supplier_category_link_company_category",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    category_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class RFQAgentRun(Base):
    __tablename__ = "rfq_agent_runs"
    __table_args__ = (UniqueConstraint("rfq_id", "agent_key", name="uq_rfq_agent_run"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement_rfqs.id"), nullable=False, index=True)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="not_configured", nullable=False)
    result_summary: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class RFQCommunicationLog(Base):
    __tablename__ = "rfq_communication_logs"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_rfq_communication_idempotency",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "rfq_supplier_id"],
            ["procurement_rfq_suppliers.rfq_id", "procurement_rfq_suppliers.id"],
            name="fk_rfq_communication_log_matching_invitation",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement_rfqs.id"), nullable=False, index=True)
    rfq_supplier_id: Mapped[str] = mapped_column(ForeignKey("procurement_rfq_suppliers.id"), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    recipient: Mapped[str] = mapped_column(String(254), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="queued", nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentInstructionProfile(Base):
    """Company-scoped operating instructions for the six NOVA procurement agents."""
    __tablename__ = "agent_instruction_profiles"
    __table_args__ = (UniqueConstraint("company_id", "agent_key", name="uq_agent_instruction_company_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class ProcurementScoringProfile(Base):
    """Company-scoped reusable quotation evaluation weights."""

    __tablename__ = "procurement_scoring_profiles"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_proc_scoring_profile_company_name"),
        UniqueConstraint("company_id", "id", name="uq_proc_scoring_profile_company_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    weights: Mapped[dict] = mapped_column(JSON, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class SupplierContact(Base):
    __tablename__ = "supplier_contacts"

    __table_args__ = (
        UniqueConstraint(
            "id", "supplier_id",
            name="uq_supplier_contact_id_supplier",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_id
    )
    supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_suppliers.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    job_title: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(40))
    whatsapp: Mapped[str | None] = mapped_column(String(40))
    is_primary: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ProcurementApprovalPolicy(Base):
    """Company-scoped, ordered approval rules for purchase requests."""

    __tablename__ = "procurement_approval_policies"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_proc_approval_policy_company_id"),
        UniqueConstraint("company_id", "name", name="uq_proc_approval_policy_company_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str | None] = mapped_column(String(120))
    project_name: Mapped[str | None] = mapped_column(String(250))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    min_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0"))
    max_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    approval_roles: Mapped[list] = mapped_column(JSON, nullable=False)
    priority: Mapped[int] = mapped_column(default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PurchaseRequestApprovalStep(Base):
    """Immutable per-request approval route and its decision audit."""

    __tablename__ = "purchase_request_approval_steps"
    __table_args__ = (
        UniqueConstraint("company_id", "purchase_request_id", "step_order", name="uq_pr_approval_company_request_step"),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_pr_approval_company_request",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["company_id", "policy_id"],
            ["procurement_approval_policies.company_id", "procurement_approval_policies.id"],
            name="fk_pr_approval_company_policy",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    purchase_request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    policy_id: Mapped[str] = mapped_column(String(36), nullable=False)
    step_order: Mapped[int] = mapped_column(nullable=False)
    approver_role: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ProcurementSupplierDocument(Base):
    """Company-scoped supplier evidence files with immutable upload metadata."""

    __tablename__ = "procurement_supplier_documents"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_proc_supplier_document_company_id"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_proc_supplier_document_company_supplier",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "file_size > 0 AND file_size <= 10485760",
            name="ck_proc_supplier_document_file_size",
        ),
        CheckConstraint(
            "document_type IN ('bank_evidence','certificate','tax_document','trade_license','quality_certificate','other')",
            name="ck_proc_supplier_document_type",
        ),
        Index("ix_proc_supplier_document_company_supplier", "company_id", "supplier_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(30), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    expires_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(String(1000))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deactivated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))