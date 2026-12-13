"""Bind company approval action tokens to their exact registration.

Revision ID: auth20261213a
Revises: proc20261212v
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "auth20261213a"
down_revision: Union[str, Sequence[str], None] = "proc20261212v"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "auth_action_tokens",
        sa.Column("company_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_auth_action_tokens_company_id",
        "auth_action_tokens",
        ["company_id"],
        unique=False,
    )
    # Old approval links have no safe company association. Retire them once;
    # the owner queue remains available from pending company memberships.
    op.execute(
        sa.text(
            "UPDATE auth_action_tokens "
            "SET used_at = CURRENT_TIMESTAMP "
            "WHERE purpose = 'company_approval' "
            "AND company_id IS NULL AND used_at IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_action_tokens_company_id",
        table_name="auth_action_tokens",
    )
    op.drop_column("auth_action_tokens", "company_id")
