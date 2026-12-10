
"""Add project and category fields to purchase requests and RFQs."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a7c9e2d4b610"
down_revision: Union[str, Sequence[str], None] = "f5a8c2d91e40"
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


def _add_missing_columns(table_name: str, columns: dict) -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if table_name not in inspector.get_table_names():
        raise RuntimeError(
            f"Required table '{table_name}' does not exist."
        )

    existing = {
        column["name"]
        for column in inspector.get_columns(table_name)
    }

    missing = [
        (name, column_type)
        for name, column_type in columns.items()
        if name not in existing
    ]

    if not missing:
        return

    with op.batch_alter_table(table_name) as batch_op:
        for name, column_type in missing:
            batch_op.add_column(
                sa.Column(name, column_type, nullable=True)
            )


def upgrade() -> None:
    for table_name, columns in NEW_COLUMNS.items():
        _add_missing_columns(table_name, columns)


def downgrade() -> None:
    bind = op.get_bind()

    for table_name, columns in reversed(list(NEW_COLUMNS.items())):
        inspector = sa.inspect(bind)

        if table_name not in inspector.get_table_names():
            continue

        existing = {
            column["name"]
            for column in inspector.get_columns(table_name)
        }

        removable = [
            name
            for name in columns
            if name in existing
        ]

        if not removable:
            continue

        with op.batch_alter_table(table_name) as batch_op:
            for name in removable:
                batch_op.drop_column(name)
