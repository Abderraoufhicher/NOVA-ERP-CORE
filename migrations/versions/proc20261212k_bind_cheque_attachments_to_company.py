"""Bind cheque request attachments to the company owning the request."""

from alembic import op
import sqlalchemy as sa


revision = "proc20261212k"
down_revision = "proc20261212j"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def _has_unique(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_unique_constraints(table))


def _has_fk(bind, table, name):
    return any(item.get("name") == name for item in sa.inspect(bind).get_foreign_keys(table))


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    # These two Accounts tables were present in the ORM but had no creating
    # Alembic revision. Create their canonical base schema here before applying
    # the tenant-integrity constraints below. This is idempotent for databases
    # where either table already exists.
    if "accounts_cheque_requests" not in tables:
        op.create_table(
            "accounts_cheque_requests",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("invoice_id", sa.String(length=36), sa.ForeignKey("accounts_invoices.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("installment_id", sa.String(length=36), sa.ForeignKey("accounts_installments.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("request_number", sa.String(length=40), nullable=False),
            sa.Column("supplier_name_snapshot", sa.String(length=200), nullable=False),
            sa.Column("invoice_number_snapshot", sa.String(length=100), nullable=False),
            sa.Column("purchase_order_number_snapshot", sa.String(length=80), nullable=True),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=40), nullable=False, server_default="pending_procurement_approval"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("review_note", sa.Text(), nullable=True),
            sa.Column("executed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cheque_number", sa.String(length=100), nullable=True),
            sa.Column("execution_note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("company_id", "id", name="uq_cheque_request_company_id"),
            sa.UniqueConstraint("company_id", "request_number", name="uq_cheque_request_company_number"),
            sa.ForeignKeyConstraint(
                ["company_id", "invoice_id"],
                ["accounts_invoices.company_id", "accounts_invoices.id"],
                name="fk_cheque_request_company_invoice",
                ondelete="RESTRICT",
            ),
            sa.ForeignKeyConstraint(
                ["invoice_id", "installment_id"],
                ["accounts_installments.invoice_id", "accounts_installments.id"],
                name="fk_cheque_request_invoice_installment",
                ondelete="RESTRICT",
            ),
        )
        op.create_index("ix_accounts_cheque_requests_company_id", "accounts_cheque_requests", ["company_id"])
        op.create_index("ix_accounts_cheque_requests_invoice_id", "accounts_cheque_requests", ["invoice_id"])
        op.create_index("ix_accounts_cheque_requests_installment_id", "accounts_cheque_requests", ["installment_id"])
        op.create_index("ix_accounts_cheque_requests_status", "accounts_cheque_requests", ["status"])

    if "accounts_cheque_request_attachments" not in tables:
        op.create_table(
            "accounts_cheque_request_attachments",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("company_id", sa.String(length=36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cheque_request_id", sa.String(length=36), nullable=False),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("content_type", sa.String(length=100), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False),
            sa.Column("file_data", sa.LargeBinary(), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("company_id", "cheque_request_id", name="uq_cheque_attachment_company_request"),
            sa.ForeignKeyConstraint(
                ["company_id", "cheque_request_id"],
                ["accounts_cheque_requests.company_id", "accounts_cheque_requests.id"],
                name="fk_cheque_attachment_company_request",
                ondelete="CASCADE",
            ),
        )
        op.create_index("ix_accounts_cheque_request_attachments_company_id", "accounts_cheque_request_attachments", ["company_id"])
        op.create_index(
            "ix_accounts_cheque_request_attachments_cheque_request_id",
            "accounts_cheque_request_attachments",
            ["cheque_request_id"],
            unique=True,
        )

    count = int(bind.execute(sa.text("""
        SELECT COUNT(*)
        FROM accounts_cheque_request_attachments attachment
        LEFT JOIN accounts_cheque_requests request
          ON request.id = attachment.cheque_request_id
        WHERE request.id IS NULL
    """)).scalar_one() or 0)
    if count:
        raise RuntimeError(
            f"Cheque attachment tenant migration blocked: {count} orphan attachment(s). "
            "Correct them explicitly before retrying; no records were reassigned."
        )

    if not _has_unique(bind, "accounts_cheque_requests", "uq_cheque_request_company_id"):
        op.create_unique_constraint(
            "uq_cheque_request_company_id",
            "accounts_cheque_requests",
            ["company_id", "id"],
        )

    had_company_id = "company_id" in _columns(
        bind, "accounts_cheque_request_attachments"
    )
    if had_company_id:
        mismatched = int(bind.execute(sa.text("""
            SELECT COUNT(*)
            FROM accounts_cheque_request_attachments AS attachment
            JOIN accounts_cheque_requests AS request
              ON request.id = attachment.cheque_request_id
            WHERE attachment.company_id IS NOT NULL
              AND attachment.company_id <> request.company_id
        """)).scalar_one() or 0)
        if mismatched:
            raise RuntimeError(
                "Cheque attachment tenant migration blocked: "
                f"{mismatched} attachment(s) already carry a company_id "
                "different from their cheque request. Resolve the ownership "
                "conflict explicitly before retrying; no rows were reassigned."
            )
    else:
        op.add_column(
            "accounts_cheque_request_attachments",
            sa.Column(
                "company_id",
                sa.String(length=36),
                sa.ForeignKey("companies.id", ondelete="CASCADE"),
                nullable=True,
            ),
        )

    # Backfill only missing ownership. Never silently reassign an existing
    # attachment from one company to another during a schema migration.
    bind.execute(sa.text("""
        UPDATE accounts_cheque_request_attachments AS attachment
        SET company_id = request.company_id
        FROM accounts_cheque_requests AS request
        WHERE request.id = attachment.cheque_request_id
          AND attachment.company_id IS NULL
    """))
    op.alter_column(
        "accounts_cheque_request_attachments",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    if not _has_unique(bind, "accounts_cheque_request_attachments", "uq_cheque_attachment_company_request"):
        op.create_unique_constraint(
            "uq_cheque_attachment_company_request",
            "accounts_cheque_request_attachments",
            ["company_id", "cheque_request_id"],
        )
    if not _has_fk(bind, "accounts_cheque_request_attachments", "fk_cheque_attachment_company_request"):
        op.create_foreign_key(
            "fk_cheque_attachment_company_request",
            "accounts_cheque_request_attachments",
            "accounts_cheque_requests",
            ["company_id", "cheque_request_id"],
            ["company_id", "id"],
            ondelete="CASCADE",
        )
    indexes = {item.get("name") for item in sa.inspect(bind).get_indexes("accounts_cheque_request_attachments")}
    if "ix_accounts_cheque_request_attachments_company_id" not in indexes:
        op.create_index(
            "ix_accounts_cheque_request_attachments_company_id",
            "accounts_cheque_request_attachments",
            ["company_id"],
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "accounts_cheque_request_attachments" in tables:
        fks = {item.get("name") for item in sa.inspect(bind).get_foreign_keys("accounts_cheque_request_attachments")}
        if "fk_cheque_attachment_company_request" in fks:
            op.drop_constraint(
                "fk_cheque_attachment_company_request",
                "accounts_cheque_request_attachments",
                type_="foreignkey",
            )
        uniques = {item.get("name") for item in sa.inspect(bind).get_unique_constraints("accounts_cheque_request_attachments")}
        if "uq_cheque_attachment_company_request" in uniques:
            op.drop_constraint(
                "uq_cheque_attachment_company_request",
                "accounts_cheque_request_attachments",
                type_="unique",
            )
        indexes = {item.get("name") for item in sa.inspect(bind).get_indexes("accounts_cheque_request_attachments")}
        if "ix_accounts_cheque_request_attachments_company_id" in indexes:
            op.drop_index(
                "ix_accounts_cheque_request_attachments_company_id",
                table_name="accounts_cheque_request_attachments",
            )
        if "company_id" in _columns(bind, "accounts_cheque_request_attachments"):
            op.drop_column("accounts_cheque_request_attachments", "company_id")

    if "accounts_cheque_requests" in tables:
        uniques = {item.get("name") for item in sa.inspect(bind).get_unique_constraints("accounts_cheque_requests")}
        if "uq_cheque_request_company_id" in uniques:
            op.drop_constraint(
                "uq_cheque_request_company_id",
                "accounts_cheque_requests",
                type_="unique",
            )
