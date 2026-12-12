"""Add general-ledger opening balance batches."""
from alembic import op
import sqlalchemy as sa

revision = "ob20261206a"
down_revision = "pay20261206a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "opening_balance_batches",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("batch_number",sa.String(60),nullable=False),
        sa.Column("opening_date",sa.Date(),nullable=False),
        sa.Column("currency",sa.String(3),nullable=False),
        sa.Column("total_debit",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("total_credit",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("status",sa.String(20),nullable=False,server_default="draft"),
        sa.Column("journal_entry_id",sa.String(36),unique=True),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("approved_by",sa.Integer(),sa.ForeignKey("users.id")),
        sa.Column("approved_at",sa.DateTime(timezone=True)),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","journal_entry_id"],["ledger_journal_entries.company_id","ledger_journal_entries.id"],name="fk_opening_batch_company_journal",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","id",name="uq_opening_batch_company_id"),
        sa.UniqueConstraint("company_id","batch_number",name="uq_opening_batch_company_number"),
        sa.UniqueConstraint("company_id","opening_date",name="uq_opening_batch_company_date"),
        sa.CheckConstraint("status IN ('draft','approved','pending_post','posted','void')",name="ck_opening_batch_status"),
        sa.CheckConstraint("total_debit >= 0 AND total_credit >= 0",name="ck_opening_batch_totals"),
    )
    op.create_index("ix_opening_balance_batches_company_id","opening_balance_batches",["company_id"])
    op.create_table(
        "opening_balance_lines",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("batch_id",sa.String(36),nullable=False),
        sa.Column("account_id",sa.String(36),nullable=False),
        sa.Column("description",sa.Text()),
        sa.Column("debit",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("credit",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.ForeignKeyConstraint(["company_id","batch_id"],["opening_balance_batches.company_id","opening_balance_batches.id"],name="fk_opening_line_company_batch",ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id","account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_opening_line_company_account",ondelete="RESTRICT"),
        sa.UniqueConstraint("batch_id","account_id",name="uq_opening_line_batch_account"),
        sa.CheckConstraint("(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)",name="ck_opening_line_one_side"),
    )
    op.create_index("ix_opening_balance_lines_company_id","opening_balance_lines",["company_id"])
    op.create_index("ix_opening_balance_lines_batch_id","opening_balance_lines",["batch_id"])
    op.create_index("ix_opening_balance_lines_account_id","opening_balance_lines",["account_id"])


def downgrade():
    op.drop_table("opening_balance_lines")
    op.drop_table("opening_balance_batches")
