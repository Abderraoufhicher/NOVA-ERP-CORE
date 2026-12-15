"""Add configurable company-scoped purchase request approval matrix.

Revision ID: pam20261215a
Revises: chq20261214a, proc20261212o
"""
from alembic import op
import sqlalchemy as sa

revision = "pam20261215a"
down_revision = ("chq20261214a", "proc20261212o")
branch_labels = None
depends_on = None


def _enable_tenant_rls(table_name, policy_name):
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(f'ALTER TABLE "{table_name}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table_name}" FORCE ROW LEVEL SECURITY')
        op.execute(f'''
            CREATE POLICY "{policy_name}" ON "{table_name}"
            USING (company_id = NULLIF(current_setting('app.company_id', true), ''))
            WITH CHECK (company_id = NULLIF(current_setting('app.company_id', true), ''))
        ''')


def upgrade():
    bind = op.get_bind()
    request_columns = {c["name"] for c in sa.inspect(bind).get_columns("purchase_requests")}
    if "project_name" not in request_columns:
        op.add_column("purchase_requests", sa.Column("project_name", sa.String(length=250), nullable=True))

    op.create_table(
        "procurement_approval_policies",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("department", sa.String(length=120), nullable=True),
        sa.Column("project_name", sa.String(length=250), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("min_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("max_amount", sa.Numeric(18, 4), nullable=True),
        sa.Column("approval_roles", sa.JSON(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "id", name="uq_proc_approval_policy_company_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_proc_approval_policy_company_name"),
    )
    op.create_index("ix_procurement_approval_policies_company_id", "procurement_approval_policies", ["company_id"])

    op.create_table(
        "purchase_request_approval_steps",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("purchase_request_id", sa.String(length=36), nullable=False),
        sa.Column("policy_id", sa.String(length=36), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("approver_role", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "purchase_request_id", "step_order", name="uq_pr_approval_company_request_step"),
        sa.ForeignKeyConstraint(
            ["company_id", "purchase_request_id"],
            ["purchase_requests.company_id", "purchase_requests.id"],
            name="fk_pr_approval_company_request",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "policy_id"],
            ["procurement_approval_policies.company_id", "procurement_approval_policies.id"],
            name="fk_pr_approval_company_policy",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("step_order > 0", name="ck_pr_approval_step_order_positive"),
        sa.CheckConstraint("status IN ('queued','pending','approved','rejected')", name="ck_pr_approval_step_status"),
        sa.CheckConstraint("approver_role IN ('company_admin','procurement_manager')", name="ck_pr_approval_step_role"),
    )
    op.create_index("ix_purchase_request_approval_steps_company_id", "purchase_request_approval_steps", ["company_id"])
    op.create_index("ix_purchase_request_approval_steps_purchase_request_id", "purchase_request_approval_steps", ["purchase_request_id"])

    _enable_tenant_rls("procurement_approval_policies", "procurement_approval_policies_tenant_isolation")
    _enable_tenant_rls("purchase_request_approval_steps", "purchase_request_approval_steps_tenant_isolation")


def downgrade():
    op.drop_index("ix_purchase_request_approval_steps_purchase_request_id", table_name="purchase_request_approval_steps")
    op.drop_index("ix_purchase_request_approval_steps_company_id", table_name="purchase_request_approval_steps")
    op.drop_table("purchase_request_approval_steps")
    op.drop_index("ix_procurement_approval_policies_company_id", table_name="procurement_approval_policies")
    op.drop_table("procurement_approval_policies")
    bind = op.get_bind()
    request_columns = {c["name"] for c in sa.inspect(bind).get_columns("purchase_requests")}
    if "project_name" in request_columns:
        op.drop_column("purchase_requests", "project_name")
