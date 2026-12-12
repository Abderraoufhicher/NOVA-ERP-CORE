"""Add independent supplier installment payment records for partial settlements."""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "app20261210a"
down_revision: Union[str, Sequence[str], None] = "ivfx20261210a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts_installments") as batch_op:
        batch_op.create_unique_constraint(
            "uq_accounts_installment_invoice_id",
            ["invoice_id", "id"],
        )
    op.create_table(
        "accounts_installment_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("invoice_id", sa.String(36), nullable=False),
        sa.Column("installment_id", sa.String(36), nullable=False),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("external_payment_reference", sa.String(150), nullable=False),
        sa.Column("memo", sa.Text()),
        sa.Column("status", sa.String(24), nullable=False, server_default="recorded_external"),
        sa.Column("exchange_rate", sa.Numeric(18, 8)),
        sa.Column("carrying_base_amount", sa.Numeric(18, 4)),
        sa.Column("cash_account_id", sa.String(36)),
        sa.Column("bank_account_id", sa.String(36)),
        sa.Column("journal_entry_id", sa.String(36)),
        sa.Column("reversal_entry_id", sa.String(36)),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "id", name="uq_ap_payment_company_id"),
        sa.UniqueConstraint("company_id", "invoice_id", "external_payment_reference", name="uq_ap_payment_invoice_external_reference"),
        sa.UniqueConstraint("journal_entry_id", name="uq_ap_payment_journal_entry"),
        sa.UniqueConstraint("reversal_entry_id", name="uq_ap_payment_reversal_entry"),
        sa.ForeignKeyConstraint(
            ["company_id", "invoice_id"],
            ["accounts_invoices.company_id", "accounts_invoices.id"],
            name="fk_ap_payment_company_invoice",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id", "installment_id"],
            ["accounts_installments.invoice_id", "accounts_installments.id"],
            name="fk_ap_payment_invoice_installment",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "cash_account_id"],
            ["ledger_accounts.company_id", "ledger_accounts.id"],
            name="fk_ap_payment_company_cash_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "bank_account_id"],
            ["bank_accounts.company_id", "bank_accounts.id"],
            name="fk_ap_payment_company_bank_account",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "journal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_ap_payment_company_journal",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "reversal_entry_id"],
            ["ledger_journal_entries.company_id", "ledger_journal_entries.id"],
            name="fk_ap_payment_company_reversal",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("amount > 0", name="ck_ap_payment_amount_positive"),
        sa.CheckConstraint(
            "status IN ('recorded_external','draft_journal','posted','reversed')",
            name="ck_ap_payment_status",
        ),
        sa.CheckConstraint("exchange_rate IS NULL OR exchange_rate > 0", name="ck_ap_payment_exchange_rate_positive"),
        sa.CheckConstraint("carrying_base_amount IS NULL OR carrying_base_amount > 0", name="ck_ap_payment_carrying_base_positive"),
        sa.CheckConstraint("length(currency) = 3", name="ck_ap_payment_currency_length"),
        sa.CheckConstraint("length(trim(external_payment_reference)) > 0", name="ck_ap_payment_reference_nonempty"),
        sa.CheckConstraint(
            "(status = 'recorded_external' AND journal_entry_id IS NULL AND reversal_entry_id IS NULL "
            "AND exchange_rate IS NULL AND carrying_base_amount IS NULL AND cash_account_id IS NULL AND bank_account_id IS NULL) "
            "OR (status IN ('draft_journal','posted') AND journal_entry_id IS NOT NULL AND reversal_entry_id IS NULL "
            "AND exchange_rate IS NOT NULL AND carrying_base_amount IS NOT NULL AND cash_account_id IS NOT NULL) "
            "OR (status = 'reversed' AND journal_entry_id IS NOT NULL AND reversal_entry_id IS NOT NULL "
            "AND exchange_rate IS NOT NULL AND carrying_base_amount IS NOT NULL AND cash_account_id IS NOT NULL)",
            name="ck_ap_payment_journal_lifecycle",
        ),
    )
    op.create_index("ix_accounts_installment_payments_company_id", "accounts_installment_payments", ["company_id"])
    op.create_index("ix_accounts_installment_payments_invoice_id", "accounts_installment_payments", ["invoice_id"])
    op.create_index("ix_accounts_installment_payments_installment_id", "accounts_installment_payments", ["installment_id"])
    op.create_index("ix_accounts_installment_payments_status", "accounts_installment_payments", ["status"])
    op.create_index(
        "ix_ap_payment_company_installment_status",
        "accounts_installment_payments",
        ["company_id", "installment_id", "status"],
    )
    op.create_index(
        "ix_ap_payment_company_invoice_date",
        "accounts_installment_payments",
        ["company_id", "invoice_id", "payment_date"],
    )


def downgrade() -> None:
    op.drop_table("accounts_installment_payments")
    with op.batch_alter_table("accounts_installments") as batch_op:
        batch_op.drop_constraint("uq_accounts_installment_invoice_id", type_="unique")
