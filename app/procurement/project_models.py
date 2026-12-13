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
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Numeric, String, Text, UniqueConstraint, select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base

PROJECT_STATUSES = (
    "tender", "planned", "active", "on_hold", "completed", "cancelled",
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
            "status IN ('tender','planned','active','on_hold',"
            "'completed','cancelled')",
            name="ck_project_status"),
        CheckConstraint(
            "contract_value >= 0 AND approved_budget >= 0",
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
        String(20), default="planned", server_default="planned",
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
