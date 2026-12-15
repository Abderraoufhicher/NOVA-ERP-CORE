"""Add company-scoped heartbeat-only infrastructure connectors."""

from alembic import op
import sqlalchemy as sa

revision = "if20261206a"
down_revision = "cp20261205a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_infrastructure_connectors",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("connector_version", sa.String(length=40), nullable=True),
        sa.Column("health_status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("backup_status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("company_id", name="uq_company_infrastructure_connector"),
    )
    op.create_index(
        "ix_company_infrastructure_connectors_company_id",
        "company_infrastructure_connectors",
        ["company_id"],
    )

    op.create_table(
        "company_infrastructure_connector_audits",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connector_id", sa.String(length=36), sa.ForeignKey("company_infrastructure_connectors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_company_infrastructure_connector_audits_company_id",
        "company_infrastructure_connector_audits",
        ["company_id"],
    )
    op.create_index(
        "ix_company_infrastructure_connector_audits_connector_id",
        "company_infrastructure_connector_audits",
        ["connector_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_company_infrastructure_connector_audits_connector_id",
        table_name="company_infrastructure_connector_audits",
    )
    op.drop_index(
        "ix_company_infrastructure_connector_audits_company_id",
        table_name="company_infrastructure_connector_audits",
    )
    op.drop_table("company_infrastructure_connector_audits")
    op.drop_index(
        "ix_company_infrastructure_connectors_company_id",
        table_name="company_infrastructure_connectors",
    )
    op.drop_table("company_infrastructure_connectors")
