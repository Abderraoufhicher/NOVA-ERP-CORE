"""Track manual receipt lines and supplier-invoice GRNI settlements."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206c"
down_revision = "iv20261206b"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    movement_columns = {c["name"] for c in sa.inspect(bind).get_columns("inventory_movements")}
    if "source_receipt_line_id" not in movement_columns:
        op.add_column("inventory_movements", sa.Column("source_receipt_line_id", sa.String(36), nullable=True))
        op.create_index("ix_inventory_movements_source_receipt_line_id", "inventory_movements", ["source_receipt_line_id"])

    tables = set(sa.inspect(bind).get_table_names())
    if "inventory_invoice_cost_settlements" not in tables:
        op.create_table(
            "inventory_invoice_cost_settlements",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("invoice_id", sa.String(36), nullable=False),
            sa.Column("invoice_line_id", sa.String(36), sa.ForeignKey("accounts_invoice_lines.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("po_line_id", sa.String(36), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False),
            sa.Column("grni_amount_base", sa.Numeric(20, 4), nullable=False),
            sa.Column("invoice_amount_base", sa.Numeric(20, 4), nullable=False),
            sa.Column("price_variance_base", sa.Numeric(20, 4), nullable=False),
            sa.Column("journal_entry_id", sa.String(36), sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "invoice_line_id", name="uq_inventory_invoice_settlement_line"),
            sa.CheckConstraint("quantity > 0", name="ck_inventory_invoice_settlement_quantity_positive"),
            sa.CheckConstraint("grni_amount_base >= 0 AND invoice_amount_base >= 0", name="ck_inventory_invoice_settlement_amounts_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "invoice_id"], ["accounts_invoices.company_id", "accounts_invoices.id"], name="fk_inventory_invoice_settlement_company_invoice", ondelete="RESTRICT"),
        )
        op.create_index("ix_inventory_invoice_cost_settlements_company_id", "inventory_invoice_cost_settlements", ["company_id"])
        op.create_index("ix_inventory_invoice_cost_settlements_invoice_id", "inventory_invoice_cost_settlements", ["invoice_id"])
        op.create_index("ix_inventory_invoice_cost_settlements_journal_entry_id", "inventory_invoice_cost_settlements", ["journal_entry_id"])
        op.create_index("ix_inventory_invoice_settlement_po_line", "inventory_invoice_cost_settlements", ["company_id", "po_line_id"])


def downgrade():
    op.drop_table("inventory_invoice_cost_settlements")
    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.drop_index("ix_inventory_movements_source_receipt_line_id")
        batch_op.drop_column("source_receipt_line_id")
