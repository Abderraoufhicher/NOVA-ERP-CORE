
"""Purchase order audit history and manual draft update endpoints."""

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.quotations import require_company_access
from app.procurement.purchase_orders import (
    PurchaseOrder,
    PurchaseOrderAudit,
)
from app.procurement.manual_purchase_orders import (
    CREATE_ROLES,
    ManualPurchaseOrder,
    ManualPurchaseOrderAudit,
    ManualPurchaseOrderCreate,
    ManualPurchaseOrderItem,
    ManualPurchaseOrderItemCreate,
    money,
    order_response,
    order_state,
    get_items,
    get_order_or_404,
    require_po_role,
    resolve_manual_po_project,
)
from app.procurement.models import ProcurementSupplier
from app.procurement.materials import MaterialCatalogItem
from app.security import get_current_user


router = APIRouter(
    prefix="/procurement",
    tags=["Purchase Order Audit"],
)


class ManualPurchaseOrderUpdate(ManualPurchaseOrderCreate):
    reason: str = Field(min_length=3, max_length=2000)


def _audit_response(records, db: Session) -> list[dict]:
    actor_ids = {record.actor_id for record in records}

    users = {}
    if actor_ids:
        users = {
            user.id: user
            for user in db.scalars(
                select(User).where(User.id.in_(actor_ids))
            ).all()
        }

    return [
        {
            "id": record.id,
            "purchase_order_id": record.purchase_order_id,
            "actor_id": record.actor_id,
            "actor_name": (
                users[record.actor_id].full_name
                if record.actor_id in users
                else "Unknown user"
            ),
            "action": record.action,
            "reason": record.reason,
            "before_state": record.before_state,
            "after_state": record.after_state,
            "created_at": record.created_at,
        }
        for record in records
    ]


def _manual_full_state(db: Session, order: ManualPurchaseOrder) -> dict:
    return {
        **order_state(order),
        "supplier_id": order.supplier_id,
        "supplier_name_snapshot": order.supplier_name_snapshot,
        "supplier_email_snapshot": order.supplier_email_snapshot,
        "supplier_phone_snapshot": order.supplier_phone_snapshot,
        "payment_terms_snapshot": order.payment_terms_snapshot,
        "delivery_terms_snapshot": order.delivery_terms_snapshot,
        "delivery_days_snapshot": order.delivery_days_snapshot,
        "delivery_location_snapshot": order.delivery_location_snapshot,
        "subtotal": str(order.subtotal),
        "tax_amount": str(order.tax_amount),
        "discount_amount": str(order.discount_amount),
        "items": [
            {
                "id": item.id,
                "item_description": item.item_description,
                "specification": item.specification,
                "category": item.category,
                "quantity": str(item.quantity),
                "unit": item.unit,
                "unit_price": str(item.unit_price),
                "line_total": str(item.line_total),
                "currency": item.currency,
                "notes": item.notes,
            }
            for item in get_items(db, order.id)
        ],
    }


@router.get(
    "/companies/{company_id}/purchase-orders/{order_id}/audit"
)
def get_purchase_order_audit(
    company_id: str,
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False)

    order = db.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.id == order_id,
            PurchaseOrder.company_id == company_id,
        )
    )

    if order is None:
        raise HTTPException(404, "Purchase order not found")

    records = db.scalars(
        select(PurchaseOrderAudit)
        .where(
            PurchaseOrderAudit.purchase_order_id == order_id,
            PurchaseOrderAudit.company_id == company_id,
        )
        .order_by(
            PurchaseOrderAudit.created_at.desc(),
            PurchaseOrderAudit.id.desc(),
        )
    ).all()

    return _audit_response(records, db)


@router.get(
    "/companies/{company_id}/manual-purchase-orders/{order_id}/audit"
)
def get_manual_purchase_order_audit(
    company_id: str,
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_company_access(db, company_id, user, write=False)

    order = db.scalar(
        select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == order_id,
            ManualPurchaseOrder.company_id == company_id,
        )
    )

    if order is None:
        raise HTTPException(
            404,
            "Manual purchase order not found",
        )

    records = db.scalars(
        select(ManualPurchaseOrderAudit)
        .where(
            ManualPurchaseOrderAudit.purchase_order_id == order_id,
            ManualPurchaseOrderAudit.company_id == company_id,
        )
        .order_by(
            ManualPurchaseOrderAudit.created_at.desc(),
            ManualPurchaseOrderAudit.id.desc(),
        )
    ).all()

    return _audit_response(records, db)


@router.put(
    "/companies/{company_id}/manual-purchase-orders/{order_id}"
)
def update_manual_purchase_order_draft(
    company_id: str,
    order_id: str,
    payload: ManualPurchaseOrderUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_po_role(db, company_id, user, CREATE_ROLES)

    order = get_order_or_404(
        db,
        company_id,
        order_id,
        lock=True,
    )

    if order.status != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only draft manual purchase orders can be edited",
        )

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

    catalog_items_by_id = {}
    for line in payload.items:
        if not line.catalog_item_id:
            continue
        catalog_item = db.scalar(
            select(MaterialCatalogItem).where(
                MaterialCatalogItem.id == line.catalog_item_id,
                MaterialCatalogItem.company_id == company_id,
                MaterialCatalogItem.is_active.is_(True),
            )
        )
        if catalog_item is None:
            raise HTTPException(
                422, "Selected catalog item is not active in this company"
            )
        if line.item_no and line.item_no.strip().casefold() != catalog_item.item_no.casefold():
            raise HTTPException(
                422, "Catalog item number does not match the selected item"
            )
        if line.unit.strip().casefold() != catalog_item.unit.strip().casefold():
            raise HTTPException(
                422,
                f"Unit does not match catalog item {catalog_item.item_no}: "
                f"expected {catalog_item.unit}, received {line.unit}",
            )
        catalog_items_by_id[line.catalog_item_id] = catalog_item

    subtotal = sum(
        (
            money(item.quantity * item.unit_price)
            for item in payload.items
        ),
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

    reason = payload.reason.strip()

    if len(reason) < 3:
        raise HTTPException(
            status_code=422,
            detail="A change reason of at least 3 characters is required",
        )

    before = _manual_full_state(db, order)

    order.supplier_id = supplier.id
    order.currency = payload.currency
    order.project_id = project.id if project else None
    order.project_name = project.name if project else payload.project_name
    order.cost_center = payload.cost_center

    order.subtotal = subtotal
    order.tax_amount = tax
    order.discount_amount = discount
    order.total_amount = total

    order.supplier_name_snapshot = supplier.name
    order.supplier_email_snapshot = supplier.email
    order.supplier_phone_snapshot = supplier.phone

    order.payment_terms_snapshot = payload.payment_terms
    order.delivery_terms_snapshot = payload.delivery_terms
    order.delivery_days_snapshot = payload.delivery_days
    order.delivery_location_snapshot = payload.delivery_location

    db.execute(
        delete(ManualPurchaseOrderItem).where(
            ManualPurchaseOrderItem.purchase_order_id == order.id
        )
    )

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

    db.flush()

    after = _manual_full_state(db, order)

    db.add(
        ManualPurchaseOrderAudit(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="updated",
            reason=reason,
            before_state=before,
            after_state=after,
        )
    )

    db.commit()
    db.refresh(order)

    return order_response(db, order)
