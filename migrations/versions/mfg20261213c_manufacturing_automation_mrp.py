"""Manufacturing batch M3: sales automation + MRP.

Additive only, on head mfg20261213b: seven new tenant tables
(automation config, production demands, demand allocations,
automation events/outbox, automation decisions, MRP runs, MRP
recommendations), each with composite tenant foreign keys and the
fail-closed tenant_isolation RLS policy, plus the nullable
sales_orders.requested_delivery_date column.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export automation/MRP data first;
it is destroyed) and the requested-delivery-date column.
"""

from alembic import op
import sqlalchemy as sa


revision = "mfg20261213c"
down_revision = "mfg20261213b"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "manufacturing_automation_configs",
    "manufacturing_production_demands",
    "manufacturing_demand_allocations",
    "manufacturing_automation_events",
    "manufacturing_automation_decisions",
    "manufacturing_mrp_runs",
    "manufacturing_mrp_recommendations",
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns, unique=False):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    existing |= {uc["name"] for uc in
                 sa.inspect(bind).get_unique_constraints(table)}
    if name not in existing:
        op.create_index(name, table, columns, unique=unique)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "manufacturing_automation_configs" not in tables:
        op.create_table(
            "manufacturing_automation_configs",
            sa.Column("enabled", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("trigger_status", sa.String(20), server_default='confirmed', nullable=False),
            sa.Column("auto_create_demand", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("auto_create_production_order", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("auto_approve_production_order", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("manual_release_approval", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("consolidation_enabled", sa.Boolean(), server_default='true', nullable=False),
            sa.Column("default_priority", sa.Integer(), server_default='0', nullable=False),
            sa.Column("minimum_quantity", sa.Numeric(18, 4), nullable=True),
            sa.Column("batch_size", sa.Numeric(18, 4), nullable=True),
            sa.Column("production_lead_time_days", sa.Integer(), server_default='0', nullable=False),
            sa.Column("procurement_lead_time_days", sa.Integer(), server_default='0', nullable=False),
            sa.Column("delivery_buffer_days", sa.Integer(), server_default='0', nullable=False),
            sa.Column("default_source_warehouse_id", sa.String(36), nullable=True),
            sa.Column("default_destination_warehouse_id", sa.String(36), nullable=True),
            sa.Column("default_factory_id", sa.String(36), nullable=True),
            sa.Column("default_production_line_id", sa.String(36), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "default_factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_auto_config_company_factory", ondelete="RESTRICT"),
            sa.CheckConstraint("trigger_status IN ('confirmed','approved','both')", name="ck_mfg_auto_config_trigger"),
            sa.CheckConstraint('(minimum_quantity IS NULL OR minimum_quantity >= 0) AND (batch_size IS NULL OR batch_size > 0)', name="ck_mfg_auto_config_quantities"),
            sa.ForeignKeyConstraint(["company_id", "default_factory_id", "default_production_line_id"], ["manufacturing_production_lines.company_id", "manufacturing_production_lines.factory_id", "manufacturing_production_lines.id"], name="fk_mfg_auto_config_company_factory_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "default_destination_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_auto_config_company_dest_wh", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", name="uq_mfg_auto_config_company"),
            sa.ForeignKeyConstraint(["company_id", "default_source_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_auto_config_company_source_wh", ondelete="RESTRICT"),
            sa.CheckConstraint('production_lead_time_days >= 0 AND procurement_lead_time_days >= 0 AND delivery_buffer_days >= 0', name="ck_mfg_auto_config_lead_times"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_auto_config_company_id"),
        )
    _ensure_index(bind, "manufacturing_automation_configs", "ix_manufacturing_automation_configs_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_automation_configs", "ix_manufacturing_automation_configs_default_destination_warehouse_id", ["default_destination_warehouse_id"])
    _ensure_index(bind, "manufacturing_automation_configs", "ix_manufacturing_automation_configs_default_factory_id", ["default_factory_id"])
    _ensure_index(bind, "manufacturing_automation_configs", "ix_manufacturing_automation_configs_default_production_line_id", ["default_production_line_id"])
    _ensure_index(bind, "manufacturing_automation_configs", "ix_manufacturing_automation_configs_default_source_warehouse_id", ["default_source_warehouse_id"])
    if "manufacturing_production_demands" not in tables:
        op.create_table(
            "manufacturing_production_demands",
            sa.Column("sales_order_id", sa.String(36), nullable=False),
            sa.Column("sales_order_line_id", sa.String(36), nullable=False),
            sa.Column("customer_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("bom_id", sa.String(36), nullable=True),
            sa.Column("bom_version", sa.Integer(), nullable=True),
            sa.Column("warehouse_id", sa.String(36), nullable=True),
            sa.Column("outcome", sa.String(30), server_default='manual', nullable=False),
            sa.Column("status", sa.String(20), server_default='open', nullable=False),
            sa.Column("required_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("stock_allocated_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("production_allocated_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("quantity_to_produce", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("priority", sa.Integer(), server_default='0', nullable=False),
            sa.Column("required_date", sa.Date(), nullable=True),
            sa.Column("expected_completion_date", sa.Date(), nullable=True),
            sa.Column("expected_delivery_date", sa.Date(), nullable=True),
            sa.Column("blocked_reason", sa.Text(), nullable=True),
            sa.Column("surplus_review_required", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("change_approval_required", sa.Boolean(), server_default='false', nullable=False),
            sa.Column("evaluation", sa.JSON(), nullable=False),
            sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "sales_order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_mfg_demand_company_sales_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_demand_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_mfg_demand_company_customer", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('open','fulfilled','cancelled','blocked','surplus_review')", name="ck_mfg_demand_status"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_demand_company_id"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_mfg_demand_company_sales_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id", "bom_id"], ["manufacturing_boms.company_id", "manufacturing_boms.item_id", "manufacturing_boms.id"], name="fk_mfg_demand_company_item_bom", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "sales_order_line_id", name="uq_mfg_demand_company_sales_line"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_demand_company_warehouse", ondelete="RESTRICT"),
            sa.CheckConstraint('required_quantity >= 0 AND stock_allocated_quantity >= 0 AND production_allocated_quantity >= 0 AND quantity_to_produce >= 0', name="ck_mfg_demand_quantities_nonnegative"),
            sa.CheckConstraint("outcome IN ('stock','partial','production','blocked_configuration','manual')", name="ck_mfg_demand_outcome"),
        )
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_bom_id", ["bom_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_customer_id", ["customer_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_item_id", ["item_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_outcome", ["outcome"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_sales_order_line_id", ["sales_order_line_id"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_status", ["status"])
    _ensure_index(bind, "manufacturing_production_demands", "ix_manufacturing_production_demands_warehouse_id", ["warehouse_id"])
    if "manufacturing_demand_allocations" not in tables:
        op.create_table(
            "manufacturing_demand_allocations",
            sa.Column("demand_id", sa.String(36), nullable=False),
            sa.Column("production_order_id", sa.String(36), nullable=True),
            sa.Column("warehouse_id", sa.String(36), nullable=True),
            sa.Column("allocation_type", sa.String(20), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("status", sa.String(20), server_default='active', nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "demand_id", "allocation_type", "production_order_id", name="uq_mfg_allocation_demand_type_order"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_allocation_company_warehouse", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('active','released','fulfilled','cancelled')", name="ck_mfg_allocation_status"),
            sa.CheckConstraint("(allocation_type = 'production' AND production_order_id IS NOT NULL) OR (allocation_type = 'stock' AND production_order_id IS NULL)", name="ck_mfg_allocation_order_presence"),
            sa.CheckConstraint("allocation_type IN ('stock','production')", name="ck_mfg_allocation_type"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_allocation_company_production_order", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_allocation_company_id"),
            sa.ForeignKeyConstraint(["company_id", "demand_id"], ["manufacturing_production_demands.company_id", "manufacturing_production_demands.id"], name="fk_mfg_allocation_company_demand", ondelete="CASCADE"),
            sa.CheckConstraint('quantity >= 0', name="ck_mfg_allocation_quantity_nonnegative"),
        )
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_allocation_type", ["allocation_type"])
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_demand_id", ["demand_id"])
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_status", ["status"])
    _ensure_index(bind, "manufacturing_demand_allocations", "ix_manufacturing_demand_allocations_warehouse_id", ["warehouse_id"])
    if "manufacturing_automation_events" not in tables:
        op.create_table(
            "manufacturing_automation_events",
            sa.Column("idempotency_key", sa.String(200), nullable=False),
            sa.Column("event_type", sa.String(60), nullable=False),
            sa.Column("sales_order_id", sa.String(36), nullable=True),
            sa.Column("sales_order_line_id", sa.String(36), nullable=True),
            sa.Column("status", sa.String(20), server_default='pending', nullable=False),
            sa.Column("attempts", sa.Integer(), server_default='0', nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("result", sa.JSON(), nullable=False),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_event_company_id"),
            sa.CheckConstraint('attempts >= 0', name="ck_mfg_event_attempts"),
            sa.CheckConstraint("status IN ('pending','processed','failed')", name="ck_mfg_event_status"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_line_id"], ["sales_order_lines.company_id", "sales_order_lines.id"], name="fk_mfg_event_company_sales_line", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_mfg_event_company_idempotency_key"),
            sa.ForeignKeyConstraint(["company_id", "sales_order_id"], ["sales_orders.company_id", "sales_orders.id"], name="fk_mfg_event_company_sales_order", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_event_type", ["event_type"])
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_idempotency_key", ["idempotency_key"])
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_sales_order_id", ["sales_order_id"])
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_sales_order_line_id", ["sales_order_line_id"])
    _ensure_index(bind, "manufacturing_automation_events", "ix_manufacturing_automation_events_status", ["status"])
    if "manufacturing_automation_decisions" not in tables:
        op.create_table(
            "manufacturing_automation_decisions",
            sa.Column("demand_id", sa.String(36), nullable=True),
            sa.Column("event_id", sa.String(36), nullable=True),
            sa.Column("production_order_id", sa.String(36), nullable=True),
            sa.Column("decision", sa.String(60), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_decision_company_production_order", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "event_id"], ["manufacturing_automation_events.company_id", "manufacturing_automation_events.id"], name="fk_mfg_decision_company_event", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_decision_company_id"),
            sa.ForeignKeyConstraint(["company_id", "demand_id"], ["manufacturing_production_demands.company_id", "manufacturing_production_demands.id"], name="fk_mfg_decision_company_demand", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "manufacturing_automation_decisions", "ix_manufacturing_automation_decisions_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_automation_decisions", "ix_manufacturing_automation_decisions_decision", ["decision"])
    _ensure_index(bind, "manufacturing_automation_decisions", "ix_manufacturing_automation_decisions_demand_id", ["demand_id"])
    _ensure_index(bind, "manufacturing_automation_decisions", "ix_manufacturing_automation_decisions_event_id", ["event_id"])
    _ensure_index(bind, "manufacturing_automation_decisions", "ix_manufacturing_automation_decisions_production_order_id", ["production_order_id"])
    if "manufacturing_mrp_runs" not in tables:
        op.create_table(
            "manufacturing_mrp_runs",
            sa.Column("idempotency_key", sa.String(200), nullable=True),
            sa.Column("warehouse_id", sa.String(36), nullable=True),
            sa.Column("horizon_days", sa.Integer(), server_default='90', nullable=False),
            sa.Column("status", sa.String(20), server_default='completed', nullable=False),
            sa.Column("parameters", sa.JSON(), nullable=False),
            sa.Column("summary", sa.JSON(), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('horizon_days > 0', name="ck_mfg_mrp_run_horizon"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_mfg_mrp_run_company_idempotency_key"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_mrp_run_company_warehouse", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_mrp_run_company_id"),
            sa.CheckConstraint("status IN ('completed','failed')", name="ck_mfg_mrp_run_status"),
        )
    _ensure_index(bind, "manufacturing_mrp_runs", "ix_manufacturing_mrp_runs_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_mrp_runs", "ix_manufacturing_mrp_runs_idempotency_key", ["idempotency_key"])
    _ensure_index(bind, "manufacturing_mrp_runs", "ix_manufacturing_mrp_runs_status", ["status"])
    _ensure_index(bind, "manufacturing_mrp_runs", "ix_manufacturing_mrp_runs_warehouse_id", ["warehouse_id"])
    if "manufacturing_mrp_recommendations" not in tables:
        op.create_table(
            "manufacturing_mrp_recommendations",
            sa.Column("mrp_run_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=True),
            sa.Column("transfer_from_warehouse_id", sa.String(36), nullable=True),
            sa.Column("recommendation_type", sa.String(30), nullable=False),
            sa.Column("status", sa.String(20), server_default='open', nullable=False),
            sa.Column("dedupe_key", sa.String(250), nullable=False),
            sa.Column("gross_requirement", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("on_hand_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("reserved_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("quality_held_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("safety_stock_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("open_purchase_order_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("production_supply_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("net_requirement", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("recommended_quantity", sa.Numeric(18, 4), server_default='0', nullable=False),
            sa.Column("lead_time_days", sa.Integer(), server_default='0', nullable=False),
            sa.Column("required_date", sa.Date(), nullable=True),
            sa.Column("suggested_start_date", sa.Date(), nullable=True),
            sa.Column("purchase_request_id", sa.String(36), nullable=True),
            sa.Column("production_order_id", sa.String(36), nullable=True),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_mrp_rec_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "transfer_from_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_mrp_rec_company_transfer_from", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('open','actioned','dismissed','superseded')", name="ck_mfg_mrp_rec_status"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_mrp_rec_company_id"),
            sa.UniqueConstraint("company_id", "dedupe_key", name="uq_mfg_mrp_rec_company_dedupe_key"),
            sa.ForeignKeyConstraint(["company_id", "mrp_run_id"], ["manufacturing_mrp_runs.company_id", "manufacturing_mrp_runs.id"], name="fk_mfg_mrp_rec_company_run", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "purchase_request_id"], ["purchase_requests.company_id", "purchase_requests.id"], name="fk_mfg_mrp_rec_company_purchase_request", ondelete="RESTRICT"),
            sa.CheckConstraint("recommendation_type IN ('production','purchase_requisition','transfer','shortage')", name="ck_mfg_mrp_rec_type"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_mrp_rec_company_warehouse", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_mrp_rec_company_production_order", ondelete="RESTRICT"),
            sa.CheckConstraint('gross_requirement >= 0 AND recommended_quantity >= 0 AND net_requirement >= 0', name="ck_mfg_mrp_rec_quantities_nonnegative"),
        )
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_dedupe_key", ["dedupe_key"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_item_id", ["item_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_mrp_run_id", ["mrp_run_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_purchase_request_id", ["purchase_request_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_recommendation_type", ["recommendation_type"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_status", ["status"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_transfer_from_warehouse_id", ["transfer_from_warehouse_id"])
    _ensure_index(bind, "manufacturing_mrp_recommendations", "ix_manufacturing_mrp_recommendations_warehouse_id", ["warehouse_id"])


def _install_rls(bind):
    if bind.dialect.name != "postgresql":
        return
    for table in NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "tenant_isolation" ON "{table}"')
        op.execute(
            f'CREATE POLICY "tenant_isolation" ON "{table}" '
            f"USING ({_FAIL_CLOSED}) WITH CHECK ({_FAIL_CLOSED})"
        )


def upgrade():
    bind = op.get_bind()
    if "sales_orders" in _tables(bind):
        columns = {c["name"] for c in
                   sa.inspect(bind).get_columns("sales_orders")}
        if "requested_delivery_date" not in columns:
            op.add_column(
                "sales_orders",
                sa.Column("requested_delivery_date", sa.Date(),
                          nullable=True))
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    if "sales_orders" in _tables(bind):
        columns = {c["name"] for c in
                   sa.inspect(bind).get_columns("sales_orders")}
        if "requested_delivery_date" in columns:
            op.drop_column("sales_orders", "requested_delivery_date")
