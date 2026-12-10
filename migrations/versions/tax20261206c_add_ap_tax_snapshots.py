"""Add tax calculation snapshots to AP supplier invoice lines."""
from alembic import op
import sqlalchemy as sa
revision="tax20261206c"
down_revision="tax20261206b"
branch_labels=None
depends_on=None

def upgrade():
    for name,col in [
        ("discount_amount",sa.Column("discount_amount",sa.Numeric(18,4),nullable=False,server_default="0")),
        ("taxable_base",sa.Column("taxable_base",sa.Numeric(18,4))),
        ("tax_rate",sa.Column("tax_rate",sa.Numeric(18,8))),
        ("tax_treatment",sa.Column("tax_treatment",sa.String(20))),
        ("tax_code_id",sa.Column("tax_code_id",sa.String(36))),
        ("tax_rule_version_id",sa.Column("tax_rule_version_id",sa.String(36))),
        ("tax_account_id_snapshot",sa.Column("tax_account_id_snapshot",sa.String(36))),
        ("recoverable_tax_amount",sa.Column("recoverable_tax_amount",sa.Numeric(18,4),nullable=False,server_default="0")),
        ("nonrecoverable_tax_amount",sa.Column("nonrecoverable_tax_amount",sa.Numeric(18,4),nullable=False,server_default="0")),
        ("withholding_amount",sa.Column("withholding_amount",sa.Numeric(18,4),nullable=False,server_default="0")),
        ("tax_snapshot_json",sa.Column("tax_snapshot_json",sa.Text())),
    ]:
        op.add_column("accounts_invoice_lines",col)
    with op.batch_alter_table("accounts_invoice_lines") as batch_op:
        batch_op.create_foreign_key("fk_ap_line_company_tax_code","company_tax_codes",["company_id","tax_code_id"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_foreign_key("fk_ap_line_company_tax_rule","company_tax_rule_versions",["company_id","tax_rule_version_id"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_foreign_key("fk_ap_line_company_tax_account","ledger_accounts",["company_id","tax_account_id_snapshot"],["company_id","id"],ondelete="RESTRICT")
        batch_op.create_index("ix_accounts_invoice_lines_tax_code_id",["tax_code_id"])
        batch_op.create_index("ix_accounts_invoice_lines_tax_rule_version_id",["tax_rule_version_id"])
        batch_op.create_index("ix_accounts_invoice_lines_tax_account_id_snapshot",["tax_account_id_snapshot"])

def downgrade():
    with op.batch_alter_table("accounts_invoice_lines") as batch_op:
        batch_op.drop_index("ix_accounts_invoice_lines_tax_account_id_snapshot")
        batch_op.drop_index("ix_accounts_invoice_lines_tax_rule_version_id")
        batch_op.drop_index("ix_accounts_invoice_lines_tax_code_id")
        batch_op.drop_constraint("fk_ap_line_company_tax_account",type_="foreignkey")
        batch_op.drop_constraint("fk_ap_line_company_tax_rule",type_="foreignkey")
        batch_op.drop_constraint("fk_ap_line_company_tax_code",type_="foreignkey")
        for name in ("tax_snapshot_json","withholding_amount","nonrecoverable_tax_amount","recoverable_tax_amount","tax_account_id_snapshot","tax_rule_version_id","tax_code_id","tax_treatment","tax_rate","taxable_base","discount_amount"):
            batch_op.drop_column(name)
