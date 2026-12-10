"""Allow signed sales credit-note sources in tax-return snapshots."""
from alembic import op

revision = "arct20261210a"
down_revision = "arcn20261210a"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("company_tax_return_lines") as batch:
        batch.drop_constraint("ck_tax_return_line_source_type", type_="check")
        batch.create_check_constraint(
            "ck_tax_return_line_source_type",
            "source_type IN ('sales_invoice','supplier_invoice','sales_credit_note')",
        )


def downgrade():
    with op.batch_alter_table("company_tax_return_lines") as batch:
        batch.drop_constraint("ck_tax_return_line_source_type", type_="check")
        batch.create_check_constraint(
            "ck_tax_return_line_source_type",
            "source_type IN ('sales_invoice','supplier_invoice')",
        )
