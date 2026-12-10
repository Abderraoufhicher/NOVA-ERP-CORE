"""Add supplier invoice detail lines for three-way matching."""

from alembic import op
import sqlalchemy as sa


revision = "nvi20261206a"
down_revision = "nm20261206a"
branch_labels = None
depends_on = None


def _unique_exists(bind, table, columns):
    return any(
        item.get("column_names") == list(columns)
        for item in sa.inspect(bind).get_unique_constraints(table)
    )


def upgrade():
    bind = op.get_bind()
    if "accounts_invoices" not in sa.inspect(bind).get_table_names():
        raise RuntimeError("Cannot add invoice lines before accounts_invoices exists")

    if not _unique_exists(bind, "accounts_invoices", ["company_id", "id"]):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("accounts_invoices", recreate="always") as batch:
                batch.create_unique_constraint(
                    "uq_accounts_invoice_company_id", ["company_id", "id"]
                )
        else:
            op.create_unique_constraint(
                "uq_accounts_invoice_company_id",
                "accounts_invoices",
                ["company_id", "id"],
            )

    if "accounts_invoice_lines" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "accounts_invoice_lines",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("invoice_id", sa.String(36), nullable=False),
            sa.Column("purchase_order_item_id", sa.String(36), sa.ForeignKey("procurement_purchase_order_items.id")),
            sa.Column("manual_purchase_order_item_id", sa.String(36), sa.ForeignKey("procurement_manual_purchase_order_items.id")),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
            sa.Column("unit", sa.String(30), nullable=False),
            sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
            sa.Column("line_subtotal", sa.Numeric(18, 4), nullable=False),
            sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
            sa.ForeignKeyConstraint(
                ["company_id", "invoice_id"],
                ["accounts_invoices.company_id", "accounts_invoices.id"],
                name="fk_accounts_invoice_line_company_invoice",
                ondelete="CASCADE",
            ),
            sa.CheckConstraint(
                "quantity > 0",
                name="ck_accounts_invoice_line_quantity_positive",
            ),
            sa.CheckConstraint(
                "unit_price >= 0",
                name="ck_accounts_invoice_line_unit_price_nonnegative",
            ),
            sa.CheckConstraint(
                "(purchase_order_item_id IS NOT NULL AND manual_purchase_order_item_id IS NULL) "
                "OR (purchase_order_item_id IS NULL AND manual_purchase_order_item_id IS NOT NULL)",
                name="ck_accounts_invoice_line_exactly_one_po_line",
            ),
            sa.UniqueConstraint(
                "invoice_id", "purchase_order_item_id",
                name="uq_invoice_line_award_po_line",
            ),
            sa.UniqueConstraint(
                "invoice_id", "manual_purchase_order_item_id",
                name="uq_invoice_line_manual_po_line",
            ),
        )
        op.create_index("ix_accounts_invoice_lines_company_id", "accounts_invoice_lines", ["company_id"])
        op.create_index("ix_accounts_invoice_lines_invoice_id", "accounts_invoice_lines", ["invoice_id"])
        op.create_index("ix_accounts_invoice_lines_purchase_order_item_id", "accounts_invoice_lines", ["purchase_order_item_id"])
        op.create_index("ix_accounts_invoice_lines_manual_purchase_order_item_id", "accounts_invoice_lines", ["manual_purchase_order_item_id"])


def downgrade():
    bind = op.get_bind()
    if "accounts_invoice_lines" in sa.inspect(bind).get_table_names():
        op.drop_table("accounts_invoice_lines")

    if _unique_exists(bind, "accounts_invoices", ["company_id", "id"]):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("accounts_invoices", recreate="always") as batch:
                batch.drop_constraint("uq_accounts_invoice_company_id", type_="unique")
        else:
            op.drop_constraint(
                "uq_accounts_invoice_company_id",
                "accounts_invoices",
                type_="unique",
            )
