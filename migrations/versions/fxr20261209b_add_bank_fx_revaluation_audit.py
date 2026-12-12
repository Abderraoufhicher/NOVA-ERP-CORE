"""Create company-scoped bank FX revaluation audit records."""
from alembic import op
import sqlalchemy as sa

revision = "fxr20261209b"
down_revision = "fxr20261209a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bank_fx_revaluations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("bank_account_id", sa.String(length=36), nullable=False),
        sa.Column("valuation_date", sa.Date(), nullable=False),
        sa.Column("bank_currency", sa.String(length=3), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("foreign_balance", sa.Numeric(18, 4), nullable=False),
        sa.Column("carrying_value_before", sa.Numeric(18, 4), nullable=False),
        sa.Column("closing_rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("target_carrying_value", sa.Numeric(18, 4), nullable=False),
        sa.Column("delta_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("rate_source", sa.String(length=40), nullable=False),
        sa.Column("rate_reference", sa.String(length=160), nullable=False),
        sa.Column("rate_identity", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="prepared"),
        sa.Column("journal_entry_id", sa.String(length=36), nullable=True),
        sa.Column("reversal_entry_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("posted_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id", "bank_account_id"], ["bank_accounts.company_id", "bank_accounts.id"], name="fk_bank_fx_revaluation_company_bank", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_bank_fx_revaluation_company_journal", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "reversal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_bank_fx_revaluation_company_reversal", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["posted_by"], ["users.id"]),
        sa.UniqueConstraint("company_id", "id", name="uq_bank_fx_revaluation_company_id"),
        sa.UniqueConstraint("company_id", "idempotency_key", name="uq_bank_fx_revaluation_idempotency"),
        sa.CheckConstraint("status IN ('prepared','posted','reversed','void','no_change')", name="ck_bank_fx_revaluation_status"),
        sa.CheckConstraint("closing_rate > 0", name="ck_bank_fx_revaluation_rate_positive"),
        sa.CheckConstraint("foreign_balance >= 0", name="ck_bank_fx_revaluation_balance_nonnegative"),
    )
    op.create_index("ix_bank_fx_revaluations_company_id", "bank_fx_revaluations", ["company_id"])
    op.create_index("ix_bank_fx_revaluations_bank_account_id", "bank_fx_revaluations", ["bank_account_id"])
    op.create_index("ix_bank_fx_revaluations_valuation_date", "bank_fx_revaluations", ["valuation_date"])
    op.create_index(
        "uq_bank_fx_revaluation_active_account_date",
        "bank_fx_revaluations",
        ["company_id", "bank_account_id", "valuation_date"],
        unique=True,
        postgresql_where=sa.text("status IN ('prepared','posted')"),
        sqlite_where=sa.text("status IN ('prepared','posted')"),
    )


def downgrade():
    op.drop_index("uq_bank_fx_revaluation_active_account_date", table_name="bank_fx_revaluations")
    op.drop_index("ix_bank_fx_revaluations_valuation_date", table_name="bank_fx_revaluations")
    op.drop_index("ix_bank_fx_revaluations_bank_account_id", table_name="bank_fx_revaluations")
    op.drop_index("ix_bank_fx_revaluations_company_id", table_name="bank_fx_revaluations")
    op.drop_table("bank_fx_revaluations")
