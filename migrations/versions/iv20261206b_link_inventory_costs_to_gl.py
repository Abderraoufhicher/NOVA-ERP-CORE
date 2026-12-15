"""Attach inventory valuation entries to draft general-ledger journals."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206b"
down_revision = "iv20261206a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("inventory_cost_transactions")}
    indexes = {i["name"] for i in inspector.get_indexes("inventory_cost_transactions")}
    add_journal = "journal_entry_id" not in columns
    add_status = "accounting_status" not in columns
    add_index = "ix_inventory_cost_transactions_journal_entry_id" not in indexes
    if add_journal or add_status or add_index:
        with op.batch_alter_table("inventory_cost_transactions") as batch_op:
            if add_journal:
                batch_op.add_column(sa.Column(
                    "journal_entry_id", sa.String(36),
                    sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT", name="fk_inventory_cost_tx_journal_entry"),
                    nullable=True,
                ))
            if add_status:
                batch_op.add_column(sa.Column(
                    "accounting_status", sa.String(24), nullable=False,
                    server_default="pending_period",
                ))
            if add_index:
                batch_op.create_index(
                    "ix_inventory_cost_transactions_journal_entry_id",
                    ["journal_entry_id"],
                )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("inventory_cost_transactions")}
    indexes = {i["name"] for i in inspector.get_indexes("inventory_cost_transactions")}
    with op.batch_alter_table("inventory_cost_transactions") as batch_op:
        if "ix_inventory_cost_transactions_journal_entry_id" in indexes:
            batch_op.drop_index("ix_inventory_cost_transactions_journal_entry_id")
        if "accounting_status" in columns:
            batch_op.drop_column("accounting_status")
        if "journal_entry_id" in columns:
            batch_op.drop_column("journal_entry_id")
