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
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("auth_action_tokens")}
    if "company_id" not in columns:
        op.add_column(
            "auth_action_tokens",
            sa.Column("company_id", sa.String(length=36), nullable=True),
        )
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("auth_action_tokens")}
    if "ix_auth_action_tokens_company_id" not in indexes:
        op.create_index(
            "ix_auth_action_tokens_company_id",
            "auth_action_tokens",
            ["company_id"],
            unique=False,
        )


def downgrade() -> None:
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("auth_action_tokens")}
    if "ix_auth_action_tokens_company_id" in indexes:
        op.drop_index("ix_auth_action_tokens_company_id", table_name="auth_action_tokens")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("auth_action_tokens")}
    if "company_id" in columns:
        op.drop_column("auth_action_tokens", "company_id")
