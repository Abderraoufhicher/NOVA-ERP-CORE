"""Tenant-isolated, configurable tax setup models; no country rates are assumed."""
from datetime import date, datetime, timezone
from uuid import uuid4
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

def _id(): return str(uuid4())
def _now(): return datetime.now(timezone.utc)

class CompanyTaxProfile(Base):
    __tablename__="company_tax_profiles"
    __table_args__=(UniqueConstraint("company_id",name="uq_tax_profile_company"),CheckConstraint("length(country_code)=2",name="ck_tax_profile_country"),CheckConstraint("length(filing_currency)=3",name="ck_tax_profile_currency"),CheckConstraint("status IN ('setup','active','suspended')",name="ck_tax_profile_status"),CheckConstraint("effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",name="ck_tax_profile_dates"))
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=_id)
    company_id:Mapped[str]=mapped_column(ForeignKey("companies.id",ondelete="CASCADE"),nullable=False,index=True)
    country_code:Mapped[str]=mapped_column(String(2),nullable=False)
    region_code:Mapped[str|None]=mapped_column(String(12))
    filing_currency:Mapped[str]=mapped_column(String(3),nullable=False)
    tax_calendar:Mapped[str]=mapped_column(String(30),nullable=False,default="calendar")
    filing_frequency:Mapped[str|None]=mapped_column(String(20))
    status:Mapped[str]=mapped_column(String(16),nullable=False,default="setup")
    effective_from:Mapped[date|None]=mapped_column(Date)
    effective_to:Mapped[date|None]=mapped_column(Date)
    created_by:Mapped[int]=mapped_column(ForeignKey("users.id"),nullable=False)
    updated_by:Mapped[int]=mapped_column(ForeignKey("users.id"),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=_now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=_now,onupdate=_now)

class CompanyTaxCode(Base):
    __tablename__="company_tax_codes"
    __table_args__=(UniqueConstraint("company_id","code",name="uq_tax_code_company_code"),UniqueConstraint("company_id","id",name="uq_tax_code_company_id"),ForeignKeyConstraint(["company_id","input_tax_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_input_account",ondelete="RESTRICT"),ForeignKeyConstraint(["company_id","output_tax_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_output_account",ondelete="RESTRICT"),ForeignKeyConstraint(["company_id","withholding_payable_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_withholding_payable",ondelete="RESTRICT"),ForeignKeyConstraint(["company_id","withholding_receivable_account_id"],["ledger_accounts.company_id","ledger_accounts.id"],name="fk_tax_code_withholding_receivable",ondelete="RESTRICT"),CheckConstraint("regime_type IN ('vat_gst','sales_tax','withholding','excise','other')",name="ck_tax_code_regime"),CheckConstraint("treatment IN ('standard','reduced','zero_rated','exempt','out_of_scope','reverse_charge','import','export','withholding','custom')",name="ck_tax_code_treatment"),CheckConstraint("supply_direction IN ('sales','purchase','both')",name="ck_tax_code_direction"),CheckConstraint("recoverability_percent >= 0 AND recoverability_percent <= 100",name="ck_tax_code_recoverability"),CheckConstraint("status IN ('active','inactive')",name="ck_tax_code_status"))
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=_id)
    company_id:Mapped[str]=mapped_column(ForeignKey("companies.id",ondelete="CASCADE"),nullable=False,index=True)
    code:Mapped[str]=mapped_column(String(40),nullable=False)
    name:Mapped[str]=mapped_column(String(120),nullable=False)
    regime_type:Mapped[str]=mapped_column(String(20),nullable=False)
    treatment:Mapped[str]=mapped_column(String(20),nullable=False)
    supply_direction:Mapped[str]=mapped_column(String(12),nullable=False,default="both")
    recoverability_percent:Mapped[float]=mapped_column(Numeric(7,4),nullable=False,default=100)
    price_inclusive_default:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    tax_point_basis:Mapped[str]=mapped_column(String(24),nullable=False,default="document_date")
    input_tax_account_id:Mapped[str|None]=mapped_column(String(36))
    output_tax_account_id:Mapped[str|None]=mapped_column(String(36))
    withholding_payable_account_id:Mapped[str|None]=mapped_column(String(36))
    withholding_receivable_account_id:Mapped[str|None]=mapped_column(String(36))
    jurisdiction_notes:Mapped[str|None]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(12),nullable=False,default="active")
    created_by:Mapped[int]=mapped_column(ForeignKey("users.id"),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=_now)

class CompanyTaxRuleVersion(Base):
    __tablename__="company_tax_rule_versions"
    __table_args__=(UniqueConstraint("company_id","tax_code_id","version_number",name="uq_tax_rule_company_code_version"),UniqueConstraint("company_id","id",name="uq_tax_rule_company_id"),ForeignKeyConstraint(["company_id","tax_code_id"],["company_tax_codes.company_id","company_tax_codes.id"],name="fk_tax_rule_company_code",ondelete="CASCADE"),CheckConstraint("rate >= 0 AND (calculation_method='fixed' OR rate <= 100)",name="ck_tax_rule_rate"),CheckConstraint("calculation_method IN ('percentage','fixed')",name="ck_tax_rule_method"),CheckConstraint("rounding_mode IN ('half_up','half_even','down','up')",name="ck_tax_rule_rounding"),CheckConstraint("rounding_precision BETWEEN 0 AND 6",name="ck_tax_rule_precision"),CheckConstraint("effective_to IS NULL OR effective_to >= effective_from",name="ck_tax_rule_dates"),CheckConstraint("status IN ('draft','active','retired')",name="ck_tax_rule_status"),CheckConstraint("currency IS NULL OR length(currency)=3",name="ck_tax_rule_currency"))
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=_id)
    company_id:Mapped[str]=mapped_column(ForeignKey("companies.id",ondelete="CASCADE"),nullable=False,index=True)
    tax_code_id:Mapped[str]=mapped_column(String(36),nullable=False,index=True)
    version_number:Mapped[int]=mapped_column(Integer,nullable=False)
    effective_from:Mapped[date]=mapped_column(Date,nullable=False)
    effective_to:Mapped[date|None]=mapped_column(Date)
    rate:Mapped[float]=mapped_column(Numeric(18,8),nullable=False)
    calculation_method:Mapped[str]=mapped_column(String(12),nullable=False,default="percentage")
    currency:Mapped[str|None]=mapped_column(String(3))
    rounding_mode:Mapped[str]=mapped_column(String(12),nullable=False,default="half_up")
    rounding_precision:Mapped[int]=mapped_column(Integer,nullable=False,default=2)
    price_inclusive:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    compound:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    source_authority:Mapped[str|None]=mapped_column(String(180))
    source_url:Mapped[str|None]=mapped_column(String(1000))
    source_effective_date:Mapped[date|None]=mapped_column(Date)
    review_note:Mapped[str|None]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(10),nullable=False,default="draft")
    created_by:Mapped[int]=mapped_column(ForeignKey("users.id"),nullable=False)
    approved_by:Mapped[int|None]=mapped_column(ForeignKey("users.id"))
    approved_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=_now)

class CompanyTaxAuditEvent(Base):
    __tablename__="company_tax_audit_events"
    __table_args__=(CheckConstraint("action IN ('profile_created','profile_updated','code_created','rule_created','rule_activated','mapping_updated')",name="ck_tax_audit_action"),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=_id)
    company_id:Mapped[str]=mapped_column(ForeignKey("companies.id",ondelete="CASCADE"),nullable=False,index=True)
    actor_id:Mapped[int]=mapped_column(ForeignKey("users.id"),nullable=False)
    action:Mapped[str]=mapped_column(String(32),nullable=False)
    entity_type:Mapped[str]=mapped_column(String(32),nullable=False)
    entity_id:Mapped[str]=mapped_column(String(36),nullable=False)
    details_json:Mapped[str]=mapped_column(Text,nullable=False,default="{}")
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,default=_now)


class CompanyTaxReturn(Base):
    """Immutable source-based tax return draft with maker-checker lifecycle."""
    __tablename__ = "company_tax_returns"
    __table_args__ = (
        UniqueConstraint("company_id", "period_start", "period_end", "revision_number",
                         name="uq_tax_return_company_period_revision"),
        UniqueConstraint("company_id", "id", name="uq_tax_return_company_id"),
        ForeignKeyConstraint(
            ["company_id", "carry_forward_source_return_id"],
            ["company_tax_returns.company_id", "company_tax_returns.id"],
            name="fk_tax_return_company_carry_forward_source",
            ondelete="RESTRICT",
        ),
        CheckConstraint("period_end >= period_start", name="ck_tax_return_period_dates"),
        CheckConstraint("status IN ('draft','reviewed','approved','void')", name="ck_tax_return_status"),
        CheckConstraint(
            "carry_forward_credit_applied_base >= 0 "
            "AND carry_forward_credit_used_base >= 0",
            name="ck_tax_return_adjustment_values",
        ),
        CheckConstraint(
            "net_tax_payable_base >= 0 AND credit_to_carry_forward_base >= 0",
            name="ck_tax_return_net_values",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    filing_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft", index=True)
    output_tax_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    recoverable_input_tax_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    nonrecoverable_input_tax_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    withholding_payable_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    reverse_charge_output_tax_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    adjustment_amount_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    adjustment_reason: Mapped[str | None] = mapped_column(Text)
    carry_forward_credit_applied_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    carry_forward_source_return_id: Mapped[str | None] = mapped_column(String(36))
    carry_forward_credit_used_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    net_tax_payable_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    credit_to_carry_forward_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    adjusted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    adjusted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CompanyTaxReturnLine(Base):
    """Immutable, line-level source snapshot included in a tax return revision."""
    __tablename__ = "company_tax_return_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "return_id"],
            ["company_tax_returns.company_id", "company_tax_returns.id"],
            name="fk_tax_return_line_company_return",
            ondelete="CASCADE",
        ),
        UniqueConstraint("company_id", "return_id", "source_type", "source_line_id",
                         name="uq_tax_return_line_company_source"),
        CheckConstraint("source_type IN ('sales_invoice','supplier_invoice','sales_credit_note')", name="ck_tax_return_line_source_type"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    return_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_line_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_number: Mapped[str] = mapped_column(String(100), nullable=False)
    source_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), nullable=False)
    tax_code_id: Mapped[str | None] = mapped_column(String(36))
    tax_code: Mapped[str | None] = mapped_column(String(40))
    tax_treatment: Mapped[str | None] = mapped_column(String(20))
    taxable_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    output_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    recoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    nonrecoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    withholding_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    reverse_charge_output_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_taxable_base: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_output_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_recoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_nonrecoverable_tax_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_withholding_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    base_reverse_charge_output_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False, default=0)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
