"""Ensure warehouse composite tenant key exists for receipt references."""
from alembic import op
import sqlalchemy as sa

revision = "inv20261215a"
down_revision = "nvs20261214c"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    if "inventory_warehouses" not in sa.inspect(bind).get_table_names():
        return
    unique_sets = {
        tuple(item.get("column_names") or ())
        for item in sa.inspect(bind).get_unique_constraints("inventory_warehouses")
    }
    if ("company_id", "id") in unique_sets:
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("inventory_warehouses") as batch:
            batch.create_unique_constraint(
                "uq_inventory_warehouse_company_id", ["company_id", "id"]
            )
    else:
        op.create_unique_constraint(
            "uq_inventory_warehouse_company_id",
            "inventory_warehouses",
            ["company_id", "id"],
        )

def downgrade():
    # Keep this tenant key because manual receipt tables reference it.
    pass
