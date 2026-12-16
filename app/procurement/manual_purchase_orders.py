
"""Manual purchase orders, independent from RFQ and award workflows."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import (
    DateTime, ForeignKey, ForeignKeyConstraint, JSON, Numeric, String, Text, UniqueConstraint, select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.models import CompanyMembership, ProcurementSupplier
from app.procurement.materials import MaterialCatalogItem
from app.procurement.quotations import require_company_access
from app.procurement.po_numbering import generate_purchase_order_number
from app.security import get_current_user
from app.procurement.inventory_models import ManualInventoryReceipt


router = APIRouter(prefix="/procurement", tags=["Manual Purchase Orders"])

CREATE_ROLES = ("company_admin", "procurement_manager", "procurement_user")
ISSUE_ROLES = ("company_admin", "procurement_manager")
CANCEL_ROLES = ("company_admin", "procurement_manager")


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


class ManualPurchaseOrder(Base):
    __tablename__ = "procurement_manual_purchase_orders"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_manual_po_company_id"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_manual_po_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["procurement_projects.company_id", "procurement_projects.id"],
            name="fk_manual_po_company_project",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    supplier_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_suppliers.id"), nullable=False, index=True
    )
    po_number: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", nullable=False, index=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_name: Mapped[str | None] = mapped_column(String(250))
    cost_center: Mapped[str | None] = mapped_column(String(120))

    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    supplier_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_email_snapshot: Mapped[str | None] = mapped_column(String(254))
    supplier_phone_snapshot: Mapped[str | None] = mapped_column(String(40))

    payment_terms_snapshot: Mapped[str | None] = mapped_column(Text)
    delivery_terms_snapshot: Mapped[str | None] = mapped_column(Text)
    delivery_days_snapshot: Mapped[int | None] = mapped_column()
    delivery_location_snapshot: Mapped[str | None] = mapped_column(Text)

    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    issued_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ManualPurchaseOrderItem(Base):
    __tablename__ = "procurement_manual_purchase_order_items"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_manual_po_item_company_id"),
        UniqueConstraint("company_id", "purchase_order_id", "id", name="uq_manual_po_item_company_order_id"),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"],
            name="fk_manual_po_item_company_order",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["company_id", "catalog_item_id"],
            ["material_catalog_items.company_id", "material_catalog_items.id"],
            name="fk_manual_po_item_company_catalog_material",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    purchase_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_description: Mapped[str] = mapped_column(Text, nullable=False)
    catalog_item_id: Mapped[str | None] = mapped_column(String(36))
    item_no: Mapped[str | None] = mapped_column(String(80))
    specification: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManualPurchaseOrderAudit(Base):
    __tablename__ = "procurement_manual_purchase_order_audits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"],
            name="fk_manual_po_audit_company_order",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    purchase_order_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_manual_purchase_orders.id"),
        nullable=False,
        index=True,
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    before_state: Mapped[dict | None] = mapped_column(JSON)
    after_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ManualPurchaseOrderItemCreate(BaseModel):
    catalog_item_id: str | None = Field(default=None, max_length=36)
    item_no: str | None = Field(default=None, max_length=80)
    item_description: str = Field(min_length=2, max_length=2000)
    specification: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=120)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("item_description", "unit")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("specification", "category", "notes")
    @classmethod
    def clean_optional_text(cls, value):
        value = value.strip() if value else None
        return value or None


class ManualPurchaseOrderCreate(BaseModel):
    supplier_id: str = Field(min_length=1, max_length=36)
    currency: str = Field(default="AED", min_length=3, max_length=3)
    project_id: str | None = Field(default=None, max_length=36)
    project_name: str | None = Field(default=None, max_length=250)
    cost_center: str | None = Field(default=None, max_length=120)

    tax_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4
    )
    discount_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4
    )
    payment_terms: str | None = Field(default=None, max_length=4000)
    delivery_terms: str | None = Field(default=None, max_length=4000)
    delivery_days: int | None = Field(default=None, ge=0, le=36500)
    delivery_location: str | None = Field(default=None, max_length=2000)
    items: list[ManualPurchaseOrderItemCreate] = Field(min_length=1, max_length=200)

    @field_validator("supplier_id")
    @classmethod
    def clean_supplier_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Supplier is required")
        return value

    @field_validator("currency")
    @classmethod
    def clean_currency(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("Currency must contain exactly three ASCII letters")
        return value

    @field_validator(
        "project_name", "cost_center", "payment_terms",
        "delivery_terms", "delivery_location",
    )
    @classmethod
    def clean_optional_fields(cls, value):
        value = value.strip() if value else None
        return value or None


class IssueManualPurchaseOrderRequest(BaseModel):
    comment: str = Field(min_length=3, max_length=2000)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Issue comment is required")
        return value


class CancelManualPurchaseOrderRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Cancellation reason is required")
        return value


def resolve_manual_po_project(db: Session, company_id: str, project_id: str | None):
    if not project_id:
        return None
    # Local import avoids coupling the Projects router to this module.
    from app.procurement.projects import Project

    project = db.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.company_id == company_id,
        ).with_for_update()
    )
    if project is None:
        raise HTTPException(404, "Project not found in this company")
    if project.status in ("completed", "cancelled"):
        raise HTTPException(409, "Closed projects cannot receive new purchase orders")
    return project


def require_po_role(
    db: Session,
    company_id: str,
    user: User,
    allowed_roles: tuple[str, ...],
) -> CompanyMembership:
    member = require_company_access(db, company_id, user, write=False)
    if member.role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to perform this purchase order action",
        )
    return member


def get_order_or_404(
    db: Session, company_id: str, order_id: str, lock: bool = False
):
    statement = select(ManualPurchaseOrder).where(
        ManualPurchaseOrder.id == order_id,
        ManualPurchaseOrder.company_id == company_id,
    )
    if lock:
        statement = statement.with_for_update()
    order = db.scalar(statement)
    if order is None:
        raise HTTPException(404, "Manual purchase order not found")
    return order


def get_items(db: Session, order_id: str):
    return list(
        db.scalars(
            select(ManualPurchaseOrderItem)
            .where(ManualPurchaseOrderItem.purchase_order_id == order_id)
            .order_by(ManualPurchaseOrderItem.id)
        ).all()
    )


def order_state(order: ManualPurchaseOrder) -> dict:
    return {
        "purchase_order_id": order.id,
        "po_number": order.po_number,
        "status": order.status,
        "total_amount": str(order.total_amount),
        "currency": order.currency,
        "project_id": order.project_id,
        "project_name": order.project_name,
        "cost_center": order.cost_center,
        "cancellation_reason": order.cancellation_reason,
    }


def order_response(db: Session, order: ManualPurchaseOrder) -> dict:
    return {
        "id": order.id,
        "company_id": order.company_id,
        "award_decision_id": None,
        "rfq_id": None,
        "quotation_id": None,
        "supplier_id": order.supplier_id,
        "po_number": order.po_number,
        "status": order.status,
        "currency": order.currency,
        "subtotal": order.subtotal,
        "tax_amount": order.tax_amount,
        "discount_amount": order.discount_amount,
        "total_amount": order.total_amount,
        "supplier_name_snapshot": order.supplier_name_snapshot,
        "supplier_email_snapshot": order.supplier_email_snapshot,
        "supplier_phone_snapshot": order.supplier_phone_snapshot,
        "quotation_number_snapshot": None,
        "payment_terms_snapshot": order.payment_terms_snapshot,
        "delivery_terms_snapshot": order.delivery_terms_snapshot,
        "delivery_days_snapshot": order.delivery_days_snapshot,
        "delivery_location_snapshot": order.delivery_location_snapshot,
        "project_id": order.project_id,
        "project_name": order.project_name,
        "cost_center": order.cost_center,
        "cancellation_reason": order.cancellation_reason,
        "cancelled_by": order.cancelled_by,
        "cancelled_at": order.cancelled_at,
        "award_snapshot": {"source": "manual"},
        "created_by": order.created_by,
        "created_at": order.created_at,
        "issued_by": order.issued_by,
        "issued_at": order.issued_at,
        "source": "manual",
        "items": [
            {
                "id": item.id,
                "item_description": item.item_description,
                "catalog_item_id": item.catalog_item_id,
                "item_id": item.catalog_item_id,
                "item_no": item.item_no,
                "specification": item.specification,
                "category": item.category,
                "quantity": item.quantity,
                "unit": item.unit,
                "unit_price": item.unit_price,
                "line_total": item.line_total,
                "currency": item.currency,
                "lead_time_days": None,
                "notes": item.notes,
            }
            for item in get_items(db, order.id)
        ],
    }


@router.post(
    "/companies/{company_id}/manual-purchase-orders",
    status_code=201,
)
def create_manual_purchase_order(
    company_id: str,
    payload: ManualPurchaseOrderCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_po_role(db, company_id, user, CREATE_ROLES)

    catalog_items_by_id = {}
    for line in payload.items:
        if line.catalog_item_id:
            catalog_item = db.scalar(
                select(MaterialCatalogItem).where(
                    MaterialCatalogItem.id == line.catalog_item_id,
                    MaterialCatalogItem.company_id == company_id,
                    MaterialCatalogItem.is_active.is_(True),
                )
            )
            if catalog_item is None:
                raise HTTPException(422, "Selected catalog item is not active in this company")
            if line.item_no and line.item_no.strip().casefold() != catalog_item.item_no.casefold():
                raise HTTPException(422, "Catalog item number does not match the selected item")
            if line.unit.strip().casefold() != catalog_item.unit.strip().casefold():
                raise HTTPException(
                    422,
                    f"Unit does not match catalog item {catalog_item.item_no}: "
                    f"expected {catalog_item.unit}, received {line.unit}",
                )
            catalog_items_by_id[line.catalog_item_id] = catalog_item

    project = resolve_manual_po_project(db, company_id, payload.project_id)

    supplier = db.scalar(
        select(ProcurementSupplier).where(
            ProcurementSupplier.id == payload.supplier_id,
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.is_active.is_(True),
        )
    )
    if supplier is None:
        raise HTTPException(
            status_code=404,
            detail="Active supplier not found in this company",
        )

    subtotal = sum(
        (money(item.quantity * item.unit_price) for item in payload.items),
        Decimal("0"),
    )
    tax = money(payload.tax_amount)
    discount = money(payload.discount_amount)

    if subtotal <= 0:
        raise HTTPException(
            status_code=422,
            detail="Purchase order merchandise subtotal must be greater than zero",
        )

    if discount > subtotal:
        raise HTTPException(
            status_code=422,
            detail="Discount cannot exceed the merchandise subtotal",
        )

    total = money(subtotal + tax - discount)
    if total < 0:
        raise HTTPException(
            status_code=422,
            detail="Purchase order total cannot be negative",
        )

    order_id = new_id()
    po_number = generate_purchase_order_number(db, company_id)

    order = ManualPurchaseOrder(
        id=order_id,
        company_id=company_id,
        supplier_id=supplier.id,
        po_number=po_number,
        status="draft",
        currency=payload.currency,
        project_id=project.id if project else None,
        project_name=project.name if project else payload.project_name,
        cost_center=payload.cost_center,
        subtotal=subtotal,
        tax_amount=tax,
        discount_amount=discount,
        total_amount=total,
        supplier_name_snapshot=supplier.name,
        supplier_email_snapshot=supplier.email,
        supplier_phone_snapshot=supplier.phone,
        payment_terms_snapshot=payload.payment_terms,
        delivery_terms_snapshot=payload.delivery_terms,
        delivery_days_snapshot=payload.delivery_days,
        delivery_location_snapshot=payload.delivery_location,
        created_by=user.id,
    )

    db.add(order)
    db.flush()

    for item in payload.items:
        db.add(
            ManualPurchaseOrderItem(
                company_id=company_id,
                purchase_order_id=order.id,
                item_description=item.item_description,
                catalog_item_id=item.catalog_item_id,
                item_no=(
                    catalog_items_by_id[item.catalog_item_id].item_no
                    if item.catalog_item_id
                    else item.item_no
                ),
                specification=item.specification,
                category=item.category,
                quantity=item.quantity,
                unit=item.unit,
                unit_price=item.unit_price,
                line_total=money(item.quantity * item.unit_price),
                currency=payload.currency,
                notes=item.notes,
            )
        )

    db.add(
        ManualPurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="created",
            reason="Manual purchase order created as draft",
            before_state=None,
            after_state=order_state(order),
        )
    )

    db.commit()
    db.refresh(order)
    return order_response(db, order)


@router.get("/companies/{company_id}/manual-purchase-orders")
def list_manual_purchase_orders(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False)
    orders = db.scalars(
        select(ManualPurchaseOrder)
        .where(ManualPurchaseOrder.company_id == company_id)
        .order_by(ManualPurchaseOrder.created_at.desc())
    ).all()
    return [order_response(db, order) for order in orders]


@router.post(
    "/companies/{company_id}/manual-purchase-orders/{order_id}/issue"
)
def issue_manual_purchase_order(
    company_id: str,
    order_id: str,
    payload: IssueManualPurchaseOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_po_role(db, company_id, user, ISSUE_ROLES)
    order = get_order_or_404(db, company_id, order_id, lock=True)

    if order.status != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only draft purchase orders can be issued",
        )
    if not get_items(db, order.id):
        raise HTTPException(
            status_code=409,
            detail="A purchase order without line items cannot be issued",
        )

    supplier = db.scalar(
        select(ProcurementSupplier)
        .where(
            ProcurementSupplier.id == order.supplier_id,
            ProcurementSupplier.company_id == company_id,
        )
        .with_for_update()
    )
    if supplier is None or not supplier.is_active:
        raise HTTPException(
            status_code=409,
            detail="The purchase order supplier is missing or inactive; the order cannot be issued",
        )

    before = order_state(order)
    order.status = "issued"
    order.issued_by = user.id
    order.issued_at = utc_now()

    db.add(
        ManualPurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="issued",
            reason=payload.comment,
            before_state=before,
            after_state=order_state(order),
        )
    )
    db.commit()
    db.refresh(order)
    return order_response(db, order)


@router.post(
    "/companies/{company_id}/manual-purchase-orders/{order_id}/cancel"
)
def cancel_manual_purchase_order(
    company_id: str,
    order_id: str,
    payload: CancelManualPurchaseOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_po_role(db, company_id, user, CANCEL_ROLES)
    order = get_order_or_404(db, company_id, order_id, lock=True)

    if order.status not in ("draft", "issued"):
        raise HTTPException(
            status_code=409,
            detail="Only draft or issued purchase orders can be cancelled",
        )

    posted_receipt = db.scalar(select(ManualInventoryReceipt.id).where(
        ManualInventoryReceipt.company_id == company_id,
        ManualInventoryReceipt.purchase_order_id == order.id,
        ManualInventoryReceipt.status == "posted",
    ).limit(1))
    if posted_receipt:
        raise HTTPException(
            status_code=409,
            detail="A purchase order with posted goods receipts cannot be cancelled. Resolve or formally close the remaining quantity instead.",
        )

    before = order_state(order)
    order.status = "cancelled"
    order.cancellation_reason = payload.reason
    order.cancelled_by = user.id
    order.cancelled_at = utc_now()

    db.add(
        ManualPurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="cancelled",
            reason=payload.reason,
            before_state=before,
            after_state=order_state(order),
        )
    )

    db.commit()
    db.refresh(order)
    return order_response(db, order)
