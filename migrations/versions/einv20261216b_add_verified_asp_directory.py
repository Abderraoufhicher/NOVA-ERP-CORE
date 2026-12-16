"""Add verified shared ASP directory for tenant-level provider selection."""
from alembic import op
import sqlalchemy as sa

revision = "einv20261216b"
down_revision = "einv20261216a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "e_invoicing_providers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("provider_code", sa.String(80), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("country_code", sa.String(2), nullable=False),
        sa.Column("accreditation_status", sa.String(32), nullable=False),
        sa.Column("accreditation_number", sa.String(120)),
        sa.Column("website_url", sa.String(1000)),
        sa.Column("contact_email", sa.String(254)),
        sa.Column("contact_phone", sa.String(120)),
        sa.Column("official_source_url", sa.String(1000)),
        sa.Column("last_verified_at", sa.DateTime(timezone=True)),
        sa.Column("supported_standards_json", sa.Text(), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider_code", name="uq_einv_provider_code"),
        sa.CheckConstraint("length(country_code) = 2", name="ck_einv_provider_country"),
        sa.CheckConstraint(
            "accreditation_status IN ('pending_verification', 'accredited', 'suspended', 'withdrawn')",
            name="ck_einv_provider_accreditation_status",
        ),
    )
    op.create_index("ix_einv_provider_country_active", "e_invoicing_providers", ["country_code", "is_active"])


def downgrade():
    op.drop_index("ix_einv_provider_country_active", table_name="e_invoicing_providers")
    op.drop_table("e_invoicing_providers")
