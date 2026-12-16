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


from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import CompanyMembership
from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
from app.procurement.inventory_models import (
    InventoryReceipt, InventoryReceiptLine,
    ManualInventoryReceipt, ManualInventoryReceiptLine,
)
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.procurement.router import require_membership
from app.security import get_current_user


router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects",
    tags=["Projects"],
)

PROJECT_ADMIN_ROLES = ("company_admin", "procurement_manager")
PROJECT_ASSIGNMENT_ROLES = ("company_admin", "procurement_manager")


class ProjectCreate(BaseModel):
    code: str | None = Field(default=None, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    status: str = "planned"
    start_date: date | None = None
    end_date: date | None = None
    budget_amount: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="AED", min_length=3, max_length=3)


class ProjectUpdate(BaseModel):
    code: str | None = Field(default=None, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    status: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    budget_amount: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class ProjectMemberUpdate(BaseModel):
    project_role: str | None = None
    is_active: bool | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    code: str | None
    name: str
    description: str | None
    status: str
    start_date: date | None
    end_date: date | None
    budget_amount: Decimal | None
    currency: str
    created_by: int
    created_at: datetime
    updated_at: datetime


class ProjectMemberCreate(BaseModel):
    membership_id: str = Field(min_length=1, max_length=36)
    project_role: str = "project_member"


class ProjectMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    project_id: str
    membership_id: str
    project_role: str
    is_active: bool
    assigned_by: int
    assigned_at: datetime
    member_name: str | None = None
    member_email: str | None = None
    is_current_user: bool = False


class ProjectEligibleMemberOut(BaseModel):
    id: str
    full_name: str | None = None
    email: str | None = None
    role: str
    is_active: bool


def _project_or_404(db: Session, company_id: str, project_id: str) -> Project:
    project = db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.company_id == company_id,
        )
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _require_project_manager(
    db: Session,
    company_id: str,
    project_id: str,
    actor_membership: CompanyMembership,
) -> None:
    if actor_membership.role in PROJECT_ASSIGNMENT_ROLES:
        return
    assignment = db.scalar(
        select(ProjectMembership).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.membership_id == actor_membership.id,
            ProjectMembership.project_role == "project_manager",
            ProjectMembership.is_active.is_(True),
        )
    )
    if assignment is None:
        raise HTTPException(status_code=403, detail="Project manager permission is required")


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    company_id: str,
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_membership(company_id, db, user, allowed_roles=PROJECT_ADMIN_ROLES)
    if payload.status not in ("planned", "active", "on_hold", "completed", "cancelled"):
        raise HTTPException(status_code=422, detail="Invalid project status")
    if payload.end_date and payload.start_date and payload.end_date < payload.start_date:
        raise HTTPException(status_code=422, detail="Project end date cannot precede start date")
    project = Project(
        company_id=company_id,
        code=payload.code.strip() if payload.code else None,
        name=payload.name.strip(),
        description=payload.description,
        status=payload.status,
        start_date=payload.start_date,
        end_date=payload.end_date,
        budget_amount=payload.budget_amount,
        currency=payload.currency.upper(),
        created_by=user.id,
    )
    if not project.name:
        raise HTTPException(status_code=422, detail="Project name is required")
    db.add(project)
    try:
        db.commit()
        db.refresh(project)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A project with this code already exists in this company")
    return project


@router.get("", response_model=list[ProjectOut])
def list_projects(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    statement = select(Project).where(Project.company_id == company_id)
    if actor.role not in PROJECT_ADMIN_ROLES:
        statement = statement.join(
            ProjectMembership,
            (ProjectMembership.project_id == Project.id)
            & (ProjectMembership.company_id == Project.company_id),
        ).where(
            ProjectMembership.membership_id == actor.id,
            ProjectMembership.is_active.is_(True),
        )
    return list(db.scalars(statement.order_by(Project.created_at.desc())).unique().all())


@router.get("/purchase-order-options")
def list_purchase_order_project_options(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Minimal active-project choices for purchasing staff creating purchase orders."""
    actor = require_membership(
        company_id, db, user,
        allowed_roles=("company_admin", "procurement_manager", "procurement_user"),
    )
    rows = db.scalars(
        select(Project).where(
            Project.company_id == company_id,
            Project.status.notin_(("completed", "cancelled")),
        ).order_by(Project.name.asc(), Project.id.asc())
    ).all()
    return [
        {"id": row.id, "code": row.code, "name": row.name, "status": row.status}
        for row in rows
    ]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    company_id: str,
    project_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    project = _project_or_404(db, company_id, project_id)
    if actor.role not in PROJECT_ADMIN_ROLES:
        access = db.scalar(select(ProjectMembership.id).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.membership_id == actor.id,
            ProjectMembership.is_active.is_(True),
        ))
        if access is None:
            raise HTTPException(status_code=403, detail="Project membership is required")
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    company_id: str,
    project_id: str,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    project = db.scalar(select(Project).where(
        Project.company_id == company_id,
        Project.id == project_id,
    ).with_for_update())
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    _require_project_manager(db, company_id, project_id, actor)

    changes = payload.model_dump(exclude_unset=True)
    requested_status = changes.get("status")
    allowed_statuses = {"planned", "active", "on_hold", "completed", "cancelled"}
    if requested_status is not None and requested_status not in allowed_statuses:
        raise HTTPException(status_code=422, detail="Invalid project status")
    if requested_status is not None and requested_status != project.status:
        if actor.role not in PROJECT_ADMIN_ROLES:
            raise HTTPException(status_code=403, detail="Only company administrators or procurement managers may change project lifecycle status")
        if project.status in ("completed", "cancelled") and requested_status not in ("active", "on_hold"):
            raise HTTPException(status_code=409, detail="Closed project can only be explicitly reopened to active or on_hold")
    for field in ("code", "name", "description", "status", "start_date", "end_date", "budget_amount", "currency"):
        if field in changes:
            value = changes[field]
            if field == "code":
                value = value.strip() if value else None
            elif field == "name":
                value = value.strip() if value else ""
                if not value:
                    raise HTTPException(status_code=422, detail="Project name is required")
            elif field == "currency" and value is not None:
                value = value.strip().upper()
                if len(value) != 3 or not value.isascii() or not value.isalpha():
                    raise HTTPException(status_code=422, detail="Currency must contain three ASCII letters")
            setattr(project, field, value)
    if project.start_date and project.end_date and project.end_date < project.start_date:
        raise HTTPException(status_code=422, detail="Project end date cannot precede start date")
    try:
        db.commit()
        db.refresh(project)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Project code is already used in this company")
    return project


@router.post(
    "/{project_id}/members",
    response_model=ProjectMemberOut,
    status_code=status.HTTP_201_CREATED,
)
def assign_project_member(
    company_id: str,
    project_id: str,
    payload: ProjectMemberCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    _project_or_404(db, company_id, project_id)
    _require_project_manager(db, company_id, project_id, actor)

    target = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.id == payload.membership_id,
            CompanyMembership.is_active.is_(True),
        )
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Active company membership not found")
    if payload.project_role not in (
        "project_manager", "project_engineer", "site_supervisor",
        "project_member", "project_viewer",
    ):
        raise HTTPException(status_code=422, detail="Invalid project role")
    if payload.project_role == "project_manager" and actor.role not in PROJECT_ASSIGNMENT_ROLES:
        raise HTTPException(status_code=403, detail="Only company administrators or procurement managers may appoint project managers")

    existing_assignment = db.scalar(
        select(ProjectMembership).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.membership_id == target.id,
        ).with_for_update()
    )
    if existing_assignment is not None:
        if existing_assignment.is_active:
            raise HTTPException(status_code=409, detail="This employee is already assigned to the project")
        # Reactivate the existing unique assignment instead of inserting a
        # duplicate row that would violate uq_project_membership_assignment.
        existing_assignment.project_role = payload.project_role
        existing_assignment.is_active = True
        existing_assignment.assigned_by = user.id
        existing_assignment.assigned_at = _project_now()
        try:
            db.commit()
            db.refresh(existing_assignment)
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="The project assignment could not be reactivated")
        return existing_assignment

    assignment = ProjectMembership(
        company_id=company_id,
        project_id=project_id,
        membership_id=target.id,
        project_role=payload.project_role,
        assigned_by=user.id,
    )
    db.add(assignment)
    try:
        db.commit()
        db.refresh(assignment)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This employee is already assigned to the project")
    return assignment


@router.patch("/{project_id}/members/{membership_id}", response_model=ProjectMemberOut)
def update_project_member(
    company_id: str,
    project_id: str,
    membership_id: str,
    payload: ProjectMemberUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    _project_or_404(db, company_id, project_id)
    _require_project_manager(db, company_id, project_id, actor)
    assignment = db.scalar(select(ProjectMembership).where(
        ProjectMembership.company_id == company_id,
        ProjectMembership.project_id == project_id,
        ProjectMembership.id == membership_id,
    ).with_for_update())
    if assignment is None:
        raise HTTPException(status_code=404, detail="Project member assignment not found")
    changes = payload.model_dump(exclude_unset=True)
    new_role = changes.get("project_role", assignment.project_role)
    new_active = changes.get("is_active", assignment.is_active)
    allowed_roles = {"project_manager", "project_engineer", "site_supervisor", "project_member", "project_viewer"}
    if new_role not in allowed_roles:
        raise HTTPException(status_code=422, detail="Invalid project role")
    if new_role == "project_manager" and actor.role not in PROJECT_ASSIGNMENT_ROLES:
        raise HTTPException(status_code=403, detail="Only company administrators or procurement managers may appoint project managers")
    if assignment.project_role == "project_manager" and (new_role != "project_manager" or not new_active):
        remaining = db.scalar(select(func.count(ProjectMembership.id)).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.project_role == "project_manager",
            ProjectMembership.is_active.is_(True),
            ProjectMembership.id != assignment.id,
        )) or 0
        if remaining == 0:
            raise HTTPException(status_code=409, detail="A project must retain at least one active project manager")
    assignment.project_role = new_role
    assignment.is_active = new_active
    if new_active:
        assignment.assigned_by = user.id
        assignment.assigned_at = _project_now()
    db.commit()
    db.refresh(assignment)
    return assignment


@router.get("/{project_id}/members", response_model=list[ProjectMemberOut])
def list_project_members(
    company_id: str,
    project_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    _project_or_404(db, company_id, project_id)
    membership_access = db.scalar(
        select(ProjectMembership.id).where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.membership_id == actor.id,
            ProjectMembership.is_active.is_(True),
        )
    )
    if actor.role not in PROJECT_ADMIN_ROLES and membership_access is None:
        raise HTTPException(status_code=403, detail="Project membership is required")
    rows = db.execute(
        select(ProjectMembership, User.full_name, User.email, User.id)
        .join(
            CompanyMembership,
            (CompanyMembership.company_id == ProjectMembership.company_id)
            & (CompanyMembership.id == ProjectMembership.membership_id),
        )
        .join(User, User.id == CompanyMembership.user_id)
        .where(
            ProjectMembership.company_id == company_id,
            ProjectMembership.project_id == project_id,
            ProjectMembership.is_active.is_(True),
            CompanyMembership.is_active.is_(True),
        )
        .order_by(ProjectMembership.assigned_at.asc())
    ).all()
    return [
        ProjectMemberOut.model_validate({
            **{column.name: getattr(assignment, column.name) for column in ProjectMembership.__table__.columns},
            "member_name": full_name,
            "member_email": email,
            "is_current_user": user_id == user.id,
        })
        for assignment, full_name, email, user_id in rows
    ]


@router.get("/{project_id}/cost-summary")
def project_cost_summary(
    company_id: str,
    project_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    _project_or_404(db, company_id, project_id)
    if actor.role not in PROJECT_ADMIN_ROLES:
        access = db.scalar(
            select(ProjectMembership.id)
            .join(
                CompanyMembership,
                (CompanyMembership.company_id == ProjectMembership.company_id)
                & (CompanyMembership.id == ProjectMembership.membership_id),
            )
            .where(
                ProjectMembership.company_id == company_id,
                ProjectMembership.project_id == project_id,
                ProjectMembership.membership_id == actor.id,
                ProjectMembership.is_active.is_(True),
                CompanyMembership.is_active.is_(True),
            )
        )
        if access is None:
            raise HTTPException(status_code=403, detail="Project membership is required")

    committed_rows = db.execute(
        select(PurchaseOrder.currency, func.sum(PurchaseOrder.total_amount))
        .where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.project_id == project_id,
            PurchaseOrder.status.in_(("issued", "received")),
        )
        .group_by(PurchaseOrder.currency)
        .order_by(PurchaseOrder.currency)
    ).all()

    manual_committed_rows = db.execute(
        select(ManualPurchaseOrder.currency, func.sum(ManualPurchaseOrder.total_amount))
        .where(
            ManualPurchaseOrder.company_id == company_id,
            ManualPurchaseOrder.project_id == project_id,
            ManualPurchaseOrder.status.in_(("issued", "received")),
        )
        .group_by(ManualPurchaseOrder.currency)
        .order_by(ManualPurchaseOrder.currency)
    ).all()

    manual_received_rows = db.execute(
        select(
            ManualPurchaseOrder.currency,
            func.sum(ManualInventoryReceiptLine.quantity * ManualPurchaseOrderItem.unit_price),
        )
        .join(
            ManualPurchaseOrderItem,
            (ManualPurchaseOrderItem.company_id == ManualPurchaseOrder.company_id)
            & (ManualPurchaseOrderItem.purchase_order_id == ManualPurchaseOrder.id),
        )
        .join(
            ManualInventoryReceipt,
            (ManualInventoryReceipt.company_id == ManualPurchaseOrder.company_id)
            & (ManualInventoryReceipt.purchase_order_id == ManualPurchaseOrder.id),
        )
        .join(
            ManualInventoryReceiptLine,
            (ManualInventoryReceiptLine.company_id == ManualInventoryReceipt.company_id)
            & (ManualInventoryReceiptLine.receipt_id == ManualInventoryReceipt.id)
            & (ManualInventoryReceiptLine.purchase_order_id == ManualPurchaseOrder.id)
            & (ManualInventoryReceiptLine.purchase_order_item_id == ManualPurchaseOrderItem.id),
        )
        .where(
            ManualPurchaseOrder.company_id == company_id,
            ManualPurchaseOrder.project_id == project_id,
            ManualPurchaseOrder.status.in_(("issued", "received")),
            ManualInventoryReceipt.status == "posted",
        )
        .group_by(ManualPurchaseOrder.currency)
        .order_by(ManualPurchaseOrder.currency)
    ).all()

    received_rows = db.execute(
        select(
            PurchaseOrder.currency,
            func.sum(InventoryReceiptLine.quantity * PurchaseOrderItem.unit_price),
        )
        .join(
            PurchaseOrderItem,
            (PurchaseOrderItem.company_id == PurchaseOrder.company_id)
            & (PurchaseOrderItem.purchase_order_id == PurchaseOrder.id),
        )
        .join(
            InventoryReceipt,
            (InventoryReceipt.company_id == PurchaseOrder.company_id)
            & (InventoryReceipt.purchase_order_id == PurchaseOrder.id),
        )
        .join(
            InventoryReceiptLine,
            (InventoryReceiptLine.company_id == InventoryReceipt.company_id)
            & (InventoryReceiptLine.receipt_id == InventoryReceipt.id)
            & (InventoryReceiptLine.purchase_order_id == PurchaseOrder.id)
            & (InventoryReceiptLine.purchase_order_item_id == PurchaseOrderItem.id),
        )
        .where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.project_id == project_id,
            PurchaseOrder.status.in_(("issued", "received")),
            InventoryReceipt.status == "posted",
        )
        .group_by(PurchaseOrder.currency)
        .order_by(PurchaseOrder.currency)
    ).all()

    committed_totals = {}
    for currency, amount in [*committed_rows, *manual_committed_rows]:
        committed_totals[currency] = committed_totals.get(currency, Decimal("0")) + (amount or Decimal("0")).quantize(Decimal("0.0001"))
    received_totals = {}
    for currency, amount in [*received_rows, *manual_received_rows]:
        received_totals[currency] = received_totals.get(currency, Decimal("0")) + (amount or Decimal("0")).quantize(Decimal("0.0001"))

    return {
        "project_id": project_id,
        "committed_purchase_orders": [
            {"currency": currency, "amount": str(amount)}
            for currency, amount in sorted(committed_totals.items())
        ],
        "received_merchandise_value": [
            {"currency": currency, "amount": str(amount)}
            for currency, amount in sorted(received_totals.items())
        ],
        "received_value_basis": "accepted posted receipt quantities multiplied by purchase-order item unit prices; excludes order-level tax, discounts, freight and posted supplier-invoice adjustments",
    }


@router.get("/{project_id}/eligible-members", response_model=list[ProjectEligibleMemberOut])
def list_eligible_project_members(
    company_id: str,
    project_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    actor = require_membership(company_id, db, user)
    _project_or_404(db, company_id, project_id)
    _require_project_manager(db, company_id, project_id, actor)
    rows = db.execute(
        select(CompanyMembership, User.full_name, User.email)
        .join(User, User.id == CompanyMembership.user_id)
        .where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.is_active.is_(True),
            ~select(ProjectMembership.id).where(
                ProjectMembership.company_id == company_id,
                ProjectMembership.project_id == project_id,
                ProjectMembership.membership_id == CompanyMembership.id,
                ProjectMembership.is_active.is_(True),
            ).exists(),
        )
        .order_by(User.full_name.asc(), User.email.asc())
    ).all()
    return [
        ProjectEligibleMemberOut(
            id=membership.id,
            full_name=full_name,
            email=email,
            role=membership.role,
            is_active=membership.is_active,
        )
        for membership, full_name, email in rows
    ]
