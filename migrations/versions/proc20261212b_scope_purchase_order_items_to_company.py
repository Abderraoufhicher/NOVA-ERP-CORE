"""Enforce tenant ownership on generated purchase-order items."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212b"
down_revision = "proc20261212a"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _has_index(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_indexes(table)
    )


def _has_fk(bind, table, name):
    return any(
        item.get("name") == name
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {
        "procurement_purchase_order_items",
        "procurement_purchase_orders",
        "procurement_purchase_order_audits",
        "procurement_manual_purchase_order_audits",
        "procurement_manual_purchase_orders",
        "companies",
    }
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Purchase-order item tenant migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    invalid_audits = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_audits a
            LEFT JOIN procurement_purchase_orders p
              ON p.id = a.purchase_order_id
            WHERE p.id IS NULL OR a.company_id <> p.company_id
        """)).scalar_one() or 0
    )
    if invalid_audits:
        raise RuntimeError(
            "Purchase-order audit tenant migration blocked: "
            f"{invalid_audits} audit record(s) reference a missing or foreign order."
        )

    invalid_manual_audits = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_manual_purchase_order_audits a
            LEFT JOIN procurement_manual_purchase_orders p
              ON p.id = a.purchase_order_id
            WHERE p.id IS NULL OR a.company_id <> p.company_id
        """)).scalar_one() or 0
    )
    if invalid_manual_audits:
        raise RuntimeError(
            "Manual purchase-order audit tenant migration blocked: "
            f"{invalid_manual_audits} audit record(s) reference a missing or foreign order."
        )

    if "company_id" not in _columns(bind, "procurement_purchase_order_items"):
        op.add_column(
            "procurement_purchase_order_items",
            sa.Column("company_id", sa.String(length=36), nullable=True),
        )

    invalid = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_items i
            LEFT JOIN procurement_purchase_orders p
              ON p.id = i.purchase_order_id
            WHERE p.id IS NULL
        """)).scalar_one() or 0
    )
    if invalid:
        raise RuntimeError(
            "Purchase-order item tenant migration blocked: "
            f"{invalid} item(s) have no owning purchase order. "
            "Review and repair these rows before retrying."
        )

    mismatched_existing = int(
        bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM procurement_purchase_order_items i
            JOIN procurement_purchase_orders p
              ON p.id = i.purchase_order_id
            WHERE i.company_id IS NOT NULL
              AND i.company_id <> p.company_id
        """)).scalar_one() or 0
    )
    if mismatched_existing:
        raise RuntimeError(
            "Purchase-order item tenant migration blocked: "
            f"{mismatched_existing} item(s) already carry a conflicting company_id."
        )

    bind.execute(sa.text("""
        UPDATE procurement_purchase_order_items AS i
        SET company_id = p.company_id
        FROM procurement_purchase_orders AS p
        WHERE p.id = i.purchase_order_id
          AND i.company_id IS DISTINCT FROM p.company_id
    """))

    op.alter_column(
        "procurement_purchase_order_items",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    if not _has_index(
        bind,
        "procurement_purchase_order_items",
        "ix_procurement_purchase_order_items_company_id",
    ):
        op.create_index(
            "ix_procurement_purchase_order_items_company_id",
            "procurement_purchase_order_items",
            ["company_id"],
        )

    if not _has_fk(
        bind,
        "procurement_purchase_order_items",
        "fk_procurement_po_item_company",
    ):
        op.create_foreign_key(
            "fk_procurement_po_item_company",
            "procurement_purchase_order_items",
            "companies",
            ["company_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    if not _has_fk(
        bind,
        "procurement_purchase_order_audits",
        "fk_purchase_order_audit_company_order",
    ):
        op.create_foreign_key(
            "fk_purchase_order_audit_company_order",
            "procurement_purchase_order_audits",
            "procurement_purchase_orders",
            ["company_id", "purchase_order_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )

    if not _has_fk(
        bind,
        "procurement_manual_purchase_order_audits",
        "fk_manual_po_audit_company_order",
    ):
        op.create_foreign_key(
            "fk_manual_po_audit_company_order",
            "procurement_manual_purchase_order_audits",
            "procurement_manual_purchase_orders",
            ["company_id", "purchase_order_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )

    if not _has_fk(
        bind,
        "procurement_purchase_order_items",
        "fk_purchase_order_item_company_order",
    ):
        op.create_foreign_key(
            "fk_purchase_order_item_company_order",
            "procurement_purchase_order_items",
            "procurement_purchase_orders",
            ["company_id", "purchase_order_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "procurement_purchase_order_items" not in tables:
        return
    names = {
        item.get("name")
        for item in sa.inspect(bind).get_foreign_keys(
            "procurement_purchase_order_items"
        )
    }
    audit_names = {
        item.get("name")
        for item in sa.inspect(bind).get_foreign_keys(
            "procurement_purchase_order_audits"
        )
    }
    if "fk_purchase_order_audit_company_order" in audit_names:
        op.drop_constraint(
            "fk_purchase_order_audit_company_order",
            "procurement_purchase_order_audits",
            type_="foreignkey",
        )

    manual_audit_names = {
        item.get("name")
        for item in sa.inspect(bind).get_foreign_keys(
            "procurement_manual_purchase_order_audits"
        )
    }
    if "fk_manual_po_audit_company_order" in manual_audit_names:
        op.drop_constraint(
            "fk_manual_po_audit_company_order",
            "procurement_manual_purchase_order_audits",
            type_="foreignkey",
        )

    for name in (
        "fk_purchase_order_item_company_order",
        "fk_procurement_po_item_company",
    ):
        if name in names:
            op.drop_constraint(
                name,
                "procurement_purchase_order_items",
                type_="foreignkey",
            )
    if _has_index(
        bind,
        "procurement_purchase_order_items",
        "ix_procurement_purchase_order_items_company_id",
    ):
        op.drop_index(
            "ix_procurement_purchase_order_items_company_id",
            table_name="procurement_purchase_order_items",
        )
    if "company_id" in _columns(bind, "procurement_purchase_order_items"):
        op.drop_column("procurement_purchase_order_items", "company_id")
