"""Add lot, batch and serial tracking foundations."""
from alembic import op
import sqlalchemy as sa

revision = "it20261206a"
down_revision = "ib20261206b"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    item_columns = {c["name"] for c in sa.inspect(bind).get_columns("inventory_items")}
    if "tracking_mode" not in item_columns:
        op.add_column("inventory_items", sa.Column("tracking_mode", sa.String(12), nullable=False, server_default="none"))
    item_checks = {entry.get("name") for entry in sa.inspect(bind).get_check_constraints("inventory_items")}
    item_uniques = {tuple(c.get("column_names") or ()) for c in sa.inspect(bind).get_unique_constraints("inventory_items")}
    if (
        "ck_inventory_item_tracking_mode" not in item_checks
        or ("company_id", "id") not in item_uniques
    ):
        with op.batch_alter_table("inventory_items") as batch_op:
            if "ck_inventory_item_tracking_mode" not in item_checks:
                batch_op.create_check_constraint(
                    "ck_inventory_item_tracking_mode",
                    "tracking_mode IN ('none', 'lot', 'serial')",
                )
            if ("company_id", "id") not in item_uniques:
                batch_op.create_unique_constraint(
                    "uq_inventory_item_company_id", ["company_id", "id"]
                )

    tables = set(sa.inspect(bind).get_table_names())
    if "inventory_lots" not in tables:
        op.create_table(
            "inventory_lots",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("lot_number", sa.String(100), nullable=False),
            sa.Column("manufacture_date", sa.DateTime(timezone=False)),
            sa.Column("expiry_date", sa.DateTime(timezone=False)),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "item_id", "lot_number", name="uq_inventory_lot_company_item_number"),
            sa.UniqueConstraint("company_id", "id", name="uq_inventory_lot_company_id"),
            sa.CheckConstraint("expiry_date IS NULL OR manufacture_date IS NULL OR expiry_date >= manufacture_date", name="ck_inventory_lot_dates_order"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_inventory_lot_company_item", ondelete="RESTRICT"),
        )
    if "inventory_lot_balances" not in tables:
        op.create_table(
            "inventory_lot_balances",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id"), nullable=False),
            sa.Column("item_id", sa.String(36), sa.ForeignKey("inventory_items.id"), nullable=False),
            sa.Column("bin_id", sa.String(36), sa.ForeignKey("inventory_bins.id"), nullable=False),
            sa.Column("lot_id", sa.String(36), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("warehouse_id", "item_id", "bin_id", "lot_id", name="uq_inventory_lot_balance_location"),
            sa.CheckConstraint("quantity >= 0", name="ck_inventory_lot_balance_nonnegative"),
            sa.ForeignKeyConstraint(["company_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.id"], name="fk_inventory_lot_balance_company_lot", ondelete="RESTRICT"),
        )
    if "inventory_serials" not in tables:
        op.create_table(
            "inventory_serials",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("item_id", sa.String(36), nullable=False),
            sa.Column("serial_number", sa.String(120), nullable=False),
            sa.Column("lot_id", sa.String(36), nullable=True),
            sa.Column("current_warehouse_id", sa.String(36), sa.ForeignKey("inventory_warehouses.id")),
            sa.Column("current_bin_id", sa.String(36), sa.ForeignKey("inventory_bins.id")),
            sa.Column("status", sa.String(20), nullable=False, server_default="in_stock"),
            sa.Column("last_movement_id", sa.String(36), sa.ForeignKey("inventory_movements.id")),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "item_id", "serial_number", name="uq_inventory_serial_company_item_number"),
            sa.UniqueConstraint("company_id", "id", name="uq_inventory_serial_company_id"),
            sa.CheckConstraint("status IN ('in_stock', 'reserved', 'issued', 'returned')", name="ck_inventory_serial_status"),
            sa.ForeignKeyConstraint(["company_id", "item_id"], ["inventory_items.company_id", "inventory_items.id"], name="fk_inventory_serial_company_item", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.id"], name="fk_inventory_serial_company_lot", ondelete="RESTRICT"),
        )
    if "inventory_movement_tracking" not in tables:
        op.create_table(
            "inventory_movement_tracking",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("movement_id", sa.String(36), sa.ForeignKey("inventory_movements.id", ondelete="CASCADE"), nullable=False),
            sa.Column("lot_id", sa.String(36), nullable=True),
            sa.Column("serial_id", sa.String(36), nullable=True),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("(lot_id IS NOT NULL AND serial_id IS NULL) OR (lot_id IS NULL AND serial_id IS NOT NULL)", name="ck_inventory_movement_tracking_one_identity"),
            sa.CheckConstraint("quantity > 0", name="ck_inventory_movement_tracking_quantity_positive"),
            sa.UniqueConstraint("movement_id", "lot_id", name="uq_inventory_movement_tracking_lot"),
            sa.UniqueConstraint("movement_id", "serial_id", name="uq_inventory_movement_tracking_serial"),
            sa.ForeignKeyConstraint(["company_id", "lot_id"], ["inventory_lots.company_id", "inventory_lots.id"], name="fk_inventory_movement_tracking_company_lot", ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["company_id", "serial_id"], ["inventory_serials.company_id", "inventory_serials.id"], name="fk_inventory_movement_tracking_company_serial", ondelete="RESTRICT"),
        )
    for table, columns in (
        ("inventory_lots", ["company_id"]), ("inventory_lots", ["item_id"]), ("inventory_lots", ["expiry_date"]),
        ("inventory_lot_balances", ["company_id"]), ("inventory_lot_balances", ["warehouse_id"]),
        ("inventory_lot_balances", ["item_id"]), ("inventory_lot_balances", ["bin_id"]), ("inventory_lot_balances", ["lot_id"]),
        ("inventory_serials", ["company_id"]), ("inventory_serials", ["item_id"]), ("inventory_serials", ["lot_id"]),
        ("inventory_serials", ["current_warehouse_id"]), ("inventory_serials", ["current_bin_id"]), ("inventory_serials", ["status"]),
        ("inventory_movement_tracking", ["company_id"]), ("inventory_movement_tracking", ["movement_id"]),
        ("inventory_movement_tracking", ["lot_id"]), ("inventory_movement_tracking", ["serial_id"]),
    ):
        name = "ix_" + table + "_" + "_".join(columns)
        if name not in {i["name"] for i in sa.inspect(bind).get_indexes(table)}:
            op.create_index(name, table, columns)

    existing_indexes = {entry["name"] for entry in sa.inspect(bind).get_indexes("inventory_lots")}
    if "uq_inventory_lot_company_item_number_ci" not in existing_indexes:
        op.create_index(
            "uq_inventory_lot_company_item_number_ci", "inventory_lots",
            ["company_id", "item_id", sa.text("lower(lot_number)")], unique=True,
        )
    existing_indexes = {entry["name"] for entry in sa.inspect(bind).get_indexes("inventory_serials")}
    if "uq_inventory_serial_company_item_number_ci" not in existing_indexes:
        op.create_index(
            "uq_inventory_serial_company_item_number_ci", "inventory_serials",
            ["company_id", "item_id", sa.text("lower(serial_number)")], unique=True,
        )


def downgrade():
    bind = op.get_bind()
    tracked_items = bind.execute(
        sa.text("SELECT count(*) FROM inventory_items WHERE tracking_mode <> 'none'")
    ).scalar_one()
    if tracked_items:
        raise RuntimeError(
            "Cannot downgrade lot/serial tracking while tracked items exist; "
            "convert or export tracking data before retrying."
        )
    for table in (
        "inventory_movement_tracking",
        "inventory_serials",
        "inventory_lot_balances",
        "inventory_lots",
    ):
        if bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one():
            raise RuntimeError(
                f"Cannot downgrade lot/serial tracking while {table} contains data."
            )
    for table, index_name in (
        ("inventory_serials", "uq_inventory_serial_company_item_number_ci"),
        ("inventory_lots", "uq_inventory_lot_company_item_number_ci"),
    ):
        indexes = {entry["name"] for entry in sa.inspect(bind).get_indexes(table)}
        if index_name in indexes:
            op.drop_index(index_name, table_name=table)
    op.drop_table("inventory_movement_tracking")
    op.drop_table("inventory_serials")
    op.drop_table("inventory_lot_balances")
    op.drop_table("inventory_lots")
    # Remove the check before dropping its column; batch mode is required by SQLite.
    # Do not remove a pre-existing company/id unique constraint that may have come from metadata.
    item_columns = {c["name"] for c in sa.inspect(bind).get_columns("inventory_items")}
    item_checks = {entry.get("name") for entry in sa.inspect(bind).get_check_constraints("inventory_items")}
    if "tracking_mode" in item_columns:
        with op.batch_alter_table("inventory_items") as batch_op:
            if "ck_inventory_item_tracking_mode" in item_checks:
                batch_op.drop_constraint("ck_inventory_item_tracking_mode", type_="check")
            batch_op.drop_column("tracking_mode")
