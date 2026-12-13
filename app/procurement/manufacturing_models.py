"""Manufacturing batch M1: master-data models.

Tables (all tenant-scoped with composite FKs + fail-closed RLS in
migration mfg20261213a):

* ``manufacturing_factories`` / ``manufacturing_production_lines`` /
  ``manufacturing_work_centers`` / ``manufacturing_machines`` --
  plant structure. A machine optionally references a ``fixed_assets``
  row (one machine per asset); depreciation/maintenance stay in the
  fixed-asset register, never duplicated here.
* ``manufacturing_product_configs`` -- make/buy sidecar config for an
  existing ``inventory_items`` row (lot sizing, lead time, safety
  stock, defaults). Manufactured products are ordinary items.
* ``manufacturing_routings`` + ``manufacturing_routing_operations``
  -- versioned, effective-dated operation sequences.
* ``manufacturing_boms`` + ``manufacturing_bom_lines`` +
  ``manufacturing_bom_alternatives`` -- versioned, effective-dated,
  multi-level bills of material with scrap allowance and alternative
  components. Circularity is prevented in the router (recursive
  walk over non-obsolete BOMs); the DB cannot express that check.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


MACHINE_STATUSES = ("active", "maintenance", "broken", "retired")
PROCUREMENT_TYPES = ("make", "buy", "make_or_buy")
LOT_SIZING_RULES = ("lot_for_lot", "fixed", "min_max")
VERSION_STATUSES = ("draft", "active", "obsolete")


class _Base:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class ManufacturingFactory(_Base, Base):
    __tablename__ = "manufacturing_factories"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_factory_company_id"),
        UniqueConstraint("company_id", "code",
                         name="uq_mfg_factory_company_code"),
    )

    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    location: Mapped[str | None] = mapped_column(String(250))
    timezone: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingProductionLine(_Base, Base):
    __tablename__ = "manufacturing_production_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_line_company_id"),
        UniqueConstraint("company_id", "factory_id", "id",
                         name="uq_mfg_line_company_factory_id"),
        UniqueConstraint("company_id", "factory_id", "code",
                         name="uq_mfg_line_company_factory_code"),
        CheckConstraint(
            "capacity_per_day IS NULL OR capacity_per_day >= 0",
            name="ck_mfg_line_capacity_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_line_company_factory", ondelete="RESTRICT"),
    )

    factory_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                            index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    capacity_per_day: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingWorkCenter(_Base, Base):
    __tablename__ = "manufacturing_work_centers"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_work_center_company_id"),
        UniqueConstraint("company_id", "code",
                         name="uq_mfg_work_center_company_code"),
        CheckConstraint(
            "labor_rate_per_hour >= 0 AND machine_rate_per_hour >= 0",
            name="ck_mfg_work_center_rates_nonnegative"),
        CheckConstraint(
            "capacity_hours_per_day IS NULL OR capacity_hours_per_day >= 0",
            name="ck_mfg_work_center_capacity_nonnegative"),
        CheckConstraint(
            "efficiency_percent > 0 AND efficiency_percent <= 200",
            name="ck_mfg_work_center_efficiency_range"),
        ForeignKeyConstraint(
            ["company_id", "factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_work_center_company_factory", ondelete="RESTRICT"),
        # The line, when given, must belong to the same factory.
        ForeignKeyConstraint(
            ["company_id", "factory_id", "production_line_id"],
            ["manufacturing_production_lines.company_id",
             "manufacturing_production_lines.factory_id",
             "manufacturing_production_lines.id"],
            name="fk_mfg_work_center_company_factory_line",
            ondelete="RESTRICT"),
    )

    factory_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                            index=True)
    production_line_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    labor_rate_per_hour: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    machine_rate_per_hour: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    capacity_hours_per_day: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4))
    efficiency_percent: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), default=Decimal(100), server_default="100",
        nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingMachine(_Base, Base):
    __tablename__ = "manufacturing_machines"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_machine_company_id"),
        UniqueConstraint("company_id", "work_center_id", "id",
                         name="uq_mfg_machine_company_work_center_id"),
        UniqueConstraint("company_id", "code",
                         name="uq_mfg_machine_company_code"),
        # One machine per fixed asset: reference, never duplicate,
        # the fixed-asset register.
        Index(
            "uq_mfg_machine_company_fixed_asset",
            "company_id", "fixed_asset_id", unique=True,
            postgresql_where=text("fixed_asset_id IS NOT NULL"),
            sqlite_where=text("fixed_asset_id IS NOT NULL")),
        CheckConstraint(
            "status IN ('active','maintenance','broken','retired')",
            name="ck_mfg_machine_status"),
        CheckConstraint(
            "hourly_cost_rate IS NULL OR hourly_cost_rate >= 0",
            name="ck_mfg_machine_rate_nonnegative"),
        CheckConstraint(
            "capacity_per_hour IS NULL OR capacity_per_hour >= 0",
            name="ck_mfg_machine_capacity_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "work_center_id"],
            ["manufacturing_work_centers.company_id",
             "manufacturing_work_centers.id"],
            name="fk_mfg_machine_company_work_center", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "fixed_asset_id"],
            ["fixed_assets.company_id", "fixed_assets.id"],
            name="fk_mfg_machine_company_fixed_asset", ondelete="RESTRICT"),
    )

    work_center_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                                index=True)
    fixed_asset_id: Mapped[str | None] = mapped_column(String(36), index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(160))
    model: Mapped[str | None] = mapped_column(String(160))
    serial_number: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False, index=True)
    hourly_cost_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    capacity_per_hour: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingProductConfig(_Base, Base):
    """Make/buy configuration sidecar for one inventory item."""

    __tablename__ = "manufacturing_product_configs"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_product_config_company_id"),
        UniqueConstraint("company_id", "item_id",
                         name="uq_mfg_product_config_company_item"),
        CheckConstraint(
            "procurement_type IN ('make','buy','make_or_buy')",
            name="ck_mfg_product_config_procurement_type"),
        CheckConstraint(
            "lot_sizing_rule IN ('lot_for_lot','fixed','min_max')",
            name="ck_mfg_product_config_lot_sizing"),
        CheckConstraint(
            "lead_time_days >= 0 AND safety_stock >= 0 "
            "AND default_scrap_percent >= 0 "
            "AND default_scrap_percent < 100",
            name="ck_mfg_product_config_ranges"),
        CheckConstraint(
            "(fixed_lot_size IS NULL OR fixed_lot_size > 0) "
            "AND (minimum_order_quantity IS NULL "
            "OR minimum_order_quantity >= 0) "
            "AND (maximum_order_quantity IS NULL "
            "OR maximum_order_quantity > 0) "
            "AND (minimum_order_quantity IS NULL "
            "OR maximum_order_quantity IS NULL "
            "OR maximum_order_quantity >= minimum_order_quantity)",
            name="ck_mfg_product_config_lot_ranges"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_product_config_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_product_config_company_factory",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_factory_id",
             "default_production_line_id"],
            ["manufacturing_production_lines.company_id",
             "manufacturing_production_lines.factory_id",
             "manufacturing_production_lines.id"],
            name="fk_mfg_product_config_company_factory_line",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_product_config_company_warehouse",
            ondelete="RESTRICT"),
    )

    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    procurement_type: Mapped[str] = mapped_column(
        String(20), default="make", server_default="make", nullable=False)
    default_factory_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    default_production_line_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    default_warehouse_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    lot_sizing_rule: Mapped[str] = mapped_column(
        String(20), default="lot_for_lot", server_default="lot_for_lot",
        nullable=False)
    fixed_lot_size: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    minimum_order_quantity: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4))
    maximum_order_quantity: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4))
    lead_time_days: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    safety_stock: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    default_scrap_percent: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), default=Decimal(0), server_default="0",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingRouting(_Base, Base):
    __tablename__ = "manufacturing_routings"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_routing_company_id"),
        UniqueConstraint("company_id", "item_id", "id",
                         name="uq_mfg_routing_company_item_id"),
        UniqueConstraint("company_id", "item_id", "version",
                         name="uq_mfg_routing_company_item_version"),
        CheckConstraint("version > 0", name="ck_mfg_routing_version_positive"),
        CheckConstraint(
            "status IN ('draft','active','obsolete')",
            name="ck_mfg_routing_status"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_mfg_routing_effective_range"),
        CheckConstraint(
            "batch_quantity > 0", name="ck_mfg_routing_batch_positive"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_routing_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_routing_company_factory", ondelete="RESTRICT"),
    )

    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    factory_id: Mapped[str | None] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    batch_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(1), server_default="1",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingRoutingOperation(_Base, Base):
    __tablename__ = "manufacturing_routing_operations"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_routing_operation_company_id"),
        UniqueConstraint("company_id", "routing_id", "sequence",
                         name="uq_mfg_routing_operation_sequence"),
        CheckConstraint(
            "sequence > 0", name="ck_mfg_routing_operation_sequence_positive"),
        CheckConstraint(
            "setup_minutes >= 0 AND run_minutes_per_unit >= 0 "
            "AND queue_minutes >= 0 AND move_minutes >= 0",
            name="ck_mfg_routing_operation_times_nonnegative"),
        CheckConstraint(
            "(labor_rate_per_hour IS NULL OR labor_rate_per_hour >= 0) "
            "AND (machine_rate_per_hour IS NULL "
            "OR machine_rate_per_hour >= 0)",
            name="ck_mfg_routing_operation_rates_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "routing_id"],
            ["manufacturing_routings.company_id",
             "manufacturing_routings.id"],
            name="fk_mfg_routing_operation_company_routing",
            ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "work_center_id"],
            ["manufacturing_work_centers.company_id",
             "manufacturing_work_centers.id"],
            name="fk_mfg_routing_operation_company_work_center",
            ondelete="RESTRICT"),
        # The machine, when given, must sit in the operation's
        # work center.
        ForeignKeyConstraint(
            ["company_id", "work_center_id", "machine_id"],
            ["manufacturing_machines.company_id",
             "manufacturing_machines.work_center_id",
             "manufacturing_machines.id"],
            name="fk_mfg_routing_operation_company_wc_machine",
            ondelete="RESTRICT"),
    )

    routing_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                            index=True)
    sequence: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    work_center_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                                index=True)
    machine_id: Mapped[str | None] = mapped_column(String(36), index=True)
    setup_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    run_minutes_per_unit: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    queue_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    move_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    labor_rate_per_hour: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4))
    machine_rate_per_hour: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4))
    is_quality_checkpoint: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingBom(_Base, Base):
    __tablename__ = "manufacturing_boms"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_mfg_bom_company_id"),
        UniqueConstraint("company_id", "item_id", "id",
                         name="uq_mfg_bom_company_item_id"),
        UniqueConstraint("company_id", "item_id", "version",
                         name="uq_mfg_bom_company_item_version"),
        CheckConstraint("version > 0", name="ck_mfg_bom_version_positive"),
        CheckConstraint(
            "status IN ('draft','active','obsolete')",
            name="ck_mfg_bom_status"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_mfg_bom_effective_range"),
        CheckConstraint(
            "output_quantity > 0", name="ck_mfg_bom_output_positive"),
        CheckConstraint(
            "scrap_percent >= 0 AND scrap_percent < 100",
            name="ck_mfg_bom_scrap_range"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_bom_company_item", ondelete="RESTRICT"),
        # The linked routing must be a routing for the same item.
        ForeignKeyConstraint(
            ["company_id", "item_id", "routing_id"],
            ["manufacturing_routings.company_id",
             "manufacturing_routings.item_id",
             "manufacturing_routings.id"],
            name="fk_mfg_bom_company_item_routing", ondelete="RESTRICT"),
    )

    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    routing_id: Mapped[str | None] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft",
        nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    output_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(1), server_default="1",
        nullable=False)
    output_unit: Mapped[str] = mapped_column(String(30), nullable=False)
    scrap_percent: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), default=Decimal(0), server_default="0",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingBomLine(_Base, Base):
    __tablename__ = "manufacturing_bom_lines"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_bom_line_company_id"),
        CheckConstraint("quantity > 0", name="ck_mfg_bom_line_quantity_positive"),
        CheckConstraint(
            "scrap_allowance_percent >= 0",
            name="ck_mfg_bom_line_scrap_nonnegative"),
        CheckConstraint(
            "operation_sequence IS NULL OR operation_sequence > 0",
            name="ck_mfg_bom_line_operation_sequence_positive"),
        ForeignKeyConstraint(
            ["company_id", "bom_id"],
            ["manufacturing_boms.company_id", "manufacturing_boms.id"],
            name="fk_mfg_bom_line_company_bom", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "component_item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_bom_line_company_component", ondelete="RESTRICT"),
    )

    bom_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                        index=True)
    component_item_id: Mapped[str] = mapped_column(String(36),
                                                   nullable=False,
                                                   index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    scrap_allowance_percent: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal(0), server_default="0",
        nullable=False)
    is_optional: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    operation_sequence: Mapped[int | None] = mapped_column()
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingBomAlternative(_Base, Base):
    """Alternative component for one BOM line (substitution is M2/M3)."""

    __tablename__ = "manufacturing_bom_alternatives"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_bom_alternative_company_id"),
        UniqueConstraint("company_id", "bom_line_id", "priority",
                         name="uq_mfg_bom_alternative_priority"),
        UniqueConstraint("company_id", "bom_line_id", "alternative_item_id",
                         name="uq_mfg_bom_alternative_item"),
        CheckConstraint(
            "priority > 0", name="ck_mfg_bom_alternative_priority_positive"),
        CheckConstraint(
            "(quantity IS NULL OR quantity > 0) "
            "AND (scrap_allowance_percent IS NULL "
            "OR scrap_allowance_percent >= 0)",
            name="ck_mfg_bom_alternative_ranges"),
        ForeignKeyConstraint(
            ["company_id", "bom_line_id"],
            ["manufacturing_bom_lines.company_id",
             "manufacturing_bom_lines.id"],
            name="fk_mfg_bom_alternative_company_line", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "alternative_item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_bom_alternative_company_item", ondelete="RESTRICT"),
    )

    bom_line_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                             index=True)
    alternative_item_id: Mapped[str] = mapped_column(String(36),
                                                     nullable=False,
                                                     index=True)
    priority: Mapped[int] = mapped_column(nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit: Mapped[str | None] = mapped_column(String(30))
    scrap_allowance_percent: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4))
    notes: Mapped[str | None] = mapped_column(Text)


MANUFACTURING_TABLES = (
    "manufacturing_factories",
    "manufacturing_production_lines",
    "manufacturing_work_centers",
    "manufacturing_machines",
    "manufacturing_product_configs",
    "manufacturing_routings",
    "manufacturing_routing_operations",
    "manufacturing_boms",
    "manufacturing_bom_lines",
    "manufacturing_bom_alternatives",
)
