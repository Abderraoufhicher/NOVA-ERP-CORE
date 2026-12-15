"""Add receiving quality inspections and supplier return tracking.

Revision ID: rqi20261215a
Revises: sdoc20261215a
"""
from alembic import op
import sqlalchemy as sa

revision = "rqi20261215a"
down_revision = "sdoc20261215a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "procurement_receipt_inspections",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("supplier_id", sa.String(length=36), nullable=False),
        sa.Column("purchase_order_type", sa.String(length=12), nullable=False),
        sa.Column("purchase_order_id", sa.String(length=36), nullable=False),
        sa.Column("purchase_order_item_id", sa.String(length=36), nullable=False),
        sa.Column("inventory_receipt_id", sa.String(length=36), nullable=True),
        sa.Column("manual_receipt_id", sa.String(length=36), nullable=True),
        sa.Column("receipt_number", sa.String(length=80), nullable=False),
        sa.Column("item_id", sa.String(length=36), nullable=False),
        sa.Column("delivered_quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("accepted_quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("rejected_quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("return_status", sa.String(length=40), nullable=False, server_default="not_required"),
        sa.Column("inspected_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("inspected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status_updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_reference", sa.String(length=120), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("company_id", "id", name="uq_proc_receipt_inspection_company_id"),
        sa.UniqueConstraint("company_id", "inventory_receipt_id", "purchase_order_item_id", name="uq_proc_receipt_inspection_inventory_receipt_line"),
        sa.UniqueConstraint("company_id", "manual_receipt_id", "purchase_order_item_id", name="uq_proc_receipt_inspection_manual_receipt_line"),
        sa.ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_proc_receipt_inspection_company_supplier",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_proc_receipt_inspection_company_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "inventory_receipt_id"],
            ["inventory_receipts.company_id", "inventory_receipts.id"],
            name="fk_proc_receipt_inspection_inventory_receipt",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "manual_receipt_id"],
            ["manual_inventory_receipts.company_id", "manual_inventory_receipts.id"],
            name="fk_proc_receipt_inspection_manual_receipt",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(inventory_receipt_id IS NOT NULL AND manual_receipt_id IS NULL) OR "
            "(inventory_receipt_id IS NULL AND manual_receipt_id IS NOT NULL)",
            name="ck_proc_receipt_inspection_single_receipt_source",
        ),
        sa.CheckConstraint(
            "delivered_quantity > 0 AND accepted_quantity >= 0 AND rejected_quantity >= 0 "
            "AND accepted_quantity + rejected_quantity = delivered_quantity",
            name="ck_proc_receipt_inspection_quantity_reconciliation",
        ),
        sa.CheckConstraint(
            "rejected_quantity = 0 OR "
            "(rejection_reason IS NOT NULL AND length(trim(rejection_reason)) >= 3)",
            name="ck_proc_receipt_inspection_rejection_reason",
        ),
        sa.CheckConstraint("purchase_order_type IN ('rfq','manual')", name="ck_proc_receipt_inspection_po_type"),
        sa.CheckConstraint(
            "return_status IN ('not_required','awaiting_supplier_collection','collected','resolved')",
            name="ck_proc_receipt_inspection_return_status",
        ),
        sa.CheckConstraint(
            "(rejected_quantity = 0 AND return_status = 'not_required') OR "
            "(rejected_quantity > 0 AND return_status <> 'not_required')",
            name="ck_proc_receipt_inspection_return_consistency",
        ),
    )

    indexes = (
        ("ix_procurement_receipt_inspections_company_id", ["company_id"]),
        ("ix_procurement_receipt_inspections_supplier_id", ["supplier_id"]),
        ("ix_procurement_receipt_inspections_purchase_order_id", ["purchase_order_id"]),
        ("ix_procurement_receipt_inspections_purchase_order_item_id", ["purchase_order_item_id"]),
        ("ix_procurement_receipt_inspections_item_id", ["item_id"]),
        ("ix_proc_receipt_inspection_company_supplier_status", ["company_id", "supplier_id", "return_status"]),
        ("ix_proc_receipt_inspection_company_receipt", ["company_id", "inventory_receipt_id", "manual_receipt_id"]),
    )
    for name, columns in indexes:
        op.create_index(name, "procurement_receipt_inspections", columns)

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE procurement_receipt_inspections ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE procurement_receipt_inspections FORCE ROW LEVEL SECURITY")
        op.execute("""
            CREATE POLICY procurement_receipt_inspections_tenant_isolation
            ON procurement_receipt_inspections
            USING (company_id = NULLIF(current_setting('app.company_id', true), ''))
            WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), ''))
        """)


def downgrade():
    for name in (
        "ix_proc_receipt_inspection_company_receipt",
        "ix_proc_receipt_inspection_company_supplier_status",
        "ix_procurement_receipt_inspections_item_id",
        "ix_procurement_receipt_inspections_purchase_order_item_id",
        "ix_procurement_receipt_inspections_purchase_order_id",
        "ix_procurement_receipt_inspections_supplier_id",
        "ix_procurement_receipt_inspections_company_id",
    ):
        op.drop_index(name, table_name="procurement_receipt_inspections")
    op.drop_table("procurement_receipt_inspections")
