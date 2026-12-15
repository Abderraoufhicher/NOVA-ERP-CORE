"""Generic multi-company tax configuration foundation."""
from alembic import op
import sqlalchemy as sa
revision="tax20261206a"
down_revision="ob20261206a"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("company_tax_profiles",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("country_code",sa.String(2),nullable=False),sa.Column("region_code",sa.String(12)),
        sa.Column("filing_currency",sa.String(3),nullable=False),sa.Column("tax_calendar",sa.String(30),nullable=False,server_default="calendar"),
        sa.Column("filing_frequency",sa.String(20)),sa.Column("status",sa.String(16),nullable=False,server_default="setup"),
        sa.Column("effective_from",sa.Date()),sa.Column("effective_to",sa.Date()),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("updated_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint("company_id",name="uq_tax_profile_company"),sa.CheckConstraint("length(country_code)=2",name="ck_tax_profile_country"),
        sa.CheckConstraint("length(filing_currency)=3",name="ck_tax_profile_currency"),sa.CheckConstraint("status IN ('setup','active','suspended')",name="ck_tax_profile_status"),
        sa.CheckConstraint("effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",name="ck_tax_profile_dates"))
    op.create_index("ix_company_tax_profiles_company_id","company_tax_profiles",["company_id"])
    op.create_table("company_tax_codes",
        sa.Column("id",sa.String(36),primary_key=True),sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("code",sa.String(40),nullable=False),sa.Column("name",sa.String(120),nullable=False),sa.Column("regime_type",sa.String(20),nullable=False),
        sa.Column("treatment",sa.String(20),nullable=False),sa.Column("supply_direction",sa.String(12),nullable=False,server_default="both"),
        sa.Column("recoverability_percent",sa.Numeric(7,4),nullable=False,server_default="100"),sa.Column("price_inclusive_default",sa.Boolean(),nullable=False,server_default=sa.false()),
        sa.Column("tax_point_basis",sa.String(24),nullable=False,server_default="document_date"),
        sa.Column("input_tax_account_id",sa.String(36)),sa.Column("output_tax_account_id",sa.String(36)),
        sa.Column("withholding_payable_account_id",sa.String(36)),sa.Column("withholding_receivable_account_id",sa.String(36)),
        sa.Column("jurisdiction_notes",sa.Text()),sa.Column("status",sa.String(12),nullable=False,server_default="active"),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","input_tax_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_input_account",ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id","output_tax_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_output_account",ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id","withholding_payable_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_withholding_payable",ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["company_id","withholding_receivable_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_withholding_receivable",ondelete="RESTRICT"),
        sa.UniqueConstraint("company_id","code",name="uq_tax_code_company_code"),sa.UniqueConstraint("company_id","id",name="uq_tax_code_company_id"),
        sa.CheckConstraint("regime_type IN ('vat_gst','sales_tax','withholding','excise','other')",name="ck_tax_code_regime"),
        sa.CheckConstraint("treatment IN ('standard','reduced','zero_rated','exempt','out_of_scope','reverse_charge','import','export','withholding','custom')",name="ck_tax_code_treatment"),
        sa.CheckConstraint("supply_direction IN ('sales','purchase','both')",name="ck_tax_code_direction"),
        sa.CheckConstraint("recoverability_percent >= 0 AND recoverability_percent <= 100",name="ck_tax_code_recoverability"),
        sa.CheckConstraint("status IN ('active','inactive')",name="ck_tax_code_status"))
    op.create_index("ix_company_tax_codes_company_id","company_tax_codes",["company_id"])
    op.create_table("company_tax_rule_versions",
        sa.Column("id",sa.String(36),primary_key=True),sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("tax_code_id",sa.String(36),nullable=False),sa.Column("version_number",sa.Integer(),nullable=False),
        sa.Column("effective_from",sa.Date(),nullable=False),sa.Column("effective_to",sa.Date()),sa.Column("rate",sa.Numeric(18,8),nullable=False),
        sa.Column("calculation_method",sa.String(12),nullable=False,server_default="percentage"),sa.Column("currency",sa.String(3)),
        sa.Column("rounding_mode",sa.String(12),nullable=False,server_default="half_up"),sa.Column("rounding_precision",sa.Integer(),nullable=False,server_default="2"),
        sa.Column("price_inclusive",sa.Boolean(),nullable=False,server_default=sa.false()),sa.Column("compound",sa.Boolean(),nullable=False,server_default=sa.false()),
        sa.Column("source_authority",sa.String(180)),sa.Column("source_url",sa.String(1000)),sa.Column("source_effective_date",sa.Date()),sa.Column("review_note",sa.Text()),
        sa.Column("status",sa.String(10),nullable=False,server_default="draft"),sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("approved_by",sa.Integer(),sa.ForeignKey("users.id")),sa.Column("approved_at",sa.DateTime(timezone=True)),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.ForeignKeyConstraint(["company_id","tax_code_id"],["company_tax_codes.company_id","company_tax_codes.id"],name="fk_tax_rule_company_code",ondelete="CASCADE"),
        sa.UniqueConstraint("company_id","tax_code_id","version_number",name="uq_tax_rule_company_code_version"),sa.UniqueConstraint("company_id","id",name="uq_tax_rule_company_id"),
        sa.CheckConstraint("rate >= 0 AND (calculation_method='fixed' OR rate <= 100)",name="ck_tax_rule_rate"),
        sa.CheckConstraint("calculation_method IN ('percentage','fixed')",name="ck_tax_rule_method"),sa.CheckConstraint("rounding_mode IN ('half_up','half_even','down','up')",name="ck_tax_rule_rounding"),
        sa.CheckConstraint("rounding_precision BETWEEN 0 AND 6",name="ck_tax_rule_precision"),sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from",name="ck_tax_rule_dates"),
        sa.CheckConstraint("status IN ('draft','active','retired')",name="ck_tax_rule_status"),sa.CheckConstraint("currency IS NULL OR length(currency)=3",name="ck_tax_rule_currency"))
    op.create_index("ix_company_tax_rule_versions_company_id","company_tax_rule_versions",["company_id"])
    op.create_index("ix_company_tax_rule_versions_tax_code_id","company_tax_rule_versions",["tax_code_id"])
    op.create_table("company_tax_audit_events",
        sa.Column("id",sa.String(36),primary_key=True),sa.Column("company_id",sa.String(36),sa.ForeignKey("companies.id",ondelete="CASCADE"),nullable=False),
        sa.Column("actor_id",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),sa.Column("action",sa.String(32),nullable=False),
        sa.Column("entity_type",sa.String(32),nullable=False),sa.Column("entity_id",sa.String(36),nullable=False),
        sa.Column("details_json",sa.Text(),nullable=False,server_default="{}"),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.CheckConstraint("action IN ('profile_created','profile_updated','code_created','rule_created','rule_activated','mapping_updated')",name="ck_tax_audit_action"))
    op.create_index("ix_company_tax_audit_events_company_id","company_tax_audit_events",["company_id"])

def downgrade():
    op.drop_table("company_tax_audit_events")
    op.drop_table("company_tax_rule_versions")
    op.drop_table("company_tax_codes")
    op.drop_table("company_tax_profiles")
