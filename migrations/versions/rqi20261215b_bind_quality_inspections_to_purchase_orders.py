"""Bind quality inspections to the exact RFQ or manual purchase order source."""

from alembic import op
import sqlalchemy as sa


revision = "rqi20261215b"
down_revision = ("bvr20261215a", "sup20261215b")
branch_labels = None
depends_on = None


def _assert_clean(bind, label, sql):
    count = int(bind.execute(sa.text(sql)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"Cannot bind receipt inspections to {label}: found {count} "
            "inconsistent inspection row(s). Correct the source records "
            "explicitly; no rows were reassigned."
        )


def _has_fk(bind, table, name):
    return any(fk.get("name") == name for fk in sa.inspect(bind).get_foreign_keys(table))


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    required = {
        "procurement_receipt_inspections",
        "procurement_purchase_orders",
        "procurement_purchase_order_items",
        "procurement_manual_purchase_orders",
        "procurement_manual_purchase_order_items",
        "inventory_receipts",
        "manual_inventory_receipts",
    }
    missing = required - tables
    if missing:
        raise RuntimeError("Receipt inspection migration stopped; missing tables: " + ", ".join(sorted(missing)))

    _assert_clean(bind, "RFQ purchase orders", """
        SELECT COUNT(*)
        FROM procurement_receipt_inspections i
        LEFT JOIN procurement_purchase_orders p
          ON p.company_id = i.company_id AND p.id = i.purchase_order_id
        LEFT JOIN procurement_purchase_order_items pi
          ON pi.company_id = i.company_id
         AND pi.purchase_order_id = i.purchase_order_id
         AND pi.id = i.purchase_order_item_id
        LEFT JOIN inventory_receipts r
          ON r.company_id = i.company_id AND r.id = i.inventory_receipt_id
        WHERE i.purchase_order_type = 'rfq'
          AND (p.id IS NULL OR pi.id IS NULL OR r.id IS NULL
               OR r.purchase_order_id <> i.purchase_order_id
               OR i.manual_receipt_id IS NOT NULL)
    """)
    _assert_clean(bind, "manual purchase orders", """
        SELECT COUNT(*)
        FROM procurement_receipt_inspections i
        LEFT JOIN procurement_manual_purchase_orders p
          ON p.company_id = i.company_id AND p.id = i.purchase_order_id
        LEFT JOIN procurement_manual_purchase_order_items pi
          ON pi.company_id = i.company_id
         AND pi.purchase_order_id = i.purchase_order_id
         AND pi.id = i.purchase_order_item_id
        LEFT JOIN manual_inventory_receipts r
          ON r.company_id = i.company_id AND r.id = i.manual_receipt_id
        WHERE i.purchase_order_type = 'manual'
          AND (p.id IS NULL OR pi.id IS NULL OR r.id IS NULL
               OR r.purchase_order_id <> i.purchase_order_id
               OR i.inventory_receipt_id IS NOT NULL)
    """)
    _assert_clean(bind, "purchase-order type", """
        SELECT COUNT(*) FROM procurement_receipt_inspections
        WHERE purchase_order_type NOT IN ('rfq', 'manual')
           OR purchase_order_id IS NULL OR purchase_order_item_id IS NULL
    """)

    columns = {item["name"] for item in sa.inspect(bind).get_columns("procurement_receipt_inspections")}
    if "manual_purchase_order_id" not in columns:
        op.add_column("procurement_receipt_inspections", sa.Column("manual_purchase_order_id", sa.String(36), nullable=True))
    if "manual_purchase_order_item_id" not in columns:
        op.add_column("procurement_receipt_inspections", sa.Column("manual_purchase_order_item_id", sa.String(36), nullable=True))

    op.execute(sa.text("""
        UPDATE procurement_receipt_inspections
        SET manual_purchase_order_id = purchase_order_id,
            manual_purchase_order_item_id = purchase_order_item_id
        WHERE purchase_order_type = 'manual'
    """))
    op.alter_column("procurement_receipt_inspections", "purchase_order_id", existing_type=sa.String(36), nullable=True)
    op.alter_column("procurement_receipt_inspections", "purchase_order_item_id", existing_type=sa.String(36), nullable=True)
    op.execute(sa.text("""
        UPDATE procurement_receipt_inspections
        SET purchase_order_id = NULL, purchase_order_item_id = NULL
        WHERE purchase_order_type = 'manual'
    """))

    if _has_unique(bind, "procurement_receipt_inspections", "uq_proc_receipt_inspection_manual_receipt_line"):
        op.drop_constraint("uq_proc_receipt_inspection_manual_receipt_line", "procurement_receipt_inspections", type_="unique")
    op.create_unique_constraint(
        "uq_proc_receipt_inspection_manual_receipt_line",
        "procurement_receipt_inspections",
        ["company_id", "manual_receipt_id", "manual_purchase_order_item_id"],
    )

    op.create_check_constraint(
        "ck_proc_receipt_inspection_exactly_one_po_source",
        "procurement_receipt_inspections",
        "(purchase_order_type = 'rfq' AND purchase_order_id IS NOT NULL "
        "AND purchase_order_item_id IS NOT NULL AND manual_purchase_order_id IS NULL "
        "AND manual_purchase_order_item_id IS NULL) OR "
        "(purchase_order_type = 'manual' AND purchase_order_id IS NULL "
        "AND purchase_order_item_id IS NULL AND manual_purchase_order_id IS NOT NULL "
        "AND manual_purchase_order_item_id IS NOT NULL)",
    )

    constraints = (
        ("fk_proc_receipt_inspection_company_rfq_order", ["company_id", "purchase_order_id"], "procurement_purchase_orders", ["company_id", "id"]),
        ("fk_proc_receipt_inspection_company_rfq_order_item", ["company_id", "purchase_order_id", "purchase_order_item_id"], "procurement_purchase_order_items", ["company_id", "purchase_order_id", "id"]),
        ("fk_proc_receipt_inspection_company_manual_order", ["company_id", "manual_purchase_order_id"], "procurement_manual_purchase_orders", ["company_id", "id"]),
        ("fk_proc_receipt_inspection_company_manual_order_item", ["company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"], "procurement_manual_purchase_order_items", ["company_id", "purchase_order_id", "id"]),
    )
    for name, local, remote_table, remote in constraints:
        if not _has_fk(bind, "procurement_receipt_inspections", name):
            op.create_foreign_key(name, "procurement_receipt_inspections", remote_table, local, remote, ondelete="RESTRICT")

    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("procurement_receipt_inspections")}
    if "ix_procurement_receipt_inspections_manual_purchase_order_id" not in indexes:
        op.create_index("ix_procurement_receipt_inspections_manual_purchase_order_id", "procurement_receipt_inspections", ["manual_purchase_order_id"])
    if "ix_procurement_receipt_inspections_manual_purchase_order_item_id" not in indexes:
        op.create_index("ix_procurement_receipt_inspections_manual_purchase_order_item_id", "procurement_receipt_inspections", ["manual_purchase_order_item_id"])


def downgrade():
    bind = op.get_bind()
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("procurement_receipt_inspections")}
    for name in ("ix_procurement_receipt_inspections_manual_purchase_order_item_id", "ix_procurement_receipt_inspections_manual_purchase_order_id"):
        if name in indexes:
            op.drop_index(name, table_name="procurement_receipt_inspections")
    for name in (
        "fk_proc_receipt_inspection_company_manual_order_item",
        "fk_proc_receipt_inspection_company_manual_order",
        "fk_proc_receipt_inspection_company_rfq_order_item",
        "fk_proc_receipt_inspection_company_rfq_order",
    ):
        if _has_fk(bind, "procurement_receipt_inspections", name):
            op.drop_constraint(name, "procurement_receipt_inspections", type_="foreignkey")
    op.drop_constraint("ck_proc_receipt_inspection_exactly_one_po_source", "procurement_receipt_inspections", type_="check")
    op.drop_constraint("uq_proc_receipt_inspection_manual_receipt_line", "procurement_receipt_inspections", type_="unique")
    op.create_unique_constraint(
        "uq_proc_receipt_inspection_manual_receipt_line",
        "procurement_receipt_inspections",
        ["company_id", "manual_receipt_id", "purchase_order_item_id"],
    )
    op.execute(sa.text("""
        UPDATE procurement_receipt_inspections
        SET purchase_order_id = manual_purchase_order_id,
            purchase_order_item_id = manual_purchase_order_item_id
        WHERE purchase_order_type = 'manual'
    """))
    op.alter_column("procurement_receipt_inspections", "purchase_order_id", existing_type=sa.String(36), nullable=False)
    op.alter_column("procurement_receipt_inspections", "purchase_order_item_id", existing_type=sa.String(36), nullable=False)
    op.drop_column("procurement_receipt_inspections", "manual_purchase_order_item_id")
    op.drop_column("procurement_receipt_inspections", "manual_purchase_order_id")
