"""Create company-scoped accounts invoice storage and workflow."""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "a8f3c1d9e620"
down_revision: Union[str, Sequence[str], None] = ("f8c1d6a9b240", "e42a7b9c1d30")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# --- Recovery fix (empty-database migration) ---------------------------------
# The table(s) below were historically created only by the application
# startup create_all(), never by a migration, so a database built purely
# from migrations lacked them (and later revisions that require them
# failed).  Frozen explicit DDL, guarded by inspector checks: existing
# databases that already have the table(s) are untouched, and Alembic
# never re-runs an already-applied revision.  Schema is as of this
# revision; later revisions add their columns/constraints as before.

def _recovery_create_cheque_tables():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "accounts_cheque_requests" not in existing:
        op.create_table(
            "accounts_cheque_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id"), nullable=False),
            sa.Column("installment_id", sa.String(36), sa.ForeignKey("accounts_installments.id"), nullable=True),
            sa.Column("request_number", sa.String(40), nullable=False),
            sa.Column("supplier_name_snapshot", sa.String(200), nullable=False),
            sa.Column("invoice_number_snapshot", sa.String(100), nullable=False),
            sa.Column("purchase_order_number_snapshot", sa.String(80), nullable=True),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("status", sa.String(40), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("review_note", sa.Text(), nullable=True),
            sa.Column("executed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cheque_number", sa.String(100), nullable=True),
            sa.Column("execution_note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("company_id", "request_number", name="uq_cheque_request_company_number"),
        )
        op.create_index("ix_accounts_cheque_requests_company_id", "accounts_cheque_requests", ["company_id"])
        op.create_index("ix_accounts_cheque_requests_invoice_id", "accounts_cheque_requests", ["invoice_id"])
        op.create_index("ix_accounts_cheque_requests_installment_id", "accounts_cheque_requests", ["installment_id"])
        op.create_index("ix_accounts_cheque_requests_status", "accounts_cheque_requests", ["status"])
    if "accounts_cheque_request_attachments" not in existing:
        # No company_id yet: proc20261212k adds/backfills it and installs
        # the composite FK.  cheque_request_id is unique (one attachment).
        op.create_table(
            "accounts_cheque_request_attachments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("cheque_request_id", sa.String(36), nullable=False),
            sa.Column("original_filename", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_accounts_cheque_request_attachments_cheque_request_id",
            "accounts_cheque_request_attachments", ["cheque_request_id"], unique=True,
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "accounts_invoices" not in inspector.get_table_names():
        op.create_table(
            "accounts_invoices",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("purchase_order_id", sa.String(36), sa.ForeignKey("procurement_purchase_orders.id")),
            sa.Column("manual_purchase_order_id", sa.String(36), sa.ForeignKey("procurement_manual_purchase_orders.id")),
            sa.Column("supplier_id", sa.String(36), sa.ForeignKey("procurement_suppliers.id"), nullable=False),
            sa.Column("invoice_number", sa.String(100), nullable=False),
            sa.Column("invoice_date", sa.DateTime(timezone=True)),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("subtotal", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("total_amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="pending_review"),
            sa.Column("match_status", sa.String(30), nullable=False, server_default="not_matched"),
            sa.Column("match_notes", sa.Text()),
            sa.Column("original_filename", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("reviewed_at", sa.DateTime(timezone=True)),
            sa.Column("review_note", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("company_id", "supplier_id", "invoice_number", name="uq_accounts_invoice_company_supplier_number"),
        )
        op.create_index("ix_accounts_invoices_company_id", "accounts_invoices", ["company_id"])
        op.create_index("ix_accounts_invoices_purchase_order_id", "accounts_invoices", ["purchase_order_id"])
        op.create_index("ix_accounts_invoices_manual_purchase_order_id", "accounts_invoices", ["manual_purchase_order_id"])
        op.create_index("ix_accounts_invoices_supplier_id", "accounts_invoices", ["supplier_id"])
        op.create_index("ix_accounts_invoices_status", "accounts_invoices", ["status"])
    if "accounts_installments" not in inspector.get_table_names():
        op.create_table(
            "accounts_installments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id"), nullable=False),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
            sa.Column("external_payment_reference", sa.String(150)),
            sa.Column("paid_at", sa.DateTime(timezone=True)),
            sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_accounts_installments_invoice_id", "accounts_installments", ["invoice_id"])


    _recovery_create_cheque_tables()


def downgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "accounts_installments" in tables:
        op.drop_table("accounts_installments")
    if "accounts_invoices" in tables:
        op.drop_table("accounts_invoices")
