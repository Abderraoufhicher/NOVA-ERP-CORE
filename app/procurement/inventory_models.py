
"""Inventory models for NOVA ERP."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    event,
    select,
    update,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, Session

from app.db import Base


def inventory_id() -> str:
    return str(uuid4())


def inventory_now() -> datetime:
    return datetime.now(timezone.utc)


class InventoryWarehouse(Base):
    __tablename__ = "inventory_warehouses"

    __table_args__ = (
        UniqueConstraint(
            "company_id", "warehouse_code",
            name="uq_inventory_warehouse_company_code",
        ),
        UniqueConstraint("company_id", "id", name="uq_inventory_warehouse_company_id"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    warehouse_code: Mapped[str] = mapped_column(
        String(60), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now, nullable=False
    )


class InventoryItem(Base):
    __tablename__ = "inventory_items"

    __table_args__ = (
        UniqueConstraint(
            "company_id", "sku",
            name="uq_inventory_item_company_sku",
        ),
        UniqueConstraint(
            "company_id", "material_catalog_item_id",
            name="uq_inventory_item_company_catalog_material",
        ),
        UniqueConstraint("company_id", "id", name="uq_inventory_item_company_id"),
        CheckConstraint(
            "tracking_mode IN ('none', 'lot', 'serial')",
            name="ck_inventory_item_tracking_mode",
        ),
        ForeignKeyConstraint(
            ["company_id", "material_catalog_item_id"],
            ["material_catalog_items.company_id", "material_catalog_items.id"],
            name="fk_inventory_item_company_catalog_material",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "minimum_stock >= 0",
            name="ck_inventory_item_minimum_stock_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(80), nullable=False)
    material_catalog_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    specification: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    minimum_stock: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    tracking_mode: Mapped[str] = mapped_column(
        String(12), default="none", server_default="none", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now, nullable=False
    )


class InventoryBin(Base):
    __tablename__ = "inventory_bins"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "bin_code", name="uq_inventory_bin_warehouse_code"),
        UniqueConstraint("company_id", "id", name="uq_inventory_bin_company_id"),
        UniqueConstraint("company_id", "warehouse_id", "id", name="uq_inventory_bin_company_warehouse_id"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_bin_company_warehouse",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    bin_code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    zone: Mapped[str | None] = mapped_column(String(80))
    aisle: Mapped[str | None] = mapped_column(String(80))
    rack: Mapped[str | None] = mapped_column(String(80))
    shelf: Mapped[str | None] = mapped_column(String(80))
    is_default: Mapped[bool] = mapped_column(default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryBalance(Base):
    __tablename__ = "inventory_balances"

    __table_args__ = (
        UniqueConstraint(
            "warehouse_id", "item_id", "bin_id",
            name="uq_inventory_balance_warehouse_item_bin",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_balance_company_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_balance_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id", "bin_id"],
            ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"],
            name="fk_inventory_balance_company_warehouse_bin",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "quantity >= 0",
            name="ck_inventory_balance_quantity_nonnegative",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    bin_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now,
        onupdate=inventory_now, nullable=False
    )


class InventoryReceipt(Base):
    __tablename__ = "inventory_receipts"

    __table_args__ = (
        UniqueConstraint(
            "company_id", "receipt_number",
            name="uq_inventory_receipt_company_number",
        ),
        UniqueConstraint("company_id", "id", name="uq_inventory_receipt_company_id"),
        UniqueConstraint("company_id", "id", "purchase_order_id", name="uq_inventory_receipt_company_order_id"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_receipt_company_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_inventory_receipt_company_project",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # Batch 2: project allocation inherited from the PO at receipt.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    receipt_number: Mapped[str] = mapped_column(
        String(80), nullable=False
    )
    supplier_delivery_note: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="posted", nullable=False
    )
    received_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now, nullable=False
    )


class InventoryReceiptLine(Base):
    __tablename__ = "inventory_receipt_lines"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_inventory_receipt_line_quantity_positive"),
        UniqueConstraint(
            "company_id", "receipt_id", "purchase_order_item_id",
            name="uq_inventory_receipt_line_receipt_po_item",
        ),
        UniqueConstraint("company_id", "id", name="uq_inventory_receipt_line_company_id"),
        UniqueConstraint("company_id", "id", "item_id", name="uq_inventory_receipt_line_company_item"),
        ForeignKeyConstraint(
            ["company_id", "receipt_id", "purchase_order_id"],
            ["inventory_receipts.company_id", "inventory_receipts.id", "inventory_receipts.purchase_order_id"],
            name="fk_inventory_receipt_line_company_receipt_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_receipt_line_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id", "purchase_order_item_id"],
            ["procurement_purchase_order_items.company_id", "procurement_purchase_order_items.purchase_order_id", "procurement_purchase_order_items.id"],
            name="fk_inventory_receipt_line_company_order_po_item",
            ondelete="RESTRICT",
        ),
    )

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    receipt_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"

    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_inventory_movement_company_id"),
        Index("uq_inventory_movement_company_item_id", "company_id", "id", "item_id", unique=True),
        Index("uq_inventory_movement_company_warehouse_item_id", "company_id", "id", "warehouse_id", "item_id", unique=True),
        CheckConstraint(
            "quantity > 0",
            name="ck_inventory_movement_quantity_positive",
        ),
        CheckConstraint(
            "receipt_line_id IS NULL OR source_receipt_line_id IS NULL",
            name="ck_inventory_movement_single_receipt_source",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_movement_company_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_movement_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id", "bin_id"],
            ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"],
            name="fk_inventory_movement_company_warehouse_bin",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "receipt_line_id"],
            ["inventory_receipt_lines.company_id", "inventory_receipt_lines.id"],
            name="fk_inventory_movement_company_receipt_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "source_receipt_line_id"],
            ["manual_inventory_receipt_lines.company_id", "manual_inventory_receipt_lines.id"],
            name="fk_inventory_movement_company_manual_receipt_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "receipt_line_id", "item_id"],
            ["inventory_receipt_lines.company_id", "inventory_receipt_lines.id", "inventory_receipt_lines.item_id"],
            name="fk_inventory_movement_receipt_line_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "source_receipt_line_id", "item_id"],
            ["manual_inventory_receipt_lines.company_id", "manual_inventory_receipt_lines.id", "manual_inventory_receipt_lines.item_id"],
            name="fk_inventory_movement_manual_receipt_line_item",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    bin_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    receipt_line_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    source_receipt_line_id: Mapped[str | None] = mapped_column(String(36), index=True)
    movement_type: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False
    )
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[str | None] = mapped_column(String(36), index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now,
        nullable=False, index=True
    )


class ManualInventoryReceipt(Base):
    """Posted receipt linked to a manual purchase order."""

    __tablename__ = "manual_inventory_receipts"

    __table_args__ = (
        UniqueConstraint(
            "company_id", "receipt_number",
            name="uq_manual_inventory_receipt_company_number",
        ),
        UniqueConstraint("company_id", "id", name="uq_manual_inventory_receipt_company_id"),
        UniqueConstraint("company_id", "id", "purchase_order_id", name="uq_manual_inventory_receipt_company_order_id"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_manual_inventory_receipt_company_warehouse",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    receipt_number: Mapped[str] = mapped_column(String(80), nullable=False)
    supplier_delivery_note: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="posted", nullable=False
    )
    received_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=inventory_now, nullable=False
    )


class ManualInventoryReceiptLine(Base):
    """Receipt line linked to a manual purchase-order item."""

    __tablename__ = "manual_inventory_receipt_lines"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=inventory_id
    )
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_manual_inventory_receipt_line_quantity_positive"),
        UniqueConstraint(
            "company_id", "receipt_id", "purchase_order_item_id",
            name="uq_manual_inventory_receipt_line_receipt_po_item",
        ),
        UniqueConstraint("company_id", "id", name="uq_manual_inventory_receipt_line_company_id"),
        UniqueConstraint("company_id", "id", "item_id", name="uq_manual_inventory_receipt_line_company_item"),
        ForeignKeyConstraint(
            ["company_id", "receipt_id", "purchase_order_id"],
            ["manual_inventory_receipts.company_id", "manual_inventory_receipts.id", "manual_inventory_receipts.purchase_order_id"],
            name="fk_manual_inventory_receipt_line_company_receipt_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_manual_inventory_receipt_line_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id", "purchase_order_item_id"],
            ["procurement_manual_purchase_order_items.company_id", "procurement_manual_purchase_order_items.purchase_order_id", "procurement_manual_purchase_order_items.id"],
            name="fk_manual_inventory_receipt_line_company_order_po_item",
            ondelete="RESTRICT",
        ),
    )

    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    receipt_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


@event.listens_for(Session, "before_flush")
def _assign_default_inventory_bins(session, flush_context, instances):
    """Attach legacy ORM inventory writes to a safe active default bin."""
    pending = [
        obj for obj in session.new
        if isinstance(obj, (InventoryBalance, InventoryMovement)) and obj.bin_id is None
    ]
    resolved = {}
    connection = session.connection()
    for obj in pending:
        key = (obj.company_id, obj.warehouse_id)
        if key not in resolved:
            pending_default = next((
                bin_row for bin_row in session.new
                if isinstance(bin_row, InventoryBin)
                and bin_row.company_id == obj.company_id
                and bin_row.warehouse_id == obj.warehouse_id
                and bin_row.is_active and bin_row.is_default
            ), None)
            if pending_default is not None:
                if pending_default.id is None:
                    pending_default.id = inventory_id()
                resolved[key] = pending_default.id
            else:
                resolved[key] = connection.execute(
                    select(InventoryBin.id).where(
                        InventoryBin.company_id == obj.company_id,
                        InventoryBin.warehouse_id == obj.warehouse_id,
                        InventoryBin.is_default.is_(True),
                        InventoryBin.is_active.is_(True),
                    ).limit(1)
                ).scalar_one_or_none()
            if resolved[key] is None:
                active_bin = connection.execute(
                    select(InventoryBin.id).where(
                        InventoryBin.company_id == obj.company_id,
                        InventoryBin.warehouse_id == obj.warehouse_id,
                        InventoryBin.is_active.is_(True),
                    ).order_by(InventoryBin.bin_code, InventoryBin.id).limit(1)
                ).scalar_one_or_none()
                if active_bin is not None:
                    connection.execute(update(InventoryBin).where(
                        InventoryBin.company_id == obj.company_id,
                        InventoryBin.warehouse_id == obj.warehouse_id,
                    ).values(is_default=False))
                    connection.execute(update(InventoryBin).where(
                        InventoryBin.id == active_bin
                    ).values(is_default=True))
                    resolved[key] = active_bin
                else:
                    existing_bin = connection.execute(select(InventoryBin.id).where(
                        InventoryBin.company_id == obj.company_id,
                        InventoryBin.warehouse_id == obj.warehouse_id,
                    ).limit(1)).scalar_one_or_none()
                    if existing_bin is not None:
                        raise ValueError("Cannot post inventory because this warehouse has no active bins")
                    creator_id = connection.execute(select(
                        InventoryWarehouse.created_by
                    ).where(
                        InventoryWarehouse.company_id == obj.company_id,
                        InventoryWarehouse.id == obj.warehouse_id,
                    )).scalar_one_or_none()
                    if creator_id is None:
                        raise ValueError("Cannot create a default bin for an unknown warehouse")
                    default_bin = InventoryBin(
                        id=inventory_id(),
                        company_id=obj.company_id,
                        warehouse_id=obj.warehouse_id,
                        bin_code="DEFAULT",
                        name="Default",
                        is_default=True,
                        is_active=True,
                        created_by=creator_id,
                    )
                    session.add(default_bin)
                    resolved[key] = default_bin.id
        obj.bin_id = resolved[key]


class InventoryLot(Base):
    """Company- and item-scoped batch/lot master record."""
    __tablename__ = "inventory_lots"
    __table_args__ = (
        UniqueConstraint("company_id", "item_id", "lot_number", name="uq_inventory_lot_company_item_number"),
        Index("uq_inventory_lot_company_item_number_ci", "company_id", "item_id", text("lower(lot_number)"), unique=True),
        UniqueConstraint("company_id", "id", name="uq_inventory_lot_company_id"),
        UniqueConstraint("company_id", "item_id", "id", name="uq_inventory_lot_company_item_id"),
        CheckConstraint("expiry_date IS NULL OR manufacture_date IS NULL OR expiry_date >= manufacture_date",
                        name="ck_inventory_lot_dates_order"),
        ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"],
                             name="fk_inventory_lot_company_item", ondelete="RESTRICT"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    lot_number: Mapped[str] = mapped_column(String(100), nullable=False)
    manufacture_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    expiry_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryLotBalance(Base):
    """On-hand quantity for one lot at one warehouse bin."""
    __tablename__ = "inventory_lot_balances"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "item_id", "bin_id", "lot_id", name="uq_inventory_lot_balance_location"),
        CheckConstraint("quantity >= 0", name="ck_inventory_lot_balance_nonnegative"),
        ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"],
                             name="fk_inventory_lot_balance_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"],
                             name="fk_inventory_lot_balance_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "warehouse_id", "bin_id"], ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"],
                             name="fk_inventory_lot_balance_company_warehouse_bin", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "item_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.item_id", "inventory_lots.id"],
                             name="fk_inventory_lot_balance_company_item_lot", ondelete="RESTRICT"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    bin_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    lot_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, onupdate=inventory_now, nullable=False)


class InventorySerial(Base):
    """Unique serialized unit and its current stock state/location."""
    __tablename__ = "inventory_serials"
    __table_args__ = (
        UniqueConstraint("company_id", "item_id", "serial_number", name="uq_inventory_serial_company_item_number"),
        Index("uq_inventory_serial_company_item_number_ci", "company_id", "item_id", text("lower(serial_number)"), unique=True),
        UniqueConstraint("company_id", "id", name="uq_inventory_serial_company_id"),
        Index("uq_inventory_serial_company_item_id", "company_id", "item_id", "id", unique=True),
        CheckConstraint("status IN ('in_stock', 'reserved', 'issued', 'returned', 'missing')", name="ck_inventory_serial_status"),
        ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"],
                             name="fk_inventory_serial_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.id"],
                             name="fk_inventory_serial_company_lot", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "item_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.item_id", "inventory_lots.id"],
                             name="fk_inventory_serial_company_item_lot", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "current_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"],
                             name="fk_inventory_serial_company_current_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "current_warehouse_id", "current_bin_id"], ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"],
                             name="fk_inventory_serial_company_current_warehouse_bin", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "last_movement_id"], ["inventory_movements.company_id", "inventory_movements.id"],
                             name="fk_inventory_serial_company_last_movement", ondelete="RESTRICT"),
        CheckConstraint("current_bin_id IS NULL OR current_warehouse_id IS NOT NULL",
                        name="ck_inventory_serial_bin_requires_warehouse"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    serial_number: Mapped[str] = mapped_column(String(120), nullable=False)
    lot_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    current_warehouse_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    current_bin_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="in_stock", nullable=False, index=True)
    last_movement_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryMovementTracking(Base):
    """Lot/serial allocations attached to a stock ledger movement."""
    __tablename__ = "inventory_movement_tracking"
    __table_args__ = (
        CheckConstraint("(lot_id IS NOT NULL AND serial_id IS NULL) OR (lot_id IS NULL AND serial_id IS NOT NULL)",
                        name="ck_inventory_movement_tracking_one_identity"),
        CheckConstraint("quantity > 0", name="ck_inventory_movement_tracking_quantity_positive"),
        UniqueConstraint("movement_id", "lot_id", name="uq_inventory_movement_tracking_lot"),
        UniqueConstraint("movement_id", "serial_id", name="uq_inventory_movement_tracking_serial"),
        ForeignKeyConstraint(
            ["company_id", "movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_inventory_movement_tracking_company_movement",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["company_id", "movement_id", "item_id"],
            ["inventory_movements.company_id", "inventory_movements.id", "inventory_movements.item_id"],
            name="fk_inventory_movement_tracking_company_movement_item",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["company_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.id"],
                             name="fk_inventory_movement_tracking_company_lot", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id", "lot_id"],
            ["inventory_lots.company_id", "inventory_lots.item_id", "inventory_lots.id"],
            name="fk_inventory_movement_tracking_company_item_lot",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["company_id", "serial_id"], ["inventory_serials.company_id", "inventory_serials.id"],
                             name="fk_inventory_movement_tracking_company_serial", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id", "serial_id"],
            ["inventory_serials.company_id", "inventory_serials.item_id", "inventory_serials.id"],
            name="fk_inventory_movement_tracking_company_item_serial",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    movement_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    lot_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    serial_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryValuationBalance(Base):
    """Moving weighted-average cost pool shared by all bins in one warehouse."""
    __tablename__ = "inventory_valuation_balances"
    __table_args__ = (
        UniqueConstraint("company_id", "warehouse_id", "item_id", name="uq_inventory_valuation_company_warehouse_item"),
        CheckConstraint("quantity >= 0", name="ck_inventory_valuation_quantity_nonnegative"),
        CheckConstraint("total_cost >= 0", name="ck_inventory_valuation_total_cost_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_valuation_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_valuation_company_warehouse",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    average_unit_cost: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, onupdate=inventory_now, nullable=False)


class InventoryCostTransaction(Base):
    """Immutable valuation ledger entry linked one-to-one to a stock movement."""
    __tablename__ = "inventory_cost_transactions"
    __table_args__ = (
        UniqueConstraint("company_id", "movement_id", name="uq_inventory_cost_company_movement"),
        CheckConstraint("quantity > 0", name="ck_inventory_cost_quantity_positive"),
        CheckConstraint("unit_cost >= 0 AND total_cost >= 0", name="ck_inventory_cost_values_nonnegative"),
        CheckConstraint(
            "(source_currency IS NULL AND exchange_rate IS NULL) OR "
            "(source_currency IS NOT NULL AND length(source_currency) = 3 "
            "AND exchange_rate IS NOT NULL AND exchange_rate > 0)",
            name="ck_inventory_cost_source_fx_pair",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_cost_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_inventory_cost_company_warehouse",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_inventory_cost_company_movement",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "movement_id", "warehouse_id", "item_id"],
            ["inventory_movements.company_id", "inventory_movements.id", "inventory_movements.warehouse_id", "inventory_movements.item_id"],
            name="fk_inventory_cost_company_movement_location_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "reference_movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_inventory_cost_company_reference_movement",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "reference_movement_id", "item_id"],
            ["inventory_movements.company_id", "inventory_movements.id", "inventory_movements.item_id"],
            name="fk_inventory_cost_company_reference_movement_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_inventory_cost_company_journal_entry",
            ondelete="RESTRICT",
        ),
        Index("ix_inventory_cost_company_item_created", "company_id", "item_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    movement_id: Mapped[str] = mapped_column(String(36), nullable=False)
    reference_movement_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    movement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    accounting_status: Mapped[str] = mapped_column(String(24), default="pending_period", server_default="pending_period", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # Original transaction currency and applied base-currency rate. NULL on legacy
    # rows because their historical receipt rate cannot be reconstructed exactly.
    source_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    quantity_before: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    quantity_after: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    value_before: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    value_after: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False, index=True)


class InventoryCostAdjustment(Base):
    """Immutable value-only inventory capitalization; it never changes physical quantity."""
    __tablename__ = "inventory_cost_adjustments"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_line_id", "warehouse_id",
                         name="uq_inventory_cost_adjustment_invoice_line_warehouse"),
        CheckConstraint("quantity_basis > 0", name="ck_inventory_cost_adjustment_quantity_positive"),
        CheckConstraint("amount_base > 0 AND unit_cost_increase >= 0",
                        name="ck_inventory_cost_adjustment_amount_positive"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_cost_adjustment_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_inventory_cost_adjustment_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "invoice_id"], ["accounts_invoices.company_id", "accounts_invoices.id"], name="fk_inventory_cost_adjustment_company_invoice", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "invoice_id", "invoice_line_id"], ["accounts_invoice_lines.company_id", "accounts_invoice_lines.invoice_id", "accounts_invoice_lines.id"], name="fk_inventory_cost_adjustment_company_invoice_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_inventory_cost_adjustment_company_journal", ondelete="RESTRICT"),
        Index("ix_inventory_cost_adjustment_company_invoice", "company_id", "invoice_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False)
    invoice_line_id: Mapped[str] = mapped_column(String(36), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    quantity_basis: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    amount_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    unit_cost_increase: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    source_receipt_cost_allocations: Mapped[list] = mapped_column(JSON, nullable=False)
    journal_entry_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryWACReplayAdjustment(Base):
    """Immutable audit of a historical WAC replay used to split AP tax capitalization."""
    __tablename__ = "inventory_wac_replay_adjustments"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_line_id",
                         name="uq_inventory_wac_replay_invoice_line"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_wac_replay_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(["company_id", "invoice_id"], ["accounts_invoices.company_id", "accounts_invoices.id"], name="fk_inventory_wac_replay_company_invoice", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "invoice_id", "invoice_line_id"], ["accounts_invoice_lines.company_id", "accounts_invoice_lines.invoice_id", "accounts_invoice_lines.id"], name="fk_inventory_wac_replay_company_invoice_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_inventory_wac_replay_company_journal", ondelete="RESTRICT"),
        Index("ix_inventory_wac_replay_company_invoice", "company_id", "invoice_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False)
    invoice_line_id: Mapped[str] = mapped_column(String(36), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tax_amount_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    inventory_delta_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    cogs_delta_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    adjustment_expense_delta_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    adjustment_income_delta_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    transfer_net_delta_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    source_receipt_cost_allocations: Mapped[list] = mapped_column(JSON, nullable=False)
    warehouse_deltas: Mapped[list] = mapped_column(JSON, nullable=False)
    replay_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    journal_entry_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class InventoryInvoiceCostSettlement(Base):
    """Tracks the portion of received inventory cost cleared by a supplier invoice."""
    __tablename__ = "inventory_invoice_cost_settlements"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_line_id", name="uq_inventory_invoice_settlement_line"),
        CheckConstraint(
            "((purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL "
            "AND manual_purchase_order_id IS NULL AND manual_purchase_order_item_id IS NULL) "
            "OR (purchase_order_id IS NULL AND purchase_order_item_id IS NULL "
            "AND manual_purchase_order_id IS NOT NULL AND manual_purchase_order_item_id IS NOT NULL))",
            name="ck_inventory_invoice_settlement_exactly_one_po_source",
        ),
        CheckConstraint(
            "po_line_id = COALESCE(purchase_order_item_id, manual_purchase_order_item_id)",
            name="ck_inventory_invoice_settlement_legacy_line_matches_source",
        ),
        CheckConstraint("quantity > 0", name="ck_inventory_invoice_settlement_quantity_positive"),
        CheckConstraint(
            "grni_amount_base >= 0 AND invoice_amount_base >= 0",
            name="ck_inventory_invoice_settlement_amounts_nonnegative",
        ),
        ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_inventory_invoice_settlement_company_invoice",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "invoice_id", "invoice_line_id"],
            ["accounts_invoice_lines.company_id", "accounts_invoice_lines.invoice_id", "accounts_invoice_lines.id"],
            name="fk_inventory_invoice_settlement_company_invoice_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_invoice_settlement_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"],
            name="fk_inventory_invoice_settlement_company_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id", "purchase_order_item_id"],
            ["procurement_purchase_order_items.company_id", "procurement_purchase_order_items.purchase_order_id", "procurement_purchase_order_items.id"],
            name="fk_inventory_invoice_settlement_company_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"],
            name="fk_inventory_invoice_settlement_company_manual_po",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"],
            ["procurement_manual_purchase_order_items.company_id", "procurement_manual_purchase_order_items.purchase_order_id", "procurement_manual_purchase_order_items.id"],
            name="fk_inventory_invoice_settlement_company_manual_po_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_inventory_invoice_settlement_company_journal",
            ondelete="RESTRICT",
        ),
        Index("ix_inventory_invoice_settlement_po_line", "company_id", "po_line_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    invoice_line_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    po_line_id: Mapped[str] = mapped_column(String(36), nullable=False)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    purchase_order_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    manual_purchase_order_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    receipt_cost_allocations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    is_reversed: Mapped[bool] = mapped_column(default=False, server_default="false", nullable=False)
    grni_amount_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    invoice_amount_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    price_variance_base: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    journal_entry_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=inventory_now, nullable=False)


class ProcurementReceiptInspection(Base):
    """Immutable quality inspection and supplier-return state for a received PO line."""

    __tablename__ = "procurement_receipt_inspections"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_proc_receipt_inspection_company_id"),
        UniqueConstraint(
            "company_id", "inventory_receipt_id", "purchase_order_item_id",
            name="uq_proc_receipt_inspection_inventory_receipt_line",
        ),
        UniqueConstraint(
            "company_id", "manual_receipt_id", "manual_purchase_order_item_id",
            name="uq_proc_receipt_inspection_manual_receipt_line",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_proc_receipt_inspection_company_supplier",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_proc_receipt_inspection_company_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "inventory_receipt_id"],
            ["inventory_receipts.company_id", "inventory_receipts.id"],
            name="fk_proc_receipt_inspection_inventory_receipt",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_receipt_id"],
            ["manual_inventory_receipts.company_id", "manual_inventory_receipts.id"],
            name="fk_proc_receipt_inspection_manual_receipt",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"],
            name="fk_proc_receipt_inspection_company_rfq_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id", "purchase_order_item_id"],
            ["procurement_purchase_order_items.company_id", "procurement_purchase_order_items.purchase_order_id", "procurement_purchase_order_items.id"],
            name="fk_proc_receipt_inspection_company_rfq_order_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"],
            name="fk_proc_receipt_inspection_company_manual_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"],
            ["procurement_manual_purchase_order_items.company_id", "procurement_manual_purchase_order_items.purchase_order_id", "procurement_manual_purchase_order_items.id"],
            name="fk_proc_receipt_inspection_company_manual_order_item",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(inventory_receipt_id IS NOT NULL AND manual_receipt_id IS NULL) OR "
            "(inventory_receipt_id IS NULL AND manual_receipt_id IS NOT NULL)",
            name="ck_proc_receipt_inspection_single_receipt_source",
        ),
        CheckConstraint(
            "delivered_quantity > 0 AND accepted_quantity >= 0 AND rejected_quantity >= 0 "
            "AND accepted_quantity + rejected_quantity = delivered_quantity",
            name="ck_proc_receipt_inspection_quantity_reconciliation",
        ),
        CheckConstraint(
            "rejected_quantity = 0 OR "
            "(rejection_reason IS NOT NULL AND length(trim(rejection_reason)) >= 3)",
            name="ck_proc_receipt_inspection_rejection_reason",
        ),
        CheckConstraint(
            "purchase_order_type IN ('rfq','manual')",
            name="ck_proc_receipt_inspection_po_type",
        ),
        CheckConstraint(
            "return_status IN ('not_required','awaiting_supplier_collection','collected','resolved')",
            name="ck_proc_receipt_inspection_return_status",
        ),
        CheckConstraint(
            "(rejected_quantity = 0 AND return_status = 'not_required') OR "
            "(rejected_quantity > 0 AND return_status <> 'not_required')",
            name="ck_proc_receipt_inspection_return_consistency",
        ),
        CheckConstraint(
            "(purchase_order_type = 'rfq' AND purchase_order_id IS NOT NULL "
            "AND purchase_order_item_id IS NOT NULL AND manual_purchase_order_id IS NULL "
            "AND manual_purchase_order_item_id IS NULL) OR "
            "(purchase_order_type = 'manual' AND purchase_order_id IS NULL "
            "AND purchase_order_item_id IS NULL AND manual_purchase_order_id IS NOT NULL "
            "AND manual_purchase_order_item_id IS NOT NULL)",
            name="ck_proc_receipt_inspection_exactly_one_po_source",
        ),
        Index("ix_proc_receipt_inspection_company_supplier_status", "company_id", "supplier_id", "return_status"),
        Index("ix_proc_receipt_inspection_company_receipt", "company_id", "inventory_receipt_id", "manual_receipt_id"),
        Index("ix_pri_manual_po_id", "manual_purchase_order_id"),
        Index("ix_pri_manual_po_item_id", "manual_purchase_order_item_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=inventory_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    purchase_order_type: Mapped[str] = mapped_column(String(12), nullable=False)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    purchase_order_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    manual_purchase_order_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    inventory_receipt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    manual_receipt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    receipt_number: Mapped[str] = mapped_column(String(80), nullable=False)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    delivered_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    accepted_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rejected_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    return_status: Mapped[str] = mapped_column(String(40), nullable=False, default="not_required")
    inspected_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    inspected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=inventory_now)
    status_updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_reference: Mapped[str | None] = mapped_column(String(120))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
