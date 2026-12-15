"""Add supplier organization number without changing existing supplier records."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4e7a1b9d230"
down_revision: Union[str, Sequence[str], None] = "a8f3c1d9e620"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE_NAME = "procurement_suppliers"
COLUMN_NAME = "organization_number"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE_NAME not in inspector.get_table_names():
        raise RuntimeError("Migration stopped: procurement_suppliers table is missing.")
    columns = {column["name"] for column in inspector.get_columns(TABLE_NAME)}
    if COLUMN_NAME not in columns:
        op.add_column(TABLE_NAME, sa.Column(COLUMN_NAME, sa.String(length=100), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if TABLE_NAME in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns(TABLE_NAME)}
        if COLUMN_NAME in columns:
            op.drop_column(TABLE_NAME, COLUMN_NAME)
