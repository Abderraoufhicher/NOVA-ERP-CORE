"""Merge current main bootstrap with Project Management migrations.

The project FK on manual inventory receipts is installed here because the
main migration chain creates receipt tables before the project branch creates
the projects table.
"""
from alembic import op
import sqlalchemy as sa

revision = "pm20261215d"
down_revision = ("pm20261215c", "nvs20261214c")
branch_labels = None
depends_on = None

PROJECT_RECEIPT_FK = "fk_manual_inventory_receipt_company_project"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    invoice_lines = "accounts_invoice_lines"
    invoice_check = "ck_accounts_invoice_line_exactly_one_po_source"
    if invoice_lines in tables:
        checks = inspector.get_check_constraints(invoice_lines)
        if any(item.get("name") == invoice_check for item in checks):
            op.drop_constraint(invoice_check, invoice_lines, type_="check")
        op.create_check_constraint(
            invoice_check,
            invoice_lines,
            "NOT (purchase_order_id IS NOT NULL AND manual_purchase_order_id IS NOT NULL)",
        )
    if not {"manual_inventory_receipts", "projects"}.issubset(tables):
        return
    existing = inspector.get_foreign_keys("manual_inventory_receipts")
    if not any(item.get("name") == PROJECT_RECEIPT_FK for item in existing):
        op.create_foreign_key(
            PROJECT_RECEIPT_FK,
            "manual_inventory_receipts",
            "projects",
            ["company_id", "project_id"],
            ["company_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    invoice_lines = "accounts_invoice_lines"
    invoice_check = "ck_accounts_invoice_line_exactly_one_po_source"
    if invoice_lines in tables:
        checks = inspector.get_check_constraints(invoice_lines)
        if any(item.get("name") == invoice_check for item in checks):
            op.drop_constraint(invoice_check, invoice_lines, type_="check")
        op.create_check_constraint(
            invoice_check,
            invoice_lines,
            "((purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL "
            "AND manual_purchase_order_id IS NULL AND manual_purchase_order_item_id IS NULL) "
            "OR (purchase_order_id IS NULL AND purchase_order_item_id IS NULL "
            "AND manual_purchase_order_id IS NOT NULL AND manual_purchase_order_item_id IS NOT NULL))",
        )
    if "manual_inventory_receipts" not in tables:
        return
    existing = inspector.get_foreign_keys("manual_inventory_receipts")
    if any(item.get("name") == PROJECT_RECEIPT_FK for item in existing):
        op.drop_constraint(
            PROJECT_RECEIPT_FK,
            "manual_inventory_receipts",
            type_="foreignkey",
        )
