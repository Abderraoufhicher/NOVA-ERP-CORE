from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry
from app.procurement.ar_models import ARCustomer, ARInvoice, ARInvoiceLine
from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
from app.procurement.models import ProcurementSupplier
from app.procurement.tax_models import CompanyTaxProfile, CompanyTaxCode, CompanyTaxReturn, CompanyTaxReturnLine
from app.procurement import tax


@pytest.fixture
def tax_return_context():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    maker = User(phone="+971500000201", full_name="Tax Return Maker", hashed_password="test-password", role="client")
    reviewer = User(phone="+971500000202", full_name="Tax Return Reviewer", hashed_password="test-password", role="client")
    approver = User(phone="+971500000203", full_name="Tax Return Approver", hashed_password="test-password", role="client")
    company = Company(name="Tax Return Company", country="AE", currency="AED")
    other = Company(name="Other Tax Return Company", country="AE", currency="AED")
    db.add_all([maker, reviewer, approver, company, other])
    db.flush()
    db.add_all([
        CompanyMembership(company_id=company.id, user_id=maker.id, role="company_admin", is_active=True),
        CompanyMembership(company_id=company.id, user_id=reviewer.id, role="accounts_manager", is_active=True),
        CompanyMembership(company_id=company.id, user_id=approver.id, role="company_admin", is_active=True),
    ])
    today = date.today()
    profile = CompanyTaxProfile(
        company_id=company.id, country_code="AE", filing_currency="AED",
        tax_calendar="calendar", filing_frequency="quarterly", status="active",
        effective_from=today-timedelta(days=500), created_by=maker.id, updated_by=maker.id,
    )
    code = CompanyTaxCode(
        company_id=company.id, code="VAT-STD", name="Standard VAT",
        regime_type="vat_gst", treatment="standard", supply_direction="sales",
        recoverability_percent=Decimal("100"), price_inclusive_default=False,
        tax_point_basis="document_date", status="active", created_by=maker.id,
    )
    customer = ARCustomer(company_id=company.id, customer_code="C-001", name="Tax Return Customer")
    period = FiscalPeriod(company_id=company.id, name="Tax Return Period",
        start_date=today-timedelta(days=500), end_date=today+timedelta(days=500), status="open")
    db.add_all([profile, code, customer, period])
    db.commit()
    yield {"db": db, "maker": maker, "reviewer": reviewer, "approver": approver,
           "company": company, "other": other, "profile": profile, "code": code,
           "customer": customer, "period": period, "today": today}
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def add_sales_invoice(ctx, invoice_date, invoice_number, tax_amount=Decimal("5"), journal_date=None):
    db=ctx["db"]
    journal_date=journal_date or invoice_date
    invoice=ARInvoice(
        company_id=ctx["company"].id, customer_id=ctx["customer"].id,
        invoice_number=invoice_number, invoice_date=invoice_date,
        due_date=invoice_date+timedelta(days=30), currency="AED",
        exchange_rate=Decimal("1"), subtotal=Decimal("100"),
        tax_amount=tax_amount, total_amount=Decimal("100")+tax_amount,
        status="posted", created_by=ctx["maker"].id,
    )
    db.add(invoice);db.flush()
    journal=JournalEntry(
        company_id=ctx["company"].id,period_id=ctx["period"].id,
        entry_number=f"JE-{invoice_number}",entry_date=journal_date,
        description=f"Sales invoice {invoice_number}",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="ar_invoice",
        reference_id=invoice.id,idempotency_key=None,request_hash="c"*64,
        created_by=ctx["maker"].id,posted_by=ctx["maker"].id,
    )
    db.add(journal);db.flush()
    invoice.journal_entry_id=journal.id
    line=ARInvoiceLine(
        company_id=ctx["company"].id,invoice_id=invoice.id,description="Consulting service",
        quantity=Decimal("1"),unit="service",unit_price=Decimal("100"),
        discount_amount=Decimal("0"),tax_amount=tax_amount,taxable_base=Decimal("100"),
        tax_rate=Decimal("5"),tax_treatment="standard",tax_code_id=ctx["code"].id,
        tax_rule_version_id=None,tax_account_id_snapshot=None,
        recoverable_tax_amount=Decimal("0"),nonrecoverable_tax_amount=Decimal("0"),
        withholding_amount=Decimal("0"),tax_snapshot_json='{"tax_code":"VAT-STD"}',
        line_total=Decimal("100")+tax_amount,
    )
    db.add(line);db.commit()
    return invoice,journal,line


def test_tax_return_source_snapshot_and_three_person_approval(tax_return_context):
    c=tax_return_context
    invoice,journal,line=add_sales_invoice(c,c["today"],"INV-TAX-001")
    draft=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=c["today"]-timedelta(days=1),period_end=c["today"]+timedelta(days=1),
        adjustment_amount_base=Decimal("-10"),adjustment_reason="Approved prior-period correction"),
        c["maker"],c["db"])
    assert draft["status"]=="draft"
    assert draft["source_count"]==1
    assert draft["output_tax_base"]=="5.0000"
    assert draft["net_tax_payable_base"]=="0.0000"
    assert draft["credit_to_carry_forward_base"]=="5.0000"
    snapshot=draft["lines"][0]
    assert snapshot["source_id"]==invoice.id
    assert snapshot["source_line_id"]==line.id
    assert snapshot["base_output_tax_amount"]==Decimal("5.0000")
    assert len(draft["snapshot_hash"])==64

    line.tax_amount=Decimal("9")
    c["db"].commit()
    detail=tax.tax_return_get(c["company"].id,draft["id"],c["maker"],c["db"])
    assert detail["lines"][0]["tax_amount"]==Decimal("5.0000")

    with pytest.raises(HTTPException) as self_review:
        tax.tax_return_review(c["company"].id,draft["id"],c["maker"],c["db"])
    assert self_review.value.status_code==403
    reviewed=tax.tax_return_review(c["company"].id,draft["id"],c["reviewer"],c["db"])
    assert reviewed["status"]=="reviewed"
    with pytest.raises(HTTPException) as self_approve:
        tax.tax_return_approve(c["company"].id,draft["id"],c["reviewer"],c["db"])
    assert self_approve.value.status_code==403
    approved=tax.tax_return_approve(c["company"].id,draft["id"],c["approver"],c["db"])
    assert approved["status"]=="approved"
    exported=tax.tax_return_export(c["company"].id,draft["id"],c["maker"],c["db"])
    assert "INV-TAX-001" in exported.body.decode("utf-8")
    with pytest.raises(HTTPException) as cross_company:
        tax.tax_return_get(c["other"].id,draft["id"],c["maker"],c["db"])
    assert cross_company.value.status_code==403


def test_tax_return_carry_forward_credit_is_capped_and_cannot_be_reused(tax_return_context):
    c=tax_return_context
    add_sales_invoice(c,c["today"],"INV-TAX-CF-1",tax_amount=Decimal("5"))
    first=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=c["today"]-timedelta(days=1),period_end=c["today"]+timedelta(days=1),
        adjustment_amount_base=Decimal("-10"),adjustment_reason="Credit balance"),
        c["maker"],c["db"])
    tax.tax_return_review(c["company"].id,first["id"],c["reviewer"],c["db"])
    tax.tax_return_approve(c["company"].id,first["id"],c["approver"],c["db"])

    second=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=c["today"]+timedelta(days=10),period_end=c["today"]+timedelta(days=20),
        adjustment_amount_base=Decimal("10"),adjustment_reason="Current period tax adjustment",
        carry_forward_source_return_id=first["id"]),c["maker"],c["db"])
    assert second["carry_forward_credit_applied_base"]=="5.0000"
    assert second["carry_forward_credit_used_base"]=="5.0000"
    assert second["net_tax_payable_base"]=="5.0000"
    with pytest.raises(HTTPException) as exhausted:
        tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
            period_start=c["today"]+timedelta(days=30),period_end=c["today"]+timedelta(days=40),
            adjustment_amount_base=Decimal("10"),adjustment_reason="Another period",
            carry_forward_source_return_id=first["id"]),c["maker"],c["db"])
    assert exhausted.value.status_code==409


def test_tax_return_includes_reversal_as_negative_source_in_reversal_period(tax_return_context):
    c=tax_return_context
    original_date=c["today"]-timedelta(days=40)
    invoice,original,line=add_sales_invoice(c,original_date,"INV-TAX-REV")
    reversal=JournalEntry(
        company_id=c["company"].id,period_id=c["period"].id,
        entry_number="JE-REV-TAX-001",entry_date=c["today"],
        description="Reverse sales invoice",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="reversal",
        reference_id=original.id,idempotency_key=None,request_hash="d"*64,
        created_by=c["maker"].id,posted_by=c["maker"].id,
    )
    c["db"].add(reversal);c["db"].commit()
    draft=tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
        period_start=c["today"]-timedelta(days=1),period_end=c["today"]+timedelta(days=1)),
        c["maker"],c["db"])
    assert draft["source_count"]==1
    assert draft["output_tax_base"]=="-5.0000"
    assert draft["credit_to_carry_forward_base"]=="5.0000"
    assert draft["lines"][0]["source_number"]=="REV-JE-REV-TAX-001"
    assert draft["lines"][0]["base_output_tax_amount"]==Decimal("-5.0000")


def test_tax_return_blocks_non_base_filing_currency_without_conversion(tax_return_context):
    c=tax_return_context
    c["profile"].filing_currency="USD"
    c["db"].commit()
    with pytest.raises(HTTPException) as error:
        tax.tax_return_draft(c["company"].id,tax.TaxReturnDraftIn(
            period_start=c["today"],period_end=c["today"]),c["maker"],c["db"])
    assert error.value.status_code==409


def test_sales_credit_note_is_a_negative_tax_return_source(tax_return_context):
    c = tax_return_context
    credit_note = SimpleNamespace(id="credit-note-1", currency="AED")
    journal = SimpleNamespace(id="journal-credit-1", exchange_rate=Decimal("1"))
    line = SimpleNamespace(
        id="credit-line-1", tax_treatment="standard",
        taxable_base=Decimal("100"), line_total=Decimal("105"),
        tax_amount=Decimal("5"), tax_code_id=None,
        tax_snapshot_json=None, withholding_amount=Decimal("0"),
    )
    result = tax._tax_source_line(
        c["db"], c["company"].id, "sales_credit_note",
        credit_note, journal, line, c["today"], "CN-001",
    )
    assert result["taxable_base"] == Decimal("-100")
    assert result["output_tax_amount"] == Decimal("-5")
    assert result["base_output_tax_amount"] == Decimal("-5.0000")


def test_reversed_supplier_invoice_and_reversal_net_to_zero_in_same_tax_period(tax_return_context):
    c = tax_return_context
    db = c["db"]
    supplier = ProcurementSupplier(
        company_id=c["company"].id,
        supplier_code="SUP-TAX-REV",
        name="Tax Reversal Supplier",
    )
    db.add(supplier)
    db.flush()
    manual_po = ManualPurchaseOrder(
        company_id=c["company"].id,
        supplier_id=supplier.id,
        po_number="MPOTAXREV-001",
        status="issued",
        currency="AED",
        subtotal=Decimal("100"),
        tax_amount=Decimal("0"),
        discount_amount=Decimal("0"),
        total_amount=Decimal("100"),
        supplier_name_snapshot=supplier.name,
        created_by=c["maker"].id,
    )
    db.add(manual_po)
    db.flush()
    manual_po_line = ManualPurchaseOrderItem(
        company_id=c["company"].id,
        purchase_order_id=manual_po.id,
        item_description="Taxable supplier purchase",
        quantity=Decimal("1"),
        unit="unit",
        unit_price=Decimal("100"),
        line_total=Decimal("100"),
        currency="AED",
    )
    db.add(manual_po_line)
    db.flush()
    invoice_date = datetime.combine(c["today"], datetime.min.time(), tzinfo=timezone.utc)
    po = ManualPurchaseOrder(
        company_id=c["company"].id,
        supplier_id=supplier.id,
        po_number="PO-TAX-REV",
        status="issued",
        currency="AED",
        subtotal=Decimal("100"),
        tax_amount=Decimal("5"),
        discount_amount=Decimal("0"),
        total_amount=Decimal("105"),
        supplier_name_snapshot="Tax Reversal Supplier",
        created_by=c["maker"].id,
    )
    db.add(po)
    db.flush()
    po_line = ManualPurchaseOrderItem(
        company_id=c["company"].id,
        purchase_order_id=po.id,
        item_description="Taxable supplier purchase",
        quantity=Decimal("1"),
        unit="unit",
        unit_price=Decimal("100"),
        line_total=Decimal("105"),
        currency="AED",
    )
    db.add(po_line)
    db.flush()
    invoice = AccountsInvoice(
        company_id=c["company"].id,
        manual_purchase_order_id=po.id,
        supplier_id=supplier.id,
        manual_purchase_order_id=manual_po.id,
        invoice_number="SUP-REV-SAME-PERIOD",
        invoice_date=invoice_date,
        currency="AED",
        subtotal=Decimal("100"),
        tax_amount=Decimal("5"),
        total_amount=Decimal("105"),
        status="reversed",
        original_filename="supplier-invoice.pdf",
        content_type="application/pdf",
        file_size=1,
        file_data=b"x",
        uploaded_by=c["maker"].id,
    )
    db.add(invoice)
    db.flush()
    line = AccountsInvoiceLine(
        company_id=c["company"].id,
        invoice_id=invoice.id,
        manual_purchase_order_id=manual_po.id,
        manual_purchase_order_item_id=manual_po_line.id,
        description="Taxable supplier purchase",
        quantity=Decimal("1"),
        unit="unit",
        unit_price=Decimal("100"),
        line_subtotal=Decimal("100"),
        tax_amount=Decimal("5"),
        discount_amount=Decimal("0"),
        taxable_base=Decimal("100"),
        tax_rate=Decimal("5"),
        tax_treatment="standard",
        tax_code_id=c["code"].id,
        recoverable_tax_amount=Decimal("5"),
        nonrecoverable_tax_amount=Decimal("0"),
        withholding_amount=Decimal("0"),
        tax_snapshot_json='{"tax_code":"VAT-STD"}',
        line_total=Decimal("105"),
    )
    db.add(line)
    original = JournalEntry(
        company_id=c["company"].id,
        period_id=c["period"].id,
        entry_number="JE-SUP-REV-ORIGINAL",
        entry_date=c["today"],
        description="Supplier invoice",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="supplier_invoice",
        reference_id=invoice.id,
        request_hash="e" * 64,
        created_by=c["maker"].id,
        posted_by=c["maker"].id,
    )
    db.add(original)
    db.flush()
    reversal = JournalEntry(
        company_id=c["company"].id,
        period_id=c["period"].id,
        entry_number="JE-SUP-REV-REVERSAL",
        entry_date=c["today"],
        description="Reverse supplier invoice in same tax period",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="reversal",
        reference_id=original.id,
        request_hash="f" * 64,
        created_by=c["maker"].id,
        posted_by=c["maker"].id,
    )
    db.add(reversal)
    db.commit()

    draft = tax.tax_return_draft(
        c["company"].id,
        tax.TaxReturnDraftIn(
            period_start=c["today"] - timedelta(days=1),
            period_end=c["today"] + timedelta(days=1),
        ),
        c["maker"],
        db,
    )
    assert draft["source_count"] == 2
    assert draft["recoverable_input_tax_base"] == "0.0000"
    assert {row["source_number"] for row in draft["lines"]} == {
        "SUP-REV-SAME-PERIOD",
        "REV-JE-SUP-REV-REVERSAL",
    }
