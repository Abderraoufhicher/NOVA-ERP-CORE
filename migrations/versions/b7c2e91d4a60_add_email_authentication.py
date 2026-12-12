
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


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_auth_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "api_keys" not in existing:
        op.create_table(
            "api_keys",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("key_hash", sa.String(64), nullable=False),
            sa.Column("key_prefix", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_api_keys_user_id", "api_keys", ["user_id"])
        op.create_index("ix_api_keys_key_hash", "api_keys", ["key_hash"], unique=True)
    if "user_security" not in existing:
        op.create_table(
            "user_security",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("totp_secret_enc", sa.Text(), nullable=True),
            sa.Column("pending_secret_enc", sa.Text(), nullable=True),
            sa.Column("totp_enabled", sa.Boolean(), nullable=False),
            sa.Column("backup_code_hashes", sa.JSON(), nullable=False),
            sa.Column("last_totp_counter", sa.Integer(), nullable=False),
            sa.Column("last_challenge_jti", sa.String(64), nullable=True),
        )
    if "revoked_access_tokens" not in existing:
        op.create_table(
            "revoked_access_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("jti", sa.String(64), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_revoked_access_tokens_jti", "revoked_access_tokens", ["jti"], unique=True)
        op.create_index("ix_revoked_access_tokens_user_id", "revoked_access_tokens", ["user_id"])
        op.create_index("ix_revoked_access_tokens_expires_at", "revoked_access_tokens", ["expires_at"])
    if "platform_admin_grants" not in existing:
        op.create_table(
            "platform_admin_grants",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("scopes", sa.JSON(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("user_id", name="uq_platform_admin_grant_user"),
        )
        op.create_index("ix_platform_admin_grants_user_id", "platform_admin_grants", ["user_id"])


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


    _recovery_create_auth_tables()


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
