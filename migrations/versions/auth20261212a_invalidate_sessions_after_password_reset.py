"""Invalidate existing NOVA sessions after password recovery."""
from alembic import op
import sqlalchemy as sa


revision = "auth20261212a"
down_revision = ("ivfx20261210a", "aib20261211b")
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "users" not in sa.inspect(bind).get_table_names():
        raise RuntimeError("Users table must exist before adding auth_version")
    columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "auth_version" not in columns:
        op.add_column(
            "users",
            sa.Column("auth_version", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade():
    bind = op.get_bind()
    if "users" in sa.inspect(bind).get_table_names():
        columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
        if "auth_version" in columns:
            op.drop_column("users", "auth_version")
