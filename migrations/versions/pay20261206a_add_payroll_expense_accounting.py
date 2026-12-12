"""Add payroll and employee expense accounting foundation."""
from alembic import op
import sqlalchemy as sa

revision = "pay20261206a"
down_revision = "bn20261206a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("company_memberships") as batch_op:
        batch_op.create_unique_constraint("uq_company_membership_company_id", ["company_id", "id"])

    op.create_table(
        "payroll_compensations",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("membership_id",sa.String(36),nullable=False),
        sa.Column("currency",sa.String(3),nullable=False),
        sa.Column("base_salary",sa.Numeric(18,4),nullable=False),
        sa.Column("allowances",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("fixed_deductions",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("effective_from",sa.Date(),nullable=False),
        sa.Column("is_active",sa.Boolean(),nullable=False,server_default=sa.true()),
        sa.Column("updated_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","membership_id"],["company_memberships.company_id","company_memberships.id"],name="fk_payroll_comp_company_member",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","membership_id",name="uq_payroll_comp_company_member"),
        sa.CheckConstraint("currency = upper(currency)",name="ck_payroll_comp_currency_upper"),
        sa.CheckConstraint("base_salary >= 0 AND allowances >= 0 AND fixed_deductions >= 0",name="ck_payroll_comp_nonnegative"),
    )
    op.create_index("ix_payroll_compensations_company_id","payroll_compensations",["company_id"])
    op.create_index("ix_payroll_compensations_membership_id","payroll_compensations",["membership_id"])

    op.create_table(
        "payroll_runs",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("run_number",sa.String(60),nullable=False),
        sa.Column("period_start",sa.Date(),nullable=False),
        sa.Column("period_end",sa.Date(),nullable=False),
        sa.Column("pay_date",sa.Date(),nullable=False),
        sa.Column("currency",sa.String(3),nullable=False),
        sa.Column("gross_total",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("deductions_total",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("net_total",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("status",sa.String(20),nullable=False,server_default="draft"),
        sa.Column("journal_entry_id",sa.String(36),unique=True),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("approved_by",sa.Integer(),sa.ForeignKey("users.id")),
        sa.Column("approved_at",sa.DateTime(timezone=True)),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","journal_entry_id"],["ledger_journal_entries.company_id","ledger_journal_entries.id"],name="fk_payroll_run_company_journal",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","id",name="uq_payroll_run_company_id"),
        sa.UniqueConstraint("company_id","run_number",name="uq_payroll_run_company_number"),
        sa.UniqueConstraint("company_id","period_start","period_end",name="uq_payroll_run_company_period"),
        sa.CheckConstraint("period_end >= period_start",name="ck_payroll_run_period"),
        sa.CheckConstraint("status IN ('draft','approved','pending_post','posted','void')",name="ck_payroll_run_status"),
        sa.CheckConstraint("gross_total >= 0 AND deductions_total >= 0 AND net_total >= 0",name="ck_payroll_run_totals"),
    )
    op.create_index("ix_payroll_runs_company_id","payroll_runs",["company_id"])

    op.create_table(
        "payroll_run_lines",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("run_id",sa.String(36),nullable=False),
        sa.Column("membership_id",sa.String(36),nullable=False),
        sa.Column("employee_name",sa.String(200),nullable=False),
        sa.Column("department",sa.String(120)),
        sa.Column("base_salary",sa.Numeric(18,4),nullable=False),
        sa.Column("allowances",sa.Numeric(18,4),nullable=False),
        sa.Column("deductions",sa.Numeric(18,4),nullable=False),
        sa.Column("net_amount",sa.Numeric(18,4),nullable=False),
        sa.ForeignKeyConstraint(["company_id","run_id"],["payroll_runs.company_id","payroll_runs.id"],name="fk_payroll_line_company_run",ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id","membership_id"],["company_memberships.company_id","company_memberships.id"],name="fk_payroll_line_company_member",ondelete="RESTRICT"),
        sa.UniqueConstraint("run_id","membership_id",name="uq_payroll_line_run_member"),
        sa.CheckConstraint("base_salary >= 0 AND allowances >= 0 AND deductions >= 0 AND net_amount >= 0",name="ck_payroll_line_nonnegative"),
    )
    op.create_index("ix_payroll_run_lines_company_id","payroll_run_lines",["company_id"])
    op.create_index("ix_payroll_run_lines_run_id","payroll_run_lines",["run_id"])
    op.create_index("ix_payroll_run_lines_membership_id","payroll_run_lines",["membership_id"])

    op.create_table(
        "expense_claims",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("membership_id",sa.String(36),nullable=False),
        sa.Column("claim_number",sa.String(60),nullable=False),
        sa.Column("expense_date",sa.Date(),nullable=False),
        sa.Column("category",sa.String(100),nullable=False),
        sa.Column("description",sa.Text(),nullable=False),
        sa.Column("vendor_name",sa.String(160)),
        sa.Column("receipt_reference",sa.String(100)),
        sa.Column("currency",sa.String(3),nullable=False),
        sa.Column("amount",sa.Numeric(18,4),nullable=False),
        sa.Column("tax_amount",sa.Numeric(18,4),nullable=False,server_default="0"),
        sa.Column("total_amount",sa.Numeric(18,4),nullable=False),
        sa.Column("expense_account_id",sa.String(36),nullable=True),
        sa.Column("status",sa.String(20),nullable=False,server_default="submitted"),
        sa.Column("journal_entry_id",sa.String(36),unique=True),
        sa.Column("submitted_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("approved_by",sa.Integer(),sa.ForeignKey("users.id")),
        sa.Column("approved_at",sa.DateTime(timezone=True)),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","membership_id"],["company_memberships.company_id","company_memberships.id"],name="fk_expense_claim_company_member",ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id","expense_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_expense_claim_company_expense_account",ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id","journal_entry_id"],["ledger_journal_entries.company_id","ledger_journal_entries.id"],name="fk_expense_claim_company_journal",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","id",name="uq_expense_claim_company_id"),
        sa.UniqueConstraint("company_id","claim_number",name="uq_expense_claim_company_number"),
        sa.CheckConstraint("amount > 0 AND tax_amount >= 0 AND total_amount = amount + tax_amount",name="ck_expense_claim_amounts"),
        sa.CheckConstraint("status IN ('submitted','approved','rejected','pending_post','posted','void')",name="ck_expense_claim_status"),
    )
    op.create_index("ix_expense_claims_company_id","expense_claims",["company_id"])
    op.create_index("ix_expense_claims_membership_id","expense_claims",["membership_id"])


def downgrade():
    op.drop_table("expense_claims")
    op.drop_table("payroll_run_lines")
    op.drop_table("payroll_runs")
    op.drop_table("payroll_compensations")
    with op.batch_alter_table("company_memberships") as batch_op:
        batch_op.drop_constraint("uq_company_membership_company_id",type_="unique")
