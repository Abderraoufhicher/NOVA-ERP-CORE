"""Persist source currency and applied FX rates for inventory cost audit.

Legacy cost transactions are intentionally left NULL: their exact original
receipt rate cannot be reconstructed reliably from rounded base-currency WAC.
"""
from alembic import op
import sqlalchemy as sa


revision = "ivfx20261210a"
down_revision = "mrg20261210c"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "inventory_cost_transactions" not in sa.inspect(bind).get_table_names():
        raise RuntimeError("Inventory cost transactions must exist before adding source FX audit fields")
    columns = {column["name"] for column in sa.inspect(bind).get_columns("inventory_cost_transactions")}
    if "source_currency" not in columns:
        op.add_column(
            "inventory_cost_transactions",
            sa.Column("source_currency", sa.String(length=3), nullable=True),
        )
    if "exchange_rate" not in columns:
        op.add_column(
            "inventory_cost_transactions",
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=True),
        )
    constraints = {
        constraint.get("name")
        for constraint in sa.inspect(bind).get_check_constraints("inventory_cost_transactions")
    }
    if "ck_inventory_cost_source_fx_pair" not in constraints:
        with op.batch_alter_table("inventory_cost_transactions") as batch_op:
            batch_op.create_check_constraint(
                "ck_inventory_cost_source_fx_pair",
                "(source_currency IS NULL AND exchange_rate IS NULL) OR "
                "(source_currency IS NOT NULL AND length(source_currency) = 3 "
                "AND exchange_rate IS NOT NULL AND exchange_rate > 0)",
            )


def downgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("inventory_cost_transactions")}
    constraints = {
        constraint.get("name")
        for constraint in sa.inspect(bind).get_check_constraints("inventory_cost_transactions")
    }
    with op.batch_alter_table("inventory_cost_transactions") as batch_op:
        if "ck_inventory_cost_source_fx_pair" in constraints:
            batch_op.drop_constraint("ck_inventory_cost_source_fx_pair", type_="check")
        if "exchange_rate" in columns:
            batch_op.drop_column("exchange_rate")
        if "source_currency" in columns:
            batch_op.drop_column("source_currency")
