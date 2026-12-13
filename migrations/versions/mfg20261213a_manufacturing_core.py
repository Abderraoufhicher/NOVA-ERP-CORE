"""Manufacturing batch M1: master data, BOM/routing core.

Additive only, on head ent20261213h:

1. Ten new tenant tables (factories, production lines, work
   centers, machines, product configs, routings + operations, BOMs
   + lines + alternatives), each with composite tenant foreign keys
   and the fail-closed tenant_isolation RLS policy.
2. ``company_memberships`` role check widened for the production
   roles (production_manager/planner/supervisor/operator).

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export manufacturing master data
first; it is destroyed) and narrows the role check back -- which
fails if production-role memberships exist, by design, rather than
silently rewriting them.
"""

from alembic import op
import sqlalchemy as sa


revision = "mfg20261213a"
down_revision = "ent20261213h"
branch_labels = None
depends_on = None

NEW_TABLES = (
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
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)
_OLD_ROLES = "'company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager'"
_NEW_ROLES = "'company_admin', 'company_admin_limited', 'procurement_manager', 'procurement_user', 'requester', 'viewer', 'accounts_manager', 'accounts_clerk', 'hr_manager', 'general_manager', 'finance_manager', 'board_member', 'internal_auditor', 'sales_manager', 'sales_user', 'quality_manager', 'quality_user', 'project_manager', 'employee', 'warehouse_manager', 'warehouse_user', 'operations_manager', 'production_manager', 'production_planner', 'production_supervisor', 'production_operator'"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _ensure_unique_index(bind, table, name, columns, where):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(
            name, table, columns, unique=True,
            postgresql_where=sa.text(where), sqlite_where=sa.text(where))


def _create_new_tables(bind):
    tables = _tables(bind)
    if "manufacturing_factories" not in tables:
        op.create_table(
            "manufacturing_factories",
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("location", sa.String(250), nullable=True),
            sa.Column("timezone", sa.String(60), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "code", name="uq_mfg_factory_company_code"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_factory_company_id"),
        )
    _ensure_index(bind, "manufacturing_factories", "ix_manufacturing_factories_company_id", ["company_id"])
    if "manufacturing_production_lines" not in tables:
        op.create_table(
            "manufacturing_production_lines",
            sa.Column("factory_id", sa.String(36), nullable=False),
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("capacity_per_day", sa.Numeric(18, 4), nullable=True),
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('capacity_per_day IS NULL OR capacity_per_day >= 0', name="ck_mfg_line_capacity_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_line_company_factory", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "factory_id", "code", name="uq_mfg_line_company_factory_code"),
            sa.UniqueConstraint("company_id", "factory_id", "id", name="uq_mfg_line_company_factory_id"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_line_company_id"),
        )
    _ensure_index(bind, "manufacturing_production_lines", "ix_manufacturing_production_lines_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_production_lines", "ix_manufacturing_production_lines_factory_id", ["factory_id"])
    if "manufacturing_work_centers" not in tables:
        op.create_table(
            "manufacturing_work_centers",
            sa.Column("factory_id", sa.String(36), nullable=False),
            sa.Column("production_line_id", sa.String(36), nullable=True),
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("labor_rate_per_hour", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("machine_rate_per_hour", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("capacity_hours_per_day", sa.Numeric(10, 4), nullable=True),
            sa.Column("efficiency_percent", sa.Numeric(8, 4), server_default="100", nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('capacity_hours_per_day IS NULL OR capacity_hours_per_day >= 0', name="ck_mfg_work_center_capacity_nonnegative"),
            sa.CheckConstraint('efficiency_percent > 0 AND efficiency_percent <= 200', name="ck_mfg_work_center_efficiency_range"),
            sa.CheckConstraint('labor_rate_per_hour >= 0 AND machine_rate_per_hour >= 0', name="ck_mfg_work_center_rates_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_work_center_company_factory", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "factory_id", "production_line_id"], ["manufacturing_production_lines.company_id", "manufacturing_production_lines.factory_id", "manufacturing_production_lines.id"], name="fk_mfg_work_center_company_factory_line", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "code", name="uq_mfg_work_center_company_code"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_work_center_company_id"),
        )
    _ensure_index(bind, "manufacturing_work_centers", "ix_manufacturing_work_centers_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_work_centers", "ix_manufacturing_work_centers_factory_id", ["factory_id"])
    _ensure_index(bind, "manufacturing_work_centers", "ix_manufacturing_work_centers_production_line_id", ["production_line_id"])
    if "manufacturing_machines" not in tables:
        op.create_table(
            "manufacturing_machines",
            sa.Column("work_center_id", sa.String(36), nullable=False),
            sa.Column("fixed_asset_id", sa.String(36), nullable=True),
            sa.Column("code", sa.String(60), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("manufacturer", sa.String(160), nullable=True),
            sa.Column("model", sa.String(160), nullable=True),
            sa.Column("serial_number", sa.String(160), nullable=True),
            sa.Column("status", sa.String(20), server_default="active", nullable=False),
            sa.Column("hourly_cost_rate", sa.Numeric(18, 4), nullable=True),
            sa.Column("capacity_per_hour", sa.Numeric(18, 4), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('capacity_per_hour IS NULL OR capacity_per_hour >= 0', name="ck_mfg_machine_capacity_nonnegative"),
            sa.CheckConstraint('hourly_cost_rate IS NULL OR hourly_cost_rate >= 0', name="ck_mfg_machine_rate_nonnegative"),
            sa.CheckConstraint("status IN ('active','maintenance','broken','retired')", name="ck_mfg_machine_status"),
            sa.ForeignKeyConstraint(["company_id", "fixed_asset_id"], ["fixed_assets.company_id", "fixed_assets.id"], name="fk_mfg_machine_company_fixed_asset", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "work_center_id"], ["manufacturing_work_centers.company_id", "manufacturing_work_centers.id"], name="fk_mfg_machine_company_work_center", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "code", name="uq_mfg_machine_company_code"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_machine_company_id"),
            sa.UniqueConstraint("company_id", "work_center_id", "id", name="uq_mfg_machine_company_work_center_id"),
        )
    _ensure_index(bind, "manufacturing_machines", "ix_manufacturing_machines_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_machines", "ix_manufacturing_machines_fixed_asset_id", ["fixed_asset_id"])
    _ensure_index(bind, "manufacturing_machines", "ix_manufacturing_machines_status", ["status"])
    _ensure_index(bind, "manufacturing_machines", "ix_manufacturing_machines_work_center_id", ["work_center_id"])
    _ensure_unique_index(bind, "manufacturing_machines", "uq_mfg_machine_company_fixed_asset", ["company_id", "fixed_asset_id"], "fixed_asset_id IS NOT NULL")
    if "manufacturing_product_configs" not in tables:
        op.create_table(
            "manufacturing_product_configs",
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("procurement_type", sa.String(20), server_default="make", nullable=False),
            sa.Column("default_factory_id", sa.String(36), nullable=True),
            sa.Column("default_production_line_id", sa.String(36), nullable=True),
            sa.Column("default_warehouse_id", sa.String(36), nullable=True),
            sa.Column("lot_sizing_rule", sa.String(20), server_default="lot_for_lot", nullable=False),
            sa.Column("fixed_lot_size", sa.Numeric(18, 4), nullable=True),
            sa.Column("minimum_order_quantity", sa.Numeric(18, 4), nullable=True),
            sa.Column("maximum_order_quantity", sa.Numeric(18, 4), nullable=True),
            sa.Column("lead_time_days", sa.Integer(), server_default="0", nullable=False),
            sa.Column("safety_stock", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("default_scrap_percent", sa.Numeric(8, 4), server_default="0", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('(fixed_lot_size IS NULL OR fixed_lot_size > 0) AND (minimum_order_quantity IS NULL OR minimum_order_quantity >= 0) AND (maximum_order_quantity IS NULL OR maximum_order_quantity > 0) AND (minimum_order_quantity IS NULL OR maximum_order_quantity IS NULL OR maximum_order_quantity >= minimum_order_quantity)', name="ck_mfg_product_config_lot_ranges"),
            sa.CheckConstraint("lot_sizing_rule IN ('lot_for_lot','fixed','min_max')", name="ck_mfg_product_config_lot_sizing"),
            sa.CheckConstraint("procurement_type IN ('make','buy','make_or_buy')", name="ck_mfg_product_config_procurement_type"),
            sa.CheckConstraint('lead_time_days >= 0 AND safety_stock >= 0 AND default_scrap_percent >= 0 AND default_scrap_percent < 100', name="ck_mfg_product_config_ranges"),
            sa.ForeignKeyConstraint(["company_id", "default_factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_product_config_company_factory", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "default_factory_id", "default_production_line_id"], ["manufacturing_production_lines.company_id", "manufacturing_production_lines.factory_id", "manufacturing_production_lines.id"], name="fk_mfg_product_config_company_factory_line", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_product_config_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "default_warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_mfg_product_config_company_warehouse", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_product_config_company_id"),
            sa.UniqueConstraint("company_id", "item_id", name="uq_mfg_product_config_company_item"),
        )
    _ensure_index(bind, "manufacturing_product_configs", "ix_manufacturing_product_configs_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_product_configs", "ix_manufacturing_product_configs_default_factory_id", ["default_factory_id"])
    _ensure_index(bind, "manufacturing_product_configs", "ix_manufacturing_product_configs_default_production_line_id", ["default_production_line_id"])
    _ensure_index(bind, "manufacturing_product_configs", "ix_manufacturing_product_configs_default_warehouse_id", ["default_warehouse_id"])
    _ensure_index(bind, "manufacturing_product_configs", "ix_manufacturing_product_configs_item_id", ["item_id"])
    if "manufacturing_routings" not in tables:
        op.create_table(
            "manufacturing_routings",
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("factory_id", sa.String(36), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("status", sa.String(20), server_default="draft", nullable=False),
            sa.Column("effective_from", sa.Date(), nullable=False),
            sa.Column("effective_to", sa.Date(), nullable=True),
            sa.Column("batch_quantity", sa.Numeric(18, 4), server_default="1", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('batch_quantity > 0', name="ck_mfg_routing_batch_positive"),
            sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name="ck_mfg_routing_effective_range"),
            sa.CheckConstraint("status IN ('draft','active','obsolete')", name="ck_mfg_routing_status"),
            sa.CheckConstraint('version > 0', name="ck_mfg_routing_version_positive"),
            sa.ForeignKeyConstraint(["company_id", "factory_id"], ["manufacturing_factories.company_id", "manufacturing_factories.id"], name="fk_mfg_routing_company_factory", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_routing_company_item", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_routing_company_id"),
            sa.UniqueConstraint("company_id", "item_id", "id", name="uq_mfg_routing_company_item_id"),
            sa.UniqueConstraint("company_id", "item_id", "version", name="uq_mfg_routing_company_item_version"),
        )
    _ensure_index(bind, "manufacturing_routings", "ix_manufacturing_routings_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_routings", "ix_manufacturing_routings_factory_id", ["factory_id"])
    _ensure_index(bind, "manufacturing_routings", "ix_manufacturing_routings_item_id", ["item_id"])
    _ensure_index(bind, "manufacturing_routings", "ix_manufacturing_routings_status", ["status"])
    if "manufacturing_routing_operations" not in tables:
        op.create_table(
            "manufacturing_routing_operations",
            sa.Column("routing_id", sa.String(36), nullable=False),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("work_center_id", sa.String(36), nullable=False),
            sa.Column("machine_id", sa.String(36), nullable=True),
            sa.Column("setup_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("run_minutes_per_unit", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("queue_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("move_minutes", sa.Numeric(14, 4), server_default="0", nullable=False),
            sa.Column("labor_rate_per_hour", sa.Numeric(18, 4), nullable=True),
            sa.Column("machine_rate_per_hour", sa.Numeric(18, 4), nullable=True),
            sa.Column("is_quality_checkpoint", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('(labor_rate_per_hour IS NULL OR labor_rate_per_hour >= 0) AND (machine_rate_per_hour IS NULL OR machine_rate_per_hour >= 0)', name="ck_mfg_routing_operation_rates_nonnegative"),
            sa.CheckConstraint('sequence > 0', name="ck_mfg_routing_operation_sequence_positive"),
            sa.CheckConstraint('setup_minutes >= 0 AND run_minutes_per_unit >= 0 AND queue_minutes >= 0 AND move_minutes >= 0', name="ck_mfg_routing_operation_times_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "routing_id"], ["manufacturing_routings.company_id", "manufacturing_routings.id"], name="fk_mfg_routing_operation_company_routing", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "work_center_id", "machine_id"], ["manufacturing_machines.company_id", "manufacturing_machines.work_center_id", "manufacturing_machines.id"], name="fk_mfg_routing_operation_company_wc_machine", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "work_center_id"], ["manufacturing_work_centers.company_id", "manufacturing_work_centers.id"], name="fk_mfg_routing_operation_company_work_center", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_routing_operation_company_id"),
            sa.UniqueConstraint("company_id", "routing_id", "sequence", name="uq_mfg_routing_operation_sequence"),
        )
    _ensure_index(bind, "manufacturing_routing_operations", "ix_manufacturing_routing_operations_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_routing_operations", "ix_manufacturing_routing_operations_machine_id", ["machine_id"])
    _ensure_index(bind, "manufacturing_routing_operations", "ix_manufacturing_routing_operations_routing_id", ["routing_id"])
    _ensure_index(bind, "manufacturing_routing_operations", "ix_manufacturing_routing_operations_work_center_id", ["work_center_id"])
    if "manufacturing_boms" not in tables:
        op.create_table(
            "manufacturing_boms",
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("routing_id", sa.String(36), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(250), nullable=False),
            sa.Column("status", sa.String(20), server_default="draft", nullable=False),
            sa.Column("effective_from", sa.Date(), nullable=False),
            sa.Column("effective_to", sa.Date(), nullable=True),
            sa.Column("output_quantity", sa.Numeric(18, 4), server_default="1", nullable=False),
            sa.Column("output_unit", sa.String(30), nullable=False),
            sa.Column("scrap_percent", sa.Numeric(8, 4), server_default="0", nullable=False),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name="ck_mfg_bom_effective_range"),
            sa.CheckConstraint('output_quantity > 0', name="ck_mfg_bom_output_positive"),
            sa.CheckConstraint('scrap_percent >= 0 AND scrap_percent < 100', name="ck_mfg_bom_scrap_range"),
            sa.CheckConstraint("status IN ('draft','active','obsolete')", name="ck_mfg_bom_status"),
            sa.CheckConstraint('version > 0', name="ck_mfg_bom_version_positive"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_bom_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id", "routing_id"], ["manufacturing_routings.company_id", "manufacturing_routings.item_id", "manufacturing_routings.id"], name="fk_mfg_bom_company_item_routing", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_bom_company_id"),
            sa.UniqueConstraint("company_id", "item_id", "version", name="uq_mfg_bom_company_item_version"),
        )
    _ensure_index(bind, "manufacturing_boms", "ix_manufacturing_boms_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_boms", "ix_manufacturing_boms_item_id", ["item_id"])
    _ensure_index(bind, "manufacturing_boms", "ix_manufacturing_boms_routing_id", ["routing_id"])
    _ensure_index(bind, "manufacturing_boms", "ix_manufacturing_boms_status", ["status"])
    if "manufacturing_bom_lines" not in tables:
        op.create_table(
            "manufacturing_bom_lines",
            sa.Column("bom_id", sa.String(36), nullable=False),
            sa.Column("component_item_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("scrap_allowance_percent", sa.Numeric(10, 4), server_default="0", nullable=False),
            sa.Column("is_optional", sa.Boolean(), server_default="false", nullable=False),
            sa.Column("operation_sequence", sa.Integer(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('operation_sequence IS NULL OR operation_sequence > 0', name="ck_mfg_bom_line_operation_sequence_positive"),
            sa.CheckConstraint('quantity > 0', name="ck_mfg_bom_line_quantity_positive"),
            sa.CheckConstraint('scrap_allowance_percent >= 0', name="ck_mfg_bom_line_scrap_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "bom_id"], ["manufacturing_boms.company_id", "manufacturing_boms.id"], name="fk_mfg_bom_line_company_bom", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "component_item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_bom_line_company_component", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_bom_line_company_id"),
        )
    _ensure_index(bind, "manufacturing_bom_lines", "ix_manufacturing_bom_lines_bom_id", ["bom_id"])
    _ensure_index(bind, "manufacturing_bom_lines", "ix_manufacturing_bom_lines_company_id", ["company_id"])
    _ensure_index(bind, "manufacturing_bom_lines", "ix_manufacturing_bom_lines_component_item_id", ["component_item_id"])
    if "manufacturing_bom_alternatives" not in tables:
        op.create_table(
            "manufacturing_bom_alternatives",
            sa.Column("bom_line_id", sa.String(36), nullable=False),
            sa.Column("alternative_item_id", sa.String(36), nullable=False),
            sa.Column("priority", sa.Integer(), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=True),
            sa.Column("unit", sa.String(30), nullable=True),
            sa.Column("scrap_allowance_percent", sa.Numeric(10, 4), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint('priority > 0', name="ck_mfg_bom_alternative_priority_positive"),
            sa.CheckConstraint('(quantity IS NULL OR quantity > 0) AND (scrap_allowance_percent IS NULL OR scrap_allowance_percent >= 0)', name="ck_mfg_bom_alternative_ranges"),
            sa.ForeignKeyConstraint(["company_id", "alternative_item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_mfg_bom_alternative_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "bom_line_id"], ["manufacturing_bom_lines.company_id", "manufacturing_bom_lines.id"], name="fk_mfg_bom_alternative_company_line", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_mfg_bom_alternative_company_id"),
            sa.UniqueConstraint("company_id", "bom_line_id", "alternative_item_id", name="uq_mfg_bom_alternative_item"),
            sa.UniqueConstraint("company_id", "bom_line_id", "priority", name="uq_mfg_bom_alternative_priority"),
        )
    _ensure_index(bind, "manufacturing_bom_alternatives", "ix_manufacturing_bom_alternatives_alternative_item_id", ["alternative_item_id"])
    _ensure_index(bind, "manufacturing_bom_alternatives", "ix_manufacturing_bom_alternatives_bom_line_id", ["bom_line_id"])
    _ensure_index(bind, "manufacturing_bom_alternatives", "ix_manufacturing_bom_alternatives_company_id", ["company_id"])


def _set_role_check(bind, roles):
    if "company_memberships" not in _tables(bind):
        return
    check = f"role IN ({roles})"
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE company_memberships "
            "DROP CONSTRAINT IF EXISTS ck_company_membership_role")
        op.execute(
            "ALTER TABLE company_memberships "
            "ADD CONSTRAINT ck_company_membership_role "
            f"CHECK ({check})")
    else:
        with op.batch_alter_table("company_memberships") as batch:
            batch.drop_constraint(
                "ck_company_membership_role", type_="check")
            batch.create_check_constraint(
                "ck_company_membership_role", check)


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
    _create_new_tables(bind)
    _set_role_check(bind, _NEW_ROLES)
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    _set_role_check(bind, _OLD_ROLES)
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
