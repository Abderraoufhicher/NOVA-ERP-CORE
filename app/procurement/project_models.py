"""Project master + cost centers (enterprise batch 4).

Kept in its own module so every document module (purchase requests,
both purchase-order tables, AP invoices, sales orders, GL journal
lines) can validate a ``project_id`` link without circular imports.
The free-text ``project_name`` / ``project_reference`` / ``cost_center``
fields on RFQs and purchase orders are kept for history; ``project_id``
is the structured link and is never backfilled from free text.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Integer, LargeBinary, Numeric, String, Text,
    UniqueConstraint, select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base

PROJECT_STATUSES = (
    "draft", "pending", "approved", "active", "on_hold", "completed",
    "cancelled", "archived",
    # Legacy enterprise-batch-4 statuses, retained so existing rows and
    # the current frontend keep working; they transition into the
    # lifecycle above and are never assigned by new workflows.
    "tender", "planned",
)

#: Server-side lifecycle transition map (Batch 1). ``archived`` is
#: terminal; completed/cancelled may only be archived.
PROJECT_TRANSITIONS = {
    "draft": ("pending", "cancelled", "archived"),
    "pending": ("approved", "draft", "cancelled"),
    "approved": ("active", "cancelled"),
    "active": ("on_hold", "completed", "cancelled"),
    "on_hold": ("active", "completed", "cancelled"),
    "completed": ("archived",),
    "cancelled": ("archived",),
    "archived": (),
    "tender": ("planned", "pending", "cancelled"),
    "planned": ("pending", "draft", "cancelled"),
}

TEAM_ROLES = (
    "project_manager", "engineer", "site_engineer", "supervisor",
    "accountant", "procurement_officer", "quality_engineer",
    "safety_officer", "member", "viewer",
)
PHASE_STATUSES = (
    "not_started", "in_progress", "on_hold", "completed", "cancelled",
)
MILESTONE_STATUSES = ("pending", "achieved", "missed", "cancelled")
DOCUMENT_TYPES = (
    "contract", "drawing", "permit", "report", "photo",
    "correspondence", "other",
)


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CostCenter(Base):
    """Simple company cost-center master (code + name).

    Replaces reliance on the free-text ``cost_center`` strings carried
    on RFQs/purchase orders; those strings stay untouched.
    """

    __tablename__ = "cost_centers"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "code", name="uq_cost_center_company_code"),
        UniqueConstraint(
            "company_id", "id", name="uq_cost_center_company_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "project_code",
            name="uq_project_company_code"),
        UniqueConstraint("company_id", "id", name="uq_project_company_id"),
        ForeignKeyConstraint(
            ["company_id", "customer_id"],
            ["ar_customers.company_id", "ar_customers.id"],
            name="fk_project_company_customer", ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('draft','pending','approved','active','on_hold',"
            "'completed','cancelled','archived','tender','planned')",
            name="ck_project_status"),
        CheckConstraint(
            "contract_value >= 0 AND approved_budget >= 0 "
            "AND estimated_cost >= 0",
            name="ck_project_amounts"),
        CheckConstraint(
            "completion_percent >= 0 AND completion_percent <= 100",
            name="ck_project_completion"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="ck_project_dates"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Project manager is a platform user; the API additionally requires
    # an active membership in this company when it is set.
    manager_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    # Contract/tender value: what the customer pays (or the tender bid
    # while status='tender'). Approved budget: internal cost budget.
    contract_value: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    approved_budget: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # Physical completion reported by the project manager (0-100);
    # financial consumption is derived separately in the dashboard.
    completion_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    tender_reference: Mapped[str | None] = mapped_column(String(120))
    # Batch 1 core gaps. project_type/category/location are bounded
    # free text (companies classify differently); client_name covers a
    # client that is not an AR customer (customer_id stays structured).
    project_type: Mapped[str | None] = mapped_column(String(60))
    category: Mapped[str | None] = mapped_column(String(60))
    client_name: Mapped[str | None] = mapped_column(String(250))
    location: Mapped[str | None] = mapped_column(String(250))
    # Pre-approval estimate; approved_budget is the cost ceiling and
    # contract_value what the client pays (see assessment doc S4).
    estimated_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    actual_start_date: Mapped[date | None] = mapped_column(Date)
    actual_end_date: Mapped[date | None] = mapped_column(Date)
    approved_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectCostCenter(Base):
    """Link between a project and one of the company's cost centers."""

    __tablename__ = "project_cost_centers"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "project_id", "cost_center_id",
            name="uq_project_cost_center_pair"),
        UniqueConstraint(
            "company_id", "id", name="uq_project_cost_center_company_id"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_project_cost_center_company_project",
            ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "cost_center_id"],
            ["cost_centers.company_id", "cost_centers.id"],
            name="fk_project_cost_center_company_cost_center",
            ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    cost_center_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)



# ------------------------------------------------- Batch 1: team/phases/etc
# Every table below is a tenant table: company_id + composite FKs +
# (company_id, id) unique, with fail-closed RLS installed by migration
# pm20261215a. Memberships are the employee identity (HR profile,
# payroll and leave all join through membership); user_id is
# denormalized on assignments only for scoped-access queries and is
# bound by a composite FK to the same membership row.


def _tenant_fk(name, table, column, ondelete="CASCADE"):
    return ForeignKeyConstraint(
        ["company_id", column], [f"{table}.company_id", f"{table}.id"],
        name=name, ondelete=ondelete)


class ProjectTeamAssignment(Base):
    """One member's role on one project (multi-project allowed).

    Allocation rule (enforced in the API): overlapping active
    assignments for one member may not sum over 100 percent.
    """

    __tablename__ = "project_team_assignments"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_team_company_id"),
        _tenant_fk("fk_project_team_company_project", "projects",
                   "project_id"),
        _tenant_fk("fk_project_team_company_membership",
                   "company_memberships", "membership_id"),
        ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["company_memberships.company_id",
             "company_memberships.user_id"],
            name="fk_project_team_company_user", ondelete="CASCADE"),
        CheckConstraint(
            "role_on_project IN ('project_manager','engineer',"
            "'site_engineer','supervisor','accountant',"
            "'procurement_officer','quality_engineer','safety_officer',"
            "'member','viewer')",
            name="ck_project_team_role"),
        CheckConstraint(
            "allocation_percent > 0 AND allocation_percent <= 100",
            name="ck_project_team_allocation"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL "
            "OR end_date >= start_date",
            name="ck_project_team_dates"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(nullable=False, index=True)
    role_on_project: Mapped[str] = mapped_column(
        String(40), default="member", server_default="member",
        nullable=False)
    responsibilities: Mapped[str | None] = mapped_column(Text)
    allocation_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), default=Decimal("100"), server_default="100",
        nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False,
        index=True)
    assigned_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectPhase(Base):
    __tablename__ = "project_phases"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_phase_company_id"),
        UniqueConstraint(
            "company_id", "project_id", "code",
            name="uq_project_phase_project_code"),
        _tenant_fk("fk_project_phase_company_project", "projects",
                   "project_id"),
        _tenant_fk("fk_project_phase_company_predecessor",
                   "project_phases", "predecessor_phase_id",
                   ondelete="RESTRICT"),
        _tenant_fk("fk_project_phase_company_lead",
                   "company_memberships", "lead_membership_id",
                   ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('not_started','in_progress','on_hold',"
            "'completed','cancelled')",
            name="ck_project_phase_status"),
        CheckConstraint(
            "budget_amount >= 0 AND progress_percent >= 0 "
            "AND progress_percent <= 100 AND weight_percent >= 0 "
            "AND weight_percent <= 100 AND lag_days >= 0",
            name="ck_project_phase_amounts"),
        CheckConstraint(
            "planned_end_date IS NULL OR planned_start_date IS NULL "
            "OR planned_end_date >= planned_start_date",
            name="ck_project_phase_dates"),
        CheckConstraint(
            "predecessor_phase_id IS NULL OR predecessor_phase_id <> id",
            name="ck_project_phase_not_self"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    sequence: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="not_started", server_default="not_started",
        nullable=False, index=True)
    planned_start_date: Mapped[date | None] = mapped_column(Date)
    planned_end_date: Mapped[date | None] = mapped_column(Date)
    actual_start_date: Mapped[date | None] = mapped_column(Date)
    actual_end_date: Mapped[date | None] = mapped_column(Date)
    # Allocation of the project approved_budget, in project currency.
    budget_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    progress_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    weight_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    predecessor_phase_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    lag_days: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    lead_membership_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectMilestone(Base):
    __tablename__ = "project_milestones"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_milestone_company_id"),
        _tenant_fk("fk_project_milestone_company_project", "projects",
                   "project_id"),
        _tenant_fk("fk_project_milestone_company_phase", "project_phases",
                   "phase_id", ondelete="RESTRICT"),
        _tenant_fk("fk_project_milestone_company_predecessor",
                   "project_milestones", "predecessor_milestone_id",
                   ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('pending','achieved','missed','cancelled')",
            name="ck_project_milestone_status"),
        CheckConstraint(
            "budget_amount >= 0 AND progress_percent >= 0 "
            "AND progress_percent <= 100",
            name="ck_project_milestone_amounts"),
        CheckConstraint(
            "predecessor_milestone_id IS NULL "
            "OR predecessor_milestone_id <> id",
            name="ck_project_milestone_not_self"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending",
        nullable=False, index=True)
    budget_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    progress_percent: Mapped[Decimal] = mapped_column(
        Numeric(9, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    predecessor_milestone_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    achieved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    achieved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectPhaseAssignee(Base):
    __tablename__ = "project_phase_assignees"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_phase_assignee_company_id"),
        UniqueConstraint(
            "company_id", "phase_id", "membership_id",
            name="uq_project_phase_assignee_pair"),
        _tenant_fk("fk_project_phase_assignee_company_phase",
                   "project_phases", "phase_id"),
        _tenant_fk("fk_project_phase_assignee_company_membership",
                   "company_memberships", "membership_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    phase_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    role_on_phase: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class ProjectMilestoneAssignee(Base):
    __tablename__ = "project_milestone_assignees"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id",
            name="uq_project_milestone_assignee_company_id"),
        UniqueConstraint(
            "company_id", "milestone_id", "membership_id",
            name="uq_project_milestone_assignee_pair"),
        _tenant_fk("fk_project_milestone_assignee_company_milestone",
                   "project_milestones", "milestone_id"),
        _tenant_fk("fk_project_milestone_assignee_company_membership",
                   "company_memberships", "membership_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    milestone_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    role_on_milestone: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class ProjectDocument(Base):
    """Project file stored as a DB blob (cheque-attachment pattern)."""

    __tablename__ = "project_documents"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_document_company_id"),
        _tenant_fk("fk_project_document_company_project", "projects",
                   "project_id"),
        _tenant_fk("fk_project_document_company_phase", "project_phases",
                   "phase_id", ondelete="RESTRICT"),
        CheckConstraint(
            "document_type IN ('contract','drawing','permit','report',"
            "'photo','correspondence','other')",
            name="ck_project_document_type"),
        CheckConstraint("file_size > 0", name="ck_project_document_size"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    document_type: Mapped[str] = mapped_column(
        String(30), default="other", server_default="other", nullable=False)
    version: Mapped[str | None] = mapped_column(String(40))
    original_filename: Mapped[str] = mapped_column(
        String(250), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class ProjectNote(Base):
    __tablename__ = "project_notes"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_note_company_id"),
        _tenant_fk("fk_project_note_company_project", "projects",
                   "project_id"),
        _tenant_fk("fk_project_note_company_phase", "project_phases",
                   "phase_id", ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    phase_id: Mapped[str | None] = mapped_column(String(36), index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    author_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectEvent(Base):
    """Append-only project history readable by project readers.

    The generic audit trail (admin/auditor only) is written in
    parallel; this table is the project-facing history and has no
    update/delete endpoint.
    """

    __tablename__ = "project_events"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_project_event_company_id"),
        _tenant_fk("fk_project_event_company_project", "projects",
                   "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    details: Mapped[dict | None] = mapped_column(JSON)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False, index=True)


def validate_project_id(
    db: Session, company_id: str, project_id: str | None,
) -> Project | None:
    """Resolve an optional project link inside one company.

    A project id from another company is indistinguishable from a
    missing one (422, same shape as the warehouse link checks), so
    document creation never leaks cross-tenant existence.
    """
    if not project_id:
        return None
    project = db.scalar(select(Project).where(
        Project.id == project_id, Project.company_id == company_id))
    if project is None:
        raise HTTPException(422, "Project not found in this company")
    return project
