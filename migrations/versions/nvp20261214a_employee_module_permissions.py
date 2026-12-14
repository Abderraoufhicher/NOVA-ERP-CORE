"""Merge employee-access migration heads and add module assignment columns."""
from alembic import op
import sqlalchemy as sa

revision = "nvp20261214a"
down_revision = ("nvs20261214c", "proc20261213a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("company_memberships")}
    if "visible_modules" not in columns:
        op.add_column("company_memberships", sa.Column("visible_modules", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))
    if "editable_modules" not in columns:
        op.add_column("company_memberships", sa.Column("editable_modules", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))
    if "can_manage_member_modules" not in columns:
        op.add_column("company_memberships", sa.Column("can_manage_member_modules", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("company_memberships")}
    for name in ("can_manage_member_modules", "editable_modules", "visible_modules"):
        if name in columns:
            op.drop_column("company_memberships", name)
