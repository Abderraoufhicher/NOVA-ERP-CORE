"""Add reusable company-scoped quotation scoring profiles.

Revision ID: qsp20261215a
Revises: sup20261215b
"""
from alembic import op
import sqlalchemy as sa

revision = "qsp20261215a"
down_revision = "sup20261215b"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    op.create_table(
        "procurement_scoring_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("weights", sa.JSON(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "name", name="uq_proc_scoring_profile_company_name"),
        sa.UniqueConstraint("company_id", "id", name="uq_proc_scoring_profile_company_id"),
    )
    op.create_index(
        "ix_procurement_scoring_profiles_company_id",
        "procurement_scoring_profiles",
        ["company_id"],
        unique=False,
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE procurement_scoring_profiles ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE procurement_scoring_profiles FORCE ROW LEVEL SECURITY")
        op.execute("""
            CREATE POLICY procurement_scoring_profiles_tenant_isolation
            ON procurement_scoring_profiles
            USING (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
            WITH CHECK (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
        """)


def downgrade():
    op.drop_index(
        "ix_procurement_scoring_profiles_company_id",
        table_name="procurement_scoring_profiles",
    )
    op.drop_table("procurement_scoring_profiles")
