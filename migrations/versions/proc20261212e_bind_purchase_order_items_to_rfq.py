"""Keep generated PO lines aligned with their PO and quotation RFQ."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212e"
down_revision = "proc20261212d"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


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


def _has_index(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_indexes(table)
    )


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "procurement_purchase_order_items",
        "procurement_purchase_orders",
        "procurement_quotation_items",
        "procurement_rfqs",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Purchase-order RFQ integrity migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    if "rfq_id" not in _columns(bind, "procurement_purchase_order_items"):
        op.add_column(
            "procurement_purchase_order_items",
            sa.Column("rfq_id", sa.String(length=36), nullable=True),
        )

    invalid_orders = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_items i
            LEFT JOIN procurement_purchase_orders p
              ON p.id = i.purchase_order_id
            WHERE p.id IS NULL
        """)).scalar_one() or 0
    )
    invalid_sources = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_items i
            JOIN procurement_purchase_orders p
              ON p.id = i.purchase_order_id
            LEFT JOIN procurement_quotation_items qi
              ON qi.id = i.source_quotation_item_id
            WHERE i.source_quotation_item_id IS NOT NULL
              AND (qi.id IS NULL OR qi.rfq_id <> p.rfq_id)
        """)).scalar_one() or 0
    )
    mismatched_existing = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_items i
            JOIN procurement_purchase_orders p
              ON p.id = i.purchase_order_id
            WHERE i.rfq_id IS NOT NULL
              AND i.rfq_id <> p.rfq_id
        """)).scalar_one() or 0
    )
    violations = {
        "purchase_order_item_without_parent": invalid_orders,
        "purchase_order_item_source_quotation_from_other_rfq": invalid_sources,
        "purchase_order_item_existing_rfq_mismatch": mismatched_existing,
    }
    violations = {key: value for key, value in violations.items() if value}
    if violations:
        raise RuntimeError(
            "Purchase-order RFQ integrity migration blocked by inconsistent "
            f"legacy references; review these rows before retrying: {violations}"
        )

    bind.execute(sa.text("""
        UPDATE procurement_purchase_order_items AS i
        SET rfq_id = p.rfq_id
        FROM procurement_purchase_orders AS p
        WHERE p.id = i.purchase_order_id
          AND i.rfq_id IS DISTINCT FROM p.rfq_id
    """))

    if not _has_unique(bind, "procurement_purchase_orders", ("rfq_id", "id")):
        op.create_unique_constraint(
            "uq_po_rfq_id",
            "procurement_purchase_orders",
            ["rfq_id", "id"],
        )

    op.alter_column(
        "procurement_purchase_order_items",
        "rfq_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    if not _has_index(
        bind,
        "procurement_purchase_order_items",
        "ix_procurement_purchase_order_items_rfq_id",
    ):
        op.create_index(
            "ix_procurement_purchase_order_items_rfq_id",
            "procurement_purchase_order_items",
            ["rfq_id"],
        )

    if not _has_fk(
        bind,
        "procurement_purchase_order_items",
        "fk_procurement_po_item_rfq",
    ):
        op.create_foreign_key(
            "fk_procurement_po_item_rfq",
            "procurement_purchase_order_items",
            "procurement_rfqs",
            ["rfq_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    if not _has_fk(
        bind,
        "procurement_purchase_order_items",
        "fk_purchase_order_item_matching_rfq",
    ):
        op.create_foreign_key(
            "fk_purchase_order_item_matching_rfq",
            "procurement_purchase_order_items",
            "procurement_purchase_orders",
            ["rfq_id", "purchase_order_id"],
            ["rfq_id", "id"],
            ondelete="RESTRICT",
        )
    if not _has_fk(
        bind,
        "procurement_purchase_order_items",
        "fk_purchase_order_item_matching_quotation_rfq",
    ):
        op.create_foreign_key(
            "fk_purchase_order_item_matching_quotation_rfq",
            "procurement_purchase_order_items",
            "procurement_quotation_items",
            ["rfq_id", "source_quotation_item_id"],
            ["rfq_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_purchase_order_items" not in tables:
        return

    for name in (
        "fk_purchase_order_item_matching_quotation_rfq",
        "fk_purchase_order_item_matching_rfq",
        "fk_procurement_po_item_rfq",
    ):
        if _has_fk(bind, "procurement_purchase_order_items", name):
            op.drop_constraint(
                name,
                "procurement_purchase_order_items",
                type_="foreignkey",
            )

    if _has_index(
        bind,
        "procurement_purchase_order_items",
        "ix_procurement_purchase_order_items_rfq_id",
    ):
        op.drop_index(
            "ix_procurement_purchase_order_items_rfq_id",
            table_name="procurement_purchase_order_items",
        )

    if (
        "procurement_purchase_orders" in tables
        and _has_unique(bind, "procurement_purchase_orders", ("rfq_id", "id"))
    ):
        op.drop_constraint(
            "uq_po_rfq_id",
            "procurement_purchase_orders",
            type_="unique",
        )

    if "rfq_id" in _columns(bind, "procurement_purchase_order_items"):
        op.drop_column("procurement_purchase_order_items", "rfq_id")
