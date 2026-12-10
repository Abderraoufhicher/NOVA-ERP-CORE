"""Add immutable audit records for historical WAC tax replay."""
from alembic import op
import sqlalchemy as sa

revision = "wac20261206a"
down_revision = "txiv20261206f"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "inventory_wac_replay_adjustments" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "inventory_wac_replay_adjustments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_line_id", sa.String(36), sa.ForeignKey("accounts_invoice_lines.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("tax_amount_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("inventory_delta_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("cogs_delta_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("adjustment_expense_delta_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("adjustment_income_delta_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("transfer_net_delta_base", sa.Numeric(20, 4), nullable=False),
        sa.Column("source_receipt_cost_allocations", sa.JSON(), nullable=False),
        sa.Column("warehouse_deltas", sa.JSON(), nullable=False),
        sa.Column("replay_snapshot", sa.JSON(), nullable=False),
        sa.Column("journal_entry_id", sa.String(36), sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("tax_amount_base > 0", name="ck_inventory_wac_replay_tax_positive"),
        sa.CheckConstraint("transfer_net_delta_base = 0", name="ck_inventory_wac_replay_transfer_neutral"),
        sa.CheckConstraint(
            "inventory_delta_base + cogs_delta_base + adjustment_expense_delta_base - adjustment_income_delta_base = tax_amount_base",
            name="ck_inventory_wac_replay_tax_reconciled",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "item_id"],
            ["inventory_items.company_id", "inventory_items.id"],
            name="fk_inventory_wac_replay_company_item",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "invoice_line_id",
            name="uq_inventory_wac_replay_invoice_line",
        ),
    )
    op.create_index("ix_inventory_wac_replay_adjustments_company_id", "inventory_wac_replay_adjustments", ["company_id"])
    op.create_index("ix_inventory_wac_replay_adjustments_item_id", "inventory_wac_replay_adjustments", ["item_id"])
    op.create_index("ix_inventory_wac_replay_adjustments_journal_entry_id", "inventory_wac_replay_adjustments", ["journal_entry_id"])
    op.create_index("ix_inventory_wac_replay_company_invoice", "inventory_wac_replay_adjustments", ["company_id", "invoice_id"])


def downgrade():
    bind = op.get_bind()
    if "inventory_wac_replay_adjustments" in sa.inspect(bind).get_table_names():
        op.drop_table("inventory_wac_replay_adjustments")
