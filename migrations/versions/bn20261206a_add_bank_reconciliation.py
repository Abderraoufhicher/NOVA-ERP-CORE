"""Add bank accounts and statement reconciliation."""
from alembic import op
import sqlalchemy as sa

revision = "bn20261206a"
down_revision = "ar20261206a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("ledger_journal_lines") as batch_op:
        batch_op.create_unique_constraint("uq_ledger_line_company_id", ["company_id", "id"])
    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_code", sa.String(32), nullable=False),
        sa.Column("bank_name", sa.String(120), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("account_last4", sa.String(4)),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("ledger_account_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id","ledger_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_bank_account_company_ledger",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","id",name="uq_bank_account_company_id"),
        sa.UniqueConstraint("company_id","account_code",name="uq_bank_account_company_code"),
        sa.CheckConstraint("status IN ('active','inactive')",name="ck_bank_account_status"),
    )
    op.create_index("ix_bank_accounts_company_id","bank_accounts",["company_id"])
    op.create_table(
        "bank_statements",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("bank_account_id",sa.String(36),nullable=False),
        sa.Column("statement_number",sa.String(80),nullable=False),
        sa.Column("period_start",sa.Date(),nullable=False),
        sa.Column("period_end",sa.Date(),nullable=False),
        sa.Column("opening_balance",sa.Numeric(18,4),nullable=False),
        sa.Column("closing_balance",sa.Numeric(18,4),nullable=False),
        sa.Column("status",sa.String(12),nullable=False,server_default="open"),
        sa.Column("reconciled_at",sa.DateTime(timezone=True)),
        sa.Column("reconciled_by",sa.Integer(),sa.ForeignKey("users.id")),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","bank_account_id"],["bank_accounts.company_id","bank_accounts.id"],name="fk_bank_statement_company_account",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","bank_account_id","statement_number",name="uq_bank_statement_number"),
        sa.UniqueConstraint("company_id","id",name="uq_bank_statement_company_id"),
        sa.CheckConstraint("period_end >= period_start",name="ck_bank_statement_dates"),
        sa.CheckConstraint("status IN ('open','reconciled')",name="ck_bank_statement_status"),
    )
    op.create_index("ix_bank_statements_company_id","bank_statements",["company_id"])
    op.create_index("ix_bank_statements_bank_account_id","bank_statements",["bank_account_id"])
    op.create_table(
        "bank_statement_lines",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("statement_id",sa.String(36),nullable=False),
        sa.Column("transaction_date",sa.Date(),nullable=False),
        sa.Column("description",sa.String(300),nullable=False),
        sa.Column("external_reference",sa.String(100)),
        sa.Column("direction",sa.String(8),nullable=False),
        sa.Column("amount",sa.Numeric(18,4),nullable=False),
        sa.Column("matched_journal_line_id",sa.String(36)),
        sa.Column("status",sa.String(12),nullable=False,server_default="unmatched"),
        sa.Column("matched_at",sa.DateTime(timezone=True)),
        sa.Column("matched_by",sa.Integer(),sa.ForeignKey("users.id")),
        sa.ForeignKeyConstraint(["company_id","statement_id"],["bank_statements.company_id","bank_statements.id"],name="fk_bank_line_company_statement",ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id","matched_journal_line_id"],["ledger_journal_lines.company_id","ledger_journal_lines.id"],name="fk_bank_line_company_journal_line",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","statement_id","external_reference",name="uq_bank_line_external_reference"),
        sa.UniqueConstraint("company_id","matched_journal_line_id",name="uq_bank_line_journal_match"),
        sa.CheckConstraint("direction IN ('inflow','outflow')",name="ck_bank_line_direction"),
        sa.CheckConstraint("amount > 0",name="ck_bank_line_amount_positive"),
        sa.CheckConstraint("status IN ('unmatched','matched')",name="ck_bank_line_status"),
    )
    op.create_index("ix_bank_statement_lines_company_id","bank_statement_lines",["company_id"])
    op.create_index("ix_bank_statement_lines_statement_id","bank_statement_lines",["statement_id"])


def downgrade():
    op.drop_table("bank_statement_lines")
    op.drop_table("bank_statements")
    op.drop_table("bank_accounts")
    with op.batch_alter_table("ledger_journal_lines") as batch_op:
        batch_op.drop_constraint("uq_ledger_line_company_id", type_="unique")
