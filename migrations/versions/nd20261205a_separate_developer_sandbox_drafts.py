"""Separate NOVA Developer drafts from published company modules."""

from alembic import op
import sqlalchemy as sa

revision = "nd20261205a"
down_revision = "hr20261205a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_custom_modules"
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "is_published" not in columns:
        op.add_column(
            table_name,
            sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_custom_modules"
    if table_name in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "is_published" in columns:
            op.drop_column(table_name, "is_published")
