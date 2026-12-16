"""Lock ASP selection after first electronic-invoicing activation."""
from alembic import op
import sqlalchemy as sa

revision = "einv20261216d"
down_revision = "einv20261216c"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "company_e_invoicing_settings",
        sa.Column("provider_change_locked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("""
        UPDATE company_e_invoicing_settings AS settings
        SET provider_change_locked = TRUE
        WHERE settings.e_invoicing_enabled IS TRUE
           OR EXISTS (
               SELECT 1
               FROM company_e_invoicing_audit_events AS audit
               WHERE audit.company_id = settings.company_id
                 AND audit.new_value_json LIKE '%"e_invoicing_enabled": true%'
           )
    """)


def downgrade():
    op.drop_column("company_e_invoicing_settings", "provider_change_locked")
