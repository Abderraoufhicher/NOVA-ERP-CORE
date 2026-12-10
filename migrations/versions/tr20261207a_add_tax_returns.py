"""Add immutable company tax returns and source-line snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "tr20261207a"
down_revision = "aprc20261207a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "company_tax_returns",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("filing_currency", sa.String(length=3), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("output_tax_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("recoverable_input_tax_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("nonrecoverable_input_tax_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("withholding_payable_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("reverse_charge_output_tax_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("adjustment_amount_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("adjustment_reason", sa.Text(), nullable=True),
        sa.Column("carry_forward_credit_applied_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("carry_forward_source_return_id", sa.String(length=36), nullable=True),
        sa.Column("carry_forward_credit_used_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("net_tax_payable_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("credit_to_carry_forward_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=False),
        sa.Column("snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"]),
        sa.ForeignKeyConstraint(
            ["company_id", "carry_forward_source_return_id"],
            ["company_tax_returns.company_id", "company_tax_returns.id"],
            name="fk_tax_return_company_carry_forward_source",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("company_id", "id", name="uq_tax_return_company_id"),
        sa.UniqueConstraint(
            "company_id", "period_start", "period_end", "revision_number",
            name="uq_tax_return_company_period_revision",
        ),
        sa.CheckConstraint("period_end >= period_start", name="ck_tax_return_period_dates"),
        sa.CheckConstraint("status IN ('draft','reviewed','approved','void')", name="ck_tax_return_status"),
        sa.CheckConstraint(
            "carry_forward_credit_applied_base >= 0 AND carry_forward_credit_used_base >= 0",
            name="ck_tax_return_adjustment_values",
        ),
        sa.CheckConstraint(
            "net_tax_payable_base >= 0 AND credit_to_carry_forward_base >= 0",
            name="ck_tax_return_net_values",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_company_tax_returns_company_id", "company_tax_returns", ["company_id"])
    op.create_index("ix_company_tax_returns_status", "company_tax_returns", ["status"])

    op.create_table(
        "company_tax_return_lines",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("return_id", sa.String(length=36), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("source_line_id", sa.String(length=36), nullable=False),
        sa.Column("source_number", sa.String(length=100), nullable=False),
        sa.Column("source_date", sa.Date(), nullable=False),
        sa.Column("source_currency", sa.String(length=3), nullable=False),
        sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("tax_code_id", sa.String(length=36), nullable=True),
        sa.Column("tax_code", sa.String(length=40), nullable=True),
        sa.Column("tax_treatment", sa.String(length=20), nullable=True),
        sa.Column("taxable_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("output_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("recoverable_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("nonrecoverable_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("withholding_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("reverse_charge_output_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_taxable_base", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_output_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_recoverable_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_nonrecoverable_tax_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_withholding_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("base_reverse_charge_output_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["company_id", "return_id"],
            ["company_tax_returns.company_id", "company_tax_returns.id"],
            name="fk_tax_return_line_company_return",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "company_id", "return_id", "source_type", "source_line_id",
            name="uq_tax_return_line_company_source",
        ),
        sa.CheckConstraint(
            "source_type IN ('sales_invoice','supplier_invoice')",
            name="ck_tax_return_line_source_type",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_company_tax_return_lines_company_id", "company_tax_return_lines", ["company_id"])
    op.create_index("ix_company_tax_return_lines_return_id", "company_tax_return_lines", ["return_id"])
    op.create_index("ix_company_tax_return_lines_source_id", "company_tax_return_lines", ["source_id"])


def downgrade():
    op.drop_index("ix_company_tax_return_lines_source_id", table_name="company_tax_return_lines")
    op.drop_index("ix_company_tax_return_lines_return_id", table_name="company_tax_return_lines")
    op.drop_index("ix_company_tax_return_lines_company_id", table_name="company_tax_return_lines")
    op.drop_table("company_tax_return_lines")
    op.drop_index("ix_company_tax_returns_status", table_name="company_tax_returns")
    op.drop_index("ix_company_tax_returns_company_id", table_name="company_tax_returns")
    op.drop_table("company_tax_returns")
