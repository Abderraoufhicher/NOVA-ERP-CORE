"""Support separate foreign-currency opening balance batches.

Existing batches remain in the company base currency at an exchange rate of 1.
The migration tolerates databases where the legacy unique constraint has
already been removed or equivalent schema objects have been provisioned.
"""
from alembic import op
import sqlalchemy as sa

revision = "ob20261210a"
down_revision = "fxr20261210c"
branch_labels = None
depends_on = None


def _schema_state():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns("opening_balance_batches")}
    uniques = inspector.get_unique_constraints("opening_balance_batches")
    indexes = inspector.get_indexes("opening_balance_batches")
    return bind, columns, uniques, indexes


def upgrade():
    bind, columns, uniques, indexes = _schema_state()
    legacy_name = "uq_opening_batch_company_date"
    target_name = "uq_opening_batch_company_date_currency"
    target_columns = ["company_id", "opening_date", "currency"]

    unique_names = {item.get("name") for item in uniques}
    equivalent_constraint = any(
        item.get("column_names") == target_columns for item in uniques
    )
    standalone_indexes = [
        item for item in indexes
        if item.get("unique")
        and item.get("column_names") == target_columns
        and not item.get("duplicates_constraint")
    ]
    # Normalize a standalone unique index into a named UNIQUE constraint so
    # the following void-audit migration can replace it with a partial index.
    if not equivalent_constraint:
        for item in standalone_indexes:
            op.drop_index(item["name"], table_name="opening_balance_batches")

    with op.batch_alter_table("opening_balance_batches") as batch_op:
        if legacy_name in unique_names:
            batch_op.drop_constraint(legacy_name, type_="unique")
        if "exchange_rate" not in columns:
            batch_op.add_column(
                sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1")
            )
        if not equivalent_constraint and target_name not in unique_names:
            batch_op.create_unique_constraint(target_name, target_columns)


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {item["name"] for item in inspector.get_columns("opening_balance_batches")}
    uniques = inspector.get_unique_constraints("opening_balance_batches")
    indexes = inspector.get_indexes("opening_balance_batches")

    if "exchange_rate" in columns:
        foreign_batches = bind.execute(sa.text(
            "SELECT count(*) FROM opening_balance_batches b "
            "JOIN companies c ON c.id = b.company_id "
            "WHERE b.currency <> c.currency OR b.exchange_rate <> 1"
        )).scalar_one()
        if foreign_batches:
            raise RuntimeError(
                "Cannot downgrade while foreign-currency opening batches exist; "
                "their translated base-currency values must be preserved."
            )

    duplicate = bind.execute(sa.text(
        "SELECT company_id, opening_date FROM opening_balance_batches "
        "GROUP BY company_id, opening_date HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError(
            "Cannot downgrade while multiple currency opening batches share a company/date."
        )

    target_name = "uq_opening_batch_company_date_currency"
    unique_names = {item.get("name") for item in uniques}
    with op.batch_alter_table("opening_balance_batches") as batch_op:
        if target_name in unique_names:
            batch_op.drop_constraint(target_name, type_="unique")
        else:
            for item in indexes:
                if item.get("name") == target_name and item.get("unique"):
                    op.drop_index(target_name, table_name="opening_balance_batches")
                    break
        if "exchange_rate" in columns:
            batch_op.drop_column("exchange_rate")
        legacy_exists = any(
            item.get("column_names") == ["company_id", "opening_date"]
            for item in uniques
        ) or any(
            item.get("unique") and item.get("column_names") == ["company_id", "opening_date"]
            for item in indexes
        )
        if not legacy_exists:
            batch_op.create_unique_constraint(
                "uq_opening_batch_company_date",
                ["company_id", "opening_date"],
            )
