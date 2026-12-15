"""Project Management Batch 2 models: material-request approval.

A project material request is the existing ``PurchaseRequest`` row
with ``source_type='project_material'`` (see models.py) -- there is
no parallel request record to duplicate or drift. These four tenant
tables hold only what the purchase request itself cannot: the
company approval policy, the per-submission approval steps snapshot,
the append-only workflow history, and file attachments. Final
approval transfers the same row to Procurement (status ``approved``
+ ``transferred_at``), preserving id, number, lines, attachments,
requester and history by construction.
"""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, JSON, LargeBinary, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

#: Roles a policy level may name. Read-only roles (auditor/board/
#: viewer) and requester/engineer/employee can never be approvers.
APPROVER_ROLES = (
    "company_admin", "general_manager", "operations_manager",
    "project_manager", "finance_manager", "procurement_manager",
    "accounts_manager",
)
MATERIAL_REQUEST_STATUSES = (
    "draft", "pending_approval", "revision_requested", "rejected",
    "approved", "cancelled",
)
EDITABLE_STATUSES = ("draft", "revision_requested", "rejected")


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tenant_fk(name, table, column, ondelete="CASCADE"):
    return ForeignKeyConstraint(
        ["company_id", column], [f"{table}.company_id", f"{table}.id"],
        name=name, ondelete=ondelete)


class ProjectMaterialApprovalPolicy(Base):
    """Company-configurable approval policy for project material PRs.

    Matching (in the router): active policies whose currency, value
    band [min_amount, max_amount), project and department all match
    the request; the most specific (project > department > bounded
    band), then highest ``priority``, wins. ``levels`` is the ordered
    list of ADDITIONAL approval levels after the project manager,
    each ``{"label": str, "approver_role": role}`` or
    ``{"label": str, "approver_membership_id": id}``. Levels are
    snapshotted into approval steps at submit time, so editing a
    policy never rewrites an in-flight request.
    """

    __tablename__ = "project_material_approval_policies"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id",
            name="uq_project_material_policy_company_id"),
        UniqueConstraint(
            "company_id", "name",
            name="uq_project_material_policy_company_name"),
        _tenant_fk("fk_project_material_policy_company_project",
                   "projects", "project_id", ondelete="RESTRICT"),
        CheckConstraint(
            "min_amount >= 0 AND (max_amount IS NULL "
            "OR max_amount > min_amount)",
            name="ck_project_material_policy_amounts"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    department: Mapped[str | None] = mapped_column(String(120), index=True)
    currency: Mapped[str | None] = mapped_column(String(3))
    min_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0",
        nullable=False)
    max_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    levels: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    allow_over_budget: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    priority: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False,
        index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ProjectMaterialApprovalStep(Base):
    """One approval level of one submission round (snapshot).

    Level 1 is always the project manager (specific user); further
    levels come from the matched policy. A step is decided only by
    its named user/membership or a holder of its named role, never
    by the requester/submitter (segregation of duties).
    """

    __tablename__ = "project_material_approval_steps"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id",
            name="uq_project_material_step_company_id"),
        UniqueConstraint(
            "company_id", "purchase_request_id", "round", "level",
            name="uq_project_material_step_round_level"),
        _tenant_fk("fk_project_material_step_company_request",
                   "purchase_requests", "purchase_request_id"),
        _tenant_fk("fk_project_material_step_company_policy",
                   "project_material_approval_policies", "policy_id",
                   ondelete="RESTRICT"),
        _tenant_fk("fk_project_material_step_company_membership",
                   "company_memberships", "approver_membership_id",
                   ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('pending','approved','rejected',"
            "'revision_requested','skipped','cancelled')",
            name="ck_project_material_step_status"),
        CheckConstraint(
            "level >= 1 AND round >= 1",
            name="ck_project_material_step_level"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    purchase_request_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    policy_id: Mapped[str | None] = mapped_column(String(36), index=True)
    round: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    approver_role: Mapped[str | None] = mapped_column(String(40))
    approver_membership_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    approver_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="pending", server_default="pending",
        nullable=False, index=True)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by_role: Mapped[str | None] = mapped_column(String(40))
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class ProjectMaterialRequestHistory(Base):
    """Append-only workflow history of a project material request.

    Written in the same transaction as the generic audit event and
    the project event; there is no update/delete endpoint.
    """

    __tablename__ = "project_material_request_history"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id",
            name="uq_project_material_history_company_id"),
        _tenant_fk("fk_project_material_history_company_request",
                   "purchase_requests", "purchase_request_id"),
        _tenant_fk("fk_project_material_history_company_project",
                   "projects", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    purchase_request_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str | None] = mapped_column(String(30))
    approval_round: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    approval_level: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSON)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_role: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False, index=True)


class ProjectMaterialRequestAttachment(Base):
    """File attached to a project material request (DB blob, SHA-256).

    Attachments stay on the same purchase-request row after transfer,
    so Procurement sees exactly what the engineer submitted.
    """

    __tablename__ = "project_material_request_attachments"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id",
            name="uq_project_material_attachment_company_id"),
        _tenant_fk("fk_project_material_attachment_company_request",
                   "purchase_requests", "purchase_request_id"),
        _tenant_fk("fk_project_material_attachment_company_project",
                   "projects", "project_id"),
        CheckConstraint(
            "file_size > 0", name="ck_project_material_attachment_size"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    purchase_request_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(250))
    original_filename: Mapped[str] = mapped_column(
        String(250), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
