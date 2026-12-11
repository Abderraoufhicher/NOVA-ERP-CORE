"""Persist company-scoped accounting AI audit findings and run history."""
from alembic import op
import sqlalchemy as sa

revision = "aia20261211a"
down_revision = ("fxr20261210c", "mrg20261210c")
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "accounting_ai_audit_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("agent_key", sa.String(60), nullable=False),
        sa.Column("rule_code", sa.String(80), nullable=False),
        sa.Column("severity", sa.String(12), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("recommendation", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(60), nullable=False),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("resolution_note", sa.Text()),
        sa.UniqueConstraint("company_id", "fingerprint", name="uq_accounting_ai_finding_fingerprint"),
        sa.CheckConstraint("status IN ('open','acknowledged','resolved')", name="ck_accounting_ai_finding_status"),
        sa.CheckConstraint("severity IN ('critical','high','medium','low','info')", name="ck_accounting_ai_finding_severity"),
    )
    for column in ("company_id", "agent_key", "severity", "status"):
        op.create_index(f"ix_accounting_ai_audit_findings_{column}", "accounting_ai_audit_findings", [column])
    op.create_table(
        "accounting_ai_audit_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_key", sa.String(64), nullable=False),
        sa.Column("trigger", sa.String(24), nullable=False, server_default="manual"),
        sa.Column("findings_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "run_key", name="uq_accounting_ai_run_company_key"),
    )
    op.create_index("ix_accounting_ai_audit_runs_company_id", "accounting_ai_audit_runs", ["company_id"])


def downgrade():
    op.drop_index("ix_accounting_ai_audit_runs_company_id", table_name="accounting_ai_audit_runs")
    op.drop_table("accounting_ai_audit_runs")
    for column in ("status", "severity", "agent_key", "company_id"):
        op.drop_index(f"ix_accounting_ai_audit_findings_{column}", table_name="accounting_ai_audit_findings")
    op.drop_table("accounting_ai_audit_findings")
