"""Bind purchase-order lines to the exact quotation awarded to the order."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261216a"
down_revision = "roles20261216a"
branch_labels = None
depends_on = None

PO_UNIQUE = "uq_po_rfq_id_quotation"
QUOTE_ITEM_UNIQUE = "uq_procurement_quotation_item_rfq_quotation_id"
ORDER_FK = "fk_purchase_order_item_exact_order_quotation"
LINE_FK = "fk_purchase_order_item_exact_quotation_line"
SOURCE_CHECK = "ck_po_item_source_quotation_required"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def _has_check(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_check_constraints(table))


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "procurement_purchase_orders",
        "procurement_purchase_order_items",
        "procurement_quotation_items",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Exact purchase-order quotation migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    item_columns = _columns(bind, "procurement_purchase_order_items")
    if "source_quotation_item_id" not in item_columns:
        raise RuntimeError(
            "Exact purchase-order quotation migration stopped: source quotation item column is missing."
        )

    mismatches = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM procurement_purchase_order_items poi
        JOIN procurement_purchase_orders po
          ON po.id = poi.purchase_order_id
         AND po.rfq_id = poi.rfq_id
        LEFT JOIN procurement_quotation_items qi
          ON qi.id = poi.source_quotation_item_id
         AND qi.rfq_id = poi.rfq_id
        WHERE poi.source_quotation_item_id IS NOT NULL
          AND (qi.id IS NULL OR qi.quotation_id <> po.quotation_id)
    """)).scalar_one() or 0)
    if mismatches:
        raise RuntimeError(
            "Exact purchase-order quotation migration blocked: "
            f"{mismatches} purchase-order line(s) reference a quotation other than "
            "the order's awarded quotation. Repair these records before retrying; "
            "no data was changed."
        )

    if "source_quotation_id" not in item_columns:
        op.add_column(
            "procurement_purchase_order_items",
            sa.Column("source_quotation_id", sa.String(length=36), nullable=True),
        )

    bind.execute(sa.text("""
        UPDATE procurement_purchase_order_items
        SET source_quotation_id = (
            SELECT po.quotation_id
            FROM procurement_purchase_orders po
            WHERE po.id = procurement_purchase_order_items.purchase_order_id
              AND po.rfq_id = procurement_purchase_order_items.rfq_id
        )
        WHERE source_quotation_item_id IS NOT NULL
          AND source_quotation_id IS NULL
    """))

    if not _has_unique(bind, "procurement_purchase_orders", PO_UNIQUE):
        op.create_unique_constraint(
            PO_UNIQUE, "procurement_purchase_orders",
            ["rfq_id", "id", "quotation_id"],
        )
    if not _has_unique(bind, "procurement_quotation_items", QUOTE_ITEM_UNIQUE):
        op.create_unique_constraint(
            QUOTE_ITEM_UNIQUE, "procurement_quotation_items",
            ["rfq_id", "quotation_id", "id"],
        )
    if not _has_check(bind, "procurement_purchase_order_items", SOURCE_CHECK):
        op.create_check_constraint(
            SOURCE_CHECK, "procurement_purchase_order_items",
            "source_quotation_item_id IS NULL OR source_quotation_id IS NOT NULL",
        )
    if not _has_fk(bind, "procurement_purchase_order_items", ORDER_FK):
        op.create_foreign_key(
            ORDER_FK,
            "procurement_purchase_order_items",
            "procurement_purchase_orders",
            ["rfq_id", "purchase_order_id", "source_quotation_id"],
            ["rfq_id", "id", "quotation_id"],
            ondelete="RESTRICT",
        )
    if not _has_fk(bind, "procurement_purchase_order_items", LINE_FK):
        op.create_foreign_key(
            LINE_FK,
            "procurement_purchase_order_items",
            "procurement_quotation_items",
            ["rfq_id", "source_quotation_id", "source_quotation_item_id"],
            ["rfq_id", "quotation_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_purchase_order_items" in tables:
        if _has_fk(bind, "procurement_purchase_order_items", LINE_FK):
            op.drop_constraint(LINE_FK, "procurement_purchase_order_items", type_="foreignkey")
        if _has_fk(bind, "procurement_purchase_order_items", ORDER_FK):
            op.drop_constraint(ORDER_FK, "procurement_purchase_order_items", type_="foreignkey")
        if _has_check(bind, "procurement_purchase_order_items", SOURCE_CHECK):
            op.drop_constraint(SOURCE_CHECK, "procurement_purchase_order_items", type_="check")
        if "source_quotation_id" in _columns(bind, "procurement_purchase_order_items"):
            op.drop_column("procurement_purchase_order_items", "source_quotation_id")
    if "procurement_quotation_items" in tables and _has_unique(bind, "procurement_quotation_items", QUOTE_ITEM_UNIQUE):
        op.drop_constraint(QUOTE_ITEM_UNIQUE, "procurement_quotation_items", type_="unique")
    if "procurement_purchase_orders" in tables and _has_unique(bind, "procurement_purchase_orders", PO_UNIQUE):
        op.drop_constraint(PO_UNIQUE, "procurement_purchase_orders", type_="unique")
