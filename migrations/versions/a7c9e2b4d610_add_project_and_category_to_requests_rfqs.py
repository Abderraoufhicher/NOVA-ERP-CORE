
"""Add project and category fields to purchase requests and RFQs."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a7c9e2b4d610"

# This migration follows the first project/category migration.
# The database inspection confirms that this revision is already
# recorded in the current database.
down_revision: Union[str, Sequence[str], None] = "a7c9e2d4b610"

branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_COLUMNS = {
    "purchase_request_items": {
        "category": sa.String(length=120),
    },
    "procurement_rfqs": {
        "project_name": sa.String(length=250),
        "cost_center": sa.String(length=120),
    },
    "procurement_rfq_items": {
        "category": sa.String(length=120),
    },
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_tables = set(inspector.get_table_names())
    required_tables = set(NEW_COLUMNS)
    missing_tables = required_tables - existing_tables

    if missing_tables:
        raise RuntimeError(
            "Migration stopped. Required tables are missing: "
            + ", ".join(sorted(missing_tables))
        )

    for table_name, columns in NEW_COLUMNS.items():
        inspector = sa.inspect(bind)

        existing_columns = {
            column["name"]
            for column in inspector.get_columns(table_name)
        }

        missing_columns = [
            (column_name, column_type)
            for column_name, column_type in columns.items()
            if column_name not in existing_columns
        ]

        if not missing_columns:
            continue

        with op.batch_alter_table(table_name) as batch_op:
            for column_name, column_type in missing_columns:
                batch_op.add_column(
                    sa.Column(
                        column_name,
                        column_type,
                        nullable=True,
                    )
                )


def downgrade() -> None:
    bind = op.get_bind()

    # Remove only the columns introduced by this migration.
    # Existing records are retained; the new optional metadata is removed.

    for table_name, columns in reversed(list(NEW_COLUMNS.items())):
        inspector = sa.inspect(bind)

        if table_name not in inspector.get_table_names():
            continue

        existing_columns = {
            column["name"]
            for column in inspector.get_columns(table_name)
        }

        removable_columns = [
            column_name
            for column_name in columns
            if column_name in existing_columns
        ]

        if not removable_columns:
            continue

        with op.batch_alter_table(table_name) as batch_op:
            for column_name in removable_columns:
                batch_op.drop_column(column_name)
