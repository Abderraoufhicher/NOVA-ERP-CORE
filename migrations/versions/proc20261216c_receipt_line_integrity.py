"""Enforce positive and unique purchase-order receipt lines."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261216c"
down_revision = "proc20261216b"
branch_labels = None
depends_on = None

SPECS = (
    (
        "inventory_receipt_lines",
        "ck_inventory_receipt_line_quantity_positive",
        "uq_inventory_receipt_line_receipt_po_item",
    ),
    (
        "manual_inventory_receipt_lines",
        "ck_manual_inventory_receipt_line_quantity_positive",
        "uq_manual_inventory_receipt_line_receipt_po_item",
    ),
)


def _checks(bind, table):
    return {
        item.get("name")
        for item in sa.inspect(bind).get_check_constraints(table)
    }


def _uniques(bind, table):
    return {
        item.get("name")
        for item in sa.inspect(bind).get_unique_constraints(table)
    }


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    missing = {table for table, _check, _unique in SPECS} - tables
    if missing:
        raise RuntimeError(
            "Receipt-line integrity migration stopped; missing tables: "
            + ", ".join(sorted(missing))
        )

    problems = []
    for table, check_name, unique_name in SPECS:
        nonpositive = int(bind.execute(sa.text(
            f"SELECT COUNT(*) FROM {table} WHERE quantity <= 0"
        )).scalar_one() or 0)
        duplicates = int(bind.execute(sa.text(f"""
            SELECT COUNT(*) FROM (
                SELECT company_id, receipt_id, purchase_order_item_id
                FROM {table}
                GROUP BY company_id, receipt_id, purchase_order_item_id
                HAVING COUNT(*) > 1
            ) duplicate_lines
        """)).scalar_one() or 0)
        if nonpositive or duplicates:
            problems.append(
                f"{table}: {nonpositive} non-positive quantity row(s), "
                f"{duplicates} duplicate receipt/order-line group(s)"
            )
    if problems:
        raise RuntimeError(
            "Receipt-line integrity migration blocked: "
            + "; ".join(problems)
            + ". Resolve these records before retrying; no data was changed."
        )

    for table, check_name, unique_name in SPECS:
        if check_name not in _checks(bind, table):
            op.create_check_constraint(check_name, table, "quantity > 0")
        if unique_name not in _uniques(bind, table):
            op.create_unique_constraint(
                unique_name, table,
                ["company_id", "receipt_id", "purchase_order_item_id"],
            )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, check_name, unique_name in reversed(SPECS):
        if table not in tables:
            continue
        if unique_name in _uniques(bind, table):
            op.drop_constraint(unique_name, table, type_="unique")
        if check_name in _checks(bind, table):
            op.drop_constraint(check_name, table, type_="check")
