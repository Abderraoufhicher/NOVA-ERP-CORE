"""Add approval-gated infrastructure execution records.

Infrastructure plans and plan audits are provisioned by the preceding
infrastructure-plans migration on fresh databases, or may already exist from
an earlier SQLAlchemy create_all startup. This migration creates only the new
execution and execution-audit tables.
"""

from alembic import op
import sqlalchemy as sa

revision = "ie20261206a"
down_revision = "ip20261206a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "company_infrastructure_executions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("company_infrastructure_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("plan_digest", sa.String(length=64), nullable=False),
        sa.Column("operation_key", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("approval_acknowledgement", sa.JSON(), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("company_id", "plan_id", name="uq_company_infrastructure_execution_plan"),
    )
    op.create_index("ix_company_infrastructure_executions_company_id", "company_infrastructure_executions", ["company_id"])
    op.create_index("ix_company_infrastructure_executions_plan_id", "company_infrastructure_executions", ["plan_id"])
    op.create_index("ix_company_infrastructure_executions_plan_digest", "company_infrastructure_executions", ["plan_digest"])
    op.create_index("ix_company_infrastructure_executions_status", "company_infrastructure_executions", ["status"])

    op.create_table(
        "company_infrastructure_execution_audits",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("execution_id", sa.String(length=36), sa.ForeignKey("company_infrastructure_executions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_company_infrastructure_execution_audits_company_id", "company_infrastructure_execution_audits", ["company_id"])
    op.create_index("ix_company_infrastructure_execution_audits_execution_id", "company_infrastructure_execution_audits", ["execution_id"])


def downgrade() -> None:
    op.drop_index("ix_company_infrastructure_execution_audits_execution_id", table_name="company_infrastructure_execution_audits")
    op.drop_index("ix_company_infrastructure_execution_audits_company_id", table_name="company_infrastructure_execution_audits")
    op.drop_table("company_infrastructure_execution_audits")
    op.drop_index("ix_company_infrastructure_executions_status", table_name="company_infrastructure_executions")
    op.drop_index("ix_company_infrastructure_executions_plan_digest", table_name="company_infrastructure_executions")
    op.drop_index("ix_company_infrastructure_executions_plan_id", table_name="company_infrastructure_executions")
    op.drop_index("ix_company_infrastructure_executions_company_id", table_name="company_infrastructure_executions")
    op.drop_table("company_infrastructure_executions")
