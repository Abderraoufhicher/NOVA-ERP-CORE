
"""Inventory API for NOVA ERP."""

from decimal import Decimal, ROUND_HALF_UP
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import and_, select, func, case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import get_current_user
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.procurement.general_ledger_models import LedgerAccount, JournalEntry, JournalLine
from app.permissions import roles_with_access
from app.procurement.quotations import READ_ROLES, require_company_access
from app.procurement.materials import MaterialCatalogItem
from app.procurement.purchase_orders import (
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseOrderAudit,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder,
    ManualPurchaseOrderItem,
    ManualPurchaseOrderAudit,
)
from app.procurement.inventory_costing import receive_cost, valuation_snapshot, _company_currency
from app.procurement.inventory_models import InventoryValuationBalance, InventoryCostTransaction
from app.procurement.quality_models import InventoryQualityHold
from app.procurement.inventory_models import (
    InventoryWarehouse,
    InventoryBin,
    InventoryItem,
    InventoryBalance,
    InventoryReceipt,
    InventoryReceiptLine,
    InventoryMovement,
    ManualInventoryReceipt,
    ManualInventoryReceiptLine,
    ProcurementReceiptInspection,
)

router = APIRouter(prefix="/procurement", tags=["Inventory"])

MANAGER_ROLES = (
    "company_admin", "procurement_manager",
    "warehouse_manager", "operations_manager",
)
WRITE_ROLES = (
    "company_admin",
    "procurement_manager",
    "procurement_user",
    "warehouse_manager",
    "warehouse_user",
    "operations_manager",
)
# Stock visibility is the union of the permission-matrix
# inventory-read set (sales/quality/project/production/customer-
# service read stock status) and the procurement READ_ROLES
# (finance/procurement roles such as accounts_clerk keep the
# warehouse/item/balance/movement/receipt reads they had before
# the matrix migration), minus
# ``viewer``: the matrix grants viewer inventory read, but viewer is
# denied procurement commercial data and must not read stock either
# (tests/test_fix_read_roles.py). hr_manager/requester/employee are
# in neither set and stay denied. Valuation/cost endpoints keep the
# narrower procurement READ_ROLES (unit costs are commercial data,
# not stock status).
_MATRIX_INVENTORY_READ_ROLES = tuple(
    role for role in roles_with_access("inventory", "read")
    if role != "viewer"
)
INVENTORY_READ_ROLES = tuple(sorted(
    set(_MATRIX_INVENTORY_READ_ROLES) | set(READ_ROLES)
))
# Bin layout is narrower: matrix inventory-read only (minus viewer),
# so accounts_clerk keeps general stock reads via READ_ROLES above
# but does not see warehouse bin locations
# (tests/test_e2e_defect_fixes.py).
INVENTORY_BIN_READ_ROLES = _MATRIX_INVENTORY_READ_ROLES


def make_id() -> str:
    return str(uuid4())


def _assert_valuation_seed_replay_integrity(
    movement, tx, *, company_id: str, warehouse_id: str, item_id: str,
    reference: str, currency: str, requested_unit_cost: Decimal,
):
    quantity = Decimal(str(tx.quantity)) if tx is not None else Decimal("0")
    unit_cost = Decimal(str(tx.unit_cost)) if tx is not None else Decimal("0")
    expected_total = (quantity * unit_cost).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    if (
        tx is None
        or movement.company_id != company_id
        or movement.warehouse_id != warehouse_id
        or movement.item_id != item_id
        or movement.movement_type != "valuation_seed"
        or movement.reference_type != "valuation_seed"
        or movement.reference_id != reference
        or Decimal(str(movement.quantity)) != quantity
        or tx.company_id != company_id
        or tx.warehouse_id != warehouse_id
        or tx.item_id != item_id
        or tx.movement_id != movement.id
        or tx.movement_type != "valuation_seed"
        or tx.reference_movement_id is not None
        or tx.currency != currency
        or tx.source_currency != currency
        or tx.exchange_rate is None
        or Decimal(str(tx.exchange_rate)) != Decimal("1")
        or unit_cost != Decimal(str(requested_unit_cost))
        or Decimal(str(tx.total_cost)) != expected_total
    ):
        raise HTTPException(409, "This valuation reference has inconsistent or different source costing data")


def check_membership(
    db: Session,
    company_id: str,
    user: User,
    roles: tuple[str, ...] | None = None,
):
    member: CompanyMembership = require_company_access(
        db, company_id, user, write=False
    )

    if roles and member.role not in roles:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission for this inventory action",
        )

    return member


def validate_catalog_inventory_link(
    db: Session,
    company_id: str,
    sku: str,
    unit: str,
    catalog_item_id: str | None,
    exclude_item_id: str | None = None,
    allow_inactive: bool = False,
):
    if not catalog_item_id:
        return None

    catalog_item = db.scalar(
        select(MaterialCatalogItem)
        .where(
            MaterialCatalogItem.id == catalog_item_id,
            MaterialCatalogItem.company_id == company_id,
        )
        .with_for_update()
    )
    if catalog_item is None:
        raise HTTPException(404, "Material catalog item not found in this company")
    if not catalog_item.is_active and not allow_inactive:
        raise HTTPException(409, "Inactive material catalog items cannot be linked")
    if catalog_item.item_no.strip().casefold() != sku.strip().casefold():
        raise HTTPException(409, "Inventory SKU must exactly match the material item number")
    if catalog_item.unit.strip().casefold() != unit.strip().casefold():
        raise HTTPException(409, "Inventory unit must match the material catalog unit")

    duplicate = db.scalar(
        select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.material_catalog_item_id == catalog_item.id,
            InventoryItem.id != (exclude_item_id or ""),
        )
    )
    if duplicate is not None:
        raise HTTPException(409, "This material is already linked to another inventory item")
    return catalog_item


def get_warehouse(
    db: Session,
    company_id: str,
    warehouse_id: str,
    lock: bool = False,
):
    stmt = select(InventoryWarehouse).where(
        InventoryWarehouse.id == warehouse_id,
        InventoryWarehouse.company_id == company_id,
        InventoryWarehouse.is_active.is_(True),
    )

    if lock:
        stmt = stmt.with_for_update()

    warehouse = db.scalar(stmt)

    if warehouse is None:
        raise HTTPException(404, "Warehouse not found or inactive")

    return warehouse


class WarehouseCreate(BaseModel):
    warehouse_code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=2, max_length=200)
    location: str | None = None
    description: str | None = None


class WarehouseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    warehouse_code: str
    name: str
    location: str | None
    description: str | None
    is_active: bool
    created_at: datetime


class InventoryItemCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    tracking_mode: str = Field(default="none", pattern="^(none|lot|serial)$")
    material_catalog_item_id: str | None = Field(default=None, max_length=36)
    name: str = Field(min_length=2, max_length=250)
    description: str | None = None
    specification: str | None = None
    category: str | None = None
    unit: str = Field(min_length=1, max_length=30)
    minimum_stock: Decimal = Field(default=Decimal("0"), ge=0)


class InventoryItemUpdate(InventoryItemCreate):
    is_active: bool = True


class InventoryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    sku: str
    material_catalog_item_id: str | None
    name: str
    description: str | None
    specification: str | None
    category: str | None
    unit: str
    minimum_stock: Decimal
    tracking_mode: str
    is_active: bool
    created_at: datetime


class LotAllocationInput(BaseModel):
    lot_number: str = Field(min_length=1, max_length=100)
    # Match the Numeric(18, 4) precision used by inventory balances and movements.
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    manufacture_date: datetime | None = None
    expiry_date: datetime | None = None

    @field_validator("lot_number")
    @classmethod
    def normalize_lot_number(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Lot number cannot be blank")
        if len(normalized) > 100:
            raise ValueError("Lot number cannot exceed 100 characters")
        return normalized

    @model_validator(mode="after")
    def validate_lot_dates(self):
        if (
            self.manufacture_date is not None
            and self.expiry_date is not None
            and self.expiry_date.date() < self.manufacture_date.date()
        ):
            raise ValueError("Lot expiry date cannot be earlier than its manufacture date")
        return self


class ReceiptLineCreate(BaseModel):
    purchase_order_item_id: str = Field(min_length=1, max_length=36)
    item_id: str | None = Field(default=None, min_length=1, max_length=36)
    bin_id: str | None = Field(default=None, min_length=1, max_length=36)
    # quantity is physically delivered; only accepted_quantity enters inventory and GRNI.
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    accepted_quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    rejection_reason: str | None = Field(default=None, max_length=500)
    lot_allocations: list[LotAllocationInput] = Field(default_factory=list)
    serial_numbers: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("serial_numbers")
    @classmethod
    def normalize_serial_numbers(cls, values: list[str]) -> list[str]:
        normalized = [value.strip().upper() for value in values]
        if any(not value for value in normalized):
            raise ValueError("Serial numbers cannot be blank")
        if any(len(value) > 120 for value in normalized):
            raise ValueError("Serial numbers cannot exceed 120 characters")
        if len({value.casefold() for value in normalized}) != len(normalized):
            raise ValueError("Serial numbers must be unique within a receipt line")
        return normalized

    @field_validator("rejection_reason")
    @classmethod
    def clean_rejection_reason(cls, value):
        value = value.strip() if value else None
        return value or None

    @model_validator(mode="after")
    def validate_quality_quantities(self):
        accepted = self.quantity if self.accepted_quantity is None else self.accepted_quantity
        rejected = self.quantity - accepted
        if accepted > self.quantity:
            raise ValueError("Accepted quantity cannot exceed delivered quantity")
        if rejected > 0 and (not self.rejection_reason or len(self.rejection_reason) < 3):
            raise ValueError("A rejection reason of at least 3 characters is required")
        if accepted == 0 and (self.lot_allocations or self.serial_numbers):
            raise ValueError("Rejected-only quantities cannot contain inventory tracking allocations")
        return self


class ReceiptInspectionOut(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    purchase_order_type: Literal["rfq", "manual"]
    purchase_order_id: str
    purchase_order_item_id: str
    receipt_number: str
    item_id: str
    item_name: str
    delivered_quantity: Decimal
    accepted_quantity: Decimal
    rejected_quantity: Decimal
    rejection_reason: str | None
    return_status: Literal["not_required", "awaiting_supplier_collection", "collected", "resolved"]
    inspected_by: int
    inspected_at: datetime
    status_updated_by: int | None = None
    status_updated_at: datetime | None = None
    resolution_reference: str | None = None
    resolution_note: str | None = None
    notes: str | None = None


class ReceiptInspectionStatusUpdate(BaseModel):
    status: Literal["collected", "resolved"]
    resolution_reference: str | None = Field(default=None, max_length=120)
    resolution_note: str | None = Field(default=None, max_length=1000)

    @field_validator("resolution_reference", "resolution_note")
    @classmethod
    def clean_resolution_text(cls, value):
        value = value.strip() if value else None
        return value or None

    @model_validator(mode="after")
    def require_resolution_evidence(self):
        if self.status == "resolved" and (
            not self.resolution_reference or not self.resolution_note
        ):
            raise ValueError("A replacement receipt or supplier credit reference and resolution note are required")
        return self


class ReceiptCreate(BaseModel):
    warehouse_id: str = Field(min_length=1, max_length=36)
    purchase_order_id: str = Field(min_length=1, max_length=36)
    purchase_order_type: str = Field(default="rfq", pattern="^(rfq|manual)$")
    # Company-base-currency units per one unit of the PO currency; required for foreign-currency receipts.
    exchange_rate: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=8)
    receipt_number: str = Field(min_length=1, max_length=80)
    supplier_delivery_note: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    lines: list[ReceiptLineCreate] = Field(min_length=1)

    @field_validator("receipt_number")
    @classmethod
    def normalize_receipt_number(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Receipt number cannot be blank")
        return normalized

    @field_validator("supplier_delivery_note")
    @classmethod
    def normalize_supplier_delivery_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class ValuationSeedCreate(BaseModel):
    warehouse_id: str
    item_id: str
    unit_cost: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    reference: str = Field(min_length=3, max_length=120)


class BalanceOut(BaseModel):
    item_id: str
    bin_id: str
    bin_code: str
    bin_name: str
    sku: str
    item_name: str
    unit: str
    warehouse_id: str
    warehouse_name: str
    quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    minimum_stock: Decimal
    below_minimum: bool
    suggested_replenishment: Decimal


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    warehouse_id: str
    item_id: str
    bin_id: str
    receipt_line_id: str | None
    movement_type: str
    quantity: Decimal
    reference_type: str | None
    reference_id: str | None
    notes: str | None
    created_by: int
    created_at: datetime


@router.post(
    "/companies/{company_id}/inventory/warehouses",
    response_model=WarehouseOut,
    status_code=201,
)
def create_warehouse(
    company_id: str,
    data: WarehouseCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, MANAGER_ROLES)

    warehouse = InventoryWarehouse(
        company_id=company_id,
        warehouse_code=data.warehouse_code.strip().upper(),
        name=data.name.strip(),
        location=data.location,
        description=data.description,
        created_by=user.id,
    )

    db.add(warehouse)
    db.flush()
    db.add(InventoryBin(
        company_id=company_id, warehouse_id=warehouse.id,
        bin_code="DEFAULT", name="Default", is_default=True, created_by=user.id,
    ))

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Warehouse code already exists in this company"
        )

    db.refresh(warehouse)
    return warehouse


@router.get(
    "/companies/{company_id}/inventory/warehouses",
    response_model=list[WarehouseOut],
)
def list_warehouses(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)

    return list(
        db.scalars(
            select(InventoryWarehouse)
            .where(
                InventoryWarehouse.company_id == company_id,
                InventoryWarehouse.is_active.is_(True),
            )
            .order_by(InventoryWarehouse.name)
        ).all()
    )


@router.post(
    "/companies/{company_id}/inventory/items",
    response_model=InventoryItemOut,
    status_code=201,
)
def create_inventory_item(
    company_id: str,
    data: InventoryItemCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, MANAGER_ROLES)

    item = InventoryItem(
        company_id=company_id,
        sku=data.sku.strip().upper(),
        material_catalog_item_id=(
            validate_catalog_inventory_link(
                db, company_id, data.sku, data.unit,
                data.material_catalog_item_id,
            ).id
            if data.material_catalog_item_id else None
        ),
        name=data.name.strip(),
        description=data.description,
        specification=data.specification,
        category=data.category,
        unit=data.unit.strip(),
        minimum_stock=data.minimum_stock,
        tracking_mode=data.tracking_mode,
        created_by=user.id,
    )

    db.add(item)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "SKU already exists in this company"
        )

    db.refresh(item)
    return item


@router.get(
    "/companies/{company_id}/inventory/items",
    response_model=list[InventoryItemOut],
)
def list_inventory_items(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)

    return list(
        db.scalars(
            select(InventoryItem)
            .where(
                InventoryItem.company_id == company_id,
                InventoryItem.is_active.is_(True),
            )
            .order_by(InventoryItem.name)
        ).all()
    )


@router.put(
    "/companies/{company_id}/inventory/items/{item_id}",
    response_model=InventoryItemOut,
)
def update_inventory_item(
    company_id: str,
    item_id: str,
    data: InventoryItemUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, MANAGER_ROLES)
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == item_id,
        InventoryItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(404, "Inventory item not found")

    duplicate = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.sku == data.sku.strip().upper(),
        InventoryItem.id != item_id,
    ))
    if duplicate:
        raise HTTPException(409, "SKU already exists in this company")

    if data.tracking_mode != item.tracking_mode:
        history_exists = db.scalar(select(func.count(InventoryMovement.id)).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.item_id == item_id,
        ))
        stocked_for_tracking = db.scalar(select(func.count(InventoryBalance.id)).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.item_id == item_id,
            InventoryBalance.quantity > 0,
        ))
        if history_exists or stocked_for_tracking:
            raise HTTPException(409, "Tracking mode cannot be changed after stock or movement history exists")

    if not data.is_active:
        stocked = db.scalar(select(func.count(InventoryBalance.id)).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.item_id == item_id,
            InventoryBalance.quantity > 0,
        ))
        if stocked:
            raise HTTPException(
                409,
                "This item has stock on hand. Transfer or issue its stock before deactivation.",
            )

    catalog_link_id = data.material_catalog_item_id or item.material_catalog_item_id
    if catalog_link_id:
        catalog_item = validate_catalog_inventory_link(
            db, company_id, data.sku, data.unit,
            catalog_link_id,
            exclude_item_id=item.id,
            allow_inactive=(catalog_link_id == item.material_catalog_item_id),
        )
        item.material_catalog_item_id = catalog_item.id

    item.sku = data.sku.strip().upper()
    item.name = data.name.strip()
    item.description = data.description
    item.specification = data.specification
    item.category = data.category
    item.unit = data.unit.strip()
    item.minimum_stock = data.minimum_stock
    item.tracking_mode = data.tracking_mode
    item.is_active = data.is_active

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Inventory item could not be updated")
    db.refresh(item)
    return item


@router.get(
    "/companies/{company_id}/inventory/balances",
    response_model=list[BalanceOut],
)
def list_inventory_balances(
    company_id: str,
    warehouse_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)
    reservations = (
        select(
            InventoryMovement.company_id.label("company_id"),
            InventoryMovement.warehouse_id.label("warehouse_id"),
            InventoryMovement.item_id.label("item_id"),
            InventoryMovement.bin_id.label("bin_id"),
            func.sum(case(
                (InventoryMovement.movement_type == "stock_reservation", InventoryMovement.quantity),
                else_=-InventoryMovement.quantity,
            )).label("reserved_quantity"),
        )
        .where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type.in_(("stock_reservation", "stock_reservation_release")),
        )
        .group_by(
            InventoryMovement.company_id, InventoryMovement.warehouse_id,
            InventoryMovement.item_id, InventoryMovement.bin_id,
        )
    ).subquery("inventory_reserved_totals")
    warehouse_reservations = (
        select(
            reservations.c.company_id,
            reservations.c.warehouse_id,
            reservations.c.item_id,
            func.sum(reservations.c.reserved_quantity).label("reserved_quantity"),
        )
        .group_by(
            reservations.c.company_id,
            reservations.c.warehouse_id,
            reservations.c.item_id,
        )
    ).subquery("inventory_warehouse_reserved_totals")
    # Quality quarantine holds are unavailable stock (batch 6).
    holds = (
        select(
            InventoryQualityHold.company_id.label("company_id"),
            InventoryQualityHold.warehouse_id.label("warehouse_id"),
            InventoryQualityHold.item_id.label("item_id"),
            InventoryQualityHold.bin_id.label("bin_id"),
            func.sum(InventoryQualityHold.quantity).label("held_quantity"),
        )
        .where(
            InventoryQualityHold.company_id == company_id,
            InventoryQualityHold.status == "active",
        )
        .group_by(
            InventoryQualityHold.company_id,
            InventoryQualityHold.warehouse_id,
            InventoryQualityHold.item_id,
            InventoryQualityHold.bin_id,
        )
    ).subquery("inventory_quality_held_totals")
    warehouse_holds = (
        select(
            holds.c.company_id, holds.c.warehouse_id, holds.c.item_id,
            func.sum(holds.c.held_quantity).label("held_quantity"),
        )
        .group_by(holds.c.company_id, holds.c.warehouse_id, holds.c.item_id)
    ).subquery("inventory_warehouse_held_totals")
    warehouse_stock = (
        select(
            InventoryBalance.company_id.label("company_id"),
            InventoryBalance.warehouse_id.label("warehouse_id"),
            InventoryBalance.item_id.label("item_id"),
            func.sum(InventoryBalance.quantity).label("total_quantity"),
        )
        .where(InventoryBalance.company_id == company_id)
        .group_by(
            InventoryBalance.company_id,
            InventoryBalance.warehouse_id,
            InventoryBalance.item_id,
        )
    ).subquery("inventory_warehouse_stock_totals")
    stmt = (
        select(
            InventoryItem.id.label("item_id"), InventoryItem.sku,
            InventoryItem.name.label("item_name"), InventoryItem.unit,
            InventoryWarehouse.id.label("warehouse_id"),
            InventoryWarehouse.name.label("warehouse_name"),
            InventoryBin.id.label("bin_id"), InventoryBin.bin_code,
            InventoryBin.name.label("bin_name"),
            InventoryBin.is_default.label("is_default_bin"),
            func.coalesce(InventoryBalance.quantity, 0).label("quantity"),
            func.coalesce(reservations.c.reserved_quantity, 0).label("reserved_quantity"),
            func.coalesce(warehouse_stock.c.total_quantity, 0).label("warehouse_quantity"),
            func.coalesce(warehouse_reservations.c.reserved_quantity, 0).label("warehouse_reserved_quantity"),
            func.coalesce(holds.c.held_quantity, 0).label("held_quantity"),
            func.coalesce(warehouse_holds.c.held_quantity, 0).label("warehouse_held_quantity"),
            InventoryItem.minimum_stock,
        )
        .select_from(InventoryItem)
        .join(InventoryWarehouse, InventoryWarehouse.company_id == InventoryItem.company_id)
        .join(InventoryBin, and_(
            InventoryBin.company_id == company_id,
            InventoryBin.warehouse_id == InventoryWarehouse.id,
            InventoryBin.is_active.is_(True),
        ))
        .outerjoin(reservations, and_(
            reservations.c.company_id == company_id,
            reservations.c.warehouse_id == InventoryWarehouse.id,
            reservations.c.item_id == InventoryItem.id,
            reservations.c.bin_id == InventoryBin.id,
        ))
        .outerjoin(holds, and_(
            holds.c.company_id == company_id,
            holds.c.warehouse_id == InventoryWarehouse.id,
            holds.c.item_id == InventoryItem.id,
            holds.c.bin_id == InventoryBin.id,
        ))
        .outerjoin(warehouse_holds, and_(
            warehouse_holds.c.company_id == company_id,
            warehouse_holds.c.warehouse_id == InventoryWarehouse.id,
            warehouse_holds.c.item_id == InventoryItem.id,
        ))
        .outerjoin(warehouse_stock, and_(
            warehouse_stock.c.company_id == company_id,
            warehouse_stock.c.warehouse_id == InventoryWarehouse.id,
            warehouse_stock.c.item_id == InventoryItem.id,
        ))
        .outerjoin(warehouse_reservations, and_(
            warehouse_reservations.c.company_id == company_id,
            warehouse_reservations.c.warehouse_id == InventoryWarehouse.id,
            warehouse_reservations.c.item_id == InventoryItem.id,
        ))
        .outerjoin(InventoryBalance, and_(
            InventoryBalance.company_id == company_id,
            InventoryBalance.item_id == InventoryItem.id,
            InventoryBalance.warehouse_id == InventoryWarehouse.id,
            InventoryBalance.bin_id == InventoryBin.id,
        ))
        .where(
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
            InventoryWarehouse.company_id == company_id,
            InventoryWarehouse.is_active.is_(True),
        )
    )
    if warehouse_id:
        get_warehouse(db, company_id, warehouse_id)
        stmt = stmt.where(InventoryWarehouse.id == warehouse_id)
    rows = db.execute(stmt.order_by(
        InventoryItem.name, InventoryWarehouse.name, InventoryBin.bin_code
    )).all()
    result = []
    for row in rows:
        quantity = Decimal(str(row.quantity))
        reserved = Decimal(str(row.reserved_quantity))
        warehouse_quantity = Decimal(str(row.warehouse_quantity))
        warehouse_reserved = Decimal(str(row.warehouse_reserved_quantity))
        warehouse_available = (warehouse_quantity - warehouse_reserved
                               - Decimal(str(row.warehouse_held_quantity)))
        result.append(BalanceOut(
            item_id=row.item_id, sku=row.sku, item_name=row.item_name,
            unit=row.unit, warehouse_id=row.warehouse_id,
            warehouse_name=row.warehouse_name, bin_id=row.bin_id,
            bin_code=row.bin_code, bin_name=row.bin_name,
            quantity=quantity, reserved_quantity=reserved,
            available_quantity=max(quantity - reserved
                                   - Decimal(str(row.held_quantity)),
                                   Decimal("0")),
            minimum_stock=row.minimum_stock,
            below_minimum=warehouse_available < Decimal(str(row.minimum_stock)),
            suggested_replenishment=(
                max(Decimal(str(row.minimum_stock)) - warehouse_available, Decimal("0"))
                if row.is_default_bin else Decimal("0")
            ),
        ))
    return result


@router.get("/companies/{company_id}/inventory/receiving-orders")
def list_receiving_orders(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Issued POs available for goods receipt, without commercial data.

    Warehouse roles hold inventory OPERATE but no procurement access in
    the permission matrix, so the Inventory receiving screen must not
    depend on the priced purchase-order lists. This returns only what
    receiving needs (number, supplier name, currency, line quantities)
    to the same roles that may post a receipt (WRITE_ROLES); unit
    prices, totals, discounts and supplier contacts never leave here.
    """
    check_membership(db, company_id, user, WRITE_ROLES)
    result = []
    for source, order_model, item_model in (
        ("rfq", PurchaseOrder, PurchaseOrderItem),
        ("manual", ManualPurchaseOrder, ManualPurchaseOrderItem),
    ):
        orders = db.scalars(select(order_model).where(
            order_model.company_id == company_id,
            order_model.status == "issued",
        ).order_by(order_model.created_at.desc())).all()
        if not orders:
            continue
        lines = db.scalars(select(item_model).where(
            item_model.company_id == company_id,
            item_model.purchase_order_id.in_([o.id for o in orders]),
        )).all()
        lines_by_order = {}
        for line in lines:
            lines_by_order.setdefault(line.purchase_order_id, []).append({
                "id": line.id,
                "item_no": getattr(line, "item_no", None) or getattr(line, "item_code", None),
                "item_description": line.item_description,
                "unit": line.unit,
                "quantity": str(line.quantity),
            })
        for order in orders:
            result.append({
                "id": order.id,
                "source": source,
                "po_number": order.po_number,
                "status": order.status,
                "currency": order.currency,
                "supplier_name_snapshot": order.supplier_name_snapshot,
                "warehouse_id": getattr(order, "warehouse_id", None),
                "items": lines_by_order.get(order.id, []),
            })
    return result


@router.get(
    "/companies/{company_id}/inventory/movements",
    response_model=list[MovementOut],
)
def list_inventory_movements(
    company_id: str,
    warehouse_id: str | None = None,
    item_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)

    stmt = select(InventoryMovement).where(
        InventoryMovement.company_id == company_id
    )

    if warehouse_id:
        get_warehouse(db, company_id, warehouse_id)
        stmt = stmt.where(
            InventoryMovement.warehouse_id == warehouse_id
        )

    if item_id:
        item = db.scalar(
            select(InventoryItem).where(
                InventoryItem.id == item_id,
                InventoryItem.company_id == company_id,
            )
        )
        if item is None:
            raise HTTPException(404, "Inventory item not found")

        stmt = stmt.where(InventoryMovement.item_id == item_id)

    return list(
        db.scalars(
            stmt.order_by(
                InventoryMovement.created_at.desc()
            )
        ).all()
    )


@router.get(
    "/companies/{company_id}/inventory/purchase-orders/{purchase_order_id}/received-quantities"
)
def get_purchase_order_received_quantities(
    company_id: str,
    purchase_order_id: str,
    purchase_order_type: str = "rfq",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return received and remaining quantities for either PO source."""
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)

    if purchase_order_type == "manual":
        order_model = ManualPurchaseOrder
        item_model = ManualPurchaseOrderItem
        receipt_model = ManualInventoryReceipt
        receipt_line_model = ManualInventoryReceiptLine
    elif purchase_order_type == "rfq":
        order_model = PurchaseOrder
        item_model = PurchaseOrderItem
        receipt_model = InventoryReceipt
        receipt_line_model = InventoryReceiptLine
    else:
        raise HTTPException(422, "Purchase order type must be 'rfq' or 'manual'")

    order = db.scalar(
        select(order_model).where(
            order_model.id == purchase_order_id,
            order_model.company_id == company_id,
        )
    )
    if order is None:
        raise HTTPException(404, "Purchase order not found")

    received_subquery = (
        select(
            receipt_line_model.purchase_order_item_id.label("po_item_id"),
            func.coalesce(func.sum(receipt_line_model.quantity), 0).label(
                "received_quantity"
            ),
        )
        .join(
            receipt_model,
            receipt_model.id == receipt_line_model.receipt_id,
        )
        .where(
            receipt_model.company_id == company_id,
            receipt_model.purchase_order_id == purchase_order_id,
            receipt_model.status == "posted",
        )
        .group_by(receipt_line_model.purchase_order_item_id)
        .subquery()
    )

    rows = db.execute(
        select(
            item_model,
            func.coalesce(
                received_subquery.c.received_quantity, 0
            ).label("received_quantity"),
        )
        .outerjoin(
            received_subquery,
            received_subquery.c.po_item_id == item_model.id,
        )
        .where(
            item_model.company_id == company_id,
            item_model.purchase_order_id == purchase_order_id,
        )
        .order_by(item_model.id)
    ).all()

    result_lines = []
    for po_item, received_value in rows:
        ordered = Decimal(str(po_item.quantity or 0))
        received = Decimal(str(received_value or 0))
        remaining = max(Decimal("0"), ordered - received)
        result_lines.append({
            "purchase_order_item_id": po_item.id,
            "ordered_quantity": str(ordered),
            "received_quantity": str(received),
            "remaining_quantity": str(remaining),
            "unit": po_item.unit,
        })

    return {
        "purchase_order_id": order.id,
        "purchase_order_number": order.po_number,
        "purchase_order_type": purchase_order_type,
        "lines": result_lines,
    }


def _purchase_order_inventory_discount_factor(order) -> Decimal:
    """Return the net merchandise-cost factor used by AP PO matching.

    The current AP matching policy treats the PO discount as a reduction of
    merchandise subtotal (not tax). Reject legacy/inconsistent orders rather
    than producing negative or misleading inventory cost.
    """
    subtotal = Decimal(str(getattr(order, "subtotal", 0) or 0))
    discount = Decimal(str(getattr(order, "discount_amount", 0) or 0))
    if subtotal <= 0:
        raise HTTPException(409, "Purchase order has no positive merchandise subtotal")
    if discount < 0 or discount > subtotal:
        raise HTTPException(
            409,
            "Purchase order discount exceeds merchandise subtotal; correct the purchase order before receiving stock",
        )
    return (subtotal - discount) / subtotal


@router.post(
    "/companies/{company_id}/inventory/receipts",
    status_code=201,
)
def receive_purchase_order(
    company_id: str,
    data: ReceiptCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)

    # Receipt numbers are company-wide across both RFQ and manual PO receipts.
    # Lock the shared company row so concurrent requests of different receipt
    # types cannot both pass the cross-table duplicate check.
    company_guard = db.scalar(
        select(Company).where(Company.id == company_id).with_for_update()
    )
    if company_guard is None:
        raise HTTPException(404, "Company not found")

    if len({line.purchase_order_item_id for line in data.lines}) != len(data.lines):
        raise HTTPException(
            422, "Do not repeat the same purchase order item in one receipt"
        )

    if data.purchase_order_type == "manual":
        order_model = ManualPurchaseOrder
        item_model = ManualPurchaseOrderItem
        receipt_model = ManualInventoryReceipt
        receipt_line_model = ManualInventoryReceiptLine
        movement_reference_type = "manual_purchase_order"
    elif data.purchase_order_type == "rfq":
        order_model = PurchaseOrder
        item_model = PurchaseOrderItem
        receipt_model = InventoryReceipt
        receipt_line_model = InventoryReceiptLine
        movement_reference_type = "purchase_order"
    else:
        raise HTTPException(422, "Purchase order type must be 'rfq' or 'manual'")

    warehouse = get_warehouse(
        db, company_id, data.warehouse_id, lock=True
    )
    order = db.scalar(
        select(order_model)
        .where(
            order_model.id == data.purchase_order_id,
            order_model.company_id == company_id,
        )
        .with_for_update()
    )
    if order is None:
        raise HTTPException(404, "Purchase order not found")
    if order.status != "issued":
        raise HTTPException(
            409, "Only issued purchase orders can be received"
        )
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.id == order.supplier_id,
        ProcurementSupplier.company_id == company_id,
    ))
    if supplier is None:
        raise HTTPException(409, "The purchase order supplier is missing or belongs to another company")

    duplicate_receipt = db.scalar(
        select(InventoryReceipt.id).where(
            InventoryReceipt.company_id == company_id,
            InventoryReceipt.receipt_number == data.receipt_number.strip(),
        )
    )
    duplicate_manual_receipt = db.scalar(
        select(ManualInventoryReceipt.id).where(
            ManualInventoryReceipt.company_id == company_id,
            ManualInventoryReceipt.receipt_number == data.receipt_number.strip(),
        )
    )
    if duplicate_receipt or duplicate_manual_receipt:
        raise HTTPException(409, "Receipt number already exists in this company")

    receipt = receipt_model(
        company_id=company_id,
        warehouse_id=warehouse.id,
        purchase_order_id=order.id,
        project_id=order.project_id,
        receipt_number=data.receipt_number.strip(),
        supplier_delivery_note=data.supplier_delivery_note,
        notes=data.notes,
        status="posted",
        received_by=user.id,
    )
    db.add(receipt)
    db.flush()

    response_lines = []
    for line in data.lines:
        delivered_quantity = Decimal(str(line.quantity))
        accepted_quantity = (
            delivered_quantity
            if line.accepted_quantity is None
            else Decimal(str(line.accepted_quantity))
        )
        rejected_quantity = delivered_quantity - accepted_quantity
        line_bin = (
            get_inventory_bin(db, company_id, warehouse.id, line.bin_id, lock=True)
            if accepted_quantity > 0 and line.bin_id
            else get_default_bin(db, company_id, warehouse.id, lock=True)
            if accepted_quantity > 0
            else None
        )
        po_item_query = select(item_model).where(
            item_model.company_id == company_id,
            item_model.id == line.purchase_order_item_id,
            item_model.purchase_order_id == order.id,
        )
        po_item = db.scalar(po_item_query.with_for_update())
        if po_item is None:
            raise HTTPException(404, "Purchase order line not found")

        item = None
        catalog_item = None
        catalog_item_id = getattr(po_item, "catalog_item_id", None)
        item_no = (getattr(po_item, "item_no", None) or "").strip()

        # Manual purchase-order lines can carry the exact company catalog ID.
        # Never resolve a catalog reference outside the active company.
        if catalog_item_id:
            catalog_item = db.scalar(
                select(MaterialCatalogItem).where(
                    MaterialCatalogItem.id == catalog_item_id,
                    MaterialCatalogItem.company_id == company_id,
                )
            )
            if catalog_item is None:
                raise HTTPException(
                    409, "The purchase order references a material outside this company"
                )
            if not catalog_item.is_active:
                raise HTTPException(409, "The referenced catalog material is inactive")
            item_no = catalog_item.item_no.strip()

        linked_catalog_inventory_item = None
        if catalog_item is not None:
            linked_catalog_inventory_item = db.scalar(
                select(InventoryItem).where(
                    InventoryItem.company_id == company_id,
                    InventoryItem.material_catalog_item_id == catalog_item.id,
                ).with_for_update()
            )

        if line.item_id:
            item = db.scalar(
                select(InventoryItem).where(
                    InventoryItem.id == line.item_id,
                    InventoryItem.company_id == company_id,
                    InventoryItem.is_active.is_(True),
                )
            )
            if item is None:
                raise HTTPException(404, "Inventory item not found or inactive")
            if linked_catalog_inventory_item is not None and linked_catalog_inventory_item.id != item.id:
                raise HTTPException(
                    409, "This catalog material is already linked to another inventory item"
                )
            if item.unit.strip().casefold() != po_item.unit.strip().casefold():
                raise HTTPException(
                    409,
                    f"Unit mismatch for item {item.sku}: inventory unit is "
                    f"{item.unit}, purchase order unit is {po_item.unit}",
                )
            if item_no and item.sku.strip().casefold() != item_no.casefold():
                raise HTTPException(
                    409,
                    "Selected inventory item does not match the purchase-order material code",
                )
        elif linked_catalog_inventory_item is not None:
            item = linked_catalog_inventory_item
        elif item_no:
            # Stable material-code match only. Names are descriptive and must
            # never be used as an identity key.
            item = db.scalar(
                select(InventoryItem).where(
                    InventoryItem.company_id == company_id,
                    InventoryItem.sku == item_no.upper(),
                    InventoryItem.is_active.is_(True),
                )
            )
            if item is None:
                item = InventoryItem(
                    company_id=company_id,
                    sku=item_no.upper(),
                    name=(catalog_item.description if catalog_item else po_item.item_description).strip()[:250],
                    description=(catalog_item.description if catalog_item else po_item.item_description).strip(),
                    specification=getattr(po_item, "specification", None),
                    category=(catalog_item.material_category if catalog_item else getattr(po_item, "category", None)),
                    unit=po_item.unit.strip(),
                    minimum_stock=Decimal("0"),
                    created_by=user.id,
                )
                db.add(item)
                db.flush()
            if item.unit.strip().casefold() != po_item.unit.strip().casefold():
                raise HTTPException(
                    409,
                    f"Unit mismatch for material code {item_no}: inventory unit is "
                    f"{item.unit}, purchase order unit is {po_item.unit}",
                )
        else:
            # Legacy PO lines without a catalog code receive a deterministic
            # line-specific SKU. This avoids unsafe fuzzy name matching while
            # keeping older issued purchase orders receivable.
            generated_sku = f"PO-{po_item.id[:16].upper()}"
            item = db.scalar(
                select(InventoryItem).where(
                    InventoryItem.company_id == company_id,
                    InventoryItem.sku == generated_sku,
                    InventoryItem.is_active.is_(True),
                )
            )
            if item is None:
                description = (po_item.item_description or "").strip()
                if len(description) < 2:
                    raise HTTPException(
                        422, "Purchase order item description is required"
                    )
                item = InventoryItem(
                    company_id=company_id,
                    sku=generated_sku,
                    name=description[:250],
                    description=description,
                    specification=getattr(po_item, "specification", None),
                    category=getattr(po_item, "category", None),
                    unit=po_item.unit.strip(),
                    minimum_stock=Decimal("0"),
                    created_by=user.id,
                )
                db.add(item)
                db.flush()
            if item.unit.strip().casefold() != po_item.unit.strip().casefold():
                raise HTTPException(
                    409,
                    f"Unit mismatch for generated stock item {generated_sku}",
                )

        if catalog_item is not None:
            if item.material_catalog_item_id and item.material_catalog_item_id != catalog_item.id:
                raise HTTPException(
                    409, "Selected inventory item is linked to a different catalog material"
                )
            if item.material_catalog_item_id is None:
                item.material_catalog_item_id = catalog_item.id

        received_before = db.scalar(
            select(func.coalesce(func.sum(receipt_line_model.quantity), 0))
            .join(receipt_model, receipt_model.id == receipt_line_model.receipt_id)
            .where(
                receipt_model.company_id == company_id,
                receipt_model.purchase_order_id == order.id,
                receipt_model.status == "posted",
                receipt_line_model.purchase_order_item_id == po_item.id,
            )
        )
        received_before = Decimal(str(received_before or 0))
        ordered_quantity = Decimal(str(po_item.quantity))
        cancelled_quantity = Decimal(str(getattr(po_item, "cancelled_quantity", 0) or 0))
        remaining = ordered_quantity - received_before - cancelled_quantity
        if accepted_quantity > remaining:
            raise HTTPException(
                409,
                f"Accepted quantity exceeds remaining purchase-order quantity for '{po_item.item_description}'. Remaining: {remaining} {po_item.unit}",
            )

        inspection = ProcurementReceiptInspection(
            company_id=company_id,
            supplier_id=supplier.id,
            purchase_order_type=data.purchase_order_type,
            purchase_order_id=order.id if data.purchase_order_type == "rfq" else None,
            purchase_order_item_id=po_item.id if data.purchase_order_type == "rfq" else None,
            manual_purchase_order_id=order.id if data.purchase_order_type == "manual" else None,
            manual_purchase_order_item_id=po_item.id if data.purchase_order_type == "manual" else None,
            inventory_receipt_id=receipt.id if data.purchase_order_type == "rfq" else None,
            manual_receipt_id=receipt.id if data.purchase_order_type == "manual" else None,
            receipt_number=receipt.receipt_number,
            item_id=item.id,
            delivered_quantity=delivered_quantity,
            accepted_quantity=accepted_quantity,
            rejected_quantity=rejected_quantity,
            rejection_reason=line.rejection_reason,
            return_status=("awaiting_supplier_collection" if rejected_quantity > 0 else "not_required"),
            inspected_by=user.id,
            notes=line.notes or data.notes,
        )
        db.add(inspection)
        db.flush()

        if accepted_quantity > 0:
            receipt_line = receipt_line_model(
                company_id=company_id,
                receipt_id=receipt.id,
                purchase_order_id=order.id,
                purchase_order_item_id=po_item.id,
                item_id=item.id,
                quantity=accepted_quantity,
                unit=po_item.unit,
                notes=line.notes,
            )
            db.add(receipt_line)
            db.flush()

            balance = db.scalar(
                select(InventoryBalance)
                .where(
                    InventoryBalance.company_id == company_id,
                    InventoryBalance.warehouse_id == warehouse.id,
                    InventoryBalance.item_id == item.id,
                    InventoryBalance.bin_id == line_bin.id,
                )
                .with_for_update()
            )
            if balance is None:
                balance = InventoryBalance(
                    company_id=company_id,
                    warehouse_id=warehouse.id,
                    item_id=item.id,
                    bin_id=line_bin.id,
                    quantity=Decimal("0"),
                )
                db.add(balance)
                db.flush()
            balance.quantity = Decimal(str(balance.quantity)) + accepted_quantity

            movement = InventoryMovement(
                company_id=company_id,
                warehouse_id=warehouse.id,
                item_id=item.id,
                bin_id=line_bin.id,
                receipt_line_id=(receipt_line.id if data.purchase_order_type == "rfq" else None),
                source_receipt_line_id=(receipt_line.id if data.purchase_order_type == "manual" else None),
                movement_type="receipt",
                quantity=accepted_quantity,
                reference_type=movement_reference_type,
                reference_id=order.id,
                notes=line.notes or data.notes,
                created_by=user.id,
            )
            db.add(movement)
            db.flush()
            from app.procurement.inventory_tracking import apply_receipt_tracking
            apply_receipt_tracking(
                db=db,
                company_id=company_id,
                item=item,
                warehouse_id=warehouse.id,
                bin_id=line_bin.id,
                quantity=accepted_quantity,
                movement=movement,
                lot_allocations=line.lot_allocations,
                serial_numbers=line.serial_numbers,
                created_by=user.id,
            )
            receive_cost(
                db,
                company_id=company_id,
                warehouse_id=warehouse.id,
                item_id=item.id,
                movement=movement,
                quantity=accepted_quantity,
                unit_price=(
                    Decimal(str(po_item.unit_price))
                    * _purchase_order_inventory_discount_factor(order)
                ),
                purchase_currency=order.currency,
                exchange_rate=data.exchange_rate,
                user_id=user.id,
            )

        response_lines.append({
            "inspection_id": inspection.id,
            "purchase_order_item_id": po_item.id,
            "item_id": item.id,
            "sku": item.sku,
            "item_name": item.name,
            "quantity_delivered": str(delivered_quantity),
            "quantity_received": str(accepted_quantity),
            "quantity_rejected": str(rejected_quantity),
            "rejection_reason": line.rejection_reason,
            "return_status": inspection.return_status,
            "unit": po_item.unit,
            "remaining_after_receipt": str(remaining - accepted_quantity),
        })
    # A fully received order moves to a distinct terminal receiving state.
    # AP linking explicitly accepts this state so supplier invoices can still
    # be matched and posted after the final goods receipt.
    # Flush the just-created receipt lines before evaluating the order-wide
    # received quantity. Aggregate by each PO line to avoid stale subquery
    # results when multiple partial receipts are posted in one session.
    db.flush()
    order_lines_query = select(
        item_model.id, item_model.quantity, item_model.cancelled_quantity
    ).where(
        item_model.purchase_order_id == order.id
    )
    if data.purchase_order_type == "manual":
        order_lines_query = order_lines_query.where(
            ManualPurchaseOrderItem.company_id == company_id
        )
    order_lines = db.execute(order_lines_query).all()
    fully_received = bool(order_lines)
    for po_item_id, ordered_qty, cancelled_qty in order_lines:
        received_qty = db.scalar(
            select(func.coalesce(func.sum(receipt_line_model.quantity), 0))
            .join(receipt_model, receipt_model.id == receipt_line_model.receipt_id)
            .where(
                receipt_model.company_id == company_id,
                receipt_model.purchase_order_id == order.id,
                receipt_model.status == "posted",
                receipt_line_model.purchase_order_item_id == po_item_id,
            )
        )
        if Decimal(str(received_qty or 0)) < (
            Decimal(str(ordered_qty)) - Decimal(str(cancelled_qty or 0))
        ):
            fully_received = False
            break
    if fully_received and order.status == "issued":
        before_state = {"status": "issued"}
        order.status = "received"
        after_state = {"status": "received", "receipt_id": receipt.id}
        audit_model = (
            ManualPurchaseOrderAudit
            if data.purchase_order_type == "manual"
            else PurchaseOrderAudit
        )
        db.add(audit_model(
            purchase_order_id=order.id,
            company_id=company_id,
            actor_id=user.id,
            action="fully_received",
            reason="All purchase order line quantities have been received and posted.",
            before_state=before_state,
            after_state=after_state,
        ))

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Receipt could not be saved because of a duplicate or conflicting record",
        )

    return {
        "message": "Inventory receipt posted successfully",
        "receipt_id": receipt.id,
        "receipt_number": receipt.receipt_number,
        "purchase_order_id": order.id,
        "purchase_order_number": order.po_number,
        "purchase_order_type": data.purchase_order_type,
        "project_id": order.project_id,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "received_by": user.id,
        "received_at": receipt.received_at,
        "lines": response_lines,
    }


# Register stock issue and warehouse transfer endpoints.
from app.procurement import inventory_operations
from app.procurement import inventory_adjustments


@router.get("/companies/{company_id}/inventory/receipts")
def list_inventory_receipts(
    company_id: str,
    project_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, INVENTORY_READ_ROLES)
    records = []
    for receipt_model, line_model, order_model, order_type in (
        (InventoryReceipt, InventoryReceiptLine, PurchaseOrder, "rfq"),
        (ManualInventoryReceipt, ManualInventoryReceiptLine, ManualPurchaseOrder, "manual"),
    ):
        receipt_rows = db.execute(
            select(receipt_model, order_model, InventoryWarehouse)
            .join(
                order_model,
                and_(
                    order_model.id == receipt_model.purchase_order_id,
                    order_model.company_id == company_id,
                ),
            )
            .join(
                InventoryWarehouse,
                and_(
                    InventoryWarehouse.id == receipt_model.warehouse_id,
                    InventoryWarehouse.company_id == company_id,
                ),
            )
            .where(receipt_model.company_id == company_id,
                   *([receipt_model.project_id == project_id]
                     if project_id else []))
            .order_by(receipt_model.received_at.desc())
        ).all()
        receipt_ids = [receipt.id for receipt, _order, _warehouse in receipt_rows]
        lines_by_receipt = {}
        item_ids = set()
        if receipt_ids:
            receipt_lines = db.scalars(
                select(line_model).where(line_model.receipt_id.in_(receipt_ids))
                .order_by(line_model.receipt_id, line_model.id)
            ).all()
            for line in receipt_lines:
                lines_by_receipt.setdefault(line.receipt_id, []).append(line)
                item_ids.add(line.item_id)
        items_by_id = {}
        if item_ids:
            items_by_id = {
                item.id: item for item in db.scalars(
                    select(InventoryItem).where(
                        InventoryItem.company_id == company_id,
                        InventoryItem.id.in_(item_ids),
                    )
                ).all()
            }
        for receipt, order, warehouse in receipt_rows:
            records.append({
                "id": receipt.id,
                "receipt_number": receipt.receipt_number,
                "purchase_order_id": receipt.purchase_order_id,
                "project_id": receipt.project_id or order.project_id,
                "purchase_order_number": order.po_number,
                "purchase_order_type": order_type,
                "supplier_name": getattr(order, "supplier_name_snapshot", None) or "—",
                "warehouse_name": warehouse.name,
                "supplier_delivery_note": receipt.supplier_delivery_note,
                "notes": receipt.notes,
                "status": receipt.status,
                "received_by": receipt.received_by,
                "received_at": receipt.received_at,
                "lines": [{
                    "item_id": line.item_id,
                    "item_name": items_by_id[line.item_id].name if line.item_id in items_by_id else "—",
                    "sku": items_by_id[line.item_id].sku if line.item_id in items_by_id else "—",
                    "quantity": line.quantity,
                    "unit": line.unit,
                    "notes": line.notes,
                } for line in lines_by_receipt.get(receipt.id, [])],
            })
    return sorted(records, key=lambda item: item["received_at"], reverse=True)




def _receipt_inspection_payload(inspection, supplier, item):
    return {
        "id": inspection.id,
        "supplier_id": inspection.supplier_id,
        "supplier_name": supplier.name,
        "purchase_order_type": inspection.purchase_order_type,
        "purchase_order_id": (
            inspection.purchase_order_id
            if inspection.purchase_order_type == "rfq"
            else inspection.manual_purchase_order_id
        ),
        "purchase_order_item_id": (
            inspection.purchase_order_item_id
            if inspection.purchase_order_type == "rfq"
            else inspection.manual_purchase_order_item_id
        ),
        "receipt_number": inspection.receipt_number,
        "item_id": inspection.item_id,
        "item_name": item.name,
        "delivered_quantity": inspection.delivered_quantity,
        "accepted_quantity": inspection.accepted_quantity,
        "rejected_quantity": inspection.rejected_quantity,
        "rejection_reason": inspection.rejection_reason,
        "return_status": inspection.return_status,
        "inspected_by": inspection.inspected_by,
        "inspected_at": inspection.inspected_at,
        "status_updated_by": inspection.status_updated_by,
        "status_updated_at": inspection.status_updated_at,
        "resolution_reference": inspection.resolution_reference,
        "resolution_note": inspection.resolution_note,
        "notes": inspection.notes,
    }


@router.get(
    "/companies/{company_id}/inventory/supplier-returns",
    response_model=list[ReceiptInspectionOut],
)
def list_supplier_returns(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    rows = db.execute(
        select(ProcurementReceiptInspection, ProcurementSupplier, InventoryItem)
        .join(
            ProcurementSupplier,
            and_(
                ProcurementSupplier.id == ProcurementReceiptInspection.supplier_id,
                ProcurementSupplier.company_id == company_id,
            ),
        )
        .join(
            InventoryItem,
            and_(
                InventoryItem.id == ProcurementReceiptInspection.item_id,
                InventoryItem.company_id == company_id,
            ),
        )
        .where(
            ProcurementReceiptInspection.company_id == company_id,
            ProcurementReceiptInspection.rejected_quantity > 0,
        )
        .order_by(ProcurementReceiptInspection.inspected_at.desc())
    ).all()
    return [_receipt_inspection_payload(inspection, supplier, item) for inspection, supplier, item in rows]


@router.post(
    "/companies/{company_id}/inventory/supplier-returns/{inspection_id}/status",
    response_model=ReceiptInspectionOut,
)
def update_supplier_return_status(
    company_id: str,
    inspection_id: str,
    payload: ReceiptInspectionStatusUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, MANAGER_ROLES)
    inspection = db.scalar(
        select(ProcurementReceiptInspection).where(
            ProcurementReceiptInspection.id == inspection_id,
            ProcurementReceiptInspection.company_id == company_id,
            ProcurementReceiptInspection.rejected_quantity > 0,
        ).with_for_update()
    )
    if inspection is None:
        raise HTTPException(404, "Supplier return inspection not found")
    if payload.status == "collected":
        if inspection.return_status != "awaiting_supplier_collection":
            raise HTTPException(409, "Only returns awaiting supplier collection can be marked collected")
        inspection.return_status = "collected"
        inspection.resolution_reference = None
        inspection.resolution_note = None
    elif payload.status == "resolved":
        if inspection.return_status != "collected":
            raise HTTPException(409, "A supplier return must be collected before it can be resolved")
        # A free-text reference is not evidence of an AP credit note, refund,
        # or replacement receipt. Keep the return open until a typed,
        # company-scoped settlement document can be linked and verified.
        raise HTTPException(
            409,
            "Supplier return resolution requires a linked, verified credit note, refund, or replacement receipt; free-text references are not accepted",
        )
    inspection.status_updated_by = user.id
    inspection.status_updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(inspection)
    supplier = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.id == inspection.supplier_id,
        ProcurementSupplier.company_id == company_id,
    ))
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == inspection.item_id,
        InventoryItem.company_id == company_id,
    ))
    if supplier is None or item is None:
        raise HTTPException(409, "Supplier return reference data is missing")
    return _receipt_inspection_payload(inspection, supplier, item)



# Register warehouse-bin endpoints after the router has been defined.
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin  # noqa: E402


# Tracking routes are registered after the inventory router and models exist.
from app.procurement import inventory_tracking  # noqa: E402,F401


@router.get("/companies/{company_id}/inventory/valuation")
def get_inventory_valuation(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, READ_ROLES)
    return {
        "costing_method": "moving_weighted_average",
        "cost_pool": "company_item_warehouse",
        "bin_policy": "bins_share_the_warehouse_average",
        "balances": valuation_snapshot(db, company_id),
    }


@router.post("/companies/{company_id}/inventory/valuation/seed", status_code=201)
def seed_existing_inventory_valuation(
    company_id: str,
    data: ValuationSeedCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, MANAGER_ROLES)
    warehouse = get_warehouse(db, company_id, data.warehouse_id, lock=True)
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id == data.item_id,
        InventoryItem.is_active.is_(True),
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")
    reference = data.reference.strip()
    currency = _company_currency(db, company_id)
    existing = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.warehouse_id == warehouse.id,
        InventoryMovement.item_id == item.id,
        InventoryMovement.movement_type == "valuation_seed",
        InventoryMovement.reference_id == reference,
    ))
    if existing is not None:
        tx = db.scalar(select(InventoryCostTransaction).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.movement_id == existing.id,
        ))
        _assert_valuation_seed_replay_integrity(
            existing, tx,
            company_id=company_id,
            warehouse_id=warehouse.id,
            item_id=item.id,
            reference=reference,
            currency=currency,
            requested_unit_cost=data.unit_cost,
        )
        if tx.journal_entry_id:
            journal = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.id == tx.journal_entry_id,
            ).with_for_update())
            expected_status = "posted" if journal is not None and journal.status == "posted" else "draft_created"
            if (
                journal is None
                or journal.reference_type != "inventory_cost"
                or journal.reference_id != existing.id
                or journal.idempotency_key != f"inventory_cost:{existing.id}"
                or journal.status not in ("draft", "posted")
                or tx.accounting_status != expected_status
            ):
                raise HTTPException(409, "The existing valuation seed has an inconsistent inventory-cost journal link")
            if journal.status == "posted" and db.scalar(select(JournalEntry.id).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == journal.id,
                JournalEntry.status == "posted",
            )):
                raise HTTPException(409, "The existing valuation seed journal has been reversed; reconcile it before retrying")
        elif tx.accounting_status in ("draft_created", "posted"):
            raise HTTPException(409, "The existing valuation seed is missing its referenced inventory-cost journal")
        elif tx.accounting_status not in ("pending_period", "zero_value"):
            raise HTTPException(409, "The existing valuation seed has an unsupported accounting status")
        return {
            "message": "Existing inventory valuation was already initialized",
            "movement_id": existing.id,
            "quantity": str(tx.quantity),
            "unit_cost": str(tx.unit_cost),
            "total_cost": str(tx.total_cost),
            "currency": currency,
            "idempotent_replay": True,
        }
    pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse.id,
        InventoryValuationBalance.item_id == item.id,
    ).with_for_update())
    if pool is not None:
        raise HTTPException(409, "This item already has a valuation balance in the selected warehouse")
    on_hand = Decimal(str(db.scalar(select(func.coalesce(func.sum(InventoryBalance.quantity), 0)).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
    )) or 0))
    if on_hand <= 0:
        raise HTTPException(409, "There is no existing physical stock to initialize")
    movement = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement_type="valuation_seed", quantity=on_hand,
        reference_type="valuation_seed", reference_id=reference,
        notes="Initial moving weighted-average valuation | " + reference,
        created_by=user.id,
    )
    db.add(movement)
    db.flush()
    tx = receive_cost(
        db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement=movement, quantity=on_hand, unit_price=data.unit_cost,
        purchase_currency=currency, exchange_rate=None, user_id=user.id,
        movement_type="valuation_seed",
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Inventory valuation initialization conflicted with another update")
    return {
        "message": "Existing inventory valuation initialized successfully",
        "movement_id": movement.id,
        "quantity": str(tx.quantity),
        "unit_cost": str(tx.unit_cost),
        "total_cost": str(tx.total_cost),
        "currency": currency,
        "idempotent_replay": False,
    }


@router.get("/companies/{company_id}/inventory/valuation/{item_id}/transactions")
def list_inventory_cost_transactions(
    company_id: str,
    item_id: str,
    warehouse_id: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, READ_ROLES)
    filters = [
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.item_id == item_id,
    ]
    if warehouse_id:
        filters.append(InventoryCostTransaction.warehouse_id == warehouse_id)
    # Stable ordering plus offset/limit makes the complete ledger accessible
    # without changing the existing array response contract.
    rows = db.scalars(select(InventoryCostTransaction).where(*filters).order_by(
        InventoryCostTransaction.created_at.desc(), InventoryCostTransaction.id.desc()
    ).offset(offset).limit(limit)).all()
    return [{
        "id": row.id, "movement_id": row.movement_id,
        "reference_movement_id": row.reference_movement_id,
        "warehouse_id": row.warehouse_id, "movement_type": row.movement_type,
        "currency": row.currency,
        "source_currency": row.source_currency,
        "exchange_rate": str(row.exchange_rate) if row.exchange_rate is not None else None,
        "quantity": str(row.quantity),
        "unit_cost": str(row.unit_cost), "total_cost": str(row.total_cost),
        "journal_entry_id": row.journal_entry_id,
        "accounting_status": row.accounting_status,
        "quantity_before": str(row.quantity_before),
        "quantity_after": str(row.quantity_after),
        "value_before": str(row.value_before), "value_after": str(row.value_after),
        "created_at": row.created_at,
    } for row in rows]


def _count_unresolved_inventory_cost_accounting(accounting_statuses: dict) -> int:
    terminal_statuses = {"posted", "not_required", "zero_value"}
    return sum(
        int(details.get("count", 0) or 0)
        for status, details in accounting_statuses.items()
        if status not in terminal_statuses
    )


@router.get("/companies/{company_id}/inventory/reconciliation")
def get_inventory_reconciliation(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read-only control report: physical stock, WAC pools, and posted inventory GL."""
    check_membership(db, company_id, user, READ_ROLES)
    base_currency = _company_currency(db, company_id)

    physical_rows = db.execute(select(
        InventoryBalance.warehouse_id,
        InventoryBalance.item_id,
        func.coalesce(func.sum(InventoryBalance.quantity), 0),
    ).where(
        InventoryBalance.company_id == company_id,
    ).group_by(
        InventoryBalance.warehouse_id, InventoryBalance.item_id,
    )).all()
    valuation_rows = db.execute(select(
        InventoryValuationBalance.warehouse_id,
        InventoryValuationBalance.item_id,
        InventoryValuationBalance.quantity,
        InventoryValuationBalance.total_cost,
        InventoryValuationBalance.currency,
    ).where(
        InventoryValuationBalance.company_id == company_id,
    )).all()

    warehouses = {
        row.id: row.name for row in db.scalars(select(InventoryWarehouse).where(
            InventoryWarehouse.company_id == company_id,
        )).all()
    }
    items = {
        row.id: {"name": row.name, "sku": row.sku, "unit": row.unit}
        for row in db.scalars(select(InventoryItem).where(
            InventoryItem.company_id == company_id,
        )).all()
    }
    physical = {
        (warehouse_id, item_id): Decimal(str(quantity or 0))
        for warehouse_id, item_id, quantity in physical_rows
    }
    valued = {
        (warehouse_id, item_id): {
            "quantity": Decimal(str(quantity or 0)),
            "value": Decimal(str(total_cost or 0)),
            "currency": currency,
        }
        for warehouse_id, item_id, quantity, total_cost, currency in valuation_rows
    }

    keys = sorted(set(physical) | set(valued))
    item_rows = []
    for warehouse_id, item_id in keys:
        p_qty = physical.get((warehouse_id, item_id), Decimal("0"))
        pool = valued.get((warehouse_id, item_id))
        v_qty = pool["quantity"] if pool else Decimal("0")
        value = pool["value"] if pool else Decimal("0")
        currency = pool["currency"] if pool else base_currency
        qty_difference = (p_qty - v_qty).quantize(Decimal("0.0001"))
        issues = []
        if pool is None and p_qty != 0:
            issues.append("missing_valuation_pool")
        if pool is not None and qty_difference != 0:
            issues.append("physical_valuation_quantity_mismatch")
        if currency != base_currency:
            issues.append("valuation_currency_mismatch")
        item = items.get(item_id, {})
        item_rows.append({
            "warehouse_id": warehouse_id,
            "warehouse_name": warehouses.get(warehouse_id, "—"),
            "item_id": item_id,
            "item_name": item.get("name", "—"),
            "sku": item.get("sku", "—"),
            "unit": item.get("unit", ""),
            "physical_quantity": str(p_qty),
            "valuation_quantity": str(v_qty),
            "quantity_difference": str(qty_difference),
            "valuation_value": str(value),
            "currency": currency,
            "issues": issues,
            "status": "reconcile" if issues else "matched",
        })

    inventory_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "inventory",
    ))
    gl_balance = Decimal("0")
    if inventory_account is not None:
        gl_balance = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0)
        ).join(
            JournalEntry, and_(
                JournalEntry.id == JournalLine.entry_id,
                JournalEntry.company_id == company_id,
                JournalEntry.status == "posted",
            )
        ).where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == inventory_account.id,
        )) or 0)).quantize(Decimal("0.0001"))

    valuation_total = sum((row["value"] for row in valued.values()), Decimal("0")).quantize(Decimal("0.0001"))
    gl_difference = (valuation_total - gl_balance).quantize(Decimal("0.0001"))

    pending_costs = db.execute(select(
        InventoryCostTransaction.accounting_status,
        func.count(InventoryCostTransaction.id),
        func.coalesce(func.sum(InventoryCostTransaction.total_cost), 0),
    ).where(
        InventoryCostTransaction.company_id == company_id,
    ).group_by(InventoryCostTransaction.accounting_status)).all()
    accounting_statuses = {
        status: {"count": int(count), "total_cost": str(Decimal(str(total or 0)))}
        for status, count, total in pending_costs
    }
    unvalued_movements = db.scalar(select(func.count(InventoryMovement.id)).outerjoin(
        InventoryCostTransaction, and_(
            InventoryCostTransaction.company_id == InventoryMovement.company_id,
            InventoryCostTransaction.movement_id == InventoryMovement.id,
        )
    ).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type.in_((
            "receipt", "issue", "transfer_out", "transfer_in", "stock_return",
            "adjustment_in", "adjustment_out", "opening_balance", "valuation_seed",
        )),
        InventoryCostTransaction.id.is_(None),
    )) or 0

    quantity_mismatches = sum(1 for row in item_rows if row["status"] != "matched")
    unresolved_cost_transactions = _count_unresolved_inventory_cost_accounting(accounting_statuses)
    has_valuation = inventory_account is not None
    if not has_valuation:
        overall_status = "missing_inventory_gl_account"
    elif quantity_mismatches or unvalued_movements or unresolved_cost_transactions or gl_difference != 0:
        overall_status = "reconcile"
    else:
        overall_status = "matched"

    return {
        "as_of": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "scope": "current_balances_not_historical_cutoff",
        "currency": base_currency,
        "status": overall_status,
        "summary": {
            "physical_item_warehouse_rows": len(physical),
            "valuation_pools": len(valued),
            "quantity_mismatch_rows": quantity_mismatches,
            "unvalued_movement_count": int(unvalued_movements),
            "unresolved_cost_transaction_count": int(unresolved_cost_transactions),
            "valuation_total": str(valuation_total),
            "posted_inventory_gl_balance": str(gl_balance),
            "valuation_gl_difference": str(gl_difference),
            "inventory_gl_account_configured": inventory_account is not None,
        },
        "accounting_statuses": accounting_statuses,
        "items": item_rows,
        "limitations": [
            "This is a current-balance diagnostic, not a historical as-of report.",
            "It compares the configured inventory control account only; other custom inventory accounts are not inferred.",
            "A nonzero difference requires source-document review before any journal adjustment.",
        ],
    }
