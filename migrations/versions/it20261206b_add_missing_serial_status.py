"""Allow physical inventory counts to record missing serialized units."""

from alembic import op
import sqlalchemy as sa

revision = "it20261206b"
down_revision = "it20261206a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    checks = {
        row.get("name")
        for row in sa.inspect(bind).get_check_constraints("inventory_serials")
    }
    with op.batch_alter_table("inventory_serials") as batch_op:
        if "ck_inventory_serial_status" in checks:
            batch_op.drop_constraint("ck_inventory_serial_status", type_="check")
        batch_op.create_check_constraint(
            "ck_inventory_serial_status",
            "status IN ('in_stock', 'reserved', 'issued', 'returned', 'missing')",
        )


def downgrade():
    bind = op.get_bind()
    missing_count = bind.execute(
        sa.text("SELECT count(*) FROM inventory_serials WHERE status = 'missing'")
    ).scalar_one()
    if missing_count:
        raise RuntimeError(
            "Cannot remove the missing serial status while missing serial records exist. "
            "Reconcile or export those records before retrying."
        )
    checks = {
        row.get("name")
        for row in sa.inspect(bind).get_check_constraints("inventory_serials")
    }
    with op.batch_alter_table("inventory_serials") as batch_op:
        if "ck_inventory_serial_status" in checks:
            batch_op.drop_constraint("ck_inventory_serial_status", type_="check")
        batch_op.create_check_constraint(
            "ck_inventory_serial_status",
            "status IN ('in_stock', 'reserved', 'issued', 'returned')",
        )
