"""Manufacturing batch M3: sales-to-manufacturing automation + MRP models.

Company automation policy, one production demand per sales order line
(unique constraint is the idempotency backbone), demand allocations
that trace a demand to stock and/or to (possibly consolidated, shared)
production orders, an outbox/event table whose unique idempotency key
dedupes repeated sales events, an append-only automated-decision log,
and MRP runs/recommendations whose dedupe key prevents duplicate
purchase requests / production orders on re-runs.

All tables are tenant-scoped (``company_id`` + composite FKs) with
fail-closed RLS in migration ``mfg20261213c``. Fulfillment status is
*derived* from sales/production/quality state at read time, never a
second stored status that can conflict with the sales order status.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, JSON, Numeric, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


TRIGGER_STATUSES = ("confirmed", "approved", "both")
DEMAND_OUTCOMES = (
    "stock", "partial", "production", "blocked_configuration", "manual",
)
DEMAND_STATUSES = (
    "open", "fulfilled", "cancelled", "blocked", "surplus_review",
)
ALLOCATION_TYPES = ("stock", "production")
EVENT_STATUSES = ("pending", "processed", "failed")
MRP_RUN_STATUSES = ("completed", "failed")
RECOMMENDATION_TYPES = (
    "production", "purchase_requisition", "transfer", "shortage",
)
RECOMMENDATION_STATUSES = (
    "open", "actioned", "dismissed", "superseded",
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


class ManufacturingAutomationConfig(_Base, Base):
    """One automation policy per company. Absent/disabled = manual:
    sales behaviour is exactly the pre-M3 behaviour."""

    __tablename__ = "manufacturing_automation_configs"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_auto_config_company_id"),
        UniqueConstraint("company_id", name="uq_mfg_auto_config_company"),
        CheckConstraint(
            "trigger_status IN ('confirmed','approved','both')",
            name="ck_mfg_auto_config_trigger"),
        CheckConstraint(
            "production_lead_time_days >= 0 "
            "AND procurement_lead_time_days >= 0 "
            "AND delivery_buffer_days >= 0",
            name="ck_mfg_auto_config_lead_times"),
        CheckConstraint(
            "(minimum_quantity IS NULL OR minimum_quantity >= 0) "
            "AND (batch_size IS NULL OR batch_size > 0)",
            name="ck_mfg_auto_config_quantities"),
        ForeignKeyConstraint(
            ["company_id", "default_source_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_auto_config_company_source_wh",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_destination_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_auto_config_company_dest_wh", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_factory_id"],
            ["manufacturing_factories.company_id",
             "manufacturing_factories.id"],
            name="fk_mfg_auto_config_company_factory", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "default_factory_id",
             "default_production_line_id"],
            ["manufacturing_production_lines.company_id",
             "manufacturing_production_lines.factory_id",
             "manufacturing_production_lines.id"],
            name="fk_mfg_auto_config_company_factory_line",
            ondelete="RESTRICT"),
        # Explicit short name: auto-generated name exceeds
        # PostgreSQL's 63-character identifier limit.
        Index("ix_mfg_auto_cfg_default_dest_wh",
              "default_destination_warehouse_id"),
    )

    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    trigger_status: Mapped[str] = mapped_column(
        String(20), default="confirmed", server_default="confirmed",
        nullable=False)
    auto_create_demand: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    auto_create_production_order: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    auto_approve_production_order: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    # When true an approved auto order still waits for a human release;
    # when false it is released (material auto-reserved) immediately.
    manual_release_approval: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    consolidation_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False)
    default_priority: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    minimum_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    batch_size: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    production_lead_time_days: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    procurement_lead_time_days: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    delivery_buffer_days: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    default_source_warehouse_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    default_destination_warehouse_id: Mapped[str | None] = mapped_column(
        String(36))
    default_factory_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    default_production_line_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingProductionDemand(_Base, Base):
    """Production demand for exactly one sales order line.

    ``uq_mfg_demand_company_sales_line`` makes repeated/concurrent
    sales events converge on one demand. Quantities are the latest
    evaluation snapshot; fulfillment status is derived on read.
    """

    __tablename__ = "manufacturing_production_demands"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_mfg_demand_company_id"),
        UniqueConstraint("company_id", "sales_order_line_id",
                         name="uq_mfg_demand_company_sales_line"),
        CheckConstraint(
            "outcome IN ('stock','partial','production',"
            "'blocked_configuration','manual')",
            name="ck_mfg_demand_outcome"),
        CheckConstraint(
            "status IN ('open','fulfilled','cancelled','blocked',"
            "'surplus_review')",
            name="ck_mfg_demand_status"),
        CheckConstraint(
            "required_quantity >= 0 AND stock_allocated_quantity >= 0 "
            "AND production_allocated_quantity >= 0 "
            "AND quantity_to_produce >= 0",
            name="ck_mfg_demand_quantities_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "sales_order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_mfg_demand_company_sales_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "sales_order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_mfg_demand_company_sales_line", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "customer_id"],
            ["ar_customers.company_id", "ar_customers.id"],
            name="fk_mfg_demand_company_customer", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_demand_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id", "bom_id"],
            ["manufacturing_boms.company_id",
             "manufacturing_boms.item_id", "manufacturing_boms.id"],
            name="fk_mfg_demand_company_item_bom", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_demand_company_warehouse", ondelete="RESTRICT"),
    )

    sales_order_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    sales_order_line_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    bom_id: Mapped[str | None] = mapped_column(String(36), index=True)
    bom_version: Mapped[int | None] = mapped_column()
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    outcome: Mapped[str] = mapped_column(
        String(30), default="manual", server_default="manual",
        nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open",
        nullable=False, index=True)
    required_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    stock_allocated_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    production_allocated_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    quantity_to_produce: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    priority: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    required_date: Mapped[date | None] = mapped_column(Date)
    expected_completion_date: Mapped[date | None] = mapped_column(Date)
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    surplus_review_required: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    change_approval_required: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    # Latest evaluation detail (availability, raw-material checks,
    # capacity/lead-time inputs). No cost fields: sales-safe.
    evaluation: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))


class ManufacturingDemandAllocation(_Base, Base):
    """Traceability: demand -> stock claim and/or production order.

    Several demands may allocate from one consolidated/shared
    production order; the sum of active production allocations for an
    order never exceeds its planned quantity (enforced under row
    locks in the service, unique row per demand+order here).
    """

    __tablename__ = "manufacturing_demand_allocations"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_allocation_company_id"),
        UniqueConstraint(
            "company_id", "demand_id", "allocation_type",
            "production_order_id",
            name="uq_mfg_allocation_demand_type_order"),
        CheckConstraint(
            "allocation_type IN ('stock','production')",
            name="ck_mfg_allocation_type"),
        CheckConstraint(
            "status IN ('active','released','fulfilled','cancelled')",
            name="ck_mfg_allocation_status"),
        CheckConstraint("quantity >= 0",
                        name="ck_mfg_allocation_quantity_nonnegative"),
        CheckConstraint(
            "(allocation_type = 'production' "
            "AND production_order_id IS NOT NULL) "
            "OR (allocation_type = 'stock' "
            "AND production_order_id IS NULL)",
            name="ck_mfg_allocation_order_presence"),
        ForeignKeyConstraint(
            ["company_id", "demand_id"],
            ["manufacturing_production_demands.company_id",
             "manufacturing_production_demands.id"],
            name="fk_mfg_allocation_company_demand", ondelete="CASCADE"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_allocation_company_production_order",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_allocation_company_warehouse",
            ondelete="RESTRICT"),
    )

    demand_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    production_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    allocation_type: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="active", server_default="active",
        nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text)


class ManufacturingAutomationEvent(_Base, Base):
    """Outbox / event-dedup row. The unique idempotency key means a
    repeated sales event (retry, double click, replay) is processed
    once; a failed event stays retryable with its attempt count."""

    __tablename__ = "manufacturing_automation_events"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_mfg_event_company_id"),
        UniqueConstraint("company_id", "idempotency_key",
                         name="uq_mfg_event_company_idempotency_key"),
        CheckConstraint(
            "status IN ('pending','processed','failed')",
            name="ck_mfg_event_status"),
        CheckConstraint("attempts >= 0", name="ck_mfg_event_attempts"),
        ForeignKeyConstraint(
            ["company_id", "sales_order_id"],
            ["sales_orders.company_id", "sales_orders.id"],
            name="fk_mfg_event_company_sales_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "sales_order_line_id"],
            ["sales_order_lines.company_id", "sales_order_lines.id"],
            name="fk_mfg_event_company_sales_line", ondelete="RESTRICT"),
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(200), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(
        String(60), nullable=False, index=True)
    sales_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    sales_order_line_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending",
        nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))


class ManufacturingAutomationDecision(_Base, Base):
    """Append-only record of every automated decision (also mirrored
    to the central audit log)."""

    __tablename__ = "manufacturing_automation_decisions"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_decision_company_id"),
        ForeignKeyConstraint(
            ["company_id", "demand_id"],
            ["manufacturing_production_demands.company_id",
             "manufacturing_production_demands.id"],
            name="fk_mfg_decision_company_demand", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "event_id"],
            ["manufacturing_automation_events.company_id",
             "manufacturing_automation_events.id"],
            name="fk_mfg_decision_company_event", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_decision_company_production_order",
            ondelete="RESTRICT"),
    )

    demand_id: Mapped[str | None] = mapped_column(String(36), index=True)
    event_id: Mapped[str | None] = mapped_column(String(36), index=True)
    production_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    decision: Mapped[str] = mapped_column(
        String(60), nullable=False, index=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class ManufacturingMrpRun(_Base, Base):
    __tablename__ = "manufacturing_mrp_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_mfg_mrp_run_company_id"),
        UniqueConstraint("company_id", "idempotency_key",
                         name="uq_mfg_mrp_run_company_idempotency_key"),
        CheckConstraint("status IN ('completed','failed')",
                        name="ck_mfg_mrp_run_status"),
        CheckConstraint("horizon_days > 0", name="ck_mfg_mrp_run_horizon"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_mrp_run_company_warehouse", ondelete="RESTRICT"),
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        String(200), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    horizon_days: Mapped[int] = mapped_column(
        default=90, server_default="90", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="completed", server_default="completed",
        nullable=False, index=True)
    parameters: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True))


class ManufacturingMrpRecommendation(_Base, Base):
    """One net-requirement recommendation. ``dedupe_key`` is unique
    per company while the recommendation is the live one for that
    item/warehouse/type, so re-running MRP updates it instead of
    creating duplicate purchase requests or production orders."""

    __tablename__ = "manufacturing_mrp_recommendations"
    __table_args__ = (
        UniqueConstraint("company_id", "id",
                         name="uq_mfg_mrp_rec_company_id"),
        UniqueConstraint("company_id", "dedupe_key",
                         name="uq_mfg_mrp_rec_company_dedupe_key"),
        CheckConstraint(
            "recommendation_type IN ('production',"
            "'purchase_requisition','transfer','shortage')",
            name="ck_mfg_mrp_rec_type"),
        CheckConstraint(
            "status IN ('open','actioned','dismissed','superseded')",
            name="ck_mfg_mrp_rec_status"),
        CheckConstraint(
            "gross_requirement >= 0 AND recommended_quantity >= 0 "
            "AND net_requirement >= 0",
            name="ck_mfg_mrp_rec_quantities_nonnegative"),
        ForeignKeyConstraint(
            ["company_id", "mrp_run_id"],
            ["manufacturing_mrp_runs.company_id",
             "manufacturing_mrp_runs.id"],
            name="fk_mfg_mrp_rec_company_run", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_mfg_mrp_rec_company_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_mrp_rec_company_warehouse", ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "transfer_from_warehouse_id"],
            ["inventory_warehouses.company_id", "inventory_warehouses.id"],
            name="fk_mfg_mrp_rec_company_transfer_from",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_mfg_mrp_rec_company_purchase_request",
            ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["company_id", "production_order_id"],
            ["manufacturing_production_orders.company_id",
             "manufacturing_production_orders.id"],
            name="fk_mfg_mrp_rec_company_production_order",
            ondelete="RESTRICT"),
    )

    mrp_run_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False,
                                         index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), index=True)
    transfer_from_warehouse_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    recommendation_type: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open",
        nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(
        String(250), nullable=False, index=True)
    gross_requirement: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    on_hand_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    reserved_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    quality_held_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    safety_stock_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    open_purchase_order_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    production_supply_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    net_requirement: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    recommended_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal(0), server_default="0",
        nullable=False)
    lead_time_days: Mapped[int] = mapped_column(
        default=0, server_default="0", nullable=False)
    required_date: Mapped[date | None] = mapped_column(Date)
    suggested_start_date: Mapped[date | None] = mapped_column(Date)
    purchase_request_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    production_order_id: Mapped[str | None] = mapped_column(
        String(36), index=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


AUTOMATION_TABLES = (
    "manufacturing_automation_configs",
    "manufacturing_production_demands",
    "manufacturing_demand_allocations",
    "manufacturing_automation_events",
    "manufacturing_automation_decisions",
    "manufacturing_mrp_runs",
    "manufacturing_mrp_recommendations",
)
