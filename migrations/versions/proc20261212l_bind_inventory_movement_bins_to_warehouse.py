"""Bind inventory movement bins to the movement's exact warehouse."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212l"
down_revision = "proc20261212k"
branch_labels = None
depends_on = None


def _foreign_keys(bind, table):
    return {item.get("name"): item for item in sa.inspect(bind).get_foreign_keys(table)}


def _uniques(bind, table):
    return {item.get("name") for item in sa.inspect(bind).get_unique_constraints(table)}


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {"inventory_movements", "inventory_bins", "inventory_warehouses"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Inventory movement/bin migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    invalid = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM inventory_movements movement
        LEFT JOIN inventory_warehouses warehouse
          ON warehouse.id = movement.warehouse_id
        LEFT JOIN inventory_bins bin
          ON bin.id = movement.bin_id
        WHERE movement.bin_id IS NOT NULL
          AND (
            warehouse.id IS NULL OR bin.id IS NULL
            OR warehouse.company_id <> movement.company_id
            OR bin.company_id <> movement.company_id
            OR bin.warehouse_id <> movement.warehouse_id
          )
    """)).scalar_one() or 0)
    if invalid:
        raise RuntimeError(
            f"Inventory movement/bin migration blocked: {invalid} movement(s) "
            "reference a bin outside their exact company/warehouse. Correct the "
            "records explicitly before retrying; no records were reassigned."
        )

    if "uq_inventory_bin_company_warehouse_id" not in _uniques(bind, "inventory_bins"):
        op.create_unique_constraint(
            "uq_inventory_bin_company_warehouse_id", "inventory_bins",
            ["company_id", "warehouse_id", "id"],
        )

    existing = _foreign_keys(bind, "inventory_movements")
    if "fk_inventory_movement_company_bin" in existing:
        op.drop_constraint(
            "fk_inventory_movement_company_bin", "inventory_movements",
            type_="foreignkey",
        )
    if "fk_inventory_movement_company_warehouse_bin" not in existing:
        op.create_foreign_key(
            "fk_inventory_movement_company_warehouse_bin",
            "inventory_movements", "inventory_bins",
            ["company_id", "warehouse_id", "bin_id"],
            ["company_id", "warehouse_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "inventory_movements" not in tables:
        return
    existing = _foreign_keys(bind, "inventory_movements")
    if "fk_inventory_movement_company_warehouse_bin" in existing:
        op.drop_constraint(
            "fk_inventory_movement_company_warehouse_bin",
            "inventory_movements", type_="foreignkey",
        )
    if "fk_inventory_movement_company_bin" not in _foreign_keys(bind, "inventory_movements"):
        op.create_foreign_key(
            "fk_inventory_movement_company_bin",
            "inventory_movements", "inventory_bins",
            ["company_id", "bin_id"], ["company_id", "id"],
            ondelete="RESTRICT",
        )
