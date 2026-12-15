"""Ensure warehouse composite tenant key exists for receipt references."""
from alembic import op
import sqlalchemy as sa

revision = "inv20261215a"
down_revision = "nvs20261214c"
branch_labels = None
depends_on = None

def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, name in (
        ("inventory_warehouses", "uq_inventory_warehouse_company_id"),
        ("inventory_items", "uq_inventory_item_company_id"),
    ):
        if table not in tables:
            continue
        unique_sets = {
            tuple(item.get("column_names") or ())
            for item in sa.inspect(bind).get_unique_constraints(table)
        }
        if ("company_id", "id") in unique_sets:
            continue
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(table) as batch:
                batch.create_unique_constraint(name, ["company_id", "id"])
        else:
            op.create_unique_constraint(name, table, ["company_id", "id"])

def downgrade():
    # Keep this tenant key because manual receipt tables reference it.
    pass
