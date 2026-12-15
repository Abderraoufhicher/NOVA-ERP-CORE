"""Add source-linked AR sales credit notes.

The migration only defines schema; it is not executed against any database.
"""
from alembic import op
import sqlalchemy as sa

revision = "arcn20261210a"
down_revision = "fxr20261210c"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("ar_invoice_lines") as batch:
        batch.create_unique_constraint("uq_ar_invoice_line_company_id", ["company_id", "id"])

    op.create_table(
        "ar_credit_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("invoice_id", sa.String(36), nullable=False),
        sa.Column("credit_note_number", sa.String(60), nullable=False),
        sa.Column("credit_note_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("reason_note", sa.Text()),
        sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("journal_entry_id", sa.String(36), unique=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("voided_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("voided_at", sa.DateTime(timezone=True)),
        sa.Column("void_reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_credit_note_company_customer", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_credit_note_company_invoice", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "journal_entry_id"], ["ledger_journal_entries.company_id", "ledger_journal_entries.id"], name="fk_ar_credit_note_company_journal", ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id", "credit_note_number", name="uq_ar_credit_note_company_number"),
        sa.UniqueConstraint("company_id", "id", name="uq_ar_credit_note_company_id"),
        sa.CheckConstraint("status IN ('draft','pending_post','posted','void')", name="ck_ar_credit_note_status"),
        sa.CheckConstraint("reason = 'sales_return'", name="ck_ar_credit_note_reason"),
        sa.CheckConstraint("subtotal >= 0 AND tax_amount >= 0 AND total_amount > 0", name="ck_ar_credit_note_amounts"),
        sa.CheckConstraint("exchange_rate > 0", name="ck_ar_credit_note_exchange_rate"),
    )
    op.create_index("ix_ar_credit_notes_company_id", "ar_credit_notes", ["company_id"])
    op.create_index("ix_ar_credit_notes_customer_id", "ar_credit_notes", ["customer_id"])
    op.create_index("ix_ar_credit_notes_invoice_id", "ar_credit_notes", ["invoice_id"])
    op.create_index("ix_ar_credit_notes_status", "ar_credit_notes", ["status"])

    op.create_table(
        "ar_credit_note_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("credit_note_id", sa.String(36), nullable=False),
        sa.Column("invoice_line_id", sa.String(36), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("discount_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("taxable_base", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("tax_rate", sa.Numeric(18, 8)),
        sa.Column("tax_treatment", sa.String(20)),
        sa.Column("tax_code_id", sa.String(36)),
        sa.Column("tax_rule_version_id", sa.String(36)),
        sa.Column("tax_account_id_snapshot", sa.String(36)),
        sa.Column("tax_snapshot_json", sa.Text()),
        sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "credit_note_id"], ["ar_credit_notes.company_id", "ar_credit_notes.id"], name="fk_ar_credit_line_company_note", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id", "invoice_line_id"], ["ar_invoice_lines.company_id", "ar_invoice_lines.id"], name="fk_ar_credit_line_company_invoice_line", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "tax_code_id"], ["company_tax_codes.company_id", "company_tax_codes.id"], name="fk_ar_credit_line_company_tax_code", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "tax_rule_version_id"], ["company_tax_rule_versions.company_id", "company_tax_rule_versions.id"], name="fk_ar_credit_line_company_tax_rule", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id", "tax_account_id_snapshot"], ["ledger_accounts.company_id", "ledger_accounts.id"], name="fk_ar_credit_line_company_tax_account", ondelete="RESTRICT"),
        sa.UniqueConstraint("credit_note_id", "invoice_line_id", name="uq_ar_credit_note_line_source"),
        sa.CheckConstraint("quantity > 0 AND unit_price >= 0 AND discount_amount >= 0 AND taxable_base >= 0 AND tax_amount >= 0 AND line_total > 0", name="ck_ar_credit_note_line_values"),
    )
    op.create_index("ix_ar_credit_note_lines_company_id", "ar_credit_note_lines", ["company_id"])
    op.create_index("ix_ar_credit_note_lines_credit_note_id", "ar_credit_note_lines", ["credit_note_id"])
    op.create_index("ix_ar_credit_note_lines_invoice_line_id", "ar_credit_note_lines", ["invoice_line_id"])


def downgrade():
    op.drop_index("ix_ar_credit_note_lines_invoice_line_id", table_name="ar_credit_note_lines")
    op.drop_index("ix_ar_credit_note_lines_credit_note_id", table_name="ar_credit_note_lines")
    op.drop_index("ix_ar_credit_note_lines_company_id", table_name="ar_credit_note_lines")
    op.drop_table("ar_credit_note_lines")
    op.drop_index("ix_ar_credit_notes_status", table_name="ar_credit_notes")
    op.drop_index("ix_ar_credit_notes_invoice_id", table_name="ar_credit_notes")
    op.drop_index("ix_ar_credit_notes_customer_id", table_name="ar_credit_notes")
    op.drop_index("ix_ar_credit_notes_company_id", table_name="ar_credit_notes")
    op.drop_table("ar_credit_notes")
    with op.batch_alter_table("ar_invoice_lines") as batch:
        batch.drop_constraint("uq_ar_invoice_line_company_id", type_="unique")
