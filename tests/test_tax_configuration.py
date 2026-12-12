from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.ar_models import ARCustomer, ARInvoice, ARInvoiceLine
from app.procurement.tax_models import CompanyTaxReturn
from app.procurement import tax


@pytest.fixture
def tax_context():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db=Session(engine,expire_on_commit=False)
    maker=User(phone="+971500000099",full_name="Tax Maker",hashed_password="test-password",role="client")
    approver=User(phone="+971500000098",full_name="Tax Approver",hashed_password="test-password",role="client")
    company=Company(name="Tax Company",country="AE",currency="AED")
    other=Company(name="Other Tax Company",country="DZ",currency="DZD")
    db.add_all([maker,approver,company,other]);db.flush()
    db.add_all([
        CompanyMembership(company_id=company.id,user_id=maker.id,role="company_admin",is_active=True),
        CompanyMembership(company_id=company.id,user_id=approver.id,role="accounts_manager",is_active=True),
    ])
    db.commit()
    yield {"db":db,"maker":maker,"approver":approver,"company":company,"other":other}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def setup_code(ctx):
    today=date.today()
    tax.profile_upsert(ctx["company"].id,tax.ProfileIn(country_code="AE",filing_currency="AED",effective_from=today),ctx["maker"],ctx["db"])
    code=tax.code_create(ctx["company"].id,tax.CodeIn(code="VAT_STD",name="Standard VAT test",regime_type="vat_gst",treatment="standard"),ctx["maker"],ctx["db"])
    return code


def test_tax_profile_and_codes_are_company_scoped(tax_context):
    c=tax_context
    profile=tax.profile_upsert(c["company"].id,tax.ProfileIn(country_code="DZ",filing_currency="DZD",tax_calendar="custom"),c["maker"],c["db"])
    assert profile["country_code"]=="DZ"
    code=tax.code_create(c["company"].id,tax.CodeIn(code="GST-ZERO",name="Zero rated test",regime_type="vat_gst",treatment="zero_rated"),c["maker"],c["db"])
    assert code["company_id"] if "company_id" in code else code["code"]=="GST-ZERO"
    with pytest.raises(HTTPException) as exc:
        tax.configuration(c["other"].id,c["approver"],c["db"])
    assert exc.value.status_code==403


def test_tax_rule_requires_second_person_approval_and_blocks_overlaps(tax_context):
    c=tax_context
    code=setup_code(c)
    today=date.today()
    draft=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=today,rate=Decimal("7.5"),source_authority="Test fixture"),c["maker"],c["db"])
    with pytest.raises(HTTPException) as self_approval:
        tax.rule_activate(c["company"].id,draft["id"],c["maker"],c["db"])
    assert self_approval.value.status_code==403
    active=tax.rule_activate(c["company"].id,draft["id"],c["approver"],c["db"])
    assert active["status"]=="active"
    with pytest.raises(HTTPException) as jurisdiction_lock:
        tax.profile_upsert(c["company"].id,tax.ProfileIn(country_code="DZ",filing_currency="DZD"),c["maker"],c["db"])
    assert jurisdiction_lock.value.status_code==409
    overlapping=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=today+timedelta(days=1),rate=Decimal("8")),c["maker"],c["db"])
    with pytest.raises(HTTPException) as overlap:
        tax.rule_activate(c["company"].id,overlapping["id"],c["approver"],c["db"])
    assert overlap.value.status_code==409


def test_tax_rule_versions_are_immutable_and_effective_dated(tax_context):
    c=tax_context
    code=setup_code(c)
    today=date.today()
    r1=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=today,rate=Decimal("5")),c["maker"],c["db"])
    assert r1["status"]=="draft" and r1["version_number"]==1
    r2=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=today+timedelta(days=30),rate=Decimal("6")),c["maker"],c["db"])
    assert r2["version_number"]==2
    assert c["db"].scalar(select(tax.CompanyTaxRuleVersion).where(tax.CompanyTaxRuleVersion.id==r1["id"])).rate==Decimal("5.00000000")


def test_tax_mapping_rejects_accounts_from_another_company(tax_context):
    c=tax_context
    code=setup_code(c)
    foreign=LedgerAccount(company_id=c["other"].id,code="VAT-IN",name="Foreign VAT input",account_type="asset",normal_balance="debit",is_active=True)
    c["db"].add(foreign);c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        tax.mapping_update(c["company"].id,code["id"],tax.MappingIn(input_tax_account_id=foreign.id),c["maker"],c["db"])
    assert exc.value.status_code==422


from types import SimpleNamespace
from app.procurement.tax_calculator import calculate_tax


def calculator_records(**overrides):
    code=SimpleNamespace(id="code-1",code="VAT",treatment="standard",supply_direction="both",recoverability_percent=Decimal("50"),price_inclusive_default=False)
    rule=SimpleNamespace(id="rule-1",version_number=1,rate=Decimal("5"),calculation_method="percentage",currency=None,rounding_mode="half_up",rounding_precision=2,price_inclusive=False,compound=False)
    for key,value in overrides.items():
        if key.startswith("code_"): setattr(code,key[5:],value)
        else: setattr(rule,key,value)
    return code,rule


def test_percentage_exclusive_discount_and_recoverability():
    code,rule=calculator_records()
    r=calculate_tax(code=code,rule=rule,amount=Decimal("100"),discount=Decimal("10"),direction="purchase",currency="AED",base_currency="AED")
    assert r["taxable_base"]=="90.00" and r["tax_amount"]=="4.50"
    assert r["recoverable_tax_amount"]=="2.25" and r["nonrecoverable_tax_amount"]=="2.25"
    assert r["gross_amount"]=="94.50"


def test_percentage_inclusive_extracts_tax_from_gross():
    code,rule=calculator_records(price_inclusive=True)
    r=calculate_tax(code=code,rule=rule,amount=Decimal("105"),direction="sales",currency="AED",base_currency="AED")
    assert r["taxable_base"]=="100.00" and r["tax_amount"]=="5.00" and r["gross_amount"]=="105.00"


def test_withholding_and_reverse_charge_amount_due():
    code,rule=calculator_records(code_treatment="withholding")
    r=calculate_tax(code=code,rule=rule,amount=Decimal("100"),direction="purchase",currency="AED",base_currency="AED")
    assert r["withholding_amount"]=="5.00" and r["amount_due"]=="95.00"
    assert r["recoverable_tax_amount"]=="0.00" and r["nonrecoverable_tax_amount"]=="0.00"
    code.treatment="reverse_charge"
    r=calculate_tax(code=code,rule=rule,amount=Decimal("100"),direction="purchase",currency="AED",base_currency="AED")
    assert r["reverse_charge"] is True and r["amount_due"]=="100.00" and r["recoverable_tax_amount"]=="2.50"


def test_fixed_tax_is_per_unit_and_currency_bound():
    code,rule=calculator_records(calculation_method="fixed",rate=Decimal("1.25"),currency="AED")
    r=calculate_tax(code=code,rule=rule,amount=Decimal("10"),quantity=Decimal("3"),direction="sales",currency="AED",base_currency="USD",exchange_rate=Decimal("3.67"))
    assert r["tax_amount"]=="3.75" and r["base_currency_tax_amount"]=="13.76"
    with pytest.raises(ValueError):
        calculate_tax(code=code,rule=rule,amount=Decimal("10"),quantity=1,direction="sales",currency="USD",base_currency="USD")


def test_calculator_rejects_bad_discount_and_compound_tax():
    code,rule=calculator_records(compound=True)
    with pytest.raises(ValueError): calculate_tax(code=code,rule=rule,amount=Decimal("10"),discount=Decimal("11"))
    with pytest.raises(ValueError): calculate_tax(code=code,rule=rule,amount=Decimal("10"))


def test_calculate_preview_uses_active_effective_rule_and_company_base_currency(tax_context):
    c=tax_context
    code=setup_code(c)
    today=date.today()
    draft=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=today,rate=Decimal("5")),c["maker"],c["db"])
    tax.rule_activate(c["company"].id,draft["id"],c["approver"],c["db"])
    result=tax.calculate_preview(c["company"].id,tax.CalculationIn(
        tax_code_id=code["id"],transaction_date=today,amount=Decimal("200"),
        direction="sales",currency="AED",exchange_rate=Decimal("1")),
        c["maker"],c["db"])
    assert result["tax_amount"]=="10.00"
    assert result["gross_amount"]=="210.00"
    assert result["base_currency_tax_amount"]=="10.00"


def test_calculate_preview_rejects_missing_effective_rule_and_cross_company_code(tax_context):
    c=tax_context
    code=setup_code(c)
    tomorrow=date.today()+timedelta(days=1)
    with pytest.raises(HTTPException) as missing:
        tax.calculate_preview(c["company"].id,tax.CalculationIn(
            tax_code_id=code["id"],transaction_date=date.today(),amount=Decimal("100"),
            direction="sales",currency="AED"),c["maker"],c["db"])
    assert missing.value.status_code==409
    with pytest.raises(HTTPException) as foreign:
        tax.calculate_preview(c["other"].id,tax.CalculationIn(
            tax_code_id=code["id"],transaction_date=tomorrow,amount=Decimal("100"),
            direction="sales",currency="DZD"),c["maker"],c["db"])
    assert foreign.value.status_code==403


def test_withholding_and_reverse_charge_do_not_inflate_invoice_gross():
    code,rule=calculator_records(code_treatment="withholding")
    r=calculate_tax(code=code,rule=rule,amount=Decimal("100"),direction="purchase",currency="AED",base_currency="AED")
    assert r["gross_amount"]=="100.00" and r["amount_due"]=="95.00"
    code.treatment="reverse_charge"
    r=calculate_tax(code=code,rule=rule,amount=Decimal("100"),direction="purchase",currency="AED",base_currency="AED")
    assert r["gross_amount"]=="100.00" and r["amount_due"]=="100.00"


def test_tax_rule_can_be_created_while_profile_is_in_setup(tax_context):
    c=tax_context
    code=setup_code(c)
    assert c["db"].scalar(select(tax.CompanyTaxProfile).where(tax.CompanyTaxProfile.company_id==c["company"].id)).status=="setup"
    rule=tax.rule_create(c["company"].id,tax.RuleIn(tax_code_id=code["id"],effective_from=date.today(),rate=Decimal("5")),c["maker"],c["db"])
    assert rule["status"]=="draft"


def _create_posted_sales_tax_source(ctx):
    c=ctx
    today=date.today()
    code=setup_code(c)
    output=LedgerAccount(company_id=c["company"].id,code="VAT-OUT-RET",
        name="Output VAT",account_type="liability",normal_balance="credit",is_active=True)
    receivable=LedgerAccount(company_id=c["company"].id,code="AR-RET",
        name="Trade Receivables",account_type="asset",normal_balance="debit",is_active=True)
    sales=LedgerAccount(company_id=c["company"].id,code="SALES-RET",
        name="Sales Revenue",account_type="revenue",normal_balance="credit",is_active=True)
    c["db"].add_all([output,receivable,sales]);c["db"].flush()
    tax.mapping_update(c["company"].id,code["id"],tax.MappingIn(
        output_tax_account_id=output.id),c["maker"],c["db"])
    rule=tax.rule_create(c["company"].id,tax.RuleIn(
        tax_code_id=code["id"],effective_from=today,rate=Decimal("5")),
        c["maker"],c["db"])
    tax.rule_activate(c["company"].id,rule["id"],c["approver"],c["db"])
    customer=ARCustomer(company_id=c["company"].id,customer_code="C-RET",
        name="Return Test Customer",status="active")
    c["db"].add(customer);c["db"].flush()
    invoice=ARInvoice(company_id=c["company"].id,customer_id=customer.id,
        invoice_number="AR-RET-001",invoice_date=today,due_date=today+timedelta(days=30),
        currency="AED",exchange_rate=Decimal("1"),subtotal=Decimal("100"),
        tax_amount=Decimal("5"),total_amount=Decimal("105"),status="posted",
        created_by=c["maker"].id)
    c["db"].add(invoice);c["db"].flush()
    line=ARInvoiceLine(company_id=c["company"].id,invoice_id=invoice.id,
        description="Taxable service",quantity=Decimal("1"),unit="service",
        unit_price=Decimal("100"),discount_amount=Decimal("0"),tax_amount=Decimal("5"),
        taxable_base=Decimal("100"),tax_rate=Decimal("5"),tax_treatment="standard",
        tax_code_id=code["id"],tax_rule_version_id=rule["id"],
        tax_account_id_snapshot=output.id,recoverable_tax_amount=Decimal("0"),
        nonrecoverable_tax_amount=Decimal("0"),withholding_amount=Decimal("0"),
        tax_snapshot_json='{"taxable_base":"100.00","tax_amount":"5.00"}',
        line_total=Decimal("105"))
    c["db"].add(line)
    period=FiscalPeriod(company_id=c["company"].id,name="TAX-RETURN-PERIOD",
        start_date=today-timedelta(days=30),end_date=today+timedelta(days=30),status="open")
    c["db"].add(period);c["db"].flush()
    journal=JournalEntry(company_id=c["company"].id,period_id=period.id,
        entry_number="JE-TAX-RETURN-001",entry_date=today,
        description="Sales invoice tax return fixture",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="ar_invoice",
        reference_id=invoice.id,idempotency_key="ar-invoice:tax-return-fixture",
        request_hash="b"*64,created_by=c["maker"].id)
    c["db"].add(journal);c["db"].flush()
    invoice.journal_entry_id=journal.id
    c["db"].add_all([
        JournalLine(company_id=c["company"].id,entry_id=journal.id,account_id=receivable.id,
            description="AR control",debit=Decimal("105"),credit=Decimal("0"),
            base_debit=Decimal("105"),base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id,entry_id=journal.id,account_id=sales.id,
            description="Sales",debit=Decimal("0"),credit=Decimal("100"),
            base_debit=Decimal("0"),base_credit=Decimal("100")),
        JournalLine(company_id=c["company"].id,entry_id=journal.id,account_id=output.id,
            description="Output VAT",debit=Decimal("0"),credit=Decimal("5"),
            base_debit=Decimal("0"),base_credit=Decimal("5")),
    ])
    c["db"].commit()
    return {"invoice":invoice,"line":line,"journal":journal,"output":output}


def test_tax_return_draft_uses_only_posted_sales_tax_snapshots_and_requires_maker_checker(tax_context):
    c=tax_context
    source=_create_posted_sales_tax_source(c)
    draft=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=date.today(),period_end=date.today()),c["maker"],c["db"])
    assert draft["status"]=="draft"
    assert draft["source_count"]==1
    assert draft["output_tax_base"]=="5.0000"
    assert draft["net_tax_payable_base"]=="5.0000"
    assert draft["lines"][0]["source_id"]==source["invoice"].id
    assert draft["snapshot_hash"]

    with pytest.raises(HTTPException) as self_review:
        tax.tax_return_review(c["company"].id,draft["id"],c["maker"],c["db"])
    assert self_review.value.status_code==403
    tax.tax_return_review(c["company"].id,draft["id"],c["approver"],c["db"])
    third=User(phone="+971500000097",full_name="Tax Return Approver",
        hashed_password="test-password",role="client")
    c["db"].add(third);c["db"].flush()
    c["db"].add(CompanyMembership(company_id=c["company"].id,user_id=third.id,
        role="accounts_manager",is_active=True));c["db"].commit()
    tax.tax_return_approve(c["company"].id,draft["id"],third,c["db"])
    exported=tax.tax_return_export(c["company"].id,draft["id"],c["maker"],c["db"])
    assert exported.media_type.startswith("text/csv")
    assert "AR-RET-001" in exported.body.decode("utf-8")
    with pytest.raises(HTTPException) as immutable:
        tax.update_tax_return_adjustments(c["company"].id,draft["id"],
            tax.TaxReturnAdjustmentIn(adjustment_amount_base=Decimal("1"),
                adjustment_reason="Late correction"),c["maker"],c["db"])
    assert immutable.value.status_code==409


def test_tax_return_adjustments_and_carry_forward_credit_are_bounded_and_not_double_used(tax_context):
    c=tax_context
    _create_posted_sales_tax_source(c)
    today=date.today()
    third=User(phone="+971500000096",full_name="Carry Forward Approver",
        hashed_password="test-password",role="client")
    c["db"].add(third);c["db"].flush()
    c["db"].add(CompanyMembership(company_id=c["company"].id,user_id=third.id,
        role="accounts_manager",is_active=True))
    prior=CompanyTaxReturn(company_id=c["company"].id,
        period_start=today-timedelta(days=60),period_end=today-timedelta(days=31),
        revision_number=1,filing_currency="AED",base_currency="AED",status="approved",
        output_tax_base=Decimal("0"),recoverable_input_tax_base=Decimal("20"),
        nonrecoverable_input_tax_base=Decimal("0"),withholding_payable_base=Decimal("0"),
        reverse_charge_output_tax_base=Decimal("0"),adjustment_amount_base=Decimal("0"),
        carry_forward_credit_applied_base=Decimal("0"),carry_forward_credit_used_base=Decimal("0"),
        net_tax_payable_base=Decimal("0"),credit_to_carry_forward_base=Decimal("20"),
        source_count=1,snapshot_hash="c"*64,created_by=c["maker"].id,
        reviewed_by=c["approver"].id,approved_by=third.id)
    c["db"].add(prior);c["db"].commit()
    draft=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=today,period_end=today),c["maker"],c["db"])
    adjusted=tax.update_tax_return_adjustments(c["company"].id,draft["id"],
        tax.TaxReturnAdjustmentIn(adjustment_amount_base=Decimal("2"),
            adjustment_reason="Prior-period adjustment",
            carry_forward_credit_applied_base=Decimal("5"),
            carry_forward_source_return_id=prior.id),c["maker"],c["db"])
    assert adjusted["net_tax_payable_base"]=="2.0000"
    assert Decimal(str(c["db"].get(CompanyTaxReturn,draft["id"]).carry_forward_credit_used_base))==Decimal("5.0000")
    adjusted=tax.update_tax_return_adjustments(c["company"].id,draft["id"],
        tax.TaxReturnAdjustmentIn(adjustment_amount_base=Decimal("-1"),
            adjustment_reason="Correction",
            carry_forward_credit_applied_base=Decimal("3"),
            carry_forward_source_return_id=prior.id),c["maker"],c["db"])
    assert adjusted["net_tax_payable_base"]=="1.0000"
    assert Decimal(str(c["db"].get(CompanyTaxReturn,draft["id"]).carry_forward_credit_used_base))==Decimal("3.0000")
    with pytest.raises(HTTPException) as overdraw:
        tax.update_tax_return_adjustments(c["company"].id,draft["id"],
            tax.TaxReturnAdjustmentIn(carry_forward_credit_applied_base=Decimal("25"),
                carry_forward_source_return_id=prior.id),c["maker"],c["db"])
    assert overdraw.value.status_code==422
    c["db"].rollback()
    assert Decimal(str(c["db"].get(CompanyTaxReturn,draft["id"]).carry_forward_credit_used_base))==Decimal("3.0000")


def test_tax_rule_cannot_be_activated_after_its_tax_code_is_inactivated(tax_context):
    c=tax_context
    code=setup_code(c)
    draft=tax.rule_create(c["company"].id,tax.RuleIn(
        tax_code_id=code["id"],effective_from=date.today(),rate=Decimal("5")),
        c["maker"],c["db"])
    tax_code=c["db"].get(tax.CompanyTaxCode,code["id"])
    tax_code.status="inactive"
    c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        tax.rule_activate(c["company"].id,draft["id"],c["approver"],c["db"])
    assert exc.value.status_code==409


@pytest.mark.parametrize("basis", ["payment_date", "delivery_date", "manual"])
def test_tax_code_rejects_tax_point_bases_without_source_workflows(tax_context, basis):
    c=tax_context
    with pytest.raises(HTTPException) as exc:
        tax.code_create(c["company"].id,tax.CodeIn(
            code="UNSUPPORTED-BASIS",name="Unsupported tax point",
            regime_type="vat_gst",treatment="standard",
            tax_point_basis=basis),c["maker"],c["db"])
    assert exc.value.status_code==422
