"""Add per-user session version for password-reset invalidation.

Revision ID: auth20261214b
Revises: chq20261214a
"""
from alembic import op
import sqlalchemy as sa


revision = "auth20261214b"
down_revision = "proc20261212v"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("users"):
        raise RuntimeError("Users table must exist before adding auth_version")
    columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "auth_version" not in columns:
        op.add_column(
            "users",
            sa.Column("auth_version", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("users"):
        columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
        if "auth_version" in columns:
            op.drop_column("users", "auth_version")
