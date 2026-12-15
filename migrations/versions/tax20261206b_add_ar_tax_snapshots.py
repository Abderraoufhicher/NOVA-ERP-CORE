"""Add immutable tax snapshots to AR invoice lines."""
from alembic import op
import sqlalchemy as sa

revision="tax20261206b"
down_revision="tax20261206a"
branch_labels=None
depends_on=None

def upgrade():
    op.add_column("ar_invoice_lines",sa.Column("discount_amount",sa.Numeric(18,4),nullable=False,server_default="0"))
    op.add_column("ar_invoice_lines",sa.Column("taxable_base",sa.Numeric(18,4),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("tax_rate",sa.Numeric(18,8),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("tax_treatment",sa.String(20),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("tax_code_id",sa.String(36),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("tax_rule_version_id",sa.String(36),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("tax_account_id_snapshot",sa.String(36),nullable=True))
    op.add_column("ar_invoice_lines",sa.Column("recoverable_tax_amount",sa.Numeric(18,4),nullable=False,server_default="0"))
    op.add_column("ar_invoice_lines",sa.Column("nonrecoverable_tax_amount",sa.Numeric(18,4),nullable=False,server_default="0"))
    op.add_column("ar_invoice_lines",sa.Column("withholding_amount",sa.Numeric(18,4),nullable=False,server_default="0"))
    op.add_column("ar_invoice_lines",sa.Column("tax_snapshot_json",sa.Text(),nullable=True))
    with op.batch_alter_table("ar_invoice_lines") as batch_op:
        batch_op.create_foreign_key("fk_ar_line_company_tax_code","company_tax_codes",["company_id","tax_code_id"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_foreign_key("fk_ar_line_company_tax_rule","company_tax_rule_versions",["company_id","tax_rule_version_id"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_foreign_key("fk_ar_line_company_tax_account","ledger_accounts",["company_id","tax_account_id_snapshot"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_index("ix_ar_invoice_lines_tax_code_id",["tax_code_id"])
        batch_op.create_index("ix_ar_invoice_lines_tax_rule_version_id",["tax_rule_version_id"])
        batch_op.create_index("ix_ar_invoice_lines_tax_account_id_snapshot",["tax_account_id_snapshot"])

def downgrade():
    with op.batch_alter_table("ar_invoice_lines") as batch_op:
        batch_op.drop_index("ix_ar_invoice_lines_tax_account_id_snapshot")
        batch_op.drop_index("ix_ar_invoice_lines_tax_rule_version_id")
        batch_op.drop_index("ix_ar_invoice_lines_tax_code_id")
        batch_op.drop_constraint("fk_ar_line_company_tax_account",type_="foreignkey")
        batch_op.drop_constraint("fk_ar_line_company_tax_rule",type_="foreignkey")
        batch_op.drop_constraint("fk_ar_line_company_tax_code",type_="foreignkey")
        for name in ("tax_snapshot_json","withholding_amount","nonrecoverable_tax_amount","recoverable_tax_amount","tax_account_id_snapshot","tax_rule_version_id","tax_code_id","tax_treatment","tax_rate","taxable_base","discount_amount"):
            batch_op.drop_column(name)
