"""Manufacturing batch M2: production execution models.

Production orders with a controlled lifecycle, BOM-exploded material
requirements and routing-operation snapshots taken at planning,
material transactions (reserve/release/issue/return/consume/scrap)
that reference the existing inventory movements they create,
finished-goods receipts (accepted/rejected/scrapped, linked to the
quality inspection + quarantine hold for rejected quantity),
operation time entries (labor/machine/downtime), and the
manufacturing accounting configuration + idempotent accounting
entries that reclassify the existing inventory-costing journals
(COGS/GRNI) into WIP / clearing / variance accounts.

All tables are tenant-scoped (``company_id`` + composite FKs) with
fail-closed RLS in migration ``mfg20261213b``. Stock balances are
never edited here: every quantity change is an existing
``inventory_movements`` row created through the inventory authority
(reservation/issue/return/receipt movements + lot/serial tracking +
``inventory_costing`` valuation), referenced by id.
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
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


ORDER_STATUSES = (
    "draft", "planned", "approved", "released", "in_progress",
    "partially_completed", "completed", "closed", "cancelled",
)
OPERATION_STATUSES = (
    "pending", "in_progress", "paused", "completed", "skipped",
)
MATERIAL_TRANSACTION_TYPES = (
    "reserve", "release", "issue", "return", "consume", "scrap",
)
TIME_ENTRY_TYPES = ("labor", "machine", "downtime")
ACCOUNTING_KINDS = (
    "material_issue", "material_return", "finished_goods",
    "labor_machine_overhead", "variance",
)
ACCOUNTING_STATUSES = (
    "pending", "blocked_missing_config", "blocked_no_open_period",
    "draft_created", "posted", "zero_value",
)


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


class ManufacturingAccountingConfig(_Base, Base):
    """Chart-of-accounts mapping for manufacturing posting.

    One row per company. Every account is optional in storage so a
    partially configured company is representable; posting an entry
    whose required account is missing yields an honest
    ``blocked_missing_config`` accounting entry, never a fabricated
    journal. ``cogs_account_id`` / ``grni_account_id`` fall back to
    the ledger ``system_key`` accounts (``cogs`` / ``accruals``) the
    existing inventory costing already uses.
    """

    __tablename__ = "manufacturing_accounting_configs"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_acct_config_company_id"),
        UniqueConstraint("company_id",
                         name="uq_mfg_acct_config_company"),
        ForeignKeyConstraint(
            ["company_id", "wip_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_wip", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "labor_clearing_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_labor", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "machine_clearing_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_machine", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "overhead_clearing_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_overhead",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "variance_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_variance",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "cogs_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_cogs", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "grni_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_mfg_acct_config_company_grni", ondelete="RESTRICT"),
        # Explicit short name: the auto-generated index name for this
        # column exceeds PostgreSQL's 63-character identifier limit.
        Index("ix_mfg_acct_cfg_overhead_clearing_acct",
              "overhead_clearing_account_id"),
    )

    wip_account_id: Mapped[str | None] = mapped_column(String(36), index=True)
    labor_clearing_account_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    machine_clearing_account_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    overhead_clearing_account_id: Mapped[str | None] = mapped_column(
        String(36))
    variance_account_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    cogs_account_id: Mapped[str | None] = mapped_column(String(36), index=True)
    grni_account_id: Mapped[str | None] = mapped_column(String(36), index=True)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingProductionOrder(_Base, Base):
    __tablename__ = "manufacturing_production_orders"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_order_company_id"),
        UniqueConstraint("company_id", "order_number",
                         name="uq_mfg_order_company_number"),
        CheckConstraint(
            "status IN ('draft','planned','approved','released',"
            "'in_progress','partially_completed','completed','closed',"
            "'cancelled')",
            name="ck_mfg_order_status"),
        CheckConstraint("planned_quantity > 0",
                        name="ck_mfg_order_planned_positive"),
        CheckConstraint(
            "produced_quantity >= 0 AND accepted_quantity >= 0 "
            "AND rejected_quantity >= 0 AND scrapped_quantity >= 0 "
            "AND accepted_quantity + rejected_quantity "
            "+ scrapped_quantity = produced_quantity "
            "AND produced_quantity <= planned_quantity",
            name="ck_mfg_order_produced_within_planned"),
        CheckConstraint(
            "overhead_percent >= 0 AND overhead_percent <= 1000",
            name="ck_mfg_order_overhead_range"),
        CheckConstraint(
            "planned_start_date IS NULL OR due_date IS NULL "
            "OR due_date >= planned_start_date",
            name="ck_mfg_order_dates"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_order_company_item", ondelete="RESTRICT"),
        # The BOM / routing must be versions for this order's item.
        ForeignKeyConstraint(
            ["company_id", "item_id", "bom_id"],
            ["manufacturing_boms.company_id",
             "manufacturing_boms.item_id", "manufacturing_boms.id"],
            name="fk_mfg_order_company_item_bom", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id", "routing_id"],
            ["manufacturing_routings.company_id",
             "manufacturing_routings.item_id",
             "manufacturing_routings.id"],
            name="fk_mfg_order_company_item_routing", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_order_company_factory", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "factory_id", "production_line_id"],
            ["manufacturing_production_lines.company_id",
             "manufacturing_production_lines.factory_id",
             "manufacturing_production_lines.id"],
            name="fk_mfg_order_company_factory_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "work_center_id"],
            ["manufacturing_work_centers.company_id",
             "manufacturing_work_centers.id"],
            name="fk_mfg_order_company_work_center", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "source_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_order_company_source_warehouse",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "destination_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_order_company_destination_warehouse",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["projects.company_id", "projects.id"],
            name="fk_mfg_order_company_project", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "cost_center_id"],
            ["cost_centers.company_id", "cost_centers.id"],
            name="fk_mfg_order_company_cost_center", ondelete="RESTRICT"),
        # Supervisor must be a member of this company.
        ForeignKeyConstraint(
            ["company_id", "supervisor_user_id"],
            ["company_memberships.company_id",
             "company_memberships.user_id"],
            name="fk_mfg_order_company_supervisor", ondelete="RESTRICT"),
    )

    order_number: Mapped[str] = mapped_column(String(60), nullable=False)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    bom_id: Mapped[str | None] = mapped_column(String(36), index=True)
    routing_id: Mapped[str | None] = mapped_column(String(36), index=True)
    factory_id: Mapped[str | None] = mapped_column(String(36), index=True)
    production_line_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    work_center_id: Mapped[str | None] = mapped_column(String(36), index=True)
    source_warehouse_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    destination_warehouse_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    cost_center_id: Mapped[str | None] = mapped_column(String(36), index=True)
    supervisor_user_id: Mapped[int | None] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(
        String(25), default="draft", server_default="draft",
        nullable=False, index=True)
    planned_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    produced_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    accepted_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    rejected_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    scrapped_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    planned_start_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date, index=True)
    actual_start_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    priority: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    overhead_percent: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal(0), server_default="0",
        nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # Estimated cost snapshot taken at planning (M1 rollup split).
    estimated_material_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_labor_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_machine_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_overhead_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_total_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_cost_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    batch_number: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingMaterialRequirement(_Base, Base):
    """BOM-exploded component requirement snapshot for one order.

    Counters are maintained in the same transaction as the material
    transaction that changes them. Invariants (DB checks mirror the
    router rules): net issued (issued - returned) never exceeds
    required; returned + consumed + scrapped never exceeds issued;
    active reserved never exceeds required.
    """

    __tablename__ = "manufacturing_material_requirements"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_requirement_company_id"),
        CheckConstraint("required_quantity > 0",
                        name="ck_mfg_requirement_required_positive"),
        CheckConstraint(
            "reserved_quantity >= 0 AND issued_quantity >= 0 "
            "AND returned_quantity >= 0 AND consumed_quantity >= 0 "
            "AND scrapped_quantity >= 0",
            name="ck_mfg_requirement_counters_nonnegative"),
        CheckConstraint(
            "issued_quantity - returned_quantity <= required_quantity "
            "AND reserved_quantity <= required_quantity",
            name="ck_mfg_requirement_never_exceeds_required"),
        CheckConstraint(
            "returned_quantity + consumed_quantity + scrapped_quantity "
            "<= issued_quantity",
            name="ck_mfg_requirement_disposition_within_issued"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_requirement_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "bom_line_id"],
            ["manufacturing_bom_lines.company_id",
             "manufacturing_bom_lines.id"],
            name="fk_mfg_requirement_company_bom_line",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "component_item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_requirement_company_component",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_requirement_company_warehouse",
            ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    bom_line_id: Mapped[str | None] = mapped_column(String(36), index=True)
    component_item_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    required_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    scrap_allowance_percent: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal(0), server_default="0",
        nullable=False)
    is_optional: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    operation_sequence: Mapped[int | None] = mapped_column()
    reserved_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    issued_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    returned_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    consumed_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    scrapped_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    estimated_total_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingProductionOperation(_Base, Base):
    """Routing-operation snapshot executed on one production order."""

    __tablename__ = "manufacturing_production_operations"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_operation_company_id"),
        UniqueConstraint("company_id", "production_order_id", "sequence",
                         name="uq_mfg_operation_order_sequence"),
        CheckConstraint("sequence > 0",
                        name="ck_mfg_operation_sequence_positive"),
        CheckConstraint(
            "status IN ('pending','in_progress','paused','completed',"
            "'skipped')",
            name="ck_mfg_operation_status"),
        CheckConstraint(
            "planned_setup_minutes >= 0 AND planned_run_minutes >= 0 "
            "AND actual_labor_minutes >= 0 "
            "AND actual_machine_minutes >= 0 AND downtime_minutes >= 0 "
            "AND quantity_completed >= 0 AND quantity_scrapped >= 0",
            name="ck_mfg_operation_quantities_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_operation_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "routing_operation_id"],
            ["manufacturing_routing_operations.company_id",
             "manufacturing_routing_operations.id"],
            name="fk_mfg_operation_company_routing_operation",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "work_center_id"],
            ["manufacturing_work_centers.company_id",
             "manufacturing_work_centers.id"],
            name="fk_mfg_operation_company_work_center",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "work_center_id", "machine_id"],
            ["manufacturing_machines.company_id",
             "manufacturing_machines.work_center_id",
             "manufacturing_machines.id"],
            name="fk_mfg_operation_company_wc_machine",
            ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    routing_operation_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    sequence: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    work_center_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    machine_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending",
        nullable=False, index=True)
    is_quality_checkpoint: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    planned_setup_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    planned_run_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    labor_rate_per_hour: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    machine_rate_per_hour: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    actual_labor_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    actual_machine_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    downtime_minutes: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal(0), server_default="0",
        nullable=False)
    quantity_completed: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    quantity_scrapped: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingMaterialTransaction(_Base, Base):
    """One material event against a requirement.

    ``movement_id`` references the existing inventory movement for
    reserve/release/issue/return (consume/scrap are WIP-internal and
    have no stock movement: the stock already left the warehouse at
    issue). ``source_transaction_id`` links a release/issue to the
    reservation it draws on and a return to the issue it reverses.
    """

    __tablename__ = "manufacturing_material_transactions"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_material_txn_company_id"),
        CheckConstraint(
            "transaction_type IN ('reserve','release','issue','return',"
            "'consume','scrap')",
            name="ck_mfg_material_txn_type"),
        CheckConstraint("quantity > 0",
                        name="ck_mfg_material_txn_quantity_positive"),
        CheckConstraint(
            "unit_cost >= 0 AND total_cost >= 0",
            name="ck_mfg_material_txn_cost_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_material_txn_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "requirement_id"],
            ["manufacturing_material_requirements.company_id",
             "manufacturing_material_requirements.id"],
            name="fk_mfg_material_txn_company_requirement",
            ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_mfg_material_txn_company_movement",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "source_transaction_id"],
            ["manufacturing_material_transactions.company_id",
             "manufacturing_material_transactions.id"],
            name="fk_mfg_material_txn_company_source",
            ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    requirement_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    transaction_type: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    movement_id: Mapped[str | None] = mapped_column(String(36), index=True)
    source_transaction_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), default=Decimal(0), server_default="0",
        nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    lot_number: Mapped[str | None] = mapped_column(String(80))
    serial_numbers: Mapped[list | None] = mapped_column(JSON)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingFinishedGoodsReceipt(_Base, Base):
    """Partial/full finished-goods receipt for one order.

    Accepted + rejected quantity is received into stock through the
    existing receipt movement + valuation; rejected quantity is
    immediately quarantined by an active quality hold linked to a
    product inspection, so it is not available stock. Scrapped
    quantity is produced-but-destroyed: it counts toward produced
    quantity and never enters stock.
    """

    __tablename__ = "manufacturing_finished_goods_receipts"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_fg_receipt_company_id"),
        CheckConstraint(
            "accepted_quantity >= 0 AND rejected_quantity >= 0 "
            "AND scrapped_quantity >= 0 "
            "AND accepted_quantity + rejected_quantity "
            "+ scrapped_quantity > 0",
            name="ck_mfg_fg_receipt_quantities"),
        CheckConstraint(
            "unit_cost >= 0 AND total_value >= 0",
            name="ck_mfg_fg_receipt_value_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_fg_receipt_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_fg_receipt_company_warehouse",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id", "bin_id"],
            ["inventory_bins.company_id",
             "inventory_bins.warehouse_id", "inventory_bins.id"],
            name="fk_mfg_fg_receipt_company_warehouse_bin",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "movement_id"],
            ["inventory_movements.company_id", "inventory_movements.id"],
            name="fk_mfg_fg_receipt_company_movement",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "inspection_id"],
            ["quality_inspections.company_id", "quality_inspections.id"],
            name="fk_mfg_fg_receipt_company_inspection",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "quality_hold_id"],
            ["inventory_quality_holds.company_id",
             "inventory_quality_holds.id"],
            name="fk_mfg_fg_receipt_company_hold", ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    warehouse_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    bin_id: Mapped[str | None] = mapped_column(String(36), index=True)
    accepted_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    rejected_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    scrapped_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    movement_id: Mapped[str | None] = mapped_column(String(36), index=True)
    inspection_id: Mapped[str | None] = mapped_column(String(36), index=True)
    quality_hold_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    lot_number: Mapped[str | None] = mapped_column(String(80))
    serial_numbers: Mapped[list | None] = mapped_column(JSON)
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), default=Decimal(0), server_default="0",
        nullable=False)
    total_value: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingOperationTimeEntry(_Base, Base):
    """Labor / machine / downtime minutes recorded on an operation."""

    __tablename__ = "manufacturing_operation_time_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_time_entry_company_id"),
        CheckConstraint(
            "entry_type IN ('labor','machine','downtime')",
            name="ck_mfg_time_entry_type"),
        CheckConstraint("minutes > 0",
                        name="ck_mfg_time_entry_minutes_positive"),
        CheckConstraint(
            "rate_per_hour >= 0 AND cost >= 0 AND overhead_cost >= 0",
            name="ck_mfg_time_entry_cost_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_time_entry_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "operation_id"],
            ["manufacturing_production_operations.company_id",
             "manufacturing_production_operations.id"],
            name="fk_mfg_time_entry_company_operation",
            ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "operator_user_id"],
            ["company_memberships.company_id",
             "company_memberships.user_id"],
            name="fk_mfg_time_entry_company_operator",
            ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    operation_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    entry_type: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True)
    minutes: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    rate_per_hour: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    overhead_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    operator_user_id: Mapped[int | None] = mapped_column(index=True)
    downtime_reason: Mapped[str | None] = mapped_column(String(250))
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingAccountingEntry(_Base, Base):
    """Idempotent manufacturing journal for one source event.

    Exactly one row per (company, source_type, source_id, kind);
    the GL journal carries idempotency key ``mfg:{entry_id}`` so a
    retry can never duplicate the posting. Blocked rows carry the
    honest reason (missing chart configuration / no open period)
    and can be posted later once the blocker is resolved.
    """

    __tablename__ = "manufacturing_accounting_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_acct_entry_company_id"),
        UniqueConstraint(
            "company_id", "source_type", "source_id", "kind",
            name="uq_mfg_acct_entry_source"),
        CheckConstraint(
            "kind IN ('material_issue','material_return',"
            "'finished_goods','labor_machine_overhead','variance')",
            name="ck_mfg_acct_entry_kind"),
        CheckConstraint(
            "status IN ('pending','blocked_missing_config',"
            "'blocked_no_open_period','draft_created','posted',"
            "'zero_value')",
            name="ck_mfg_acct_entry_status"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_acct_entry_company_order", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id",
             "ledger_journal_entries.id"],
            name="fk_mfg_acct_entry_company_journal",
            ondelete="RESTRICT"),
    )

    production_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                           index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    # Signed: variance may be a credit (favourable) residual.
    amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default="pending", server_default="pending",
        nullable=False, index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


PRODUCTION_TABLES = (
    "manufacturing_accounting_configs",
    "manufacturing_production_orders",
    "manufacturing_material_requirements",
    "manufacturing_production_operations",
    "manufacturing_material_transactions",
    "manufacturing_finished_goods_receipts",
    "manufacturing_operation_time_entries",
    "manufacturing_accounting_entries",
)
