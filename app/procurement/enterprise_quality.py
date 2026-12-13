"""Enterprise batch 6: quality management.

Inspections (goods receipt / supplier / product / service), NCRs
with CAPA actions, certificate/attachment references, quarantine
holds over posted stock, supplier quality-score feed and trend
reports. Permissions go through the central matrix (module
``quality``): quality_manager/quality_user write, procurement and
warehouse read (warehouse may also create a draft goods-receipt
inspection), auditor/board/GM read, sales/HR none. Disposition and
hold release additionally require the quality_manager role (or
company_admin) -- the matrix ``approve`` action alone (GM,
operations_manager) is not a quality disposition.

Goods-receipt integration: completing an inspection as failed or
conditional with rejected quantity against an item in a warehouse
creates an ``inventory_quality_holds`` quarantine row capped at the
on-hand quantity not already held. Availability in sales
confirmation/delivery and stock reservation/issue/transfer
subtracts active holds, so rejected quantity cannot be reserved or
delivered. Disposition ``return`` issues the held stock out through
the existing inventory movement + WAC costing path; ``accept`` /
``use_as_is`` releases the hold; ``reject`` / ``rework`` keep it.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit, notify
from app.models import User
from app.permissions import require_module_access
from app.procurement.inventory_bins import get_default_bin
from app.procurement.inventory_costing import issue_cost
from app.procurement.inventory_models import (
    InventoryBalance,
    InventoryBin,
    InventoryItem,
    InventoryMovement,
    InventoryReceipt,
    InventoryReceiptLine,
    InventoryWarehouse,
    ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)
from app.procurement.manual_purchase_orders import ManualPurchaseOrder
from app.procurement.models import CompanyMembership, ProcurementSupplier
from app.procurement.project_models import validate_project_id
from app.procurement.purchase_orders import PurchaseOrder
from app.procurement.quality_models import (
    InventoryQualityHold,
    QualityCapaAction,
    QualityCertificate,
    QualityInspection,
    QualityNcr,
    get_held_quantity,
    supplier_quality_metrics,
)
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/quality", tags=["Quality"])

WAREHOUSE_ROLES = ("warehouse_manager", "warehouse_user")
DISPOSITION_ROLES = ("quality_manager", "company_admin")
TERMINAL_DISPOSITIONS = ("accept", "use_as_is", "return")


def _now():
    return datetime.now(timezone.utc)


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _access(db, company_id, user, action):
    return require_module_access(db, company_id, user, "quality", action)


def _audit(db, company_id, membership, user, action, record_type, record_id,
           after=None, reason=None):
    log_audit(
        db, company_id=company_id, module="quality", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id,
        after_state=after, reason=reason)


def _commit(db, conflict):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _member_user_ids(db, company_id, roles):
    return db.scalars(select(CompanyMembership.user_id).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.is_active.is_(True),
        CompanyMembership.role.in_(roles))).all()


# ------------------------------------------------------------ resolution
def _resolve_links(db, company_id, payload):
    """Validate every link inside the company; derive from receipt/PO.

    A link id from another company is indistinguishable from a
    missing one (422), so creation never leaks cross-tenant
    existence. Conflicting links (e.g. supplier != PO supplier)
    are rejected rather than silently preferred.
    """
    links = {
        "supplier_id": payload.supplier_id,
        "purchase_order_id": payload.purchase_order_id,
        "manual_purchase_order_id": payload.manual_purchase_order_id,
        "receipt_id": payload.receipt_id,
        "manual_receipt_id": payload.manual_receipt_id,
        "item_id": payload.item_id,
        "project_id": payload.project_id,
        "warehouse_id": payload.warehouse_id,
        "bin_id": payload.bin_id,
    }
    if links["purchase_order_id"] and links["manual_purchase_order_id"]:
        raise HTTPException(422, "Link only one purchase order")
    if links["receipt_id"] and links["manual_receipt_id"]:
        raise HTTPException(422, "Link only one goods receipt")

    receipt_lines = []
    receipt = None
    if links["receipt_id"] or links["manual_receipt_id"]:
        if links["receipt_id"]:
            receipt = db.scalar(select(InventoryReceipt).where(
                InventoryReceipt.id == links["receipt_id"],
                InventoryReceipt.company_id == company_id))
            line_model, receipt_id = InventoryReceiptLine, links["receipt_id"]
        else:
            receipt = db.scalar(select(ManualInventoryReceipt).where(
                ManualInventoryReceipt.id == links["manual_receipt_id"],
                ManualInventoryReceipt.company_id == company_id))
            line_model, receipt_id = (
                ManualInventoryReceiptLine, links["manual_receipt_id"])
        if receipt is None:
            raise HTTPException(422, "Goods receipt not found in this company")
        receipt_lines = db.scalars(select(line_model).where(
            line_model.company_id == company_id,
            line_model.receipt_id == receipt_id)).all()
        po_key = ("manual_purchase_order_id" if links["manual_receipt_id"]
                  else "purchase_order_id")
        other_po = ("purchase_order_id" if links["manual_receipt_id"]
                    else "manual_purchase_order_id")
        if links[other_po]:
            raise HTTPException(
                422, "Purchase order does not match the goods receipt")
        if links[po_key] and links[po_key] != receipt.purchase_order_id:
            raise HTTPException(
                422, "Purchase order does not match the goods receipt")
        links[po_key] = receipt.purchase_order_id
        if links["warehouse_id"] and links["warehouse_id"] != receipt.warehouse_id:
            raise HTTPException(
                422, "Warehouse does not match the goods receipt")
        links["warehouse_id"] = receipt.warehouse_id
        line_items = {line.item_id for line in receipt_lines}
        if links["item_id"] and line_items and links["item_id"] not in line_items:
            raise HTTPException(
                422, "Item is not on the linked goods receipt")
        if not links["item_id"] and len(line_items) == 1:
            links["item_id"] = next(iter(line_items))

    po = None
    if links["purchase_order_id"]:
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.id == links["purchase_order_id"],
            PurchaseOrder.company_id == company_id))
        if po is None:
            raise HTTPException(422, "Purchase order not found in this company")
    elif links["manual_purchase_order_id"]:
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.id == links["manual_purchase_order_id"],
            ManualPurchaseOrder.company_id == company_id))
        if po is None:
            raise HTTPException(422, "Purchase order not found in this company")
    if po is not None:
        if links["supplier_id"] and links["supplier_id"] != po.supplier_id:
            raise HTTPException(
                422, "Supplier does not match the purchase order")
        links["supplier_id"] = po.supplier_id
        po_project = getattr(po, "project_id", None)
        if po_project:
            if links["project_id"] and links["project_id"] != po_project:
                raise HTTPException(
                    422, "Project does not match the purchase order")
            links["project_id"] = po_project

    if links["supplier_id"]:
        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.id == links["supplier_id"],
            ProcurementSupplier.company_id == company_id))
        if supplier is None:
            raise HTTPException(422, "Supplier not found in this company")
    if links["item_id"]:
        item = db.scalar(select(InventoryItem).where(
            InventoryItem.id == links["item_id"],
            InventoryItem.company_id == company_id))
        if item is None:
            raise HTTPException(422, "Item not found in this company")
    validate_project_id(db, company_id, links["project_id"])
    if links["bin_id"]:
        bin_record = db.scalar(select(InventoryBin).where(
            InventoryBin.id == links["bin_id"],
            InventoryBin.company_id == company_id))
        if bin_record is None:
            raise HTTPException(422, "Bin not found in this company")
        if links["warehouse_id"] and links["warehouse_id"] != bin_record.warehouse_id:
            raise HTTPException(422, "Bin does not belong to the warehouse")
        links["warehouse_id"] = bin_record.warehouse_id
    if links["warehouse_id"]:
        warehouse = db.scalar(select(InventoryWarehouse).where(
            InventoryWarehouse.id == links["warehouse_id"],
            InventoryWarehouse.company_id == company_id))
        if warehouse is None:
            raise HTTPException(422, "Warehouse not found in this company")
    return links, receipt_lines


def _validate_member(db, company_id, user_id, label):
    if user_id is None:
        return
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == user_id,
        CompanyMembership.is_active.is_(True)))
    if member is None:
        raise HTTPException(
            422, f"{label} is not an active member of this company")


def _validate_quantities(status, inspected, accepted, rejected):
    if min(inspected, accepted, rejected) < 0:
        raise HTTPException(422, "Quantities cannot be negative")
    if accepted + rejected > inspected:
        raise HTTPException(
            422, "Accepted + rejected quantity cannot exceed inspected quantity")
    if status in ("passed", "failed", "conditional") and inspected > 0:
        if accepted + rejected != inspected:
            raise HTTPException(
                422, "Accepted + rejected quantity must equal inspected "
                     "quantity when completing an inspection")
    if status == "passed" and rejected > 0:
        raise HTTPException(
            422, "A passed inspection cannot have rejected quantity; "
                 "use conditional or failed")
    if status == "failed" and inspected > 0 and rejected <= 0:
        raise HTTPException(
            422, "A failed inspection with inspected quantity must "
                 "record rejected quantity")


# ------------------------------------------------------------ serializers
def _inspection_out(row, holds=None):
    out = {
        "id": row.id, "company_id": row.company_id,
        "inspection_number": row.inspection_number,
        "inspection_type": row.inspection_type, "status": row.status,
        "supplier_id": row.supplier_id,
        "purchase_order_id": row.purchase_order_id,
        "manual_purchase_order_id": row.manual_purchase_order_id,
        "receipt_id": row.receipt_id,
        "manual_receipt_id": row.manual_receipt_id,
        "item_id": row.item_id, "project_id": row.project_id,
        "warehouse_id": row.warehouse_id, "bin_id": row.bin_id,
        "inspector_id": row.inspector_id, "inspected_at": row.inspected_at,
        "checklist_results": list(row.checklist_results or []),
        "inspected_quantity": str(_d(row.inspected_quantity)),
        "accepted_quantity": str(_d(row.accepted_quantity)),
        "rejected_quantity": str(_d(row.rejected_quantity)),
        "unit": row.unit, "disposition": row.disposition,
        "disposition_notes": row.disposition_notes,
        "disposition_by": row.disposition_by,
        "disposition_at": row.disposition_at, "notes": row.notes,
        "created_by": row.created_by, "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if holds is not None:
        out["holds"] = [_hold_out(hold) for hold in holds]
    return out


def _hold_out(row):
    return {
        "id": row.id, "inspection_id": row.inspection_id,
        "item_id": row.item_id, "warehouse_id": row.warehouse_id,
        "bin_id": row.bin_id, "quantity": str(_d(row.quantity)),
        "status": row.status, "reason": row.reason,
        "released_by": row.released_by, "released_at": row.released_at,
        "release_reason": row.release_reason,
        "return_movement_id": row.return_movement_id,
        "created_by": row.created_by, "created_at": row.created_at,
    }


def _ncr_out(db, row):
    actions = db.scalars(select(QualityCapaAction).where(
        QualityCapaAction.company_id == row.company_id,
        QualityCapaAction.ncr_id == row.id,
    ).order_by(QualityCapaAction.created_at)).all()
    return {
        "id": row.id, "ncr_number": row.ncr_number,
        "inspection_id": row.inspection_id, "supplier_id": row.supplier_id,
        "project_id": row.project_id, "severity": row.severity,
        "status": row.status, "description": row.description,
        "root_cause": row.root_cause,
        "containment_action": row.containment_action,
        "created_by": row.created_by, "closed_by": row.closed_by,
        "closed_at": row.closed_at, "created_at": row.created_at,
        "updated_at": row.updated_at,
        "capa_actions": [_capa_out(action) for action in actions],
    }


def _capa_out(row):
    overdue = bool(
        row.due_date and row.due_date < date.today()
        and row.status in ("open", "in_progress"))
    return {
        "id": row.id, "ncr_id": row.ncr_id, "action_type": row.action_type,
        "description": row.description, "owner_user_id": row.owner_user_id,
        "due_date": row.due_date, "status": row.status, "overdue": overdue,
        "completion_notes": row.completion_notes,
        "completed_by": row.completed_by, "completed_at": row.completed_at,
        "created_by": row.created_by, "created_at": row.created_at,
    }


def _certificate_out(row):
    return {
        "id": row.id, "kind": row.kind,
        "certificate_type": row.certificate_type, "title": row.title,
        "reference": row.reference, "issuer": row.issuer,
        "issued_date": row.issued_date, "expiry_date": row.expiry_date,
        "inspection_id": row.inspection_id, "ncr_id": row.ncr_id,
        "supplier_id": row.supplier_id, "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _inspection_or_404(db, company_id, inspection_id, lock=False):
    stmt = select(QualityInspection).where(
        QualityInspection.id == inspection_id,
        QualityInspection.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Quality inspection not found")
    return row


def _holds_for(db, company_id, inspection_id, active_only=False):
    stmt = select(InventoryQualityHold).where(
        InventoryQualityHold.company_id == company_id,
        InventoryQualityHold.inspection_id == inspection_id)
    if active_only:
        stmt = stmt.where(InventoryQualityHold.status == "active")
    return db.scalars(stmt.order_by(InventoryQualityHold.created_at)).all()


# ------------------------------------------------------------ inspections
class ChecklistItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    check: str = Field(min_length=1, max_length=250)
    result: str = Field(pattern="^(pass|fail|na)$")
    notes: str | None = Field(default=None, max_length=2000)


class InspectionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    inspection_number: str = Field(min_length=1, max_length=60)
    inspection_type: str = Field(
        pattern="^(goods_receipt|supplier|product|service)$")
    supplier_id: str | None = None
    purchase_order_id: str | None = None
    manual_purchase_order_id: str | None = None
    receipt_id: str | None = None
    manual_receipt_id: str | None = None
    item_id: str | None = None
    project_id: str | None = None
    warehouse_id: str | None = None
    bin_id: str | None = None
    inspector_id: int | None = None
    inspected_at: datetime | None = None
    checklist_results: list[ChecklistItem] = Field(
        default_factory=list, max_length=200)
    inspected_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    accepted_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    rejected_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    unit: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=4000)


@router.get("/inspections")
def list_inspections(
    company_id: str, status: str | None = None,
    inspection_type: str | None = None, supplier_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    stmt = select(QualityInspection).where(
        QualityInspection.company_id == company_id)
    if status:
        stmt = stmt.where(QualityInspection.status == status)
    if inspection_type:
        stmt = stmt.where(QualityInspection.inspection_type == inspection_type)
    if supplier_id:
        stmt = stmt.where(QualityInspection.supplier_id == supplier_id)
    rows = db.scalars(
        stmt.order_by(QualityInspection.created_at.desc())).all()
    return [_inspection_out(row) for row in rows]


@router.post("/inspections", status_code=201)
def create_inspection(
    company_id: str, payload: InspectionCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "create")
    if (membership.role in WAREHOUSE_ROLES
            and payload.inspection_type != "goods_receipt"):
        raise HTTPException(
            403, "Warehouse roles may only create goods-receipt inspections")
    links, receipt_lines = _resolve_links(db, company_id, payload)
    _validate_member(db, company_id, payload.inspector_id, "Inspector")
    _validate_quantities(
        "draft", payload.inspected_quantity, payload.accepted_quantity,
        payload.rejected_quantity)
    if receipt_lines and links["item_id"]:
        received = sum(
            (_d(line.quantity) for line in receipt_lines
             if line.item_id == links["item_id"]), Decimal(0))
        if payload.inspected_quantity > received:
            raise HTTPException(
                422, "Inspected quantity exceeds the received quantity "
                     "for this item")
    row = QualityInspection(
        company_id=company_id,
        inspection_number=payload.inspection_number,
        inspection_type=payload.inspection_type, status="draft",
        inspector_id=payload.inspector_id or user.id,
        inspected_at=payload.inspected_at,
        checklist_results=[item.model_dump() for item in payload.checklist_results],
        inspected_quantity=payload.inspected_quantity,
        accepted_quantity=payload.accepted_quantity,
        rejected_quantity=payload.rejected_quantity,
        unit=payload.unit, notes=payload.notes, created_by=user.id, **links)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "An inspection with this number already exists in this company")
    _audit(db, company_id, membership, user, "inspection_created",
           "quality_inspection", row.id,
           after={"inspection_number": row.inspection_number,
                  "inspection_type": row.inspection_type, "status": "draft"})
    _commit(db, "An inspection with this number already exists in this company")
    db.refresh(row)
    return _inspection_out(row, holds=[])


@router.get("/inspections/{inspection_id}")
def get_inspection(
    company_id: str, inspection_id: str,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    row = _inspection_or_404(db, company_id, inspection_id)
    return _inspection_out(row, holds=_holds_for(db, company_id, row.id))


class InspectionUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    checklist_results: list[ChecklistItem] | None = Field(
        default=None, max_length=200)
    inspected_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    accepted_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    rejected_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    inspector_id: int | None = None
    inspected_at: datetime | None = None
    unit: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=4000)


@router.put("/inspections/{inspection_id}")
def update_inspection(
    company_id: str, inspection_id: str, payload: InspectionUpdate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "update")
    row = _inspection_or_404(db, company_id, inspection_id, lock=True)
    if row.status != "draft":
        raise HTTPException(
            409, "A completed inspection cannot be edited; "
                 "record a new inspection instead")
    _validate_member(db, company_id, payload.inspector_id, "Inspector")
    for field in ("inspected_quantity", "accepted_quantity",
                  "rejected_quantity", "inspector_id", "inspected_at",
                  "unit", "notes"):
        value = getattr(payload, field)
        if value is not None:
            setattr(row, field, value)
    if payload.checklist_results is not None:
        row.checklist_results = [
            item.model_dump() for item in payload.checklist_results]
    _validate_quantities(
        "draft", _d(row.inspected_quantity), _d(row.accepted_quantity),
        _d(row.rejected_quantity))
    row.updated_at = _now()
    _audit(db, company_id, membership, user, "inspection_updated",
           "quality_inspection", row.id, after={"status": row.status})
    db.commit()
    db.refresh(row)
    return _inspection_out(row, holds=_holds_for(db, company_id, row.id))


class InspectionComplete(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    status: str = Field(pattern="^(passed|failed|conditional)$")
    checklist_results: list[ChecklistItem] | None = Field(
        default=None, max_length=200)
    inspected_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    accepted_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    rejected_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    inspected_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=4000)


def _create_quarantine_hold(db, company_id, row, user):
    """Hold rejected quantity that is already posted to stock.

    Capped at on-hand not already held, so repeat inspections of the
    same receipt cannot double-hold the same units and a shortfall
    (rejected units already issued before inspection) is reported
    instead of silently over-blocking future good stock.
    """
    rejected = _d(row.rejected_quantity)
    if rejected <= 0 or not row.item_id or not row.warehouse_id:
        return None, rejected if rejected > 0 else Decimal(0)
    bin_id = row.bin_id
    if not bin_id:
        bin_id = get_default_bin(db, company_id, row.warehouse_id, lock=True).id
        row.bin_id = bin_id
    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == row.warehouse_id,
        InventoryBalance.item_id == row.item_id,
        InventoryBalance.bin_id == bin_id).with_for_update())
    on_hand = _d(balance.quantity) if balance else Decimal(0)
    already_held = get_held_quantity(
        db, company_id, row.warehouse_id, row.item_id, bin_id)
    hold_qty = min(rejected, max(on_hand - already_held, Decimal(0)))
    if hold_qty <= 0:
        return None, rejected
    hold = InventoryQualityHold(
        company_id=company_id, inspection_id=row.id, item_id=row.item_id,
        warehouse_id=row.warehouse_id, bin_id=bin_id, quantity=hold_qty,
        status="active",
        reason=f"Quarantine from inspection {row.inspection_number} "
               f"({row.status}, rejected {rejected})",
        created_by=user.id)
    db.add(hold)
    db.flush()
    return hold, rejected - hold_qty


@router.post("/inspections/{inspection_id}/complete")
def complete_inspection(
    company_id: str, inspection_id: str, payload: InspectionComplete,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "update")
    row = _inspection_or_404(db, company_id, inspection_id, lock=True)
    if row.status != "draft":
        raise HTTPException(409, "This inspection is already completed")
    for field in ("inspected_quantity", "accepted_quantity",
                  "rejected_quantity"):
        value = getattr(payload, field)
        if value is not None:
            setattr(row, field, value)
    if payload.checklist_results is not None:
        row.checklist_results = [
            item.model_dump() for item in payload.checklist_results]
    if payload.notes is not None:
        row.notes = payload.notes
    _validate_quantities(
        payload.status, _d(row.inspected_quantity),
        _d(row.accepted_quantity), _d(row.rejected_quantity))
    row.status = payload.status
    row.inspected_at = payload.inspected_at or row.inspected_at or _now()
    if row.inspector_id is None:
        row.inspector_id = user.id
    row.updated_at = _now()
    hold, shortfall = (None, Decimal(0))
    if payload.status in ("failed", "conditional"):
        hold, shortfall = _create_quarantine_hold(db, company_id, row, user)
    _audit(db, company_id, membership, user, "inspection_completed",
           "quality_inspection", row.id,
           after={"status": row.status,
                  "accepted_quantity": str(_d(row.accepted_quantity)),
                  "rejected_quantity": str(_d(row.rejected_quantity)),
                  "hold_id": hold.id if hold else None,
                  "hold_quantity": str(_d(hold.quantity)) if hold else None,
                  "hold_shortfall_quantity": str(shortfall)})
    if payload.status == "failed":
        for user_id in _member_user_ids(
                db, company_id, ("quality_manager", "procurement_manager")):
            if user_id == user.id:
                continue
            notify(
                db, company_id=company_id, user_id=user_id,
                type="quality_inspection_failed",
                title=f"Inspection {row.inspection_number} failed",
                body=f"Rejected quantity {_d(row.rejected_quantity)}"
                     + (" is quarantined." if hold else "."),
                entity_type="quality_inspection", entity_id=row.id,
                dedupe_key=f"quality-failed:{row.id}:{user_id}")
    db.commit()
    db.refresh(row)
    out = _inspection_out(row, holds=_holds_for(db, company_id, row.id))
    out["hold_shortfall_quantity"] = str(shortfall)
    return out


class DispositionPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    disposition: str = Field(
        pattern="^(accept|reject|return|rework|use_as_is)$")
    notes: str | None = Field(default=None, max_length=4000)


def _require_disposition_role(db, company_id, user):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in DISPOSITION_ROLES:
        raise HTTPException(
            403, "Only a quality manager may approve a quality disposition")
    return membership


@router.post("/inspections/{inspection_id}/disposition")
def disposition_inspection(
    company_id: str, inspection_id: str, payload: DispositionPayload,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _require_disposition_role(db, company_id, user)
    row = _inspection_or_404(db, company_id, inspection_id, lock=True)
    if row.status == "draft":
        raise HTTPException(
            409, "Complete the inspection before recording a disposition")
    if row.disposition in TERMINAL_DISPOSITIONS:
        raise HTTPException(
            409, f"Disposition '{row.disposition}' is final for this inspection")
    holds = [hold for hold in _holds_for(db, company_id, row.id, active_only=True)]
    movement_ids = []
    if payload.disposition in ("accept", "use_as_is"):
        for hold in holds:
            hold.status = "released"
            hold.released_by = user.id
            hold.released_at = _now()
            hold.release_reason = (
                f"Disposition {payload.disposition} on inspection "
                f"{row.inspection_number}")
            hold.updated_at = _now()
    elif payload.disposition == "return":
        if not holds:
            raise HTTPException(
                409, "No active quarantine hold to return to the supplier")
        for hold in holds:
            item = db.scalar(select(InventoryItem).where(
                InventoryItem.id == hold.item_id,
                InventoryItem.company_id == company_id))
            if item is not None and item.tracking_mode != "none":
                raise HTTPException(
                    409, "Lot/serial-tracked stock cannot be returned "
                         "through quality disposition yet; the hold "
                         "remains active for warehouse handling")
            balance = db.scalar(select(InventoryBalance).where(
                InventoryBalance.company_id == company_id,
                InventoryBalance.warehouse_id == hold.warehouse_id,
                InventoryBalance.item_id == hold.item_id,
                InventoryBalance.bin_id == hold.bin_id).with_for_update())
            quantity = _d(hold.quantity)
            if balance is None or _d(balance.quantity) < quantity:
                raise HTTPException(
                    409, "On-hand stock is lower than the quarantined "
                         "quantity; reconcile stock before return")
            movement = InventoryMovement(
                id=str(uuid4()), company_id=company_id,
                warehouse_id=hold.warehouse_id, item_id=hold.item_id,
                bin_id=hold.bin_id, movement_type="issue", quantity=quantity,
                reference_type="quality_return", reference_id=row.id,
                notes=f"Return to supplier, inspection "
                      f"{row.inspection_number}",
                created_by=user.id)
            db.add(movement)
            db.flush()
            balance.quantity = _d(balance.quantity) - quantity
            db.flush()  # costing reconciles against physical balance
            issue_cost(
                db, company_id=company_id, warehouse_id=hold.warehouse_id,
                item_id=hold.item_id, movement=movement, quantity=quantity,
                user_id=user.id)
            hold.status = "returned"
            hold.return_movement_id = movement.id
            hold.released_by = user.id
            hold.released_at = _now()
            hold.release_reason = (
                f"Returned to supplier, inspection {row.inspection_number}")
            hold.updated_at = _now()
            movement_ids.append(movement.id)
    # reject / rework: hold stays active (still quarantined).
    row.disposition = payload.disposition
    row.disposition_notes = payload.notes
    row.disposition_by = user.id
    row.disposition_at = _now()
    row.updated_at = _now()
    _audit(db, company_id, membership, user, "inspection_disposition",
           "quality_inspection", row.id,
           after={"disposition": payload.disposition,
                  "return_movement_ids": movement_ids},
           reason=payload.notes)
    db.commit()
    db.refresh(row)
    out = _inspection_out(row, holds=_holds_for(db, company_id, row.id))
    out["return_movement_ids"] = movement_ids
    return out


# ------------------------------------------------------------ holds
@router.get("/holds")
def list_holds(
    company_id: str, status: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    stmt = select(InventoryQualityHold).where(
        InventoryQualityHold.company_id == company_id)
    if status:
        stmt = stmt.where(InventoryQualityHold.status == status)
    rows = db.scalars(
        stmt.order_by(InventoryQualityHold.created_at.desc())).all()
    return [_hold_out(row) for row in rows]


class HoldRelease(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/holds/{hold_id}/release")
def release_hold(
    company_id: str, hold_id: str, payload: HoldRelease,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    """Release after e.g. rework + passing re-inspection."""
    membership = _require_disposition_role(db, company_id, user)
    hold = db.scalar(select(InventoryQualityHold).where(
        InventoryQualityHold.id == hold_id,
        InventoryQualityHold.company_id == company_id).with_for_update())
    if hold is None:
        raise HTTPException(404, "Quality hold not found")
    if hold.status != "active":
        raise HTTPException(409, f"This hold is already {hold.status}")
    hold.status = "released"
    hold.released_by = user.id
    hold.released_at = _now()
    hold.release_reason = payload.reason
    hold.updated_at = _now()
    _audit(db, company_id, membership, user, "quality_hold_released",
           "inventory_quality_hold", hold.id,
           after={"quantity": str(_d(hold.quantity))}, reason=payload.reason)
    db.commit()
    db.refresh(hold)
    return _hold_out(hold)


# ------------------------------------------------------------ NCR / CAPA
class NcrCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ncr_number: str = Field(min_length=1, max_length=60)
    inspection_id: str | None = None
    supplier_id: str | None = None
    project_id: str | None = None
    severity: str = Field(
        default="major", pattern="^(minor|major|critical)$")
    description: str = Field(min_length=1, max_length=8000)
    root_cause: str | None = Field(default=None, max_length=8000)
    containment_action: str | None = Field(default=None, max_length=8000)


def _ncr_or_404(db, company_id, ncr_id, lock=False):
    stmt = select(QualityNcr).where(
        QualityNcr.id == ncr_id, QualityNcr.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "NCR not found")
    return row


@router.get("/ncrs")
def list_ncrs(
    company_id: str, status: str | None = None,
    supplier_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    stmt = select(QualityNcr).where(QualityNcr.company_id == company_id)
    if status:
        stmt = stmt.where(QualityNcr.status == status)
    if supplier_id:
        stmt = stmt.where(QualityNcr.supplier_id == supplier_id)
    rows = db.scalars(stmt.order_by(QualityNcr.created_at.desc())).all()
    return [_ncr_out(db, row) for row in rows]


@router.post("/ncrs", status_code=201)
def create_ncr(
    company_id: str, payload: NcrCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "create")
    supplier_id, project_id = payload.supplier_id, payload.project_id
    if payload.inspection_id:
        inspection = db.scalar(select(QualityInspection).where(
            QualityInspection.id == payload.inspection_id,
            QualityInspection.company_id == company_id))
        if inspection is None:
            raise HTTPException(422, "Inspection not found in this company")
        if supplier_id and inspection.supplier_id and supplier_id != inspection.supplier_id:
            raise HTTPException(422, "Supplier does not match the inspection")
        supplier_id = supplier_id or inspection.supplier_id
        project_id = project_id or inspection.project_id
    if supplier_id:
        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.id == supplier_id,
            ProcurementSupplier.company_id == company_id))
        if supplier is None:
            raise HTTPException(422, "Supplier not found in this company")
    validate_project_id(db, company_id, project_id)
    row = QualityNcr(
        company_id=company_id, ncr_number=payload.ncr_number,
        inspection_id=payload.inspection_id, supplier_id=supplier_id,
        project_id=project_id, severity=payload.severity, status="open",
        description=payload.description, root_cause=payload.root_cause,
        containment_action=payload.containment_action, created_by=user.id)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "An NCR with this number already exists in this company")
    _audit(db, company_id, membership, user, "ncr_created", "quality_ncr",
           row.id, after={"ncr_number": row.ncr_number,
                          "severity": row.severity})
    _commit(db, "An NCR with this number already exists in this company")
    db.refresh(row)
    return _ncr_out(db, row)


@router.get("/ncrs/{ncr_id}")
def get_ncr(
    company_id: str, ncr_id: str,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    return _ncr_out(db, _ncr_or_404(db, company_id, ncr_id))


class NcrUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    severity: str | None = Field(
        default=None, pattern="^(minor|major|critical)$")
    status: str | None = Field(
        default=None, pattern="^(open|in_progress|closed)$")
    description: str | None = Field(default=None, min_length=1, max_length=8000)
    root_cause: str | None = Field(default=None, max_length=8000)
    containment_action: str | None = Field(default=None, max_length=8000)


@router.put("/ncrs/{ncr_id}")
def update_ncr(
    company_id: str, ncr_id: str, payload: NcrUpdate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "update")
    row = _ncr_or_404(db, company_id, ncr_id, lock=True)
    if row.status == "closed" and payload.status not in (None, "closed"):
        raise HTTPException(409, "A closed NCR cannot be reopened")
    if payload.status == "closed" and row.status != "closed":
        open_actions = db.scalars(select(QualityCapaAction).where(
            QualityCapaAction.company_id == company_id,
            QualityCapaAction.ncr_id == row.id,
            QualityCapaAction.status.in_(("open", "in_progress")))).all()
        if open_actions:
            raise HTTPException(
                409, "Complete or cancel all CAPA actions before "
                     "closing the NCR")
        if not (payload.root_cause or row.root_cause):
            raise HTTPException(
                422, "Record a root cause before closing the NCR")
        row.closed_by = user.id
        row.closed_at = _now()
    for field in ("severity", "status", "description", "root_cause",
                  "containment_action"):
        value = getattr(payload, field)
        if value is not None:
            setattr(row, field, value)
    row.updated_at = _now()
    _audit(db, company_id, membership, user, "ncr_updated", "quality_ncr",
           row.id, after={"status": row.status, "severity": row.severity})
    db.commit()
    db.refresh(row)
    return _ncr_out(db, row)


class CapaCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    action_type: str = Field(
        default="corrective", pattern="^(corrective|preventive)$")
    description: str = Field(min_length=1, max_length=8000)
    owner_user_id: int | None = None
    due_date: date | None = None


@router.post("/ncrs/{ncr_id}/capa-actions", status_code=201)
def create_capa_action(
    company_id: str, ncr_id: str, payload: CapaCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "create")
    ncr = _ncr_or_404(db, company_id, ncr_id, lock=True)
    if ncr.status == "closed":
        raise HTTPException(409, "CAPA actions cannot be added to a closed NCR")
    _validate_member(db, company_id, payload.owner_user_id, "CAPA owner")
    row = QualityCapaAction(
        company_id=company_id, ncr_id=ncr.id,
        action_type=payload.action_type, description=payload.description,
        owner_user_id=payload.owner_user_id, due_date=payload.due_date,
        status="open", created_by=user.id)
    db.add(row)
    if ncr.status == "open":
        ncr.status = "in_progress"
        ncr.updated_at = _now()
    db.flush()
    _audit(db, company_id, membership, user, "capa_action_created",
           "quality_capa_action", row.id,
           after={"ncr_id": ncr.id, "owner_user_id": row.owner_user_id,
                  "due_date": str(row.due_date) if row.due_date else None})
    if payload.owner_user_id and payload.owner_user_id != user.id:
        notify(
            db, company_id=company_id, user_id=payload.owner_user_id,
            type="quality_capa_assigned",
            title=f"CAPA action assigned for NCR {ncr.ncr_number}",
            body=payload.description[:500],
            entity_type="quality_ncr", entity_id=ncr.id,
            dedupe_key=f"quality-capa:{row.id}:{payload.owner_user_id}")
    db.commit()
    db.refresh(row)
    return _capa_out(row)


class CapaUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    description: str | None = Field(default=None, min_length=1, max_length=8000)
    owner_user_id: int | None = None
    due_date: date | None = None
    status: str | None = Field(
        default=None, pattern="^(open|in_progress|completed|cancelled)$")
    completion_notes: str | None = Field(default=None, max_length=4000)


@router.put("/ncrs/{ncr_id}/capa-actions/{action_id}")
def update_capa_action(
    company_id: str, ncr_id: str, action_id: str, payload: CapaUpdate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "update")
    _ncr_or_404(db, company_id, ncr_id)
    row = db.scalar(select(QualityCapaAction).where(
        QualityCapaAction.id == action_id,
        QualityCapaAction.company_id == company_id,
        QualityCapaAction.ncr_id == ncr_id).with_for_update())
    if row is None:
        raise HTTPException(404, "CAPA action not found")
    if row.status in ("completed", "cancelled") and payload.status not in (
            None, row.status):
        raise HTTPException(
            409, f"A {row.status} CAPA action cannot change status")
    _validate_member(db, company_id, payload.owner_user_id, "CAPA owner")
    for field in ("description", "owner_user_id", "due_date", "status",
                  "completion_notes"):
        value = getattr(payload, field)
        if value is not None:
            setattr(row, field, value)
    if payload.status == "completed":
        row.completed_by = user.id
        row.completed_at = _now()
    row.updated_at = _now()
    _audit(db, company_id, membership, user, "capa_action_updated",
           "quality_capa_action", row.id, after={"status": row.status})
    db.commit()
    db.refresh(row)
    return _capa_out(row)


# ------------------------------------------------------------ certificates
class CertificateCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str = Field(default="certificate",
                      pattern="^(certificate|attachment)$")
    certificate_type: str | None = Field(default=None, max_length=80)
    title: str = Field(min_length=1, max_length=250)
    reference: str = Field(min_length=1, max_length=1000)
    issuer: str | None = Field(default=None, max_length=250)
    issued_date: date | None = None
    expiry_date: date | None = None
    inspection_id: str | None = None
    ncr_id: str | None = None
    supplier_id: str | None = None


@router.get("/certificates")
def list_certificates(
    company_id: str, supplier_id: str | None = None,
    inspection_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _access(db, company_id, user, "read")
    stmt = select(QualityCertificate).where(
        QualityCertificate.company_id == company_id)
    if supplier_id:
        stmt = stmt.where(QualityCertificate.supplier_id == supplier_id)
    if inspection_id:
        stmt = stmt.where(QualityCertificate.inspection_id == inspection_id)
    rows = db.scalars(
        stmt.order_by(QualityCertificate.created_at.desc())).all()
    return [_certificate_out(row) for row in rows]


@router.post("/certificates", status_code=201)
def create_certificate(
    company_id: str, payload: CertificateCreate,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    membership = _access(db, company_id, user, "create")
    if (payload.issued_date and payload.expiry_date
            and payload.expiry_date < payload.issued_date):
        raise HTTPException(422, "expiry_date cannot be before issued_date")
    supplier_id = payload.supplier_id
    if payload.inspection_id:
        inspection = db.scalar(select(QualityInspection).where(
            QualityInspection.id == payload.inspection_id,
            QualityInspection.company_id == company_id))
        if inspection is None:
            raise HTTPException(422, "Inspection not found in this company")
        supplier_id = supplier_id or inspection.supplier_id
    if payload.ncr_id:
        ncr = db.scalar(select(QualityNcr).where(
            QualityNcr.id == payload.ncr_id,
            QualityNcr.company_id == company_id))
        if ncr is None:
            raise HTTPException(422, "NCR not found in this company")
        supplier_id = supplier_id or ncr.supplier_id
    if supplier_id:
        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.id == supplier_id,
            ProcurementSupplier.company_id == company_id))
        if supplier is None:
            raise HTTPException(422, "Supplier not found in this company")
    row = QualityCertificate(
        company_id=company_id, kind=payload.kind,
        certificate_type=payload.certificate_type, title=payload.title,
        reference=payload.reference, issuer=payload.issuer,
        issued_date=payload.issued_date, expiry_date=payload.expiry_date,
        inspection_id=payload.inspection_id, ncr_id=payload.ncr_id,
        supplier_id=supplier_id, created_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "certificate_created",
           "quality_certificate", row.id,
           after={"kind": row.kind, "title": row.title})
    db.commit()
    db.refresh(row)
    return _certificate_out(row)


# ------------------------------------------------------------ reports/feed
@router.get("/suppliers/{supplier_id}/quality-score")
def supplier_quality_score(
    company_id: str, supplier_id: str,
    period_start: date | None = Query(default=None),
    period_end: date | None = Query(default=None),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    """Quality-score feed for supplier evaluation (passed/total)."""
    _access(db, company_id, user, "read")
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.id == supplier_id,
        ProcurementSupplier.company_id == company_id))
    if supplier is None:
        raise HTTPException(404, "Supplier not found")
    metrics = supplier_quality_metrics(
        db, company_id, supplier_id, period_start, period_end)
    if metrics is None:
        return {
            "supplier_id": supplier_id, "status": "insufficient_data",
            "quality_score": None, "inspections_total": 0,
            "inspections_passed": 0, "inspections_failed": 0,
            "inspections_conditional": 0,
        }
    return {
        "supplier_id": supplier_id, "status": "scored",
        "quality_score": metrics["pass_rate_percent"], **metrics,
    }


@router.get("/reports/trends")
def quality_trends(
    company_id: str, supplier_id: str | None = None,
    period_start: date | None = Query(default=None),
    period_end: date | None = Query(default=None),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    """Completed-inspection pass-rate trends by supplier and month."""
    _access(db, company_id, user, "read")
    stmt = select(QualityInspection).where(
        QualityInspection.company_id == company_id,
        QualityInspection.status.in_(("passed", "failed", "conditional")))
    if supplier_id:
        stmt = stmt.where(QualityInspection.supplier_id == supplier_id)
    rows = db.scalars(stmt).all()
    supplier_names = {
        supplier.id: supplier.name for supplier in db.scalars(
            select(ProcurementSupplier).where(
                ProcurementSupplier.company_id == company_id)).all()}
    buckets = {}
    for row in rows:
        when = row.inspected_at or row.created_at
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when is None:
            continue
        if period_start and when.date() < period_start:
            continue
        if period_end and when.date() > period_end:
            continue
        month = when.strftime("%Y-%m")
        key = (row.supplier_id, month)
        bucket = buckets.setdefault(key, {
            "supplier_id": row.supplier_id,
            "supplier_name": supplier_names.get(row.supplier_id),
            "month": month, "total": 0, "passed": 0, "failed": 0,
            "conditional": 0, "rejected_quantity": Decimal(0),
            "accepted_quantity": Decimal(0),
        })
        bucket["total"] += 1
        bucket[row.status] += 1
        bucket["rejected_quantity"] += _d(row.rejected_quantity)
        bucket["accepted_quantity"] += _d(row.accepted_quantity)
    trends = []
    for bucket in sorted(
            buckets.values(),
            key=lambda x: (x["month"], x["supplier_name"] or "")):
        pass_rate = (
            Decimal(bucket["passed"]) * 100 / Decimal(bucket["total"])
        ).quantize(Decimal("0.01"))
        trends.append({
            **bucket,
            "pass_rate_percent": str(pass_rate),
            "rejected_quantity": str(bucket["rejected_quantity"]),
            "accepted_quantity": str(bucket["accepted_quantity"]),
        })
    return {"trends": trends}
