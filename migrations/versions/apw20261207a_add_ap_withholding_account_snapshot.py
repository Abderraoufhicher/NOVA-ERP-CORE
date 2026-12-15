"""Add the snapshotted withholding payable account to AP invoice lines."""
from alembic import op
import sqlalchemy as sa

revision = "apw20261207a"
down_revision = "wac20261206a"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("accounts_invoice_lines")}
    foreign_keys = {
        item.get("name") for item in sa.inspect(bind).get_foreign_keys("accounts_invoice_lines")
    }
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("accounts_invoice_lines")}

    with op.batch_alter_table("accounts_invoice_lines") as batch_op:
        if "withholding_payable_account_id_snapshot" not in columns:
            batch_op.add_column(
                sa.Column("withholding_payable_account_id_snapshot", sa.String(length=36), nullable=True)
            )
        if "fk_ap_line_company_withholding_account" not in foreign_keys:
            batch_op.create_foreign_key(
                "fk_ap_line_company_withholding_account",
                "ledger_accounts",
                ["company_id", "withholding_payable_account_id_snapshot"],
                ["company_id", "id"],
                ondelete="RESTRICT",
            )
        if "ix_ap_line_wht_account" not in indexes:
            batch_op.create_index("ix_ap_line_wht_account", ["withholding_payable_account_id_snapshot"])


def downgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("accounts_invoice_lines")}
    foreign_keys = {
        item.get("name") for item in sa.inspect(bind).get_foreign_keys("accounts_invoice_lines")
    }
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("accounts_invoice_lines")}
    with op.batch_alter_table("accounts_invoice_lines") as batch_op:
        if "ix_ap_line_wht_account" in indexes:
            batch_op.drop_index("ix_ap_line_wht_account")
        if "fk_ap_line_company_withholding_account" in foreign_keys:
            batch_op.drop_constraint("fk_ap_line_company_withholding_account", type_="foreignkey")
        if "withholding_payable_account_id_snapshot" in columns:
            batch_op.drop_column("withholding_payable_account_id_snapshot")
