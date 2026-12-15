"""Persist receipt-level cost allocations used when clearing GRNI."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206d"
down_revision = "iv20261206c"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("inventory_invoice_cost_settlements")}
    if "receipt_cost_allocations" not in columns:
        op.add_column(
            "inventory_invoice_cost_settlements",
            sa.Column("receipt_cost_allocations", sa.JSON(), nullable=True),
        )


def downgrade():
    with op.batch_alter_table("inventory_invoice_cost_settlements") as batch_op:
        batch_op.drop_column("receipt_cost_allocations")
