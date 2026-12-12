"""Add platform-wide user disable flag (users.is_active)."""
from alembic import op
import sqlalchemy as sa


revision = "usr20261212a"
down_revision = "proc20261212r"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "users" not in sa.inspect(bind).get_table_names():
        raise RuntimeError("Users table must exist before adding is_active")
    columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "is_active" not in columns:
        op.add_column(
            "users",
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
        )


def downgrade():
    bind = op.get_bind()
    if "users" in sa.inspect(bind).get_table_names():
        columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
        if "is_active" in columns:
            op.drop_column("users", "is_active")
