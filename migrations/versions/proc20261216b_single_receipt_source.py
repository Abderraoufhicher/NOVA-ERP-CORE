"""Prevent a stock movement from claiming two receipt sources."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261216b"
down_revision = "proc20261216a"
branch_labels = None
depends_on = None

TABLE = "inventory_movements"
CONSTRAINT = "ck_inventory_movement_single_receipt_source"


def _has_check(bind):
    return any(
        item.get("name") == CONSTRAINT
        for item in sa.inspect(bind).get_check_constraints(TABLE)
    )


def upgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        raise RuntimeError(
            "Single receipt-source migration stopped: inventory_movements table is missing."
        )

    conflicting = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM inventory_movements
        WHERE receipt_line_id IS NOT NULL
          AND source_receipt_line_id IS NOT NULL
    """)).scalar_one() or 0)
    if conflicting:
        raise RuntimeError(
            "Single receipt-source migration blocked: "
            f"{conflicting} inventory movement(s) reference both RFQ and manual receipt lines. "
            "Resolve the ambiguous source links before retrying; no data was changed."
        )

    if not _has_check(bind):
        op.create_check_constraint(
            CONSTRAINT,
            TABLE,
            "receipt_line_id IS NULL OR source_receipt_line_id IS NULL",
        )


def downgrade():
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names() and _has_check(bind):
        op.drop_constraint(CONSTRAINT, TABLE, type_="check")
