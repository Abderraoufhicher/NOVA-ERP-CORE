"""Persist specialist Fetch.ai accounting audit assessments."""
from alembic import op
import sqlalchemy as sa

revision = "aia20261211b"
down_revision = "aia20261211a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "accounting_ai_audit_agent_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(100), nullable=False),
        sa.Column("agent_key", sa.String(60), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("assessments", sa.JSON(), nullable=False),
        sa.Column("caveats", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "request_id", "agent_key", name="uq_accounting_ai_agent_report_request"),
    )
    for column in ("company_id", "request_id", "agent_key"):
        op.create_index(f"ix_accounting_ai_audit_agent_reports_{column}", "accounting_ai_audit_agent_reports", [column])


def downgrade():
    for column in ("agent_key", "request_id", "company_id"):
        op.drop_index(f"ix_accounting_ai_audit_agent_reports_{column}", table_name="accounting_ai_audit_agent_reports")
    op.drop_table("accounting_ai_audit_agent_reports")
