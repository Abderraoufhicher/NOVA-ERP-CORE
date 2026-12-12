"""Create company-scoped accounts receivable subledger."""
from alembic import op
import sqlalchemy as sa

revision = "ar20261206a"
down_revision = "iv20261206e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ar_customers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(254)),
        sa.Column("phone", sa.String(50)),
        sa.Column("billing_address", sa.Text()),
        sa.Column("tax_number", sa.String(80)),
        sa.Column("credit_limit", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("payment_terms_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "customer_code", name="uq_ar_customer_company_code"),
        sa.UniqueConstraint("company_id", "id", name="uq_ar_customer_company_id"),
        sa.CheckConstraint("status IN ('active','inactive')", name="ck_ar_customer_status"),
    )
    op.create_index("ix_ar_customers_company_id", "ar_customers", ["company_id"])
    op.create_table(
        "ar_invoices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("invoice_number", sa.String(60), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1"),
        sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("notes", sa.Text()),
        sa.Column("journal_entry_id", sa.String(36), sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), unique=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_invoice_company_customer", ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id", "invoice_number", name="uq_ar_invoice_company_number"),
        sa.UniqueConstraint("company_id", "id", name="uq_ar_invoice_company_id"),
        sa.CheckConstraint("status IN ('draft','pending_post','posted','void')", name="ck_ar_invoice_status"),
        sa.CheckConstraint("subtotal >= 0 AND tax_amount >= 0 AND total_amount >= 0", name="ck_ar_invoice_amounts"),
        sa.CheckConstraint("exchange_rate > 0", name="ck_ar_invoice_exchange_rate"),
    )
    op.create_index("ix_ar_invoices_company_id", "ar_invoices", ["company_id"])
    op.create_index("ix_ar_invoices_customer_id", "ar_invoices", ["customer_id"])
    op.create_index("ix_ar_invoices_due_date", "ar_invoices", ["due_date"])
    op.create_index("ix_ar_invoices_status", "ar_invoices", ["status"])
    op.create_table(
        "ar_invoice_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invoice_id", sa.String(36), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_invoice_line_company_invoice", ondelete="CASCADE"),
        sa.CheckConstraint("quantity > 0 AND unit_price >= 0 AND tax_amount >= 0", name="ck_ar_invoice_line_values"),
    )
    op.create_index("ix_ar_invoice_lines_company_id", "ar_invoice_lines", ["company_id"])
    op.create_index("ix_ar_invoice_lines_invoice_id", "ar_invoice_lines", ["invoice_id"])
    op.create_table(
        "ar_payments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("payment_reference", sa.String(80), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False, server_default="1"),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending_post"),
        sa.Column("journal_entry_id", sa.String(36), sa.ForeignKey("ledger_journal_entries.id", ondelete="RESTRICT"), unique=True),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "customer_id"], ["ar_customers.company_id", "ar_customers.id"], name="fk_ar_payment_company_customer", ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id", "payment_reference", name="uq_ar_payment_company_reference"),
        sa.UniqueConstraint("company_id", "id", name="uq_ar_payment_company_id"),
        sa.CheckConstraint("amount > 0 AND exchange_rate > 0", name="ck_ar_payment_amount_rate"),
        sa.CheckConstraint("status IN ('pending_post','posted','void')", name="ck_ar_payment_status"),
    )
    op.create_index("ix_ar_payments_company_id", "ar_payments", ["company_id"])
    op.create_index("ix_ar_payments_customer_id", "ar_payments", ["customer_id"])
    op.create_index("ix_ar_payments_status", "ar_payments", ["status"])
    op.create_table(
        "ar_payment_allocations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("payment_id", sa.String(36), nullable=False),
        sa.Column("invoice_id", sa.String(36), nullable=False),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.ForeignKeyConstraint(["company_id", "payment_id"], ["ar_payments.company_id", "ar_payments.id"], name="fk_ar_allocation_company_payment", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id", "invoice_id"], ["ar_invoices.company_id", "ar_invoices.id"], name="fk_ar_allocation_company_invoice", ondelete="RESTRICT"),
        sa.CheckConstraint("amount > 0", name="ck_ar_allocation_amount_positive"),
        sa.UniqueConstraint("payment_id", "invoice_id", name="uq_ar_allocation_payment_invoice"),
    )
    op.create_index("ix_ar_payment_allocations_company_id", "ar_payment_allocations", ["company_id"])
    op.create_index("ix_ar_payment_allocations_payment_id", "ar_payment_allocations", ["payment_id"])
    op.create_index("ix_ar_payment_allocations_invoice_id", "ar_payment_allocations", ["invoice_id"])


def downgrade():
    op.drop_table("ar_payment_allocations")
    op.drop_table("ar_payments")
    op.drop_table("ar_invoice_lines")
    op.drop_table("ar_invoices")
    op.drop_table("ar_customers")
