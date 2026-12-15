"""Company-scoped project and project-team models."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _project_id() -> str:
    return str(uuid4())


def _project_now() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    """A project owned by exactly one NOVA company."""

    __tablename__ = "procurement_projects"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_project_company_id"),
        UniqueConstraint("company_id", "code", name="uq_project_company_code"),
        CheckConstraint(
            "status IN ('planned','active','on_hold','completed','cancelled')",
            name="ck_project_status",
        ),
        CheckConstraint(
            "budget_amount IS NULL OR budget_amount >= 0",
            name="ck_project_budget_nonnegative",
        ),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="ck_project_dates_ordered",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_project_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="AED")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_project_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_project_now, onupdate=_project_now)


class ProjectMembership(Base):
    """Assign an existing active company membership to a project."""

    __tablename__ = "procurement_project_memberships"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "project_id", "membership_id",
            name="uq_project_membership_assignment",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["procurement_projects.company_id", "procurement_projects.id"],
            name="fk_project_membership_project_company",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["company_id", "membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_project_membership_company_membership",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "project_role IN ('project_manager','project_engineer','site_supervisor','project_member','project_viewer')",
            name="ck_project_membership_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_project_id)
    company_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    membership_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_role: Mapped[str] = mapped_column(String(30), nullable=False, default="project_member")
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    assigned_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_project_now)
