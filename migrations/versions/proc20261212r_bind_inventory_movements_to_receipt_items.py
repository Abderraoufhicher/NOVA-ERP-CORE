"""Bind stock receipt movements to the exact item on their receipt line."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212r"
down_revision = "proc20261212q"
branch_labels = None
depends_on = None

RFQ_UNIQUE = "uq_inventory_receipt_line_company_item"
MANUAL_UNIQUE = "uq_manual_inventory_receipt_line_company_item"
RFQ_FK = "fk_inventory_movement_receipt_line_item"
MANUAL_FK = "fk_inventory_movement_manual_receipt_line_item"


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    required = {"inventory_movements", "inventory_receipt_lines", "manual_inventory_receipt_lines"}
    missing = required - tables
    if missing:
        raise RuntimeError(
            "Inventory receipt movement migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    mismatches = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM inventory_movements m
        LEFT JOIN inventory_receipt_lines l
          ON l.company_id = m.company_id AND l.id = m.receipt_line_id
        WHERE m.receipt_line_id IS NOT NULL
          AND (l.id IS NULL OR l.item_id <> m.item_id)
    """)).scalar_one() or 0)
    manual_mismatches = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM inventory_movements m
        LEFT JOIN manual_inventory_receipt_lines l
          ON l.company_id = m.company_id AND l.id = m.source_receipt_line_id
        WHERE m.source_receipt_line_id IS NOT NULL
          AND (l.id IS NULL OR l.item_id <> m.item_id)
    """)).scalar_one() or 0)
    if mismatches or manual_mismatches:
        raise RuntimeError(
            "Inventory receipt movement migration blocked: "
            f"{mismatches} RFQ receipt movement(s) and "
            f"{manual_mismatches} manual receipt movement(s) have missing or mismatched source items. "
            "Review and repair these records before retrying; no data was changed."
        )

    for table, name in (
        ("inventory_receipt_lines", RFQ_UNIQUE),
        ("manual_inventory_receipt_lines", MANUAL_UNIQUE),
    ):
        if not _has_unique(bind, table, name):
            op.create_unique_constraint(name, table, ["company_id", "id", "item_id"])

    if not _has_fk(bind, "inventory_movements", RFQ_FK):
        op.create_foreign_key(
            RFQ_FK,
            "inventory_movements",
            "inventory_receipt_lines",
            ["company_id", "receipt_line_id", "item_id"],
            ["company_id", "id", "item_id"],
            ondelete="RESTRICT",
        )

    if not _has_fk(bind, "inventory_movements", MANUAL_FK):
        op.create_foreign_key(
            MANUAL_FK,
            "inventory_movements",
            "manual_inventory_receipt_lines",
            ["company_id", "source_receipt_line_id", "item_id"],
            ["company_id", "id", "item_id"],
            ondelete="RESTRICT",
        )


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "inventory_movements" in tables:
        for name in (MANUAL_FK, RFQ_FK):
            if _has_fk(bind, "inventory_movements", name):
                op.drop_constraint(name, "inventory_movements", type_="foreignkey")
    for table, name in (
        ("manual_inventory_receipt_lines", MANUAL_UNIQUE),
        ("inventory_receipt_lines", RFQ_UNIQUE),
    ):
        if table in tables and _has_unique(bind, table, name):
            op.drop_constraint(name, table, type_="unique")
