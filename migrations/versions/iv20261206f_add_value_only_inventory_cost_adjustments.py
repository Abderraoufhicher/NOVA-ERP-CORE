"""Add immutable value-only inventory cost capitalization adjustments."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206f"
down_revision = "iv20261206e"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "inventory_cost_adjustments" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "inventory_cost_adjustments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id"), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_line_id", sa.String(36), sa.ForeignKey("accounts_invoice_lines.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("quantity_basis", sa.Numeric(18, 4), nullable=False),
        sa.Column("amount_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("unit_cost_increase", sa.Numeric(20, 8), nullable=False),
        sa.Column("source_receipt_cost_allocations", sa.JSON(), nullable=False),
        sa.Column("journal_entry_id", sa.String(36), sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity_basis > 0", name="ck_inventory_cost_adjustment_quantity_positive"),
        sa.CheckConstraint("amount_base > 0 AND unit_cost_increase >= 0", name="ck_inventory_cost_adjustment_amount_positive"),
        sa.ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_cost_adjustment_company_item",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "invoice_line_id", "warehouse_id",
            name="uq_inventory_cost_adjustment_invoice_line_warehouse",
        ),
    )
    op.create_index("ix_inventory_cost_adjustments_company_id", "inventory_cost_adjustments", ["company_id"])
    op.create_index("ix_inventory_cost_adjustments_warehouse_id", "inventory_cost_adjustments", ["warehouse_id"])
    op.create_index("ix_inventory_cost_adjustments_item_id", "inventory_cost_adjustments", ["item_id"])
    op.create_index("ix_inventory_cost_adjustments_journal_entry_id", "inventory_cost_adjustments", ["journal_entry_id"])
    op.create_index("ix_inventory_cost_adjustment_company_invoice", "inventory_cost_adjustments", ["company_id", "invoice_id"])


def downgrade():
    bind = op.get_bind()
    if "inventory_cost_adjustments" in sa.inspect(bind).get_table_names():
        op.drop_table("inventory_cost_adjustments")
