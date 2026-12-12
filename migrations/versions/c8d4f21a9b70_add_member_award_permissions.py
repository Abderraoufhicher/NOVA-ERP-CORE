
"""Add individual award approval permission to company memberships."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d4f21a9b70"
down_revision: Union[str, Sequence[str], None] = "b7c2e91d4a60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "company_memberships" not in inspector.get_table_names():
        raise RuntimeError(
            "Migration stopped: company_memberships table is missing."
        )

    columns = {
        column["name"]
        for column in inspector.get_columns("company_memberships")
    }

    if "can_approve_awards" not in columns:
        op.add_column(
            "company_memberships",
            sa.Column(
                "can_approve_awards",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "company_memberships" not in inspector.get_table_names():
        return

    columns = {
        column["name"]
        for column in inspector.get_columns("company_memberships")
    }

    if "can_approve_awards" in columns:
        op.drop_column(
            "company_memberships",
            "can_approve_awards",
        )
