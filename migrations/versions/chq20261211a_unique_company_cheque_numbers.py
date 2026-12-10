"""Create cheque-request persistence and enforce company-scoped cheque numbers.

Older schema revisions created AP invoices and installments but omitted the
cheque-request tables used by the API. Create them when absent, then ensure
issued cheque numbers are unique within each company.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "chq20261211a"
down_revision: Union[str, Sequence[str], None] = "app20261210a"
branch_labels = None
depends_on = None


def _tables():
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table_name: str):
    return {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table_name)}


def _uniques(table_name: str):
    return {item["name"] for item in sa.inspect(op.get_bind()).get_unique_constraints(table_name)}


def upgrade() -> None:
    tables = _tables()
    if "accounts_cheque_requests" not in tables:
        op.create_table(
            "accounts_cheque_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("invoice_id", sa.String(36), sa.ForeignKey("accounts_invoices.id"), nullable=False),
            sa.Column("installment_id", sa.String(36), sa.ForeignKey("accounts_installments.id")),
            sa.Column("request_number", sa.String(40), nullable=False),
            sa.Column("supplier_name_snapshot", sa.String(200), nullable=False),
            sa.Column("invoice_number_snapshot", sa.String(100), nullable=False),
            sa.Column("purchase_order_number_snapshot", sa.String(80)),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("status", sa.String(40), nullable=False, server_default="pending_procurement_approval"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("reviewed_at", sa.DateTime(timezone=True)),
            sa.Column("review_note", sa.Text()),
            sa.Column("executed_by", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("executed_at", sa.DateTime(timezone=True)),
            sa.Column("cheque_number", sa.String(100)),
            sa.Column("execution_note", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("company_id", "request_number", name="uq_cheque_request_company_number"),
            sa.UniqueConstraint("company_id", "cheque_number", name="uq_cheque_request_company_cheque_number"),
        )
    elif "uq_cheque_request_company_cheque_number" not in _uniques("accounts_cheque_requests"):
        with op.batch_alter_table("accounts_cheque_requests") as batch_op:
            batch_op.create_unique_constraint(
                "uq_cheque_request_company_cheque_number",
                ["company_id", "cheque_number"],
            )

    tables = _tables()
    if "accounts_cheque_request_attachments" not in tables:
        op.create_table(
            "accounts_cheque_request_attachments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "cheque_request_id", sa.String(36),
                sa.ForeignKey("accounts_cheque_requests.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("original_filename", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("cheque_request_id", name="uq_cheque_request_attachment_request"),
        )

    for table_name, index_name, columns in (
        ("accounts_cheque_requests", "ix_accounts_cheque_requests_company_id", ["company_id"]),
        ("accounts_cheque_requests", "ix_accounts_cheque_requests_invoice_id", ["invoice_id"]),
        ("accounts_cheque_requests", "ix_accounts_cheque_requests_installment_id", ["installment_id"]),
        ("accounts_cheque_requests", "ix_accounts_cheque_requests_status", ["status"]),
        ("accounts_cheque_request_attachments", "ix_accounts_cheque_request_attachments_cheque_request_id", ["cheque_request_id"]),
    ):
        if index_name not in _indexes(table_name):
            op.create_index(index_name, table_name, columns, unique=False)


def downgrade() -> None:
    # Keep cheque request history and attachments intact on downgrade. The
    # tables may have predated this compatibility migration in deployed DBs.
    if "accounts_cheque_requests" in _tables():
        if "uq_cheque_request_company_cheque_number" in _uniques("accounts_cheque_requests"):
            with op.batch_alter_table("accounts_cheque_requests") as batch_op:
                batch_op.drop_constraint(
                    "uq_cheque_request_company_cheque_number",
                    type_="unique",
                )
