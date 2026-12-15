"""Enterprise batch 6: quality management models.

Tables (all tenant-scoped with composite FKs + fail-closed RLS in
migration ent20261213f):

* ``quality_inspections`` -- goods-receipt / supplier / product /
  service inspections with checklist results and a disposition.
* ``quality_ncrs`` -- nonconformance reports, optionally sourced
  from an inspection.
* ``quality_capa_actions`` -- corrective/preventive actions with an
  owner and due date.
* ``quality_certificates`` -- certificate / attachment references
  (file references only; no binary storage here).
* ``inventory_quality_holds`` -- quarantine holds. A failed /
  conditional inspection with rejected quantity against posted
  stock creates an active hold; sales reservation, sales delivery,
  stock reservation/issue/transfer availability subtract active
  holds, so rejected quantity cannot become available until a
  quality manager disposition releases it (accept / use-as-is) or
  returns it to the supplier (stock issue movement).
"""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


INSPECTION_TYPES = ("goods_receipt", "supplier", "product", "service")
INSPECTION_STATUSES = ("draft", "passed", "failed", "conditional")
DISPOSITIONS = ("accept", "reject", "return", "rework", "use_as_is")
NCR_SEVERITIES = ("minor", "major", "critical")
NCR_STATUSES = ("open", "in_progress", "closed")
CAPA_STATUSES = ("open", "in_progress", "completed", "cancelled")
HOLD_STATUSES = ("active", "released", "returned")


class QualityInspection(Base):
    __tablename__ = "quality_inspections"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_quality_inspection_company_id"),
        UniqueConstraint(
            "company_id", "inspection_number",
            name="uq_quality_inspection_company_number"),
        CheckConstraint(
            "inspection_type IN ('goods_receipt','supplier','product','service')",
            name="ck_quality_inspection_type"),
        CheckConstraint(
            "status IN ('draft','passed','failed','conditional')",
            name="ck_quality_inspection_status"),
        CheckConstraint(
            "disposition IS NULL OR disposition IN "
            "('accept','reject','return','rework','use_as_is')",
            name="ck_quality_inspection_disposition"),
        CheckConstraint(
            "inspected_quantity >= 0 AND accepted_quantity >= 0 "
            "AND rejected_quantity >= 0",
            name="ck_quality_inspection_quantities"),
        CheckConstraint(
            "purchase_order_id IS NULL OR manual_purchase_order_id IS NULL",
            name="ck_quality_inspection_single_po"),
        CheckConstraint(
            "receipt_id IS NULL OR manual_receipt_id IS NULL",
            name="ck_quality_inspection_single_receipt"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_quality_inspection_company_supplier", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "purchase_order_id"],
            ["procurement_purchase_orders.company_id",
             "procurement_purchase_orders.id"],
            name="fk_quality_inspection_company_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "manual_purchase_order_id"],
            ["procurement_manual_purchase_orders.company_id",
             "procurement_manual_purchase_orders.id"],
            name="fk_quality_inspection_company_manual_po", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "receipt_id"],
            ["inventory_receipts.company_id", "inventory_receipts.id"],
            name="fk_quality_inspection_company_receipt", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "manual_receipt_id"],
            ["manual_inventory_receipts.company_id",
             "manual_inventory_receipts.id"],
            name="fk_quality_inspection_company_manual_receipt",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_quality_inspection_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_quality_inspection_company_project", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_quality_inspection_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id", "bin_id"],
            ["inventory_bins.company_id", "inventory_bins.warehouse_id",
             "inventory_bins.id"],
            name="fk_quality_inspection_company_warehouse_bin",
            ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    inspection_number: Mapped[str] = mapped_column(String(60), nullable=False)
    inspection_type: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    supplier_id: Mapped[str | None] = mapped_column(String(36), index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    manual_purchase_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    receipt_id: Mapped[str | None] = mapped_column(String(36), index=True)
    manual_receipt_id: Mapped[str | None] = mapped_column(String(36), index=True)
    item_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    bin_id: Mapped[str | None] = mapped_column(String(36), index=True)
    inspector_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checklist_results: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list)
    inspected_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0, server_default="0")
    accepted_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0, server_default="0")
    rejected_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=0, server_default="0")
    unit: Mapped[str | None] = mapped_column(String(30))
    disposition: Mapped[str | None] = mapped_column(String(20))
    disposition_notes: Mapped[str | None] = mapped_column(Text)
    disposition_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    disposition_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class QualityNcr(Base):
    """Nonconformance report."""

    __tablename__ = "quality_ncrs"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_quality_ncr_company_id"),
        UniqueConstraint(
            "company_id", "ncr_number", name="uq_quality_ncr_company_number"),
        CheckConstraint(
            "severity IN ('minor','major','critical')",
            name="ck_quality_ncr_severity"),
        CheckConstraint(
            "status IN ('open','in_progress','closed')",
            name="ck_quality_ncr_status"),
        ForeignKeyConstraint(
            ["company_id", "inspection_id"],
            ["quality_inspections.company_id", "quality_inspections.id"],
            name="fk_quality_ncr_company_inspection", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_quality_ncr_company_supplier", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_quality_ncr_company_project", ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    ncr_number: Mapped[str] = mapped_column(String(60), nullable=False)
    inspection_id: Mapped[str | None] = mapped_column(String(36), index=True)
    supplier_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    severity: Mapped[str] = mapped_column(
        String(20), default="major", server_default="major", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open",
        nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text)
    containment_action: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class QualityCapaAction(Base):
    __tablename__ = "quality_capa_actions"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_quality_capa_action_company_id"),
        CheckConstraint(
            "action_type IN ('corrective','preventive')",
            name="ck_quality_capa_action_type"),
        CheckConstraint(
            "status IN ('open','in_progress','completed','cancelled')",
            name="ck_quality_capa_action_status"),
        ForeignKeyConstraint(
            ["company_id", "ncr_id"],
            ["quality_ncrs.company_id", "quality_ncrs.id"],
            name="fk_quality_capa_company_ncr", ondelete="CASCADE"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    ncr_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(
        String(20), default="corrective", server_default="corrective",
        nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open",
        nullable=False, index=True)
    completion_notes: Mapped[str | None] = mapped_column(Text)
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class QualityCertificate(Base):
    """Certificate / attachment reference (no binary storage)."""

    __tablename__ = "quality_certificates"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_quality_certificate_company_id"),
        CheckConstraint(
            "kind IN ('certificate','attachment')",
            name="ck_quality_certificate_kind"),
        CheckConstraint(
            "expiry_date IS NULL OR issued_date IS NULL "
            "OR expiry_date >= issued_date",
            name="ck_quality_certificate_dates"),
        ForeignKeyConstraint(
            ["company_id", "inspection_id"],
            ["quality_inspections.company_id", "quality_inspections.id"],
            name="fk_quality_certificate_company_inspection",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "ncr_id"],
            ["quality_ncrs.company_id", "quality_ncrs.id"],
            name="fk_quality_certificate_company_ncr", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_quality_certificate_company_supplier",
            ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(
        String(20), default="certificate", server_default="certificate",
        nullable=False)
    certificate_type: Mapped[str | None] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    issuer: Mapped[str | None] = mapped_column(String(250))
    issued_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    inspection_id: Mapped[str | None] = mapped_column(String(36), index=True)
    ncr_id: Mapped[str | None] = mapped_column(String(36), index=True)
    supplier_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class InventoryQualityHold(Base):
    """Quarantine hold over posted stock (see module docstring)."""

    __tablename__ = "inventory_quality_holds"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "id", name="uq_inventory_quality_hold_company_id"),
        CheckConstraint("quantity > 0", name="ck_inventory_quality_hold_quantity"),
        CheckConstraint(
            "status IN ('active','released','returned')",
            name="ck_inventory_quality_hold_status"),
        ForeignKeyConstraint(
            ["company_id", "inspection_id"],
            ["quality_inspections.company_id", "quality_inspections.id"],
            name="fk_quality_hold_company_inspection", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_quality_hold_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_quality_hold_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id", "bin_id"],
            ["inventory_bins.company_id", "inventory_bins.warehouse_id",
             "inventory_bins.id"],
            name="fk_quality_hold_company_warehouse_bin", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "return_movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_quality_hold_company_return_movement",
            ondelete="RESTRICT"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    inspection_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    bin_id: Mapped[str | None] = mapped_column(String(36), index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False, index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    released_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(Text)
    return_movement_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


def get_held_quantity(
    db: Session, company_id: str, warehouse_id: str, item_id: str,
    bin_id: str | None = None,
) -> Decimal:
    """Active quarantine-held quantity for one stock location.

    Availability everywhere is ``on_hand - reserved - held``; this is
    the single held-quantity source so sales, reservation, issue and
    transfer paths cannot disagree.
    """
    stmt = select(func.coalesce(func.sum(InventoryQualityHold.quantity), 0)).where(
        InventoryQualityHold.company_id == company_id,
        InventoryQualityHold.warehouse_id == warehouse_id,
        InventoryQualityHold.item_id == item_id,
        InventoryQualityHold.status == "active",
    )
    if bin_id is not None:
        stmt = stmt.where(InventoryQualityHold.bin_id == bin_id)
    return Decimal(str(db.scalar(stmt) or 0))


def supplier_quality_metrics(
    db: Session, company_id: str, supplier_id: str,
    period_start: date | None = None, period_end: date | None = None,
) -> dict | None:
    """Passed/total inspection quality score for one supplier.

    Only completed inspections (passed/failed/conditional) count;
    drafts never inflate or deflate the score. Returns ``None``
    when there is no completed inspection in the period -- callers
    must surface insufficient data, never a fabricated score.
    """
    stmt = select(QualityInspection).where(
        QualityInspection.company_id == company_id,
        QualityInspection.supplier_id == supplier_id,
        QualityInspection.status.in_(("passed", "failed", "conditional")),
    )
    rows = list(db.scalars(stmt).all())
    kept = []
    for row in rows:
        when = row.inspected_at or row.created_at
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        day = when.date() if when else None
        if period_start and (day is None or day < period_start):
            continue
        if period_end and (day is None or day > period_end):
            continue
        kept.append(row)
    if not kept:
        return None
    passed = sum(1 for row in kept if row.status == "passed")
    failed = sum(1 for row in kept if row.status == "failed")
    conditional = sum(1 for row in kept if row.status == "conditional")
    score = (Decimal(passed) * 100 / Decimal(len(kept))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "inspections_total": len(kept),
        "inspections_passed": passed,
        "inspections_failed": failed,
        "inspections_conditional": conditional,
        "pass_rate_percent": str(score),
        "rejected_quantity": str(sum(
            (Decimal(str(row.rejected_quantity or 0)) for row in kept),
            Decimal(0))),
    }
