"""Add company-scoped heartbeat-only infrastructure connectors."""

from alembic import op
import sqlalchemy as sa

revision = "if20261206a"
down_revision = "cp20261205a"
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

def _recovery_create_infrastructure_profile_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "company_infrastructure_profiles" not in existing:
        op.create_table(
            "company_infrastructure_profiles",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("deployment_mode", sa.String(40), nullable=False),
            sa.Column("data_region", sa.String(100), nullable=True),
            sa.Column("data_classes", sa.JSON(), nullable=False),
            sa.Column("backup_mode", sa.String(40), nullable=False),
            sa.Column("encryption_mode", sa.String(40), nullable=False),
            sa.Column("status", sa.String(24), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", name="uq_company_infrastructure_profile"),
        )
        op.create_index("ix_company_infrastructure_profiles_company_id", "company_infrastructure_profiles", ["company_id"])
    if "company_infrastructure_audits" not in existing:
        op.create_table(
            "company_infrastructure_audits",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("profile_id", sa.String(36), sa.ForeignKey("company_infrastructure_profiles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_company_infrastructure_audits_company_id", "company_infrastructure_audits", ["company_id"])
        op.create_index("ix_company_infrastructure_audits_profile_id", "company_infrastructure_audits", ["profile_id"])


def upgrade() -> None:
    _recovery_create_infrastructure_profile_tables()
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
