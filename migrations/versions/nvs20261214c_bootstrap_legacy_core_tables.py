"""Bootstrap missing legacy and authentication tables for fresh installations.

Revision ID: nvs20261214c
Revises: nvs20261214b

The original application schema predates the Alembic chain. Existing installations
may already contain these tables, while a fresh self-hosted installation does not.
Create only absent tables using explicit Alembic DDL. Core commerce and account
security tables are intentionally retained on downgrade to avoid deleting user data.
"""
from alembic import op
import sqlalchemy as sa


revision = "nvs20261214c"
down_revision = "nvs20261214b"
branch_labels = None
depends_on = None


def _missing(table_name: str) -> bool:
    return not sa.inspect(op.get_bind()).has_table(table_name)


def upgrade() -> None:
    # Legacy commerce tables are part of the application's baseline schema.
    # Existing tables are left untouched; new installs receive explicit DDL.
    if _missing("stores"):
        op.create_table(
            "stores",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("city", sa.String(80), nullable=False),
            sa.Column("phone", sa.String(20), nullable=False),
            sa.Column("is_approved", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_stores_name", "stores", ["name"])

    if _missing("products"):
        op.create_table(
            "products",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
            sa.Column("name", sa.String(150), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("category", sa.String(80), nullable=False),
            sa.Column("unit", sa.String(20), nullable=False),
            sa.Column("price", sa.Numeric(12, 2), nullable=False),
            sa.Column("stock_qty", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_products_name", "products", ["name"])
        op.create_index("ix_products_category", "products", ["category"])

    if _missing("orders"):
        op.create_table(
            "orders",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("client_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("note", sa.Text()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if _missing("order_items"):
        op.create_table(
            "order_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
            sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
            sa.Column("qty", sa.Integer(), nullable=False),
            sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        )

    # Authentication state must also exist on a clean installation.
    if _missing("revoked_access_tokens"):
        op.create_table(
            "revoked_access_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("jti", sa.String(64), nullable=False, unique=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_revoked_access_tokens_jti", "revoked_access_tokens", ["jti"], unique=True)
        op.create_index("ix_revoked_access_tokens_user_id", "revoked_access_tokens", ["user_id"])
        op.create_index("ix_revoked_access_tokens_expires_at", "revoked_access_tokens", ["expires_at"])

    if _missing("user_security"):
        op.create_table(
            "user_security",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("totp_secret_enc", sa.Text()),
            sa.Column("pending_secret_enc", sa.Text()),
            sa.Column("totp_enabled", sa.Boolean(), nullable=False),
            sa.Column("backup_code_hashes", sa.JSON(), nullable=False),
            sa.Column("last_totp_counter", sa.Integer(), nullable=False),
            sa.Column("last_challenge_jti", sa.String(64)),
        )


def downgrade() -> None:
    # These are baseline commerce/authentication tables, not disposable feature
    # tables. Keep them (and any user/security data) when rolling back this
    # compatibility bootstrap revision.
    pass
