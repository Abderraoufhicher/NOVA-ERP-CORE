"""Separate NOVA Developer drafts from published company modules."""

from alembic import op
import sqlalchemy as sa

revision = "nd20261205a"
down_revision = "hr20261205a"
branch_labels = None
depends_on = None


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_custom_module_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "company_custom_modules" not in existing:
        # is_published is added by this revision's upgrade below.
        op.create_table(
            "company_custom_modules",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("fields", sa.JSON(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_custom_modules_company_id", "company_custom_modules", ["company_id"])
    if "company_custom_records" not in existing:
        op.create_table(
            "company_custom_records",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("module_id", sa.String(36), sa.ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_custom_records_company_id", "company_custom_records", ["company_id"])
        op.create_index("ix_company_custom_records_module_id", "company_custom_records", ["module_id"])
    if "company_biometric_device_tokens" not in existing:
        # expires_at is added by dev20261212a.
        op.create_table(
            "company_biometric_device_tokens",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("module_id", sa.String(36), sa.ForeignKey("company_custom_modules.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("device_name", sa.String(120), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_company_biometric_device_tokens_company_id", "company_biometric_device_tokens", ["company_id"])
        op.create_index("ix_company_biometric_device_tokens_module_id", "company_biometric_device_tokens", ["module_id"])


def upgrade() -> None:
    _recovery_create_custom_module_tables()
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_custom_modules"
    if table_name not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(table_name)}
    if "is_published" not in columns:
        op.add_column(
            table_name,
            sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_name = "company_custom_modules"
    if table_name in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        if "is_published" in columns:
            op.drop_column(table_name, "is_published")
