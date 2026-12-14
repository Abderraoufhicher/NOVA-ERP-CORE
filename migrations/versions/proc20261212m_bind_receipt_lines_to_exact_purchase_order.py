"""Bind receipt lines to the exact purchase order on their receipt header."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212m"
down_revision = "proc20261212l"
branch_labels = None
depends_on = None


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def _assert_clean(bind, label, query):
    count = bind.execute(sa.text(query)).scalar_one()
    if count:
        raise RuntimeError(
            f"Cannot bind {label}: found {count} inconsistent receipt line(s). "
            "Resolve the source mismatch before retrying; no rows were changed."
        )


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    _assert_clean(bind, "RFQ receipt lines", """
        SELECT COUNT(*)
        FROM inventory_receipt_lines l
        LEFT JOIN inventory_receipts r
          ON r.company_id = l.company_id AND r.id = l.receipt_id
        LEFT JOIN procurement_purchase_order_items poi
          ON poi.company_id = l.company_id AND poi.id = l.purchase_order_item_id
        WHERE r.id IS NULL OR poi.id IS NULL
           OR r.purchase_order_id <> poi.purchase_order_id
    """)
    _assert_clean(bind, "manual receipt lines", """
        SELECT COUNT(*)
        FROM manual_inventory_receipt_lines l
        LEFT JOIN manual_inventory_receipts r
          ON r.company_id = l.company_id AND r.id = l.receipt_id
        LEFT JOIN procurement_manual_purchase_order_items poi
          ON poi.company_id = l.company_id AND poi.id = l.purchase_order_item_id
        WHERE r.id IS NULL OR poi.id IS NULL
           OR r.purchase_order_id <> poi.purchase_order_id
    """)

    for table, constraint in (
        ("inventory_receipts", "uq_inventory_receipt_company_order_id"),
        ("manual_inventory_receipts", "uq_manual_inventory_receipt_company_order_id"),
    ):
        if not _has_unique(bind, table, constraint):
            op.create_unique_constraint(
                constraint, table, ["company_id", "id", "purchase_order_id"]
            )

    for table, receipt_table, prefix in (
        ("inventory_receipt_lines", "inventory_receipts", "inventory_receipt_line"),
        ("manual_inventory_receipt_lines", "manual_inventory_receipts", "manual_inventory_receipt_line"),
    ):
        columns = {column["name"] for column in sa.inspect(bind).get_columns(table)}
        if "purchase_order_id" not in columns:
            op.add_column(table, sa.Column("purchase_order_id", sa.String(36), nullable=True))
        op.execute(sa.text(f"""
            UPDATE {table} AS line
            SET purchase_order_id = receipt.purchase_order_id
            FROM {receipt_table} AS receipt
            WHERE receipt.company_id = line.company_id
              AND receipt.id = line.receipt_id
              AND line.purchase_order_id IS NULL
        """))
        op.alter_column(table, "purchase_order_id", existing_type=sa.String(36), nullable=False)

        receipt_fk = f"fk_{prefix}_company_receipt_order"
        if not _has_fk(bind, table, receipt_fk):
            op.create_foreign_key(
                receipt_fk, table, receipt_table,
                ["company_id", "receipt_id", "purchase_order_id"],
                ["company_id", "id", "purchase_order_id"],
                ondelete="RESTRICT",
            )

        po_table = (
            "procurement_purchase_order_items"
            if table == "inventory_receipt_lines"
            else "procurement_manual_purchase_order_items"
        )
        po_fk = f"fk_{prefix}_company_order_po_item"
        if not _has_fk(bind, table, po_fk):
            op.create_foreign_key(
                po_fk, table, po_table,
                ["company_id", "purchase_order_id", "purchase_order_item_id"],
                ["company_id", "purchase_order_id", "id"],
                ondelete="RESTRICT",
            )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, prefix in (
        ("inventory_receipt_lines", "inventory_receipt_line"),
        ("manual_inventory_receipt_lines", "manual_inventory_receipt_line"),
    ):
        if table in tables:
            for suffix in ("company_order_po_item", "company_receipt_order"):
                name = f"fk_{prefix}_{suffix}"
                if _has_fk(bind, table, name):
                    op.drop_constraint(name, table, type_="foreignkey")
            columns = {column["name"] for column in sa.inspect(bind).get_columns(table)}
            if "purchase_order_id" in columns:
                op.drop_column(table, "purchase_order_id")

    for table, constraint in (
        ("inventory_receipts", "uq_inventory_receipt_company_order_id"),
        ("manual_inventory_receipts", "uq_manual_inventory_receipt_company_order_id"),
    ):
        if table in tables and _has_unique(bind, table, constraint):
            op.drop_constraint(constraint, table, type_="unique")
