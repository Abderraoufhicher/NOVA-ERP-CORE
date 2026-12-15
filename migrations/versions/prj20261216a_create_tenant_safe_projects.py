"""Create tenant-safe projects and project-team assignments.

Revision ID: prj20261216a
Revises: rqi20261215b
"""
from alembic import op
import sqlalchemy as sa

revision = "prj20261216a"
down_revision = "rqi20261215b"
branch_labels = None
depends_on = None


def _enable_tenant_rls(table_name: str, policy_name: str) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(f'ALTER TABLE "{table_name}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table_name}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'''CREATE POLICY "{policy_name}" ON "{table_name}"
            USING (company_id = NULLIF(current_setting('app.company_id', true), ''))
            WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), ''))'''
        )


def upgrade() -> None:
    op.create_table(
        "procurement_projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("code", sa.String(60), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("budget_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="AED"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "id", name="uq_project_company_id"),
        sa.UniqueConstraint("company_id", "code", name="uq_project_company_code"),
        sa.CheckConstraint("status IN ('planned','active','on_hold','completed','cancelled')", name="ck_project_status"),
        sa.CheckConstraint("budget_amount IS NULL OR budget_amount >= 0", name="ck_project_budget_nonnegative"),
        sa.CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="ck_project_dates_ordered"),
    )
    op.create_index("ix_procurement_projects_company_id", "procurement_projects", ["company_id"])

    op.create_table(
        "procurement_project_memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("membership_id", sa.String(36), nullable=False),
        sa.Column("project_role", sa.String(30), nullable=False, server_default="project_member"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["company_id", "project_id"],
            ["procurement_projects.company_id", "procurement_projects.id"],
            name="fk_project_membership_project_company",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "membership_id"],
            ["company_memberships.company_id", "company_memberships.id"],
            name="fk_project_membership_company_membership",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("company_id", "project_id", "membership_id", name="uq_project_membership_assignment"),
        sa.CheckConstraint(
            "project_role IN ('project_manager','project_engineer','site_supervisor','project_member','project_viewer')",
            name="ck_project_membership_role",
        ),
    )
    op.create_index("ix_procurement_project_memberships_company_id", "procurement_project_memberships", ["company_id"])
    op.create_index("ix_procurement_project_memberships_project_id", "procurement_project_memberships", ["project_id"])
    op.create_index("ix_procurement_project_memberships_membership_id", "procurement_project_memberships", ["membership_id"])

    _enable_tenant_rls("procurement_projects", "procurement_projects_tenant_isolation")
    _enable_tenant_rls("procurement_project_memberships", "procurement_project_memberships_tenant_isolation")


def downgrade() -> None:
    op.drop_index("ix_procurement_project_memberships_membership_id", table_name="procurement_project_memberships")
    op.drop_index("ix_procurement_project_memberships_project_id", table_name="procurement_project_memberships")
    op.drop_index("ix_procurement_project_memberships_company_id", table_name="procurement_project_memberships")
    op.drop_table("procurement_project_memberships")
    op.drop_index("ix_procurement_projects_company_id", table_name="procurement_projects")
    op.drop_table("procurement_projects")
