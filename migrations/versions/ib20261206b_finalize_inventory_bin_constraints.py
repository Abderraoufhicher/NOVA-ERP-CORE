"""Finalize warehouse-bin constraints and merge the inventory migration branch.

The migration tolerates schemas created by Base.metadata.create_all() as well
as schemas upgraded from the previous warehouse/item-only inventory tables.
"""
import sqlalchemy as sa
from alembic import op

revision = "ib20261206b"
down_revision = "in20261206a"
branch_labels = None
depends_on = None


def _unique_constraints(bind, table):
    return sa.inspect(bind).get_unique_constraints(table)


def _foreign_keys(bind, table):
    return sa.inspect(bind).get_foreign_keys(table)


def _columns(bind, table):
    return {entry["name"]: entry for entry in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    balance_uniques = _unique_constraints(bind, "inventory_balances")
    balance_unique_names = {entry.get("name") for entry in balance_uniques}
    balance_unique_columns = {
        tuple(entry.get("column_names") or ()) for entry in balance_uniques
    }
    balance_fks = _foreign_keys(bind, "inventory_balances")
    balance_bin_fk_exists = any(
        entry.get("constrained_columns") == ["bin_id"]
        and entry.get("referred_table") == "inventory_bins"
        for entry in balance_fks
    )
    balance_bin_nullable = _columns(bind, "inventory_balances")["bin_id"]["nullable"]

    needs_balance_alter = (
        "uq_inventory_balance_warehouse_item" in balance_unique_names
        or ("warehouse_id", "item_id", "bin_id") not in balance_unique_columns
        or not balance_bin_fk_exists
        or balance_bin_nullable
    )
    if needs_balance_alter:
        with op.batch_alter_table("inventory_balances") as batch:
            if "uq_inventory_balance_warehouse_item" in balance_unique_names:
                batch.drop_constraint("uq_inventory_balance_warehouse_item", type_="unique")
            if ("warehouse_id", "item_id", "bin_id") not in balance_unique_columns:
                batch.create_unique_constraint(
                    "uq_inventory_balance_warehouse_item_bin",
                    ["warehouse_id", "item_id", "bin_id"],
                )
            if not balance_bin_fk_exists:
                batch.create_foreign_key(
                    "fk_inventory_balance_bin",
                    "inventory_bins",
                    ["bin_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )
            if balance_bin_nullable:
                batch.alter_column(
                    "bin_id",
                    existing_type=sa.String(length=36),
                    nullable=False,
                )

    movement_fks = _foreign_keys(bind, "inventory_movements")
    movement_bin_fk_exists = any(
        entry.get("constrained_columns") == ["bin_id"]
        and entry.get("referred_table") == "inventory_bins"
        for entry in movement_fks
    )
    movement_bin_nullable = _columns(bind, "inventory_movements")["bin_id"]["nullable"]
    if not movement_bin_fk_exists or movement_bin_nullable:
        with op.batch_alter_table("inventory_movements") as batch:
            if not movement_bin_fk_exists:
                batch.create_foreign_key(
                    "fk_inventory_movement_bin",
                    "inventory_bins",
                    ["bin_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )
            if movement_bin_nullable:
                batch.alter_column(
                    "bin_id",
                    existing_type=sa.String(length=36),
                    nullable=False,
                )

    index_names = {entry["name"] for entry in sa.inspect(bind).get_indexes("inventory_bins")}
    if "uq_inventory_bin_one_default_per_warehouse" not in index_names:
        op.create_index(
            "uq_inventory_bin_one_default_per_warehouse",
            "inventory_bins",
            ["warehouse_id"],
            unique=True,
            postgresql_where=sa.text("is_default = true"),
            sqlite_where=sa.text("is_default = 1"),
        )


def downgrade():
    bind = op.get_bind()
    index_names = {entry["name"] for entry in sa.inspect(bind).get_indexes("inventory_bins")}
    if "uq_inventory_bin_one_default_per_warehouse" in index_names:
        op.drop_index("uq_inventory_bin_one_default_per_warehouse", table_name="inventory_bins")

    with op.batch_alter_table("inventory_movements") as batch:
        batch.alter_column("bin_id", existing_type=sa.String(length=36), nullable=True)
        movement_fks = _foreign_keys(bind, "inventory_movements")
        for entry in movement_fks:
            if entry.get("constrained_columns") == ["bin_id"] and entry.get("referred_table") == "inventory_bins" and entry.get("name"):
                batch.drop_constraint(entry["name"], type_="foreignkey")

    with op.batch_alter_table("inventory_balances") as batch:
        batch.alter_column("bin_id", existing_type=sa.String(length=36), nullable=True)
        balance_fks = _foreign_keys(bind, "inventory_balances")
        for entry in balance_fks:
            if entry.get("constrained_columns") == ["bin_id"] and entry.get("referred_table") == "inventory_bins" and entry.get("name"):
                batch.drop_constraint(entry["name"], type_="foreignkey")
        unique_names = {entry.get("name") for entry in _unique_constraints(bind, "inventory_balances")}
        if "uq_inventory_balance_warehouse_item_bin" in unique_names:
            batch.drop_constraint("uq_inventory_balance_warehouse_item_bin", type_="unique")
        if "uq_inventory_balance_warehouse_item" not in unique_names:
            batch.create_unique_constraint(
                "uq_inventory_balance_warehouse_item",
                ["warehouse_id", "item_id"],
            )
