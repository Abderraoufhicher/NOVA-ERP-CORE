"""Add an explicit base-only mode for foreign-currency bank valuation lines.

The default remains ordinary transaction-currency journal behavior. This migration
only enables the storage invariant; valuation workflows are introduced separately.
"""
from alembic import op
import sqlalchemy as sa

revision = "fxr20261209a"
down_revision = "wac20261206a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("ledger_journal_lines") as batch:
        batch.add_column(
            sa.Column(
                "is_base_only_valuation",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.drop_constraint("ck_ledger_line_one_side", type_="check")
        batch.create_check_constraint(
            "ck_ledger_line_transaction_side_mode",
            "(is_base_only_valuation = true AND debit = 0 AND credit = 0) OR "
            "(is_base_only_valuation = false AND "
            "((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)))",
        )


def downgrade():
    # Refuse to discard valuation-only lines silently.
    bind = op.get_bind()
    count = bind.execute(
        sa.text(
            "SELECT count(*) FROM ledger_journal_lines "
            "WHERE is_base_only_valuation = true"
        )
    ).scalar_one()
    if count:
        raise RuntimeError(
            "Cannot downgrade while base-only valuation journal lines exist; "
            "reverse/remove those controlled entries first."
        )
    with op.batch_alter_table("ledger_journal_lines") as batch:
        batch.drop_constraint("ck_ledger_line_transaction_side_mode", type_="check")
        batch.create_check_constraint(
            "ck_ledger_line_one_side",
            "(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)",
        )
        batch.drop_column("is_base_only_valuation")
