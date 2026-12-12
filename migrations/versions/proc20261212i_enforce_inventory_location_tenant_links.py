"""Enforce company ownership across inventory balances, lots and serial locations."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212i"
down_revision = "proc20261212h"
branch_labels = None
depends_on = None


def _has_unique(bind, table, columns):
    return any(
        tuple(item.get("column_names") or ()) == tuple(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def _ensure_unique(bind, table, columns, name):
    if not _has_unique(bind, table, columns):
        op.create_unique_constraint(name, table, list(columns))


def _ensure_fk(bind, table, name, referred_table, local_columns, remote_columns):
    if not _has_fk(bind, table, name):
        op.create_foreign_key(
            name, table, referred_table, list(local_columns), list(remote_columns),
            ondelete="RESTRICT",
        )


def _drop_single_fk(bind, table, column, referred_table):
    for fk in sa.inspect(bind).get_foreign_keys(table):
        if (
            fk.get("name")
            and tuple(fk.get("constrained_columns") or ()) == (column,)
            and fk.get("referred_table") == referred_table
        ):
            op.drop_constraint(fk["name"], table, type_="foreignkey")


def _assert_clean(bind, label, sql):
    count = int(bind.execute(sa.text(sql)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"Inventory location tenant migration blocked: {count} {label} "
            "records have missing, cross-company or contradictory references. "
            "Correct them explicitly before retrying; no records were reassigned."
        )


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {
        "inventory_balances", "inventory_lot_balances", "inventory_serials",
        "inventory_warehouses", "inventory_items", "inventory_bins",
        "inventory_lots", "inventory_movements",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Inventory location migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    _assert_clean(bind, "inventory balance",
        """
        SELECT COUNT(*)
        FROM inventory_balances balance
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = balance.warehouse_id
        LEFT JOIN inventory_items item ON item.id = balance.item_id
        LEFT JOIN inventory_bins bin ON bin.id = balance.bin_id
        WHERE warehouse.id IS NULL OR item.id IS NULL OR bin.id IS NULL
           OR warehouse.company_id <> balance.company_id
           OR item.company_id <> balance.company_id
           OR bin.company_id <> balance.company_id
           OR bin.warehouse_id <> balance.warehouse_id
        """)

    _assert_clean(bind, "lot balance",
        """
        SELECT COUNT(*)
        FROM inventory_lot_balances balance
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = balance.warehouse_id
        LEFT JOIN inventory_items item ON item.id = balance.item_id
        LEFT JOIN inventory_bins bin ON bin.id = balance.bin_id
        LEFT JOIN inventory_lots lot ON lot.id = balance.lot_id
        WHERE warehouse.id IS NULL OR item.id IS NULL OR bin.id IS NULL OR lot.id IS NULL
           OR warehouse.company_id <> balance.company_id
           OR item.company_id <> balance.company_id
           OR bin.company_id <> balance.company_id
           OR bin.warehouse_id <> balance.warehouse_id
           OR lot.company_id <> balance.company_id
           OR lot.item_id <> balance.item_id
        """)

    _assert_clean(bind, "serialized inventory location",
        """
        SELECT COUNT(*)
        FROM inventory_serials serial
        LEFT JOIN inventory_items item ON item.id = serial.item_id
        LEFT JOIN inventory_lots lot ON lot.id = serial.lot_id
        LEFT JOIN inventory_warehouses warehouse ON warehouse.id = serial.current_warehouse_id
        LEFT JOIN inventory_bins bin ON bin.id = serial.current_bin_id
        LEFT JOIN inventory_movements movement ON movement.id = serial.last_movement_id
        WHERE item.id IS NULL
           OR (serial.lot_id IS NOT NULL AND (
                lot.id IS NULL OR lot.company_id <> serial.company_id
                OR lot.item_id <> serial.item_id
           ))
           OR (serial.current_warehouse_id IS NOT NULL AND (
                warehouse.id IS NULL OR warehouse.company_id <> serial.company_id
           ))
           OR (serial.current_bin_id IS NOT NULL AND (
                bin.id IS NULL OR serial.current_warehouse_id IS NULL
                OR bin.company_id <> serial.company_id
                OR bin.warehouse_id <> serial.current_warehouse_id
           ))
           OR (serial.last_movement_id IS NOT NULL AND (
                movement.id IS NULL OR movement.company_id <> serial.company_id
           ))
           OR item.company_id <> serial.company_id
        """)

    _ensure_unique(bind, "inventory_bins", ("company_id", "warehouse_id", "id"),
                   "uq_inventory_bin_company_warehouse_id")
    _ensure_unique(bind, "inventory_lots", ("company_id", "item_id", "id"),
                   "uq_inventory_lot_company_item_id")

    _ensure_fk(bind, "inventory_balances", "fk_inventory_balance_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_balances", "fk_inventory_balance_company_item",
               "inventory_items", ("company_id", "item_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_balances", "fk_inventory_balance_company_warehouse_bin",
               "inventory_bins", ("company_id", "warehouse_id", "bin_id"),
               ("company_id", "warehouse_id", "id"))

    _ensure_fk(bind, "inventory_lot_balances", "fk_inventory_lot_balance_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_lot_balances", "fk_inventory_lot_balance_company_item",
               "inventory_items", ("company_id", "item_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_lot_balances", "fk_inventory_lot_balance_company_warehouse_bin",
               "inventory_bins", ("company_id", "warehouse_id", "bin_id"),
               ("company_id", "warehouse_id", "id"))
    _ensure_fk(bind, "inventory_lot_balances", "fk_inventory_lot_balance_company_item_lot",
               "inventory_lots", ("company_id", "item_id", "lot_id"),
               ("company_id", "item_id", "id"))

    _ensure_fk(bind, "inventory_serials", "fk_inventory_serial_company_current_warehouse",
               "inventory_warehouses", ("company_id", "current_warehouse_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_serials", "fk_inventory_serial_company_current_warehouse_bin",
               "inventory_bins", ("company_id", "current_warehouse_id", "current_bin_id"),
               ("company_id", "warehouse_id", "id"))
    _ensure_fk(bind, "inventory_serials", "fk_inventory_serial_company_last_movement",
               "inventory_movements", ("company_id", "last_movement_id"), ("company_id", "id"))
    _ensure_fk(bind, "inventory_serials", "fk_inventory_serial_company_item_lot",
               "inventory_lots", ("company_id", "item_id", "lot_id"),
               ("company_id", "item_id", "id"))

    # Replace legacy single-column location FKs with the company-aware constraints above.
    _drop_single_fk(bind, "inventory_balances", "warehouse_id", "inventory_warehouses")
    _drop_single_fk(bind, "inventory_balances", "item_id", "inventory_items")
    _drop_single_fk(bind, "inventory_balances", "bin_id", "inventory_bins")
    _drop_single_fk(bind, "inventory_lot_balances", "warehouse_id", "inventory_warehouses")
    _drop_single_fk(bind, "inventory_lot_balances", "item_id", "inventory_items")
    _drop_single_fk(bind, "inventory_lot_balances", "bin_id", "inventory_bins")
    _drop_single_fk(bind, "inventory_serials", "current_warehouse_id", "inventory_warehouses")
    _drop_single_fk(bind, "inventory_serials", "current_bin_id", "inventory_bins")
    _drop_single_fk(bind, "inventory_serials", "last_movement_id", "inventory_movements")


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    constraints = {
        "inventory_balances": [
            "fk_inventory_balance_company_warehouse",
            "fk_inventory_balance_company_item",
            "fk_inventory_balance_company_warehouse_bin",
        ],
        "inventory_lot_balances": [
            "fk_inventory_lot_balance_company_warehouse",
            "fk_inventory_lot_balance_company_item",
            "fk_inventory_lot_balance_company_warehouse_bin",
            "fk_inventory_lot_balance_company_item_lot",
        ],
        "inventory_serials": [
            "fk_inventory_serial_company_current_warehouse",
            "fk_inventory_serial_company_current_warehouse_bin",
            "fk_inventory_serial_company_last_movement",
            "fk_inventory_serial_company_item_lot",
        ],
    }
    for table, names in constraints.items():
        if table not in tables:
            continue
        existing = {item.get("name") for item in sa.inspect(bind).get_foreign_keys(table)}
        for name in names:
            if name in existing:
                op.drop_constraint(name, table, type_="foreignkey")
