"""Enterprise batch 6: quality management.

Additive only, on head ent20261213e:

1. New tenant tables ``quality_inspections``, ``quality_ncrs``,
   ``quality_capa_actions``, ``quality_certificates`` and
   ``inventory_quality_holds`` (quarantine holds over posted stock),
   each with composite tenant foreign keys and the fail-closed
   tenant_isolation RLS policy.
2. ``supplier_evaluation_criteria.source`` check widened to allow
   ``quality`` (computed passed/total inspection feed, batch 6).

Inspector-guarded so a create_all() dev database upgrades cleanly.
Downgrade drops the new tables (export inspection/NCR/hold history
first; that history is destroyed) and narrows the criterion source
check back -- which fails if quality-source criteria exist, by
design, rather than silently rewriting them.
"""

from alembic import op
import sqlalchemy as sa


revision = "ent20261213f"
down_revision = "ent20261213e"
branch_labels = None
depends_on = None

NEW_TABLES = (
    "quality_inspections",
    "quality_ncrs",
    "quality_capa_actions",
    "quality_certificates",
    "inventory_quality_holds",
)
_FAIL_CLOSED = (
    '("company_id"::text = nullif(current_setting(\'app.company_id\', true), \'\')) '
    "OR (current_setting('app.platform_access', true) = 'on')"
)


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _ensure_index(bind, table, name, columns):
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def _create_new_tables(bind):
    tables = _tables(bind)
    if "quality_inspections" not in tables:
        op.create_table(
            "quality_inspections",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("inspection_number", sa.String(60), nullable=False),
            sa.Column("inspection_type", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), server_default="draft", nullable=False),
            sa.Column("supplier_id", sa.String(36), nullable=True),
            sa.Column("purchase_order_id", sa.String(36), nullable=True),
            sa.Column("manual_purchase_order_id", sa.String(36), nullable=True),
            sa.Column("receipt_id", sa.String(36), nullable=True),
            sa.Column("manual_receipt_id", sa.String(36), nullable=True),
            sa.Column("item_id", sa.String(36), nullable=True),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("warehouse_id", sa.String(36), nullable=True),
            sa.Column("bin_id", sa.String(36), nullable=True),
            sa.Column("inspector_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("inspected_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("checklist_results", sa.JSON(), nullable=False),
            sa.Column("inspected_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("accepted_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("rejected_quantity", sa.Numeric(18, 4), server_default="0", nullable=False),
            sa.Column("unit", sa.String(30), nullable=True),
            sa.Column("disposition", sa.String(20), nullable=True),
            sa.Column("disposition_notes", sa.Text(), nullable=True),
            sa.Column("disposition_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("disposition_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "purchase_order_id"], ["procurement_purchase_orders.company_id", "procurement_purchase_orders.id"], name="fk_quality_inspection_company_po", ondelete="RESTRICT"),
            sa.CheckConstraint("inspection_type IN ('goods_receipt','supplier','product','service')", name="ck_quality_inspection_type"),
            sa.UniqueConstraint("company_id", "id", name="uq_quality_inspection_company_id"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_quality_inspection_company_supplier", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "manual_purchase_order_id"], ["procurement_manual_purchase_orders.company_id", "procurement_manual_purchase_orders.id"], name="fk_quality_inspection_company_manual_po", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "receipt_id"], ["inventory_receipts.company_id", "inventory_receipts.id"], name="fk_quality_inspection_company_receipt", ondelete="RESTRICT"),
            sa.CheckConstraint("receipt_id IS NULL OR manual_receipt_id IS NULL", name="ck_quality_inspection_single_receipt"),
            sa.ForeignKeyConstraint(["company_id", "manual_receipt_id"], ["manual_inventory_receipts.company_id", "manual_inventory_receipts.id"], name="fk_quality_inspection_company_manual_receipt", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_quality_inspection_company_item", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('draft','passed','failed','conditional')", name="ck_quality_inspection_status"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_quality_inspection_company_project", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "inspection_number", name="uq_quality_inspection_company_number"),
            sa.CheckConstraint("disposition IS NULL OR disposition IN ('accept','reject','return','rework','use_as_is')", name="ck_quality_inspection_disposition"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_quality_inspection_company_warehouse", ondelete="RESTRICT"),
            sa.CheckConstraint("inspected_quantity >= 0 AND accepted_quantity >= 0 AND rejected_quantity >= 0", name="ck_quality_inspection_quantities"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id", "bin_id"], ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"], name="fk_quality_inspection_company_warehouse_bin", ondelete="RESTRICT"),
            sa.CheckConstraint("purchase_order_id IS NULL OR manual_purchase_order_id IS NULL", name="ck_quality_inspection_single_po"),
        )
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_bin_id", ["bin_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_company_id", ["company_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_inspection_type", ["inspection_type"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_item_id", ["item_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_manual_purchase_order_id", ["manual_purchase_order_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_manual_receipt_id", ["manual_receipt_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_project_id", ["project_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_purchase_order_id", ["purchase_order_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_receipt_id", ["receipt_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_status", ["status"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_supplier_id", ["supplier_id"])
    _ensure_index(bind, "quality_inspections", "ix_quality_inspections_warehouse_id", ["warehouse_id"])
    if "quality_ncrs" not in tables:
        op.create_table(
            "quality_ncrs",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("ncr_number", sa.String(60), nullable=False),
            sa.Column("inspection_id", sa.String(36), nullable=True),
            sa.Column("supplier_id", sa.String(36), nullable=True),
            sa.Column("project_id", sa.String(36), nullable=True),
            sa.Column("severity", sa.String(20), server_default="major", nullable=False),
            sa.Column("status", sa.String(20), server_default="open", nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("root_cause", sa.Text(), nullable=True),
            sa.Column("containment_action", sa.Text(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('open','in_progress','closed')", name="ck_quality_ncr_status"),
            sa.ForeignKeyConstraint(["company_id", "project_id"], ["projects.company_id", "projects.id"], name="fk_quality_ncr_company_project", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_quality_ncr_company_supplier", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "ncr_number", name="uq_quality_ncr_company_number"),
            sa.ForeignKeyConstraint(["company_id", "inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_quality_ncr_company_inspection", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_quality_ncr_company_id"),
            sa.CheckConstraint("severity IN ('minor','major','critical')", name="ck_quality_ncr_severity"),
        )
    _ensure_index(bind, "quality_ncrs", "ix_quality_ncrs_company_id", ["company_id"])
    _ensure_index(bind, "quality_ncrs", "ix_quality_ncrs_inspection_id", ["inspection_id"])
    _ensure_index(bind, "quality_ncrs", "ix_quality_ncrs_project_id", ["project_id"])
    _ensure_index(bind, "quality_ncrs", "ix_quality_ncrs_status", ["status"])
    _ensure_index(bind, "quality_ncrs", "ix_quality_ncrs_supplier_id", ["supplier_id"])
    if "quality_capa_actions" not in tables:
        op.create_table(
            "quality_capa_actions",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("ncr_id", sa.String(36), nullable=False),
            sa.Column("action_type", sa.String(20), server_default="corrective", nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("due_date", sa.Date(), nullable=True),
            sa.Column("status", sa.String(20), server_default="open", nullable=False),
            sa.Column("completion_notes", sa.Text(), nullable=True),
            sa.Column("completed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("status IN ('open','in_progress','completed','cancelled')", name="ck_quality_capa_action_status"),
            sa.CheckConstraint("action_type IN ('corrective','preventive')", name="ck_quality_capa_action_type"),
            sa.ForeignKeyConstraint(["company_id", "ncr_id"], ["quality_ncrs.company_id", "quality_ncrs.id"], name="fk_quality_capa_company_ncr", ondelete="CASCADE"),
            sa.UniqueConstraint("company_id", "id", name="uq_quality_capa_action_company_id"),
        )
    _ensure_index(bind, "quality_capa_actions", "ix_quality_capa_actions_company_id", ["company_id"])
    _ensure_index(bind, "quality_capa_actions", "ix_quality_capa_actions_ncr_id", ["ncr_id"])
    _ensure_index(bind, "quality_capa_actions", "ix_quality_capa_actions_status", ["status"])
    if "quality_certificates" not in tables:
        op.create_table(
            "quality_certificates",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("kind", sa.String(20), server_default="certificate", nullable=False),
            sa.Column("certificate_type", sa.String(80), nullable=True),
            sa.Column("title", sa.String(250), nullable=False),
            sa.Column("reference", sa.String(1000), nullable=False),
            sa.Column("issuer", sa.String(250), nullable=True),
            sa.Column("issued_date", sa.Date(), nullable=True),
            sa.Column("expiry_date", sa.Date(), nullable=True),
            sa.Column("inspection_id", sa.String(36), nullable=True),
            sa.Column("ncr_id", sa.String(36), nullable=True),
            sa.Column("supplier_id", sa.String(36), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("expiry_date IS NULL OR issued_date IS NULL OR expiry_date >= issued_date", name="ck_quality_certificate_dates"),
            sa.ForeignKeyConstraint(["company_id", "ncr_id"], ["quality_ncrs.company_id", "quality_ncrs.id"], name="fk_quality_certificate_company_ncr", ondelete="RESTRICT"),
            sa.CheckConstraint("kind IN ('certificate','attachment')", name="ck_quality_certificate_kind"),
            sa.ForeignKeyConstraint(["company_id", "inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_quality_certificate_company_inspection", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_quality_certificate_company_id"),
            sa.ForeignKeyConstraint(["company_id", "supplier_id"], ["procurement_suppliers.company_id", "procurement_suppliers.id"], name="fk_quality_certificate_company_supplier", ondelete="RESTRICT"),
        )
    _ensure_index(bind, "quality_certificates", "ix_quality_certificates_company_id", ["company_id"])
    _ensure_index(bind, "quality_certificates", "ix_quality_certificates_inspection_id", ["inspection_id"])
    _ensure_index(bind, "quality_certificates", "ix_quality_certificates_ncr_id", ["ncr_id"])
    _ensure_index(bind, "quality_certificates", "ix_quality_certificates_supplier_id", ["supplier_id"])
    if "inventory_quality_holds" not in tables:
        op.create_table(
            "inventory_quality_holds",
            sa.Column("id", sa.String(36), primary_key=True, nullable=False),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("inspection_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("warehouse_id", sa.String(36), nullable=False),
            sa.Column("bin_id", sa.String(36), nullable=True),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("status", sa.String(20), server_default="active", nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("released_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("release_reason", sa.Text(), nullable=True),
            sa.Column("return_movement_id", sa.String(36), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["company_id", "inspection_id"], ["quality_inspections.company_id", "quality_inspections.id"], name="fk_quality_hold_company_inspection", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "return_movement_id"], ["inventory_movements.company_id", "inventory_movements.id"], name="fk_quality_hold_company_return_movement", ondelete="RESTRICT"),
            sa.UniqueConstraint("company_id", "id", name="uq_inventory_quality_hold_company_id"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id"], ["inventory_warehouses.company_id", "inventory_warehouses.id"], name="fk_quality_hold_company_warehouse", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_quality_hold_company_item", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('active','released','returned')", name="ck_inventory_quality_hold_status"),
            sa.ForeignKeyConstraint(["company_id", "warehouse_id", "bin_id"], ["inventory_bins.company_id", "inventory_bins.warehouse_id", "inventory_bins.id"], name="fk_quality_hold_company_warehouse_bin", ondelete="RESTRICT"),
            sa.CheckConstraint("quantity > 0", name="ck_inventory_quality_hold_quantity"),
        )
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_bin_id", ["bin_id"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_company_id", ["company_id"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_inspection_id", ["inspection_id"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_item_id", ["item_id"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_return_movement_id", ["return_movement_id"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_status", ["status"])
    _ensure_index(bind, "inventory_quality_holds", "ix_inventory_quality_holds_warehouse_id", ["warehouse_id"])


def _widen_criterion_source(bind, sources):
    if "supplier_evaluation_criteria" not in _tables(bind):
        return
    check = f"source IN ({sources})"
    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE supplier_evaluation_criteria "
            "DROP CONSTRAINT IF EXISTS ck_supplier_eval_criterion_source")
        op.execute(
            "ALTER TABLE supplier_evaluation_criteria "
            "ADD CONSTRAINT ck_supplier_eval_criterion_source "
            f"CHECK ({check})")
    else:
        with op.batch_alter_table("supplier_evaluation_criteria") as batch:
            batch.drop_constraint(
                "ck_supplier_eval_criterion_source", type_="check")
            batch.create_check_constraint(
                "ck_supplier_eval_criterion_source", check)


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
    _widen_criterion_source(bind, "'manual', 'delivery', 'quality'")
    _install_rls(bind)


def downgrade():
    bind = op.get_bind()
    _widen_criterion_source(bind, "'manual', 'delivery'")
    for table in reversed(NEW_TABLES):
        if table in _tables(bind):
            op.drop_table(table)
