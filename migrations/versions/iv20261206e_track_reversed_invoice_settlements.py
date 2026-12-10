"""Track reversals of supplier invoice GRNI settlements."""
from alembic import op
import sqlalchemy as sa

revision = "iv20261206e"
down_revision = "iv20261206d"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("inventory_invoice_cost_settlements")}
    if "is_reversed" not in columns:
        op.add_column(
            "inventory_invoice_cost_settlements",
            sa.Column("is_reversed", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade():
    with op.batch_alter_table("inventory_invoice_cost_settlements") as batch_op:
        batch_op.drop_column("is_reversed")
