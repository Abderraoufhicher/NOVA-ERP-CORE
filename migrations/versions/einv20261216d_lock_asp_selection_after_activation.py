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


def downgrade():
    op.drop_column("company_e_invoicing_settings", "provider_change_locked")
