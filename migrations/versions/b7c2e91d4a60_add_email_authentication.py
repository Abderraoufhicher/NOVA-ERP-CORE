
"""Add email authentication and action tokens safely.

Revision ID: b7c2e91d4a60
Revises: 1a345cce3354
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "b7c2e91d4a60"
down_revision: Union[str, Sequence[str], None] = "1a345cce3354"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)

    tables = set(inspector.get_table_names())

    if "users" not in tables:
        raise RuntimeError("Migration stopped: users table is missing.")

    # Add only missing authentication columns.
    user_columns = {
        column["name"]
        for column in inspector.get_columns("users")
    }

    if "email" not in user_columns:
        op.add_column(
            "users",
            sa.Column("email", sa.String(length=254), nullable=True),
        )

    if "email_verified" not in user_columns:
        op.add_column(
            "users",
            sa.Column(
                "email_verified",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    # Create the email index only if it does not already exist.
    inspector = inspect(bind)
    user_indexes = {
        index["name"]
        for index in inspector.get_indexes("users")
    }

    if "ix_users_email" not in user_indexes:
        op.create_index(
            "ix_users_email",
            "users",
            ["email"],
            unique=True,
        )

    # Preserve an existing auth_action_tokens table.
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    if "auth_action_tokens" not in tables:
        op.create_table(
            "auth_action_tokens",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("purpose", sa.String(length=30), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column(
                "expires_at",
                sa.DateTime(timezone=True),
                nullable=False,
            ),
            sa.Column(
                "used_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
            ),
        )
    else:
        existing_columns = {
            column["name"]
            for column in inspector.get_columns("auth_action_tokens")
        }

        required_columns = {
            "id",
            "user_id",
            "purpose",
            "token_hash",
            "expires_at",
            "used_at",
            "created_at",
        }

        missing = required_columns - existing_columns

        if missing:
            raise RuntimeError(
                "Existing auth_action_tokens table has unexpected structure. "
                "Missing columns: " + ", ".join(sorted(missing))
            )

    # Create only missing indexes.
    inspector = inspect(bind)
    token_indexes = {
        index["name"]
        for index in inspector.get_indexes("auth_action_tokens")
    }

    if "ix_auth_action_tokens_user_id" not in token_indexes:
        op.create_index(
            "ix_auth_action_tokens_user_id",
            "auth_action_tokens",
            ["user_id"],
            unique=False,
        )

    if "ix_auth_action_tokens_purpose" not in token_indexes:
        op.create_index(
            "ix_auth_action_tokens_purpose",
            "auth_action_tokens",
            ["purpose"],
            unique=False,
        )

    if "ix_auth_action_tokens_token_hash" not in token_indexes:
        op.create_index(
            "ix_auth_action_tokens_token_hash",
            "auth_action_tokens",
            ["token_hash"],
            unique=True,
        )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_action_tokens_token_hash",
        table_name="auth_action_tokens",
    )
    op.drop_index(
        "ix_auth_action_tokens_purpose",
        table_name="auth_action_tokens",
    )
    op.drop_index(
        "ix_auth_action_tokens_user_id",
        table_name="auth_action_tokens",
    )
    op.drop_table("auth_action_tokens")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_column("users", "email_verified")
    op.drop_column("users", "email")
