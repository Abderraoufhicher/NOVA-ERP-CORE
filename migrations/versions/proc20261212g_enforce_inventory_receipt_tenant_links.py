"""Enforce same-company inventory receipt, warehouse and movement references."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212g"
down_revision = ("auth20261212a", "proc20261212f")
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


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


def _ensure_unique(table, columns, name):
    bind = op.get_bind()
    if not _has_unique(bind, table, columns):
        op.create_unique_constraint(name, table, list(columns))


def _drop_single_fk(table, column, referred_table):
    bind = op.get_bind()
    for fk in sa.inspect(bind).get_foreign_keys(table):
        if (
            fk.get("name")
            and tuple(fk.get("constrained_columns") or ()) == (column,)
            and fk.get("referred_table") == referred_table
        ):
            op.drop_constraint(fk["name"], table, type_="foreignkey")


def _ensure_fk(table, name, referred_table, local_columns, remote_columns):
    if not _has_fk(op.get_bind(), table, name):
        op.create_foreign_key(
            name,
            table,
            referred_table,
            list(local_columns),
            list(remote_columns),
            ondelete="RESTRICT",
        )


def _assert_no_violations(bind, label, sql):
    count = int(bind.execute(sa.text(sql)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"Inventory tenant migration blocked: {count} {label} record(s) "
            "have missing or cross-company references. Correct them explicitly "
            "before retrying; no records were reassigned automatically."
        )


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {
        "inventory_warehouses", "inventory_bins", "inventory_items",
        "inventory_receipts", "inventory_receipt_lines",
        "manual_inventory_receipts", "manual_inventory_receipt_lines",
        "inventory_movements", "inventory_movement_tracking", "procurement_purchase_orders",
        "procurement_purchase_order_items",
        "procurement_manual_purchase_orders",
        "procurement_manual_purchase_order_items",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Inventory tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    _assert_no_violations(bind, "warehouse/bin",
        """
        SELECT COUNT(*)
        FROM inventory_bins b
        LEFT JOIN inventory_warehouses w ON w.id = b.warehouse_id
        WHERE w.id IS NULL OR b.company_id <> w.company_id
        """)

    _assert_no_violations(bind, "RFQ receipt header",
        """
        SELECT COUNT(*)
        FROM inventory_receipts r
        LEFT JOIN inventory_warehouses w ON w.id = r.warehouse_id
        LEFT JOIN procurement_purchase_orders p ON p.id = r.purchase_order_id
        WHERE w.id IS NULL OR p.id IS NULL
           OR r.company_id <> w.company_id
           OR r.company_id <> p.company_id
        """)

    _assert_no_violations(bind, "manual receipt header",
        """
        SELECT COUNT(*)
        FROM manual_inventory_receipts r
        LEFT JOIN inventory_warehouses w ON w.id = r.warehouse_id
        LEFT JOIN procurement_manual_purchase_orders p ON p.id = r.purchase_order_id
        WHERE w.id IS NULL OR p.id IS NULL
           OR r.company_id <> w.company_id
           OR r.company_id <> p.company_id
        """)

    _assert_no_violations(bind, "RFQ receipt line",
        """
        SELECT COUNT(*)
        FROM inventory_receipt_lines l
        LEFT JOIN inventory_receipts r ON r.id = l.receipt_id
        LEFT JOIN procurement_purchase_order_items poi ON poi.id = l.purchase_order_item_id
        LEFT JOIN inventory_items i ON i.id = l.item_id
        WHERE r.id IS NULL OR poi.id IS NULL OR i.id IS NULL
           OR r.company_id <> poi.company_id
           OR r.company_id <> i.company_id
           OR r.purchase_order_id <> poi.purchase_order_id
        """)

    _assert_no_violations(bind, "manual receipt line",
        """
        SELECT COUNT(*)
        FROM manual_inventory_receipt_lines l
        LEFT JOIN manual_inventory_receipts r ON r.id = l.receipt_id
        LEFT JOIN procurement_manual_purchase_order_items poi ON poi.id = l.purchase_order_item_id
        LEFT JOIN inventory_items i ON i.id = l.item_id
        WHERE r.id IS NULL OR poi.id IS NULL OR i.id IS NULL
           OR r.company_id <> poi.company_id
           OR r.company_id <> i.company_id
           OR r.purchase_order_id <> poi.purchase_order_id
        """)

    _assert_no_violations(bind, "movement tracking",
        """
        SELECT COUNT(*)
        FROM inventory_movement_tracking tracking
        LEFT JOIN inventory_movements movement ON movement.id = tracking.movement_id
        WHERE movement.id IS NULL OR movement.company_id <> tracking.company_id
        """)

    _assert_no_violations(bind, "inventory movement",
        """
        SELECT COUNT(*)
        FROM inventory_movements m
        LEFT JOIN inventory_warehouses w ON w.id = m.warehouse_id
        LEFT JOIN inventory_items i ON i.id = m.item_id
        LEFT JOIN inventory_bins b ON b.id = m.bin_id
        LEFT JOIN inventory_receipt_lines rl ON rl.id = m.receipt_line_id
        LEFT JOIN inventory_receipts r ON r.id = rl.receipt_id
        LEFT JOIN manual_inventory_receipt_lines mrl ON mrl.id = m.source_receipt_line_id
        LEFT JOIN manual_inventory_receipts mr ON mr.id = mrl.receipt_id
        WHERE w.id IS NULL OR i.id IS NULL
           OR m.company_id <> w.company_id
           OR m.company_id <> i.company_id
           OR (m.bin_id IS NOT NULL AND
               (b.id IS NULL OR m.company_id <> b.company_id OR m.warehouse_id <> b.warehouse_id))
           OR (m.receipt_line_id IS NOT NULL AND
               (rl.id IS NULL OR r.id IS NULL OR m.company_id <> r.company_id
                OR m.item_id <> rl.item_id OR m.warehouse_id <> r.warehouse_id))
           OR (m.source_receipt_line_id IS NOT NULL AND
               (mrl.id IS NULL OR mr.id IS NULL OR m.company_id <> mr.company_id
                OR m.item_id <> mrl.item_id OR m.warehouse_id <> mr.warehouse_id))
           OR (m.receipt_line_id IS NOT NULL AND m.source_receipt_line_id IS NOT NULL)
        """)

    # Parent composite keys required by the new tenant-aware relationships.
    _ensure_unique("inventory_warehouses", ("company_id", "id"), "uq_inventory_warehouse_company_id")
    _ensure_unique("inventory_bins", ("company_id", "id"), "uq_inventory_bin_company_id")
    _ensure_unique("inventory_receipts", ("company_id", "id"), "uq_inventory_receipt_company_id")
    _ensure_unique("inventory_movements", ("company_id", "id"), "uq_inventory_movement_company_id")
    _ensure_unique("manual_inventory_receipts", ("company_id", "id"), "uq_manual_inventory_receipt_company_id")
    _ensure_unique("procurement_purchase_orders", ("company_id", "id"), "uq_po_company_id")
    _ensure_unique("procurement_manual_purchase_orders", ("company_id", "id"), "uq_manual_po_company_id")
    _ensure_unique("procurement_purchase_order_items", ("company_id", "id"), "uq_purchase_order_item_company_id")
    _ensure_unique("procurement_manual_purchase_order_items", ("company_id", "id"), "uq_manual_po_item_company_id")

    # If a tenant column already exists, verify it rather than silently
    # overwriting a contradictory owner. Only newly added/null values may be
    # derived from the receipt parent.
    for line_table, receipt_table, label in (
        ("inventory_receipt_lines", "inventory_receipts", "RFQ receipt line"),
        ("manual_inventory_receipt_lines", "manual_inventory_receipts", "manual receipt line"),
    ):
        if "company_id" in _columns(bind, line_table):
            _assert_no_violations(
                bind,
                label + " tenant ownership",
                f"""
                SELECT COUNT(*)
                FROM {line_table} line
                JOIN {receipt_table} receipt ON receipt.id = line.receipt_id
                WHERE line.company_id IS NOT NULL
                  AND line.company_id <> receipt.company_id
                """,
            )

    # Add tenant identity to legacy receipt lines only after all source references
    # have passed the fail-closed preflight above.
    if "company_id" not in _columns(bind, "inventory_receipt_lines"):
        op.add_column(
            "inventory_receipt_lines",
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=True),
        )
    if "company_id" not in _columns(bind, "manual_inventory_receipt_lines"):
        op.add_column(
            "manual_inventory_receipt_lines",
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=True),
        )

    bind.execute(sa.text("""
        UPDATE inventory_receipt_lines AS line
        SET company_id = receipt.company_id
        FROM inventory_receipts AS receipt
        WHERE receipt.id = line.receipt_id
          AND line.company_id IS NULL
    """))
    bind.execute(sa.text("""
        UPDATE manual_inventory_receipt_lines AS line
        SET company_id = receipt.company_id
        FROM manual_inventory_receipts AS receipt
        WHERE receipt.id = line.receipt_id
          AND line.company_id IS NULL
    """))

    op.alter_column("inventory_receipt_lines", "company_id",
                    existing_type=sa.String(length=36), nullable=False)
    op.alter_column("manual_inventory_receipt_lines", "company_id",
                    existing_type=sa.String(length=36), nullable=False)

    # Recovery fix: composite FKs below (and proc20261212r) reference
    # (company_id, id) on the receipt-line tables.  Deployments whose
    # tables came from ORM create_all() already have these unique keys;
    # databases built purely from migrations do not, because company_id
    # was only just added above.  Ensure them idempotently.
    _ensure_unique("inventory_receipt_lines", ("company_id", "id"),
                   "uq_inventory_receipt_line_company_id")
    _ensure_unique("manual_inventory_receipt_lines", ("company_id", "id"),
                   "uq_manual_inventory_receipt_line_company_id")

    # Remove legacy single-column FKs; composite FKs below include the tenant key.
    for table, mappings in {
        "inventory_bins": [("warehouse_id", "inventory_warehouses")],
        "inventory_receipts": [
            ("warehouse_id", "inventory_warehouses"),
            ("purchase_order_id", "procurement_purchase_orders"),
        ],
        "inventory_receipt_lines": [
            ("receipt_id", "inventory_receipts"),
            ("purchase_order_item_id", "procurement_purchase_order_items"),
            ("item_id", "inventory_items"),
        ],
        "manual_inventory_receipts": [
            ("warehouse_id", "inventory_warehouses"),
            ("purchase_order_id", "procurement_manual_purchase_orders"),
        ],
        "manual_inventory_receipt_lines": [
            ("receipt_id", "manual_inventory_receipts"),
            ("purchase_order_item_id", "procurement_manual_purchase_order_items"),
            ("item_id", "inventory_items"),
        ],
        "inventory_movements": [
            ("warehouse_id", "inventory_warehouses"),
            ("item_id", "inventory_items"),
            ("bin_id", "inventory_bins"),
            ("receipt_line_id", "inventory_receipt_lines"),
        ],
        "inventory_movement_tracking": [
            ("movement_id", "inventory_movements"),
        ],
    }.items():
        for column, parent in mappings:
            _drop_single_fk(table, column, parent)

    # Bins and receipt headers.
    _ensure_fk("inventory_bins", "fk_inventory_bin_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk("inventory_receipts", "fk_inventory_receipt_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk("inventory_receipts", "fk_inventory_receipt_company_purchase_order",
               "procurement_purchase_orders", ("company_id", "purchase_order_id"), ("company_id", "id"))
    _ensure_fk("manual_inventory_receipts", "fk_manual_inventory_receipt_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk("manual_inventory_receipts", "fk_manual_inventory_receipt_company_purchase_order",
               "procurement_manual_purchase_orders", ("company_id", "purchase_order_id"), ("company_id", "id"))

    # Receipt lines must belong to the receipt, its exact purchase order line,
    # and an inventory item in the same tenant.
    for table, receipt_table, po_item_table, prefix in (
        ("inventory_receipt_lines", "inventory_receipts", "procurement_purchase_order_items", "inventory_receipt_line"),
        ("manual_inventory_receipt_lines", "manual_inventory_receipts", "procurement_manual_purchase_order_items", "manual_inventory_receipt_line"),
    ):
        _ensure_fk(table, f"fk_{prefix}_company_receipt", receipt_table,
                   ("company_id", "receipt_id"), ("company_id", "id"))
        _ensure_fk(table, f"fk_{prefix}_company_po_item", po_item_table,
                   ("company_id", "purchase_order_item_id"), ("company_id", "id"))
        _ensure_fk(table, f"fk_{prefix}_company_item", "inventory_items",
                   ("company_id", "item_id"), ("company_id", "id"))
        if not any(x.get("name") == f"ix_{table}_company_id"
                   for x in sa.inspect(bind).get_indexes(table)):
            op.create_index(f"ix_{table}_company_id", table, ["company_id"])

    # Every movement reference, including the optional source receipt, is tenant-bound.
    _ensure_fk("inventory_movements", "fk_inventory_movement_company_warehouse",
               "inventory_warehouses", ("company_id", "warehouse_id"), ("company_id", "id"))
    _ensure_fk("inventory_movements", "fk_inventory_movement_company_item",
               "inventory_items", ("company_id", "item_id"), ("company_id", "id"))
    _ensure_fk("inventory_movements", "fk_inventory_movement_company_bin",
               "inventory_bins", ("company_id", "bin_id"), ("company_id", "id"))
    _ensure_fk("inventory_movements", "fk_inventory_movement_company_receipt_line",
               "inventory_receipt_lines", ("company_id", "receipt_line_id"), ("company_id", "id"))
    _ensure_fk("inventory_movements", "fk_inventory_movement_company_manual_receipt_line",
               "manual_inventory_receipt_lines", ("company_id", "source_receipt_line_id"), ("company_id", "id"))
    _ensure_fk("inventory_movement_tracking", "fk_inventory_movement_tracking_company_movement",
               "inventory_movements", ("company_id", "movement_id"), ("company_id", "id"))


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    composite_fks = {
        "inventory_bins": ["fk_inventory_bin_company_warehouse"],
        "inventory_receipts": [
            "fk_inventory_receipt_company_warehouse",
            "fk_inventory_receipt_company_purchase_order",
        ],
        "inventory_receipt_lines": [
            "fk_inventory_receipt_line_company_receipt",
            "fk_inventory_receipt_line_company_po_item",
            "fk_inventory_receipt_line_company_item",
        ],
        "manual_inventory_receipts": [
            "fk_manual_inventory_receipt_company_warehouse",
            "fk_manual_inventory_receipt_company_purchase_order",
        ],
        "manual_inventory_receipt_lines": [
            "fk_manual_inventory_receipt_line_company_receipt",
            "fk_manual_inventory_receipt_line_company_po_item",
            "fk_manual_inventory_receipt_line_company_item",
        ],
        "inventory_movements": [
            "fk_inventory_movement_company_warehouse",
            "fk_inventory_movement_company_item",
            "fk_inventory_movement_company_bin",
            "fk_inventory_movement_company_receipt_line",
            "fk_inventory_movement_company_manual_receipt_line",
        ],
        "inventory_movement_tracking": [
            "fk_inventory_movement_tracking_company_movement",
        ],
    }
    for table, names in composite_fks.items():
        if table in tables:
            for name in names:
                if _has_fk(bind, table, name):
                    op.drop_constraint(name, table, type_="foreignkey")

    for table, columns, name in (
        ("inventory_bins", ("warehouse_id",), "fk_inventory_bins_warehouse_id_inventory_warehouses"),
        ("inventory_receipts", ("warehouse_id",), "fk_inventory_receipts_warehouse_id_inventory_warehouses"),
        ("inventory_receipts", ("purchase_order_id",), "fk_inventory_receipts_purchase_order_id_procurement_purchase_orders"),
        ("inventory_receipt_lines", ("receipt_id",), "fk_inventory_receipt_lines_receipt_id_inventory_receipts"),
        ("inventory_receipt_lines", ("purchase_order_item_id",), "fk_inventory_receipt_lines_purchase_order_item_id_procurement_purchase_order_items"),
        ("inventory_receipt_lines", ("item_id",), "fk_inventory_receipt_lines_item_id_inventory_items"),
        ("manual_inventory_receipts", ("warehouse_id",), "fk_manual_inventory_receipts_warehouse_id_inventory_warehouses"),
        ("manual_inventory_receipts", ("purchase_order_id",), "fk_manual_inventory_receipts_purchase_order_id_procurement_manual_purchase_orders"),
        ("manual_inventory_receipt_lines", ("receipt_id",), "fk_manual_inventory_receipt_lines_receipt_id_manual_inventory_receipts"),
        ("manual_inventory_receipt_lines", ("purchase_order_item_id",), "fk_manual_inventory_receipt_lines_purchase_order_item_id_procurement_manual_purchase_order_items"),
        ("manual_inventory_receipt_lines", ("item_id",), "fk_manual_inventory_receipt_lines_item_id_inventory_items"),
        ("inventory_movements", ("warehouse_id",), "fk_inventory_movements_warehouse_id_inventory_warehouses"),
        ("inventory_movements", ("item_id",), "fk_inventory_movements_item_id_inventory_items"),
        ("inventory_movements", ("bin_id",), "fk_inventory_movements_bin_id_inventory_bins"),
        ("inventory_movements", ("receipt_line_id",), "fk_inventory_movements_receipt_line_id_inventory_receipt_lines"),
    ):
        if table in tables and tuple(columns[0:1]) not in {
            tuple(x.get("constrained_columns") or ())
            for x in sa.inspect(bind).get_foreign_keys(table)
        }:
            referred = {
                "warehouse_id": "inventory_warehouses",
                "purchase_order_id": ("procurement_purchase_orders" if table == "inventory_receipts" else "procurement_manual_purchase_orders"),
                "receipt_id": ("inventory_receipts" if table == "inventory_receipt_lines" else "manual_inventory_receipts"),
                "purchase_order_item_id": ("procurement_purchase_order_items" if table == "inventory_receipt_lines" else "procurement_manual_purchase_order_items"),
                "item_id": "inventory_items",
                "bin_id": "inventory_bins",
                "receipt_line_id": "inventory_receipt_lines",
            }[columns[0]]
            from hashlib import sha1
            short_name = (
                f"fk_{table[:28]}_{columns[0][:12]}_"
                f"{sha1(name.encode()).hexdigest()[:8]}"
            )
            op.create_foreign_key(
                op.f(short_name), table, referred, list(columns), ["id"]
            )

    for table in ("inventory_receipt_lines", "manual_inventory_receipt_lines"):
        if table in tables and "company_id" in _columns(bind, table):
            indexes = {x.get("name") for x in sa.inspect(bind).get_indexes(table)}
            index_name = f"ix_{table}_company_id"
            if index_name in indexes:
                op.drop_index(index_name, table_name=table)
            op.drop_column(table, "company_id")

    for table, columns, name in (
        ("inventory_warehouses", ("company_id", "id"), "uq_inventory_warehouse_company_id"),
        ("inventory_bins", ("company_id", "id"), "uq_inventory_bin_company_id"),
        ("inventory_receipts", ("company_id", "id"), "uq_inventory_receipt_company_id"),
        ("inventory_movements", ("company_id", "id"), "uq_inventory_movement_company_id"),
        ("manual_inventory_receipts", ("company_id", "id"), "uq_manual_inventory_receipt_company_id"),
        ("procurement_purchase_order_items", ("company_id", "id"), "uq_purchase_order_item_company_id"),
        ("procurement_manual_purchase_order_items", ("company_id", "id"), "uq_manual_po_item_company_id"),
    ):
        if table in tables and _has_unique(bind, table, columns):
            op.drop_constraint(name, table, type_="unique")
