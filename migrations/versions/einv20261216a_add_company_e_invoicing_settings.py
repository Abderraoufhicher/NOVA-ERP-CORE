"""Add company-scoped optional electronic-invoicing settings and audit."""
from alembic import op
import sqlalchemy as sa

revision = "einv20261216a"
down_revision = "rqi20261215b"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "company_e_invoicing_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("e_invoicing_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("country_code", sa.String(2), nullable=False, server_default="AE"),
        sa.Column("standard_code", sa.String(40), nullable=True),
        sa.Column("provider_code", sa.String(80), nullable=True),
        sa.Column("environment", sa.String(16), nullable=False, server_default="sandbox"),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enabled_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", name="uq_company_e_invoicing_settings_company"),
        sa.CheckConstraint("length(country_code) = 2", name="ck_einv_settings_country_code"),
        sa.CheckConstraint("environment IN ('sandbox', 'production')", name="ck_einv_settings_environment"),
        sa.CheckConstraint("standard_code IS NULL OR length(standard_code) <= 40", name="ck_einv_settings_standard_code"),
    )
    op.create_index("ix_company_e_invoicing_settings_company_id", "company_e_invoicing_settings", ["company_id"])

    op.create_table(
        "company_e_invoicing_audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("old_value_json", sa.Text(), nullable=True),
        sa.Column("new_value_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_e_invoicing_audit_events_company_id", "company_e_invoicing_audit_events", ["company_id"])
    op.create_index("ix_einv_audit_company_created", "company_e_invoicing_audit_events", ["company_id", "created_at"])


def downgrade():
    op.drop_index("ix_einv_audit_company_created", table_name="company_e_invoicing_audit_events")
    op.drop_index("ix_company_e_invoicing_audit_events_company_id", table_name="company_e_invoicing_audit_events")
    op.drop_table("company_e_invoicing_audit_events")
    op.drop_index("ix_company_e_invoicing_settings_company_id", table_name="company_e_invoicing_settings")
    op.drop_table("company_e_invoicing_settings")
