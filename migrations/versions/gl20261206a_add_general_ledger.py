"""Create the company-scoped NOVA double-entry general ledger."""
from alembic import op
import sqlalchemy as sa

revision = "gl20261206a"
down_revision = "it20261206b"
branch_labels = None
depends_on = None


def _tables(bind):
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    tables = _tables(bind)

    if "ledger_accounts" not in tables:
        op.create_table(
            "ledger_accounts",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("code", sa.String(32), nullable=False),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("account_type", sa.String(16), nullable=False),
            sa.Column("normal_balance", sa.String(8), nullable=False),
            sa.Column("system_key", sa.String(40)),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("company_id", "code", name="uq_ledger_account_company_code"),
            sa.UniqueConstraint("company_id", "id", name="uq_ledger_account_company_id"),
            sa.CheckConstraint("account_type IN ('asset','liability','equity','revenue','expense')", name="ck_ledger_account_type"),
            sa.CheckConstraint("normal_balance IN ('debit','credit')", name="ck_ledger_account_normal_balance"),
        )
        op.create_index("ix_ledger_accounts_company_id", "ledger_accounts", ["company_id"])

    if "ledger_fiscal_periods" not in tables:
        op.create_table(
            "ledger_fiscal_periods",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="open"),
            sa.Column("closed_at", sa.DateTime(timezone=True)),
            sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.UniqueConstraint("company_id", "name", name="uq_ledger_period_company_name"),
            sa.UniqueConstraint("company_id", "id", name="uq_ledger_period_company_id"),
            sa.CheckConstraint("end_date >= start_date", name="ck_ledger_period_dates"),
            sa.CheckConstraint("status IN ('open','closed')", name="ck_ledger_period_status"),
        )
        op.create_index("ix_ledger_fiscal_periods_company_id", "ledger_fiscal_periods", ["company_id"])

    if "ledger_journal_entries" not in tables:
        op.create_table(
            "ledger_journal_entries",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("period_id", sa.String(36), nullable=False),
            sa.Column("entry_number", sa.String(40), nullable=False),
            sa.Column("entry_date", sa.Date(), nullable=False),
            sa.Column("description", sa.String(500), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("base_currency", sa.String(3), nullable=False),
            sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
            sa.Column("reference_type", sa.String(40)),
            sa.Column("reference_id", sa.String(100)),
            sa.Column("idempotency_key", sa.String(120)),
            sa.Column("request_hash", sa.String(64), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.current_timestamp()),
            sa.Column("posted_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("posted_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("company_id", "entry_number", name="uq_ledger_entry_company_number"),
            sa.UniqueConstraint("company_id", "id", name="uq_ledger_entry_company_id"),
            sa.UniqueConstraint("company_id", "idempotency_key", name="uq_ledger_entry_company_idempotency"),
            sa.ForeignKeyConstraint(["company_id", "period_id"], ["ledger_fiscal_periods.company_id", "ledger_fiscal_periods.id"], name="fk_ledger_entry_company_period", ondelete="RESTRICT"),
            sa.CheckConstraint("status IN ('draft','posted')", name="ck_ledger_entry_status"),
            sa.CheckConstraint("exchange_rate > 0", name="ck_ledger_entry_exchange_rate_positive"),
        )
        op.create_index("ix_ledger_journal_entries_company_id", "ledger_journal_entries", ["company_id"])
        op.create_index("ix_ledger_journal_entries_period_id", "ledger_journal_entries", ["period_id"])
        op.create_index("ix_ledger_journal_entries_entry_date", "ledger_journal_entries", ["entry_date"])
        op.create_index("ix_ledger_journal_entries_status", "ledger_journal_entries", ["status"])

    if "ledger_journal_lines" not in tables:
        op.create_table(
            "ledger_journal_lines",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("entry_id", sa.String(36), nullable=False),
            sa.Column("account_id", sa.String(36), nullable=False),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("debit", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("credit", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("base_debit", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("base_credit", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.ForeignKeyConstraint(["company_id", "entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_ledger_line_company_entry", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["company_id", "account_id"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ledger_line_company_account", ondelete="RESTRICT"),
            sa.CheckConstraint("debit >= 0 AND credit >= 0", name="ck_ledger_line_nonnegative"),
            sa.CheckConstraint("(debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)", name="ck_ledger_line_one_side"),
            sa.CheckConstraint("base_debit >= 0 AND base_credit >= 0", name="ck_ledger_line_base_nonnegative"),
            sa.CheckConstraint("(base_debit > 0 AND base_credit = 0) OR (base_credit > 0 AND base_debit = 0)", name="ck_ledger_line_base_one_side"),
        )
        op.create_index("ix_ledger_journal_lines_company_id", "ledger_journal_lines", ["company_id"])
        op.create_index("ix_ledger_journal_lines_entry_id", "ledger_journal_lines", ["entry_id"])
        op.create_index("ix_ledger_journal_lines_account_id", "ledger_journal_lines", ["account_id"])


def downgrade():
    bind = op.get_bind()
    tables = _tables(bind)
    if "ledger_journal_entries" in tables:
        count = bind.execute(sa.text("SELECT count(*) FROM ledger_journal_entries")).scalar_one()
        if count:
            raise RuntimeError("General ledger contains journal entries; export and reconcile them before downgrade.")
    if "ledger_journal_lines" in tables:
        op.drop_table("ledger_journal_lines")
    if "ledger_journal_entries" in tables:
        op.drop_table("ledger_journal_entries")
    if "ledger_fiscal_periods" in tables:
        op.drop_table("ledger_fiscal_periods")
    if "ledger_accounts" in tables:
        op.drop_table("ledger_accounts")
