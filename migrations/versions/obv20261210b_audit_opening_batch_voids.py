"""Audit controlled voids of opening balance batches.

Schema inspection keeps this migration safe for databases where an earlier
deployment already applied part of the intended schema.
"""
from alembic import op
import sqlalchemy as sa

revision = "obv20261210b"
down_revision = "fxv20261210a"
branch_labels = None
depends_on = None


def _state():
    inspector = sa.inspect(op.get_bind())
    columns = {item["name"] for item in inspector.get_columns("opening_balance_batches")}
    uniques = inspector.get_unique_constraints("opening_balance_batches")
    indexes = inspector.get_indexes("opening_balance_batches")
    return columns, uniques, indexes


def upgrade():
    columns, uniques, indexes = _state()
    old_name = "uq_opening_batch_company_date_currency"
    active_name = "uq_opening_batch_company_date_currency_active"
    old_unique_names = {item.get("name") for item in uniques}
    active_index_exists = any(item.get("name") == active_name for item in indexes)
    # A previous deployment may have represented this uniqueness as a plain
    # unique index rather than a table constraint. Remove that index too.
    standalone_old_indexes = [
        item for item in indexes
        if item.get("unique")
        and item.get("column_names") == ["company_id", "opening_date", "currency"]
        and not item.get("duplicates_constraint")
    ]
    if old_name not in old_unique_names:
        for item in standalone_old_indexes:
            op.drop_index(item["name"], table_name="opening_balance_batches")

    with op.batch_alter_table("opening_balance_batches") as batch_op:
        if old_name in old_unique_names:
            batch_op.drop_constraint(old_name, type_="unique")
        for name, column in (
            ("voided_by", sa.Column("voided_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True)),
            ("voided_at", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True)),
            ("void_reason", sa.Column("void_reason", sa.Text(), nullable=True)),
        ):
            if name not in columns:
                batch_op.add_column(column)

    if not active_index_exists:
        op.create_index(
            active_name,
            "opening_balance_batches",
            ["company_id", "opening_date", "currency"],
            unique=True,
            postgresql_where=sa.text("status <> 'void'"),
            sqlite_where=sa.text("status <> 'void'"),
        )


def downgrade():
    bind = op.get_bind()
    columns, uniques, indexes = _state()
    duplicate = bind.execute(sa.text(
        "SELECT company_id, opening_date, currency FROM opening_balance_batches "
        "GROUP BY company_id, opening_date, currency HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError(
            "Cannot restore the unconditional opening-batch unique constraint "
            "while voided replacement batches share a date and currency."
        )

    active_name = "uq_opening_batch_company_date_currency_active"
    if any(item.get("name") == active_name for item in indexes):
        op.drop_index(active_name, table_name="opening_balance_batches")

    target_columns = ["company_id", "opening_date", "currency"]
    already_unique = any(item.get("column_names") == target_columns for item in uniques)
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        for name in ("void_reason", "voided_at", "voided_by"):
            if name in columns:
                batch_op.drop_column(name)
        if not already_unique:
            batch_op.create_unique_constraint(
                "uq_opening_batch_company_date_currency",
                target_columns,
            )
