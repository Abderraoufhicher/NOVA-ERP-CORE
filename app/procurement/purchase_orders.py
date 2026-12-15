
"""Purchase orders generated only from approved procurement award decisions."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    Boolean, DateTime, ForeignKey, ForeignKeyConstraint, JSON, Numeric, String, Text,
    UniqueConstraint, select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.award_models import ProcurementAwardDecision
from app.procurement.models import (
    CompanyMembership,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQ,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
    PurchaseRequest,
)
from app.procurement.po_numbering import generate_purchase_order_number
from app.procurement.project_models import Project, validate_project_id
from app.procurement.inventory_models import InventoryReceipt
from app.procurement.quotations import READ_ROLES, require_company_access
from app.security import get_current_user


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


router = APIRouter(prefix="/procurement", tags=["Purchase Orders"])

CREATE_ROLES = ("company_admin", "procurement_manager", "procurement_user")
ISSUE_ROLES = ("company_admin", "procurement_manager", "general_manager")


class PurchaseOrder(Base):
    __tablename__ = "procurement_purchase_orders"
    __table_args__ = (
        UniqueConstraint("award_decision_id", name="uq_po_award_decision"),
        UniqueConstraint("company_id", "po_number", name="uq_po_company_number"),
        UniqueConstraint("company_id", "id", name="uq_po_company_id"),
        UniqueConstraint("rfq_id", "id", name="uq_po_rfq_id"),
        ForeignKeyConstraint(
            ["company_id", "award_decision_id"],
            ["procurement_award_decisions.company_id", "procurement_award_decisions.id"],
            name="fk_po_company_award_decision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "award_decision_id", "rfq_id", "quotation_id", "supplier_id"],
            [
                "procurement_award_decisions.company_id",
                "procurement_award_decisions.id",
                "procurement_award_decisions.rfq_id",
                "procurement_award_decisions.quotation_id",
                "procurement_award_decisions.supplier_id",
            ],
            name="fk_po_company_award_source_chain",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "rfq_id"],
            ["procurement_rfqs.company_id", "procurement_rfqs.id"],
            name="fk_po_company_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_po_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_po_company_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_po_company_purchase_request",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    award_decision_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_award_decisions.id"), nullable=False, index=True
    )
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement_rfqs.id"), nullable=False, index=True)
    quotation_id: Mapped[str] = mapped_column(ForeignKey("procurement_quotations.id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("procurement_suppliers.id"), nullable=False, index=True)

    po_number: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    project_name: Mapped[str | None] = mapped_column(String(250))
    cost_center: Mapped[str | None] = mapped_column(String(120))

    # Enterprise batch 2 header extension (ent20261213b).
    supplier_contact_name_snapshot: Mapped[str | None] = mapped_column(String(150))
    supplier_whatsapp_snapshot: Mapped[str | None] = mapped_column(String(40))
    project_reference: Mapped[str | None] = mapped_column(String(120))
    # Enterprise batch 4: structured project link; the free-text
    # project_reference above is kept for history.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Batch 2: originating purchase request (via the RFQ), so the
    # project material request -> PO link needs no free-text match.
    purchase_request_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36))
    notes: Mapped[str | None] = mapped_column(Text)
    stamp_ref: Mapped[str | None] = mapped_column(String(500))
    signature_ref: Mapped[str | None] = mapped_column(String(500))
    discount_type: Mapped[str] = mapped_column(
        String(10), default="fixed", server_default="fixed", nullable=False
    )
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    requires_reapproval: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    amendment_count: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False
    )
    last_amended_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    is_closed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    supplier_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_email_snapshot: Mapped[str | None] = mapped_column(String(254))
    supplier_phone_snapshot: Mapped[str | None] = mapped_column(String(40))
    quotation_number_snapshot: Mapped[str | None] = mapped_column(String(100))
    payment_terms_snapshot: Mapped[str | None] = mapped_column(Text)
    delivery_terms_snapshot: Mapped[str | None] = mapped_column(Text)
    delivery_days_snapshot: Mapped[int | None] = mapped_column()
    delivery_location_snapshot: Mapped[str | None] = mapped_column(Text)

    award_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)

    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    issued_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PurchaseOrderItem(Base):
    __tablename__ = "procurement_purchase_order_items"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_purchase_order_item_company_id"),
        UniqueConstraint("company_id", "purchase_order_id", "id", name="uq_purchase_order_item_company_order_id"),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"],
            name="fk_purchase_order_item_company_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "purchase_order_id"],
            ["procurement_purchase_orders.rfq_id", "procurement_purchase_orders.id"],
            name="fk_purchase_order_item_matching_rfq",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["rfq_id", "source_quotation_item_id"],
            ["procurement_quotation_items.rfq_id", "procurement_quotation_items.id"],
            name="fk_purchase_order_item_matching_quotation_rfq",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    rfq_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_rfqs.id"), nullable=False, index=True
    )
    purchase_order_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_purchase_orders.id"), nullable=False, index=True
    )
    source_quotation_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("procurement_quotation_items.id")
    )
    item_description: Mapped[str] = mapped_column(Text, nullable=False)
    specification: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    lead_time_days: Mapped[int | None] = mapped_column()
    notes: Mapped[str | None] = mapped_column(Text)

    # Enterprise batch 2 line extension (ent20261213b).
    item_code: Mapped[str | None] = mapped_column(String(80))
    discount_type: Mapped[str] = mapped_column(
        String(10), default="fixed", server_default="fixed", nullable=False
    )
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    tax_rate_percent: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )
    cancelled_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), server_default="0", nullable=False
    )


class PurchaseOrderAudit(Base):
    __tablename__ = "procurement_purchase_order_audits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"],
            name="fk_purchase_order_audit_company_order",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    purchase_order_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_purchase_orders.id"), nullable=False, index=True
    )
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    before_state: Mapped[dict | None] = mapped_column(JSON)
    after_state: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class CreatePurchaseOrderRequest(BaseModel):
    # Optional: link the award PO to a project. Without it, the
    # project of the RFQ's purchase request is inherited if set.
    project_id: str | None = Field(default=None, max_length=36)
    project_reference: str | None = Field(default=None, max_length=120)


class IssuePurchaseOrderRequest(BaseModel):
    comment: str = Field(min_length=3, max_length=2000)


class CancelPurchaseOrderRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class PurchaseOrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    item_description: str
    specification: str | None
    category: str | None
    quantity: Decimal
    unit: str
    unit_price: Decimal
    line_total: Decimal
    currency: str
    lead_time_days: int | None
    notes: str | None
    item_code: str | None = None
    discount_type: str = "fixed"
    discount_percent: Decimal | None = None
    discount_amount: Decimal = Decimal("0")
    tax_rate_percent: Decimal | None = None
    tax_amount: Decimal = Decimal("0")
    ordered_quantity: Decimal | None = None
    received_quantity: Decimal = Decimal("0")
    cancelled_quantity: Decimal = Decimal("0")
    remaining_quantity: Decimal | None = None
    invoiced_quantity: Decimal = Decimal("0")


class PurchaseOrderOut(BaseModel):
    id: str
    company_id: str
    award_decision_id: str
    rfq_id: str
    quotation_id: str
    supplier_id: str
    po_number: str
    status: str
    currency: str

    project_name: str | None
    cost_center: str | None
    supplier_contact_name_snapshot: str | None = None
    supplier_whatsapp_snapshot: str | None = None
    project_reference: str | None = None
    project_id: str | None = None
    project_code: str | None = None
    purchase_request_id: str | None = None
    purchase_request_number: str | None = None
    warehouse_id: str | None = None
    notes: str | None = None
    stamp_ref: str | None = None
    signature_ref: str | None = None
    discount_type: str = "fixed"
    discount_percent: Decimal | None = None
    requires_reapproval: bool = False
    amendment_count: int = 0
    is_closed: bool = False
    computed_status: str = "open"

    subtotal: Decimal
    tax_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal

    supplier_name_snapshot: str
    supplier_email_snapshot: str | None
    supplier_phone_snapshot: str | None
    quotation_number_snapshot: str | None
    payment_terms_snapshot: str | None
    delivery_terms_snapshot: str | None
    delivery_days_snapshot: int | None
    delivery_location_snapshot: str | None

    award_snapshot: dict

    cancellation_reason: str | None
    cancelled_by: int | None
    cancelled_at: datetime | None

    created_by: int
    created_at: datetime
    issued_by: int | None
    issued_at: datetime | None

    items: list[PurchaseOrderItemOut]


def _membership(db: Session, company_id: str, user: User, roles: tuple[str, ...]):
    member: CompanyMembership = require_company_access(db, company_id, user, write=False)
    if member.role not in roles:
        raise HTTPException(403, "You do not have permission to perform this purchase order action")
    return member


def _order_or_404(db: Session, company_id: str, order_id: str, lock: bool = False):
    stmt = select(PurchaseOrder).where(
        PurchaseOrder.id == order_id,
        PurchaseOrder.company_id == company_id,
    )
    if lock:
        stmt = stmt.with_for_update()

    order = db.scalar(stmt)

    if order is None:
        raise HTTPException(404, "Purchase order not found")

    return order


def _items(db: Session, company_id: str, order_id: str):
    return list(
        db.scalars(
            select(PurchaseOrderItem)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .where(
                PurchaseOrderItem.company_id == company_id,
                PurchaseOrderItem.purchase_order_id == order_id,
                PurchaseOrder.company_id == company_id,
            )
            .order_by(PurchaseOrderItem.id)
        ).all()
    )


def _response(db: Session, order: PurchaseOrder) -> PurchaseOrderOut:
    from app.procurement.po_lifecycle import (
        computed_status,
        enrich_lines,
        line_quantities,
    )

    data = {
        column.name: getattr(order, column.name)
        for column in PurchaseOrder.__table__.columns
    }
    items = _items(db, order.company_id, order.id)
    quantities = line_quantities(db, order.company_id, order.id, "rfq")
    enriched = enrich_lines(items, quantities)
    data["computed_status"] = computed_status(order, items, quantities)
    project = db.scalar(select(Project).where(
        Project.company_id == order.company_id,
        Project.id == order.project_id)) if order.project_id else None
    data["project_code"] = project.project_code if project else None
    if project and not data.get("project_name"):
        data["project_name"] = project.name
    source_request = db.scalar(select(PurchaseRequest).where(
        PurchaseRequest.company_id == order.company_id,
        PurchaseRequest.id == order.purchase_request_id)) \
        if order.purchase_request_id else None
    data["purchase_request_number"] = (
        source_request.request_number if source_request else None)
    data["items"] = [
        {
            **{
                column.name: getattr(item, column.name)
                for column in PurchaseOrderItem.__table__.columns
            },
            **enriched[item.id],
        }
        for item in items
    ]
    return PurchaseOrderOut(**data)


def _state(order: PurchaseOrder) -> dict:
    return {
        "purchase_order_id": order.id,
        "po_number": order.po_number,
        "status": order.status,
        "total_amount": str(order.total_amount),
        "currency": order.currency,
        "project_name": order.project_name,
        "cost_center": order.cost_center,
        "project_reference": order.project_reference,
        "project_id": order.project_id,
        "purchase_request_id": order.purchase_request_id,
        "cancellation_reason": order.cancellation_reason,
    }


@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/awards/{decision_id}/purchase-order",
    response_model=PurchaseOrderOut,
    status_code=201,
)
def create_purchase_order(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    payload: CreatePurchaseOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _membership(db, company_id, user, CREATE_ROLES)

    decision = db.scalar(
        select(ProcurementAwardDecision)
        .where(
            ProcurementAwardDecision.id == decision_id,
            ProcurementAwardDecision.company_id == company_id,
            ProcurementAwardDecision.rfq_id == rfq_id,
        )
        .with_for_update()
    )

    if decision is None:
        raise HTTPException(404, "Award decision not found")

    if decision.status != "approved":
        raise HTTPException(409, "A purchase order can only be created from an approved award decision")

    existing = db.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.award_decision_id == decision.id,
            PurchaseOrder.company_id == company_id,
        )
    )

    if existing is not None:
        raise HTTPException(409, "A purchase order already exists for this award decision")

    rfq = db.scalar(
        select(ProcurementRFQ).where(
            ProcurementRFQ.id == rfq_id,
            ProcurementRFQ.company_id == company_id,
        )
    )

    # Resolve the award's source chain in one tenant-scoped query.  Do not
    # load a quotation, invitation, or supplier by globally unique ID alone.
    source = db.execute(
        select(ProcurementQuotation, ProcurementRFQSupplier, ProcurementSupplier)
        .join(
            ProcurementRFQSupplier,
            ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id,
        )
        .join(
            ProcurementSupplier,
            ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id,
        )
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .where(
            ProcurementQuotation.id == decision.quotation_id,
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementSupplier.id == decision.supplier_id,
            ProcurementSupplier.company_id == company_id,
            ProcurementRFQ.company_id == company_id,
        )
    ).first()
    quotation, invitation, supplier = source if source is not None else (None, None, None)

    if (
        rfq is None
        or quotation is None
        or supplier is None
        or invitation is None
        or invitation.rfq_id != rfq_id
        or invitation.supplier_id != supplier.id
        or supplier.company_id != company_id
    ):
        raise HTTPException(409, "Award source records are inconsistent; purchase order was not created")

    if quotation.currency != decision.currency:
        raise HTTPException(409, "Quotation currency no longer matches the approved award")

    po_id = _id()
    po_number = generate_purchase_order_number(db, company_id)

    subtotal = Decimal(
        str(
            quotation.subtotal
            if quotation.subtotal is not None
            else decision.awarded_amount
        )
    )
    tax = Decimal(str(quotation.tax_amount or 0))
    discount = Decimal(str(quotation.discount_amount or 0))
    total = Decimal(str(decision.awarded_amount))

    # Keep awarded quotations aligned with AP and inventory costing:
    # the commercial discount reduces merchandise subtotal, not tax.
    if subtotal <= 0 or discount < 0 or discount > subtotal:
        raise HTTPException(
            409,
            "The awarded quotation has an invalid merchandise discount; "
            "correct the quotation before creating the purchase order",
        )

    if abs((subtotal + tax - discount) - total) > Decimal("0.0001"):
        raise HTTPException(
            409,
            "The approved award total does not reconcile with quotation "
            "subtotal, tax and discount; review the award before creating "
            "the purchase order",
        )

    source_request = db.scalar(select(PurchaseRequest).where(
        PurchaseRequest.company_id == company_id,
        PurchaseRequest.id == rfq.purchase_request_id)) \
        if rfq.purchase_request_id else None
    provenance_project_id = (
        (source_request.project_id if source_request else None)
        or rfq.project_id or decision.project_id)
    project_id = payload.project_id if payload else None
    if project_id:
        validate_project_id(db, company_id, project_id)
        if provenance_project_id and project_id != provenance_project_id:
            raise HTTPException(
                422, "Purchase order project must match the project "
                     "of the originating request/RFQ/award")
    else:
        project_id = provenance_project_id
    project = db.scalar(select(Project).where(
        Project.company_id == company_id,
        Project.id == project_id)) if project_id else None

    order = PurchaseOrder(
        id=po_id,
        project_id=project_id,
        purchase_request_id=rfq.purchase_request_id,
        project_reference=(
            (payload.project_reference if payload else None)
            or (project.project_code if project else None)),
        company_id=company_id,
        award_decision_id=decision.id,
        rfq_id=rfq_id,
        quotation_id=quotation.id,
        supplier_id=supplier.id,
        po_number=po_number,
        status="draft",
        currency=decision.currency,
        project_name=rfq.project_name or (
            project.name if project else None),
        cost_center=rfq.cost_center,
        subtotal=subtotal,
        tax_amount=tax,
        discount_amount=discount,
        total_amount=total,
        supplier_name_snapshot=supplier.name,
        supplier_email_snapshot=supplier.email,
        supplier_phone_snapshot=supplier.phone,
        supplier_contact_name_snapshot=supplier.contact_person,
        supplier_whatsapp_snapshot=supplier.whatsapp,
        quotation_number_snapshot=quotation.quotation_number,
        payment_terms_snapshot=quotation.payment_terms,
        delivery_terms_snapshot=quotation.delivery_terms,
        delivery_days_snapshot=quotation.delivery_days,
        delivery_location_snapshot=(
            rfq.delivery_location
            or (source_request.delivery_location
                if source_request else None)),
        award_snapshot={
            "award_decision_id": decision.id,
            "selection_reason": decision.selection_reason,
            "decision_notes": decision.decision_notes,
            "decision_snapshot": decision.decision_snapshot,
            "awarded_amount": str(decision.awarded_amount),
            "currency": decision.currency,
            "approved_by": decision.reviewed_by,
            "approved_at": decision.reviewed_at.isoformat() if decision.reviewed_at else None,
        },
        created_by=user.id,
    )

    db.add(order)
    db.flush()

    quotation_items = db.scalars(
        select(ProcurementQuotationItem)
        .join(
            ProcurementQuotation,
            ProcurementQuotation.id == ProcurementQuotationItem.quotation_id,
        )
        .join(
            ProcurementRFQItem,
            ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id,
        )
        .where(
            ProcurementQuotationItem.quotation_id == quotation.id,
            ProcurementQuotationItem.rfq_id == rfq_id,
            ProcurementQuotation.rfq_id == rfq_id,
            ProcurementRFQItem.rfq_id == rfq_id,
        )
        .order_by(ProcurementQuotationItem.id)
    ).all()

    if not quotation_items:
        raise HTTPException(
            409,
            "The awarded quotation has no line items; purchase order was not created",
        )

    # Reconcile the approved award against the immutable quotation breakdown
    # before creating the PO. Never silently store an award total that differs
    # from its lines, tax and discount.
    reconciliation_tolerance = Decimal("0.0001")
    quoted_lines_total = sum(
        (Decimal(str(item.line_total)) for item in quotation_items),
        Decimal("0"),
    )
    expected_quotation_total = subtotal + tax - discount
    if abs(quoted_lines_total - subtotal) > reconciliation_tolerance:
        raise HTTPException(
            409,
            "Awarded quotation line totals do not reconcile with its subtotal; "
            "review the quotation before creating a purchase order",
        )
    if abs(expected_quotation_total - total) > reconciliation_tolerance:
        raise HTTPException(
            409,
            "Approved award amount does not reconcile with quotation subtotal, "
            "tax and discount; review the award before creating a purchase order",
        )

    rfq_items = {
        item.id: item
        for item in db.scalars(
            select(ProcurementRFQItem).where(
                ProcurementRFQItem.rfq_id == rfq_id
            )
        ).all()
    }

    for quoted_item in quotation_items:
        rfq_item = rfq_items.get(quoted_item.rfq_item_id)

        if rfq_item is None:
            raise HTTPException(409, "Quotation contains an item outside this RFQ")

        db.add(
            PurchaseOrderItem(
                company_id=company_id,
                rfq_id=rfq_id,
                purchase_order_id=order.id,
                source_quotation_item_id=quoted_item.id,
                item_description=quoted_item.quoted_description or rfq_item.item_description,
                specification=quoted_item.quoted_specification or rfq_item.specification,
                category=rfq_item.category,
                quantity=quoted_item.quantity,
                unit=quoted_item.unit,
                unit_price=quoted_item.unit_price,
                line_total=quoted_item.line_total,
                currency=quoted_item.currency,
                lead_time_days=quoted_item.lead_time_days,
                notes=quoted_item.notes or rfq_item.notes,
            )
        )

    db.add(
        PurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="created",
            reason="Created from approved supplier award decision",
            before_state=None,
            after_state=_state(order),
        )
    )
    from app.enterprise_foundation import notify_roles
    notify_roles(
        db, company_id=company_id, roles=ISSUE_ROLES,
        type="purchase_order_approval",
        title=f"Purchase order {order.po_number} is ready to issue",
        entity_type="purchase_order", entity_id=order.id,
        dedupe_key=f"po-draft:{order.id}", exclude_user_id=user.id)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A purchase order already exists for this award decision")

    db.refresh(order)
    return _response(db, order)


@router.get(
    "/companies/{company_id}/purchase-orders",
    response_model=list[PurchaseOrderOut],
)
def list_purchase_orders(
    company_id: str,
    status: str | None = None,
    project_id: str | None = None,
    purchase_request_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False, allowed_roles=READ_ROLES)

    stmt = select(PurchaseOrder).where(
        PurchaseOrder.company_id == company_id
    )
    if project_id:
        stmt = stmt.where(PurchaseOrder.project_id == project_id)
    if purchase_request_id:
        stmt = stmt.where(
            PurchaseOrder.purchase_request_id == purchase_request_id)

    computed_filter = None
    if status:
        if status in ("draft", "issued", "received", "cancelled"):
            stmt = stmt.where(PurchaseOrder.status == status)
        elif status in (
            "open", "partially_received", "partially_invoiced",
            "invoiced", "closed",
        ):
            computed_filter = status
        else:
            raise HTTPException(
                422,
                "Status must be draft, issued, received, cancelled, open, "
                "partially_received, partially_invoiced, invoiced or closed",
            )

    orders = db.scalars(
        stmt.order_by(PurchaseOrder.created_at.desc())
    ).all()
    responses = [_response(db, order) for order in orders]
    if computed_filter:
        responses = [
            row for row in responses if row.computed_status == computed_filter
        ]
    return responses


@router.get(
    "/companies/{company_id}/purchase-orders/{order_id}",
    response_model=PurchaseOrderOut,
)
def get_purchase_order(
    company_id: str,
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False, allowed_roles=READ_ROLES)
    return _response(db, _order_or_404(db, company_id, order_id))


@router.post(
    "/companies/{company_id}/purchase-orders/{order_id}/issue",
    response_model=PurchaseOrderOut,
)
def issue_purchase_order(
    company_id: str,
    order_id: str,
    data: IssuePurchaseOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _membership(db, company_id, user, ISSUE_ROLES)

    order = _order_or_404(db, company_id, order_id, lock=True)

    if order.status != "draft":
        raise HTTPException(409, "Only draft purchase orders can be issued")
    if order.requires_reapproval:
        raise HTTPException(
            409,
            "This purchase order was amended and requires reapproval "
            "before it can be issued",
        )

    if not _items(db, company_id, order.id):
        raise HTTPException(409, "A purchase order without line items cannot be issued")

    before = _state(order)

    order.status = "issued"
    order.issued_by = user.id
    order.issued_at = _now()

    db.add(
        PurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="issued",
            reason=data.comment.strip(),
            before_state=before,
            after_state=_state(order),
        )
    )
    from app.enterprise_foundation import notify_user
    notify_user(
        db, company_id=company_id, user_id=order.created_by,
        type="purchase_order_issued",
        title=f"Purchase order {order.po_number} issued",
        entity_type="purchase_order", entity_id=order.id,
        dedupe_key=f"po-issued:{order.id}", exclude_user_id=user.id)

    db.commit()
    db.refresh(order)

    return _response(db, order)


@router.post(
    "/companies/{company_id}/purchase-orders/{order_id}/cancel",
    response_model=PurchaseOrderOut,
)
def cancel_purchase_order(
    company_id: str,
    order_id: str,
    data: CancelPurchaseOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _membership(db, company_id, user, ISSUE_ROLES)

    order = _order_or_404(db, company_id, order_id, lock=True)

    if order.status not in ("draft", "issued"):
        raise HTTPException(
            409,
            "Only draft or issued purchase orders can be cancelled",
        )

    posted_receipt = db.scalar(select(InventoryReceipt.id).where(
        InventoryReceipt.company_id == company_id,
        InventoryReceipt.purchase_order_id == order.id,
        InventoryReceipt.status == "posted",
    ).limit(1))
    if posted_receipt:
        raise HTTPException(
            409,
            "A purchase order with posted goods receipts cannot be cancelled. Resolve or formally close the remaining quantity instead.",
        )

    reason = data.reason.strip()

    if len(reason) < 3:
        raise HTTPException(422, "A cancellation reason is required")

    before = _state(order)

    order.status = "cancelled"
    order.cancellation_reason = reason
    order.cancelled_by = user.id
    order.cancelled_at = _now()

    db.add(
        PurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="cancelled",
            reason=reason,
            before_state=before,
            after_state=_state(order),
        )
    )

    db.commit()
    db.refresh(order)

    return _response(db, order)
