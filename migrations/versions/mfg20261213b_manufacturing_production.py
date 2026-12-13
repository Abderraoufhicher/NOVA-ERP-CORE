"""Manufacturing batch M2: production orders and execution.

Additive only, on head mfg20261213a: eight new tenant tables
(accounting config, production orders, material requirements,
production operations, material transactions, finished-goods
receipts, operation time entries, accounting entries), each with
composite tenant foreign keys and the fail-closed tenant_isolation
RLS policy, plus a unique index on
manufacturing_boms(company_id, item_id, id) so production orders can
prove their BOM belongs to the ordered item.

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export production data first; it is
destroyed) and the BOM index.
"""

from alembic import op
import sqlalchemy as sa


revision = "mfg20261213b"
down_revision = "mfg20261213a"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "manufacturing_accounting_configs",
    "manufacturing_production_orders",
    "manufacturing_material_requirements",
    "manufacturing_production_operations",
    "manufacturing_material_transactions",
    "manufacturing_finished_goods_receipts",
    "manufacturing_operation_time_entries",
    "manufacturing_accounting_entries",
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
    if "manufacturing_accounting_configs" not in tables:
        op.create_table(
            "manufacturing_accounting_configs",
            sa.Column("wip_account_id", sa.String(36), nullable=True),
            sa.Column("labor_clearing_account_id", sa.String(36), nullable=True),
            sa.Column("machine_clearing_account_id", sa.String(36), nullable=True),
            sa.Column("overhead_clearing_account_id", sa.String(36), nullable=True),
            sa.Column("variance_account_id", sa.String(36), nullable=True),
            sa.Column("cogs_account_id", sa.String(36), nullable=True),
            sa.Column("grni_account_id", sa.String(36), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "machine_clearing_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_machine", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "cogs_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_cogs", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_acct_config_company_id"),
            sa.ForeignKeyConstraint(["company_id", "wip_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_wip", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "overhead_clearing_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_overhead", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "grni_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_grni", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", name="uq_mfg_acct_config_company"),
            sa.ForeignKeyConstraint(["company_id", "variance_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_variance", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "labor_clearing_account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_mfg_acct_config_company_labor", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_overhead_clearing_account_id", ["overhead_clearing_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_grni_account_id", ["grni_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_variance_account_id", ["variance_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_machine_clearing_account_id", ["machine_clearing_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_labor_clearing_account_id", ["labor_clearing_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_wip_account_id", ["wip_account_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_accounting_configs", "ix_manufacturing_accounting_configs_cogs_account_id", ["cogs_account_id"])
    if "manufacturing_production_orders" not in tables:
        op.create_table(
            "manufacturing_production_orders",
            sa.Column("order_number", sa.String(60), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("bom_id", sa.String(36), nullable=True),
            sa.Column("routing_id", sa.String(36), nullable=True),
            sa.Column("factory_id", sa.String(36), nullable=True),
            sa.Column("production_line_id", sa.String(36), nullable=True),
            sa.Column("work_center_id", sa.String(36), nullable=True),
            sa.Column("source_warehouse_id", sa.String(36), nullable=False),
            sa.Column("destination_warehouse_id", sa.String(36), nullable=False),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("cost_center_id", sa.String(36), nullable=True),
            sa.Column("supervisor_user_id", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(25), server_default="draft", nullable=False),
            sa.Column("planned_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("produced_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("accepted_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("rejected_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("scrapped_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("planned_start_date", sa.Date(), nullable=True),
            sa.Column("due_date", sa.Date(), nullable=True),
            sa.Column("actual_start_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
            sa.Column("overhead_percent", sa.Numeric(10, 4), server_default="0", nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("estimated_material_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_labor_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_machine_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_overhead_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_total_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_cost_complete", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("batch_number", sa.String(80), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "source_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_order_company_source_warehouse", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "destination_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_order_company_destination_warehouse", ondelete="RESTRICT"),
            sa.CheckConstraint('produced_quantity >= 0 AND accepted_quantity >= 0 AND rejected_quantity >= 0 AND scrapped_quantity >= 0 AND accepted_quantity + rejected_quantity + scrapped_quantity = produced_quantity AND produced_quantity <= planned_quantity', name="ck_mfg_order_produced_within_planned"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_mfg_order_company_project", ondelete="RESTRICT"),
            sa.CheckConstraint('overhead_percent >= 0 AND overhead_percent <= 1000', name="ck_mfg_order_overhead_range"),
            sa.ForeignKeyConstraint(["company_id", "cost_center_id"], ["cost_centers.company_id", "cost_centers.id"], name="fk_mfg_order_company_cost_center", ondelete="RESTRICT"),
            sa.CheckConstraint('planned_start_date IS NULL OR due_date IS NULL OR due_date >= planned_start_date', name="ck_mfg_order_dates"),
            sa.ForeignKeyConstraint(["company_id", "supervisor_user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_mfg_order_company_supervisor", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id", "bom_id"], ["manufacturing_boms.company_id", "manufacturing_boms.item_id", "manufacturing_boms.id"], name="fk_mfg_order_company_item_bom", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_order_company_item", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('draft','planned','approved','released','in_progress','partially_completed','completed','closed','cancelled')", name="ck_mfg_order_status"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_order_company_id"),
            sa.ForeignKeyConstraint(["company_id", "item_id", "routing_id"], ["manufacturing_routings.company_id", "manufacturing_routings.item_id", "manufacturing_routings.id"], name="fk_mfg_order_company_item_routing", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "order_number", name="uq_mfg_order_company_number"),
            sa.ForeignKeyConstraint(["company_id", "factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_order_company_factory", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "factory_id", "production_line_id"], ["manufacturing_production_lines.company_id", "manufacturing_production_lines.factory_id", "manufacturing_production_lines.id"], name="fk_mfg_order_company_factory_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "work_center_id"], ["manufacturing_work_centers.company_id", "manufacturing_work_centers.id"], name="fk_mfg_order_company_work_center", ondelete="RESTRICT"),
            sa.CheckConstraint('planned_quantity > 0', name="ck_mfg_order_planned_positive"),
        )
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_supervisor_user_id", ["supervisor_user_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_production_line_id", ["production_line_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_item_id", ["item_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_destination_warehouse_id", ["destination_warehouse_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_bom_id", ["bom_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_status", ["status"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_project_id", ["project_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_routing_id", ["routing_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_due_date", ["due_date"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_work_center_id", ["work_center_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_cost_center_id", ["cost_center_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_factory_id", ["factory_id"])
    _ensure_index(bind, "manufacturing_production_orders", "ix_manufacturing_production_orders_source_warehouse_id", ["source_warehouse_id"])
    if "manufacturing_material_requirements" not in tables:
        op.create_table(
            "manufacturing_material_requirements",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("bom_line_id", sa.String(36), nullable=True),
            sa.Column("component_item_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=False),
            sa.Column("required_quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("scrap_allowance_percent", sa.Numeric(10, 4), server_default="0", nullable=False),
            sa.Column("is_optional", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("operation_sequence", sa.Integer(), nullable=True),
            sa.Column("reserved_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("issued_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("returned_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("consumed_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("scrapped_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_unit_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("estimated_total_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_requirement_company_order", ondelete="CASCADE"),
            sa.CheckConstraint('issued_quantity - returned_quantity <= required_quantity AND reserved_quantity <= required_quantity', name="ck_mfg_requirement_never_exceeds_required"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_requirement_company_id"),
            sa.ForeignKeyConstraint(["company_id", "component_item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_requirement_company_component", ondelete="RESTRICT"),
            sa.CheckConstraint('returned_quantity + consumed_quantity + scrapped_quantity <= issued_quantity', name="ck_mfg_requirement_disposition_within_issued"),
            sa.CheckConstraint('required_quantity > 0', name="ck_mfg_requirement_required_positive"),
            sa.CheckConstraint('reserved_quantity >= 0 AND issued_quantity >= 0 AND returned_quantity >= 0 AND consumed_quantity >= 0 AND scrapped_quantity >= 0', name="ck_mfg_requirement_counters_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "bom_line_id"], ["manufacturing_bom_lines.company_id", "manufacturing_bom_lines.id"], name="fk_mfg_requirement_company_bom_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_requirement_company_warehouse", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "manufacturing_material_requirements", "ix_manufacturing_material_requirements_warehouse_id", ["warehouse_id"])
    _ensure_index(bind, "manufacturing_material_requirements", "ix_manufacturing_material_requirements_bom_line_id", ["bom_line_id"])
    _ensure_index(bind, "manufacturing_material_requirements", "ix_manufacturing_material_requirements_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_material_requirements", "ix_manufacturing_material_requirements_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_material_requirements", "ix_manufacturing_material_requirements_component_item_id", ["component_item_id"])
    if "manufacturing_production_operations" not in tables:
        op.create_table(
            "manufacturing_production_operations",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("routing_operation_id", sa.String(36), nullable=True),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("work_center_id", sa.String(36), nullable=False),
            sa.Column("machine_id", sa.String(36), nullable=True),
            sa.Column("status", sa.String(20), server_default="pending", nullable=False),
            sa.Column("is_quality_checkpoint", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("planned_setup_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("planned_run_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("labor_rate_per_hour", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("machine_rate_per_hour", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("actual_labor_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("actual_machine_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("downtime_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("quantity_completed", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("quantity_scrapped", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "work_center_id", "machine_id"], ["manufacturing_machines.company_id", "manufacturing_machines.work_center_id", "manufacturing_machines.id"], name="fk_mfg_operation_company_wc_machine", ondelete="RESTRICT"),
            sa.CheckConstraint('sequence > 0', name="ck_mfg_operation_sequence_positive"),
            sa.UniqueConstraint("company_id", "production_order_id", "sequence", name="uq_mfg_operation_order_sequence"),
            sa.CheckConstraint('planned_setup_minutes >= 0 AND planned_run_minutes >= 0 AND actual_labor_minutes >= 0 AND actual_machine_minutes >= 0 AND downtime_minutes >= 0 AND quantity_completed >= 0 AND quantity_scrapped >= 0', name="ck_mfg_operation_quantities_nonnegative"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_operation_company_id"),
            sa.ForeignKeyConstraint(["company_id", "routing_operation_id"], ["manufacturing_routing_operations.company_id", "manufacturing_routing_operations.id"], name="fk_mfg_operation_company_routing_operation", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "work_center_id"], ["manufacturing_work_centers.company_id", "manufacturing_work_centers.id"], name="fk_mfg_operation_company_work_center", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('pending','in_progress','paused','completed','skipped')", name="ck_mfg_operation_status"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_operation_company_order", ondelete="CASCADE"),
        )
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_status", ["status"])
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_machine_id", ["machine_id"])
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_routing_operation_id", ["routing_operation_id"])
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_production_operations", "ix_manufacturing_production_operations_work_center_id", ["work_center_id"])
    if "manufacturing_material_transactions" not in tables:
        op.create_table(
            "manufacturing_material_transactions",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("requirement_id", sa.String(36), nullable=False),
            sa.Column("transaction_type", sa.String(20), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("movement_id", sa.String(36), nullable=True),
            sa.Column("source_transaction_id", sa.String(36), nullable=True),
            sa.Column("unit_cost", sa.Numeric(18, 8), server_default="0", nullable=False),
            sa.Column("total_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("lot_number", sa.String(80), nullable=True),
            sa.Column("serial_numbers", sa.JSON(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('quantity > 0', name="ck_mfg_material_txn_quantity_positive"),
            sa.CheckConstraint("transaction_type IN ('reserve','release','issue','return','consume','scrap')", name="ck_mfg_material_txn_type"),
            sa.ForeignKeyConstraint(["company_id", "movement_id"], ["inventory_movements.company_id", "inventory_movements.id"], name="fk_mfg_material_txn_company_movement", ondelete="RESTRICT"),
            sa.CheckConstraint('unit_cost >= 0 AND total_cost >= 0', name="ck_mfg_material_txn_cost_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_material_txn_company_order", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "requirement_id"], ["manufacturing_material_requirements.company_id", "manufacturing_material_requirements.id"], name="fk_mfg_material_txn_company_requirement", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "source_transaction_id"], ["manufacturing_material_transactions.company_id", "manufacturing_material_transactions.id"], name="fk_mfg_material_txn_company_source", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_material_txn_company_id"),
        )
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_source_transaction_id", ["source_transaction_id"])
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_movement_id", ["movement_id"])
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_requirement_id", ["requirement_id"])
    _ensure_index(bind, "manufacturing_material_transactions", "ix_manufacturing_material_transactions_transaction_type", ["transaction_type"])
    if "manufacturing_finished_goods_receipts" not in tables:
        op.create_table(
            "manufacturing_finished_goods_receipts",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=False),
            sa.Column("bin_id", sa.String(36), nullable=True),
            sa.Column("accepted_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("rejected_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("scrapped_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("movement_id", sa.String(36), nullable=True),
            sa.Column("inspection_id", sa.String(36), nullable=True),
            sa.Column("quality_hold_id", sa.String(36), nullable=True),
            sa.Column("lot_number", sa.String(80), nullable=True),
            sa.Column("serial_numbers", sa.JSON(), nullable=True),
            sa.Column("unit_cost", sa.Numeric(18, 8), server_default="0", nullable=False),
            sa.Column("total_value", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_fg_receipt_company_warehouse", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "movement_id"], ["inventory_movements.company_id", "inventory_movements.id"], name="fk_mfg_fg_receipt_company_movement", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_fg_receipt_company_order", ondelete="CASCADE"),
            sa.CheckConstraint('accepted_quantity >= 0 AND rejected_quantity >= 0 AND scrapped_quantity >= 0 AND accepted_quantity + rejected_quantity + scrapped_quantity > 0', name="ck_mfg_fg_receipt_quantities"),
            sa.ForeignKeyConstraint(["company_id", "inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_mfg_fg_receipt_company_inspection", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id", "bin_id"], ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"], name="fk_mfg_fg_receipt_company_warehouse_bin", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_fg_receipt_company_id"),
            sa.CheckConstraint('unit_cost >= 0 AND total_value >= 0', name="ck_mfg_fg_receipt_value_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "quality_hold_id"], ["inventory_quality_holds.company_id", "inventory_quality_holds.id"], name="fk_mfg_fg_receipt_company_hold", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_movement_id", ["movement_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_warehouse_id", ["warehouse_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_quality_hold_id", ["quality_hold_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_bin_id", ["bin_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_inspection_id", ["inspection_id"])
    _ensure_index(bind, "manufacturing_finished_goods_receipts", "ix_manufacturing_finished_goods_receipts_company_id", ["company_id"])
    if "manufacturing_operation_time_entries" not in tables:
        op.create_table(
            "manufacturing_operation_time_entries",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("operation_id", sa.String(36), nullable=False),
            sa.Column("entry_type", sa.String(20), nullable=False),
            sa.Column("minutes", sa.Numeric(14, 4), nullable=False),
            sa.Column("rate_per_hour", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("overhead_cost", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("operator_user_id", sa.Integer(), nullable=True),
            sa.Column("downtime_reason", sa.String(250), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "operation_id"], ["manufacturing_production_operations.company_id", "manufacturing_production_operations.id"], name="fk_mfg_time_entry_company_operation", ondelete="CASCADE"),
            sa.CheckConstraint("entry_type IN ('labor','machine','downtime')", name="ck_mfg_time_entry_type"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_time_entry_company_order", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_time_entry_company_id"),
            sa.CheckConstraint('minutes > 0', name="ck_mfg_time_entry_minutes_positive"),
            sa.ForeignKeyConstraint(["company_id", "operator_user_id"], ["company_memberships.company_id", "company_memberships.user_id"], name="fk_mfg_time_entry_company_operator", ondelete="RESTRICT"),
            sa.CheckConstraint('rate_per_hour >= 0 AND cost >= 0 AND overhead_cost >= 0', name="ck_mfg_time_entry_cost_nonnegative"),
        )
    _ensure_index(bind, "manufacturing_operation_time_entries", "ix_manufacturing_operation_time_entries_entry_type", ["entry_type"])
    _ensure_index(bind, "manufacturing_operation_time_entries", "ix_manufacturing_operation_time_entries_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_operation_time_entries", "ix_manufacturing_operation_time_entries_operator_user_id", ["operator_user_id"])
    _ensure_index(bind, "manufacturing_operation_time_entries", "ix_manufacturing_operation_time_entries_operation_id", ["operation_id"])
    _ensure_index(bind, "manufacturing_operation_time_entries", "ix_manufacturing_operation_time_entries_production_order_id", ["production_order_id"])
    if "manufacturing_accounting_entries" not in tables:
        op.create_table(
            "manufacturing_accounting_entries",
            sa.Column("production_order_id", sa.String(36), nullable=False),
            sa.Column("source_type", sa.String(40), nullable=False),
            sa.Column("source_id", sa.String(36), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("status", sa.String(30), server_default="pending", nullable=False),
            sa.Column("journal_entry_id", sa.String(36), nullable=True),
            sa.Column("blocked_reason", sa.Text(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_mfg_acct_entry_company_journal", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_acct_entry_company_id"),
            sa.CheckConstraint("kind IN ('material_issue','material_return','finished_goods','labor_machine_overhead','variance')", name="ck_mfg_acct_entry_kind"),
            sa.ForeignKeyConstraint(["company_id", "production_order_id"], ["manufacturing_production_orders.company_id", "manufacturing_production_orders.id"], name="fk_mfg_acct_entry_company_order", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "source_type", "source_id", "kind", name="uq_mfg_acct_entry_source"),
            sa.CheckConstraint("status IN ('pending','blocked_missing_config','blocked_no_open_period','draft_created','posted','zero_value')", name="ck_mfg_acct_entry_status"),
        )
    _ensure_index(bind, "manufacturing_accounting_entries", "ix_manufacturing_accounting_entries_status", ["status"])
    _ensure_index(bind, "manufacturing_accounting_entries", "ix_manufacturing_accounting_entries_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_accounting_entries", "ix_manufacturing_accounting_entries_production_order_id", ["production_order_id"])
    _ensure_index(bind, "manufacturing_accounting_entries", "ix_manufacturing_accounting_entries_source_id", ["source_id"])
    _ensure_index(bind, "manufacturing_accounting_entries", "ix_manufacturing_accounting_entries_journal_entry_id", ["journal_entry_id"])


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
    if "manufacturing_boms" in _tables(bind):
        _ensure_index(bind, "manufacturing_boms",
                      "uq_mfg_bom_company_item_id",
                      ["company_id", "item_id", "id"], unique=True)
    _create_new_tables(bind)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
    if "manufacturing_boms" in _tables(bind):
        existing = {ix["name"] for ix in
                    sa.inspect(bind).get_indexes("manufacturing_boms")}
        if "uq_mfg_bom_company_item_id" in existing:
            op.drop_index("uq_mfg_bom_company_item_id",
                          table_name="manufacturing_boms")
