"""Bind inventory movement tracking allocations to the movement's exact item."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212v"
down_revision = "proc20261212u"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    required = {"inventory_movements", "inventory_lots", "inventory_serials", "inventory_movement_tracking"}
    missing = required - set(inspector.get_table_names())
    if missing:
        raise RuntimeError(
            "Inventory tracking item-link migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    # Refuse corrupted legacy links before backfilling. The backfill derives the
    # allocation item exclusively from its owning movement.
    mismatch = bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM inventory_movement_tracking AS tracking
        JOIN inventory_movements AS movement
          ON movement.company_id = tracking.company_id
         AND movement.id = tracking.movement_id
        LEFT JOIN inventory_lots AS lot
          ON lot.company_id = tracking.company_id
         AND lot.id = tracking.lot_id
        LEFT JOIN inventory_serials AS serial
          ON serial.company_id = tracking.company_id
         AND serial.id = tracking.serial_id
        WHERE (tracking.lot_id IS NOT NULL AND
               (lot.id IS NULL OR lot.item_id <> movement.item_id))
           OR (tracking.serial_id IS NOT NULL AND
               (serial.id IS NULL OR serial.item_id <> movement.item_id))
    """)).scalar_one()
    if mismatch:
        raise RuntimeError(
            f"Inventory tracking item-link migration blocked: {mismatch} allocation row(s) "
            "link a movement to a lot/serial belonging to another item or to a missing identity. "
            "Resolve these records before retrying; no tracking data was changed."
        )

    columns = {column["name"] for column in sa.inspect(bind).get_columns("inventory_movement_tracking")}
    if "item_id" not in columns:
        with op.batch_alter_table("inventory_movement_tracking") as batch:
            batch.add_column(sa.Column("item_id", sa.String(length=36), nullable=True))

    bind.execute(sa.text("""
        UPDATE inventory_movement_tracking
           SET item_id = (
               SELECT movement.item_id
                 FROM inventory_movements AS movement
                WHERE movement.company_id = inventory_movement_tracking.company_id
                  AND movement.id = inventory_movement_tracking.movement_id
           )
         WHERE item_id IS NULL
    """))
    missing_item = bind.execute(sa.text(
        "SELECT COUNT(*) FROM inventory_movement_tracking WHERE item_id IS NULL"
    )).scalar_one()
    if missing_item:
        raise RuntimeError(
            f"Inventory tracking item-link migration blocked: {missing_item} row(s) "
            "could not be associated with a movement item."
        )

    # Unique indexes provide the composite parent keys without rebuilding
    # parent tables that already have dependent foreign-key references (notably
    # on SQLite). PostgreSQL and SQLite both accept these as FK parent keys.
    index_specs = (
        ("inventory_movements", "uq_inventory_movement_company_item_id", ["company_id", "id", "item_id"]),
        ("inventory_serials", "uq_inventory_serial_company_item_id", ["company_id", "item_id", "id"]),
    )
    for table, name, columns in index_specs:
        inspector = sa.inspect(bind)
        existing_indexes = {item.get("name") for item in inspector.get_indexes(table)}
        existing_uniques = {item.get("name") for item in inspector.get_unique_constraints(table)}
        if name not in existing_indexes and name not in existing_uniques:
            op.create_index(name, table, columns, unique=True)

    existing_columns = {column["name"] for column in sa.inspect(bind).get_columns("inventory_movement_tracking")}
    if "item_id" in existing_columns:
        with op.batch_alter_table("inventory_movement_tracking") as batch:
            batch.alter_column(
                "item_id",
                existing_type=sa.String(length=36),
                nullable=False,
            )
            existing_fks = {item.get("name") for item in sa.inspect(bind).get_foreign_keys("inventory_movement_tracking")}
            if "fk_inventory_movement_tracking_company_movement_item" not in existing_fks:
                batch.create_foreign_key(
                    "fk_inventory_movement_tracking_company_movement_item",
                    "inventory_movements",
                    ["company_id", "movement_id", "item_id"],
                    ["company_id", "id", "item_id"],
                    ondelete="CASCADE",
                )
            if "fk_inventory_movement_tracking_company_item_lot" not in existing_fks:
                batch.create_foreign_key(
                    "fk_inventory_movement_tracking_company_item_lot",
                    "inventory_lots",
                    ["company_id", "item_id", "lot_id"],
                    ["company_id", "item_id", "id"],
                    ondelete="RESTRICT",
                )
            if "fk_inventory_movement_tracking_company_item_serial" not in existing_fks:
                batch.create_foreign_key(
                    "fk_inventory_movement_tracking_company_item_serial",
                    "inventory_serials",
                    ["company_id", "item_id", "serial_id"],
                    ["company_id", "item_id", "id"],
                    ondelete="RESTRICT",
                )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "inventory_movement_tracking" in tables:
        fks = {item.get("name") for item in sa.inspect(bind).get_foreign_keys("inventory_movement_tracking")}
        with op.batch_alter_table("inventory_movement_tracking") as batch:
            for name in (
                "fk_inventory_movement_tracking_company_item_serial",
                "fk_inventory_movement_tracking_company_item_lot",
                "fk_inventory_movement_tracking_company_movement_item",
            ):
                if name in fks:
                    batch.drop_constraint(name, type_="foreignkey")
            batch.drop_column("item_id")
    for table, name in (
        ("inventory_serials", "uq_inventory_serial_company_item_id"),
        ("inventory_movements", "uq_inventory_movement_company_item_id"),
    ):
        if table in tables:
            inspector = sa.inspect(bind)
            indexes = {item.get("name") for item in inspector.get_indexes(table)}
            uniques = {item.get("name") for item in inspector.get_unique_constraints(table)}
            if name in indexes:
                op.drop_index(name, table_name=table)
            elif name in uniques:
                with op.batch_alter_table(table) as batch:
                    batch.drop_constraint(name, type_="unique")
