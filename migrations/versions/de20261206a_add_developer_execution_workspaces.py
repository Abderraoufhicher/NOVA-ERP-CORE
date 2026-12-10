"""Add company-isolated NOVA Developer execution workspaces."""

from alembic import op
import sqlalchemy as sa

revision = "de20261206a"
down_revision = "ie20261206a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "company_developer_workspaces" in inspector.get_table_names():
        return
    op.create_table(
        "company_developer_workspaces",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="ready"),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("snapshot_digest", sa.String(length=64), nullable=False),
        sa.Column("preview", sa.JSON(), nullable=False),
        sa.Column("test_report", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("company_id", "request_id", name="uq_developer_workspace_company_request"),
    )
    op.create_index("ix_company_developer_workspaces_company_id", "company_developer_workspaces", ["company_id"])
    op.create_index("ix_company_developer_workspaces_request_id", "company_developer_workspaces", ["request_id"])
    op.create_index("ix_company_developer_workspaces_status", "company_developer_workspaces", ["status"])


def downgrade() -> None:
    op.drop_index("ix_company_developer_workspaces_status", table_name="company_developer_workspaces")
    op.drop_index("ix_company_developer_workspaces_request_id", table_name="company_developer_workspaces")
    op.drop_index("ix_company_developer_workspaces_company_id", table_name="company_developer_workspaces")
    op.drop_table("company_developer_workspaces")
