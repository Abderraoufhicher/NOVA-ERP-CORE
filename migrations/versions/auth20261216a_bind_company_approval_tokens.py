"""Bind company-approval action tokens to the exact registration."""

from alembic import op
import sqlalchemy as sa


revision = "auth20261216a"
down_revision = "rqi20261215b"
branch_labels = None
depends_on = None


TABLE = "auth_action_tokens"
COLUMN = "company_id"
INDEX = "ix_auth_action_tokens_company_id"


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(
            TABLE,
            sa.Column(COLUMN, sa.String(length=36), nullable=True),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, [COLUMN], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX in indexes:
        op.drop_index(INDEX, table_name=TABLE)
    columns = {column["name"] for column in sa.inspect(bind).get_columns(TABLE)}
    if COLUMN in columns:
        op.drop_column(TABLE, COLUMN)
