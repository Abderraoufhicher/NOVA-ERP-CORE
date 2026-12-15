from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine
from app.procurement.ar_models import ARCustomer, ARInvoice, ARPayment, ARInvoiceLine, ARCreditNote, ARCreditNoteLine
from app.procurement.bank_models import BankAccount
from app.procurement.general_ledger_models import LedgerAccount
from app.procurement import ar, general_ledger


@pytest.fixture
def ar_context(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    user = User(phone="+971500000077", full_name="AR Test", hashed_password="test-password", role="client")
    company = Company(name="AR Test Company", country="AE", currency="AED")
    other_company = Company(name="Other AR Company", country="AE", currency="AED")
    db.add_all([user, company, other_company])
    db.flush()
    bank_gl = LedgerAccount(
        company_id=company.id, code="1010", name="AR Test Bank",
        account_type="asset", normal_balance="debit", system_key="bank", is_active=True,
    )
    db.add(bank_gl)
    db.flush()
    bank_aed = BankAccount(
        company_id=company.id, account_code="AR-AED", bank_name="Test Bank",
        display_name="AR AED Account", currency="AED", ledger_account_id=bank_gl.id,
        status="active",
    )
    bank_usd = BankAccount(
        company_id=company.id, account_code="AR-USD", bank_name="Test Bank",
        display_name="AR USD Account", currency="USD", ledger_account_id=bank_gl.id,
        status="active",
    )
    db.add_all([bank_aed, bank_usd])
    today = date.today()
    period = FiscalPeriod(company_id=company.id, name="AR Test Period",
                          start_date=today - timedelta(days=30),
                          end_date=today + timedelta(days=30), status="open")
    cash_gl = LedgerAccount(company_id=company.id, code="1000", name="Cash",
        account_type="asset", normal_balance="debit", system_key="cash", is_active=True)
    db.add_all([period, cash_gl])
    db.commit()
    monkeypatch.setattr(ar, "require_company_access", lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    monkeypatch.setattr(general_ledger, "require_company_access", lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    yield {"db": db, "user": user, "company": company, "other_company": other_company, "period": period, "cash_gl": cash_gl, "bank_gl": bank_gl, "bank_aed": bank_aed, "bank_usd": bank_usd}
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_sales_invoice_creates_balanced_draft_then_posts_to_customer_subledger(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="C-001", name="Customer One"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="S-001",
            invoice_date=date.today(), currency="AED", exchange_rate=Decimal("1"),
            lines=[
                ar.InvoiceLineInput(description="Consulting", quantity=Decimal("2"),
                                    unit="hour", unit_price=Decimal("100"),
                                    tax_amount=Decimal("10"))
            ],
        ),
        ctx["user"], ctx["db"],
    )
    assert invoice["total_amount"] == "210.0000"
    issued = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    assert issued["journal_status"] == "draft"
    source = ctx["db"].get(ARInvoice, invoice["id"])
    assert source.status == "pending_post"

    posted = general_ledger.post_entry(
        ctx["company"].id, issued["journal_entry_id"], ctx["user"], ctx["db"]
    )
    assert posted["status"] == "posted"
    ctx["db"].refresh(source)
    assert source.status == "posted"
    journal = ctx["db"].get(JournalEntry, issued["journal_entry_id"])
    assert journal.reference_type == "ar_invoice"
    journal_lines = ctx["db"].scalars(select(JournalLine).where(JournalLine.entry_id == journal.id)).all()
    assert sum(Decimal(str(x.debit)) for x in journal_lines) == Decimal("210.0000")
    assert sum(Decimal(str(x.credit)) for x in journal_lines) == Decimal("210.0000")
    assert sum(Decimal(str(x.base_debit)) for x in journal_lines) == sum(Decimal(str(x.base_credit)) for x in journal_lines)




def test_ar_document_list_rejects_unknown_status_filters(ar_context):
    ctx = ar_context
    with pytest.raises(HTTPException) as invoice_status:
        ar.list_invoices(ctx["company"].id, status="unknown", user=ctx["user"], db=ctx["db"])
    assert invoice_status.value.status_code == 422
    with pytest.raises(HTTPException) as credit_status:
        ar.list_credit_notes(ctx["company"].id, status="unknown", user=ctx["user"], db=ctx["db"])
    assert credit_status.value.status_code == 422


def test_customer_and_invoice_are_company_scoped(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="C-002", name="Scoped Customer"),
        ctx["user"], ctx["db"],
    )
    with pytest.raises(HTTPException) as exc:
        ar.create_invoice(
            ctx["other_company"].id,
            ar.InvoiceCreate(
                customer_id=customer["id"], invoice_number="S-OTHER",
                invoice_date=date.today(), currency="AED",
                lines=[ar.InvoiceLineInput(description="Work", quantity=1, unit="ea", unit_price=5)],
            ),
            ctx["user"], ctx["db"],
        )
    assert exc.value.status_code == 404


def test_customer_receipt_must_fully_allocate_and_match_invoice_currency_rate(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="C-003", name="Receipt Customer"),
        ctx["user"], ctx["db"],
    )
    with pytest.raises(HTTPException) as exc:
        ar.record_payment(
            ctx["company"].id,
            ar.PaymentCreate(
                payment_reference="RCPT-1", customer_id=customer["id"],
                payment_date=date.today(), currency="AED", amount=Decimal("50"),
                allocations=[ar.PaymentAllocationInput(invoice_id="not-an-invoice", amount=Decimal("40"))],
            ),
            ctx["user"], ctx["db"],
        )
    assert exc.value.status_code == 422


from datetime import datetime, timezone
from app.procurement.tax_models import CompanyTaxProfile, CompanyTaxCode, CompanyTaxRuleVersion


def test_ar_invoice_uses_configured_tax_code_snapshot_and_mapped_output_account(ar_context):
    ctx=ar_context
    customer=ar.create_customer(ctx["company"].id,ar.CustomerCreate(customer_code="TAX-C1",name="Tax Customer"),ctx["user"],ctx["db"])
    approver=User(phone="+971500000076",full_name="Tax Approver",hashed_password="test-password",role="client")
    ctx["db"].add(approver);ctx["db"].flush()
    output_account=LedgerAccount(company_id=ctx["company"].id,code="2310",name="Sales Tax Payable",account_type="liability",normal_balance="credit",is_active=True)
    ctx["db"].add(output_account);ctx["db"].flush()
    profile=CompanyTaxProfile(company_id=ctx["company"].id,country_code="AE",filing_currency="AED",tax_calendar="calendar",status="active",effective_from=date.today(),created_by=ctx["user"].id,updated_by=ctx["user"].id)
    ctx["db"].add(profile);ctx["db"].flush()
    code=CompanyTaxCode(company_id=ctx["company"].id,code="VAT5",name="VAT test",regime_type="vat_gst",treatment="standard",supply_direction="sales",recoverability_percent=100,price_inclusive_default=False,tax_point_basis="document_date",output_tax_account_id=output_account.id,created_by=ctx["user"].id)
    ctx["db"].add(code);ctx["db"].flush()
    rule=CompanyTaxRuleVersion(company_id=ctx["company"].id,tax_code_id=code.id,version_number=1,effective_from=date.today(),rate=Decimal("5"),calculation_method="percentage",rounding_mode="half_up",rounding_precision=2,price_inclusive=False,compound=False,status="active",created_by=ctx["user"].id,approved_by=approver.id,approved_at=datetime.now(timezone.utc))
    ctx["db"].add(rule);ctx["db"].commit()
    invoice=ar.create_invoice(ctx["company"].id,ar.InvoiceCreate(customer_id=customer["id"],invoice_number="TAX-S-01",invoice_date=date.today(),currency="AED",exchange_rate=Decimal("1"),lines=[ar.InvoiceLineInput(description="Taxable service",quantity=Decimal("2"),unit="hour",unit_price=Decimal("100"),tax_code_id=code.id)]),ctx["user"],ctx["db"])
    assert invoice["subtotal"]=="200.0000" and invoice["tax_amount"]=="10.0000" and invoice["total_amount"]=="210.0000"
    assert invoice["lines"][0]["tax_rule_version_id"]==rule.id
    assert invoice["lines"][0]["tax_account_id_snapshot"]==output_account.id
    issued=ar.issue_invoice(ctx["company"].id,invoice["id"],ctx["user"],ctx["db"])
    posted_journal=ctx["db"].get(JournalEntry,issued["journal_entry_id"])
    journal_lines=ctx["db"].scalars(select(JournalLine).where(JournalLine.entry_id==posted_journal.id)).all()
    output_tax_line=next(x for x in journal_lines if x.account_id==output_account.id)
    assert Decimal(str(output_tax_line.credit))==Decimal("10.0000")


def test_active_ar_tax_profile_rejects_manual_tax_lines(ar_context):
    ctx=ar_context
    customer=ar.create_customer(ctx["company"].id,ar.CustomerCreate(customer_code="TAX-C2",name="Tax Customer Two"),ctx["user"],ctx["db"])
    ctx["db"].add(CompanyTaxProfile(company_id=ctx["company"].id,country_code="AE",filing_currency="AED",status="active",created_by=ctx["user"].id,updated_by=ctx["user"].id))
    ctx["db"].commit()
    with pytest.raises(HTTPException) as exc:
        ar.create_invoice(ctx["company"].id,ar.InvoiceCreate(customer_id=customer["id"],invoice_number="TAX-S-02",invoice_date=date.today(),currency="AED",lines=[ar.InvoiceLineInput(description="Manual tax",quantity=1,unit="ea",unit_price=100,tax_amount=5)]),ctx["user"],ctx["db"])
    assert exc.value.status_code==422


def test_customer_receipt_posts_realized_fx_gain_against_invoice_carrying_value(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="FX-C-01", name="FX Customer"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="FX-S-001",
            invoice_date=date.today(), currency="USD", exchange_rate=Decimal("3.5"),
            lines=[ar.InvoiceLineInput(description="Consulting", quantity=1, unit="job", unit_price=Decimal("100"))],
        ),
        ctx["user"], ctx["db"],
    )
    issued = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    general_ledger.post_entry(ctx["company"].id, issued["journal_entry_id"], ctx["user"], ctx["db"])
    receipt = ar.record_payment(
        ctx["company"].id,
        ar.PaymentCreate(
            payment_reference="FX-RCPT-001", customer_id=customer["id"],
            payment_date=date.today(), currency="USD", exchange_rate=Decimal("3.7"),
            amount=Decimal("100"),
            allocations=[ar.PaymentAllocationInput(invoice_id=invoice["id"], amount=Decimal("100"))],
        ),
        ctx["user"], ctx["db"],
    )
    lines = ctx["db"].scalars(select(JournalLine).where(
        JournalLine.entry_id == receipt["journal_entry_id"]
    )).all()
    settlement_line = next(x for x in lines if not x.is_base_only_valuation and x.debit > 0)
    assert settlement_line.account_id == ctx["bank_gl"].id
    gain = next(x for x in lines if x.is_base_only_valuation)
    assert Decimal(str(gain.base_credit)) == Decimal("20.0000")
    assert Decimal(str(gain.base_debit)) == 0
    posted = general_ledger.post_entry(
        ctx["company"].id, receipt["journal_entry_id"], ctx["user"], ctx["db"]
    )
    assert posted["status"] == "posted"
    assert sum(Decimal(str(x.base_debit)) for x in lines) == sum(Decimal(str(x.base_credit)) for x in lines)


def test_customer_receipt_calculates_each_invoice_carrying_rate_separately(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="FX-C-02", name="Multi-rate FX Customer"),
        ctx["user"], ctx["db"],
    )
    invoice_ids = []
    for number, rate in (("FX-S-101", "3.5"), ("FX-S-102", "3.6")):
        invoice = ar.create_invoice(
            ctx["company"].id,
            ar.InvoiceCreate(
                customer_id=customer["id"], invoice_number=number,
                invoice_date=date.today(), currency="USD", exchange_rate=Decimal(rate),
                lines=[ar.InvoiceLineInput(description="Service", quantity=1, unit="job", unit_price=Decimal("50"))],
            ),
            ctx["user"], ctx["db"],
        )
        issued = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
        general_ledger.post_entry(ctx["company"].id, issued["journal_entry_id"], ctx["user"], ctx["db"])
        invoice_ids.append(invoice["id"])
    receipt = ar.record_payment(
        ctx["company"].id,
        ar.PaymentCreate(
            payment_reference="FX-RCPT-002", customer_id=customer["id"],
            payment_date=date.today(), currency="USD", exchange_rate=Decimal("3.7"),
            amount=Decimal("100"), settlement_account_id=ctx["cash_gl"].id,
            allocations=[
                ar.PaymentAllocationInput(invoice_id=invoice_ids[0], amount=Decimal("50")),
                ar.PaymentAllocationInput(invoice_id=invoice_ids[1], amount=Decimal("50")),
            ],
        ),
        ctx["user"], ctx["db"],
    )
    lines = ctx["db"].scalars(select(JournalLine).where(
        JournalLine.entry_id == receipt["journal_entry_id"]
    )).all()
    ar_line = next(x for x in lines if not x.is_base_only_valuation and x.credit > 0)
    fx_line = next(x for x in lines if x.is_base_only_valuation)
    assert Decimal(str(ar_line.base_credit)) == Decimal("355.0000")
    assert Decimal(str(fx_line.base_credit)) == Decimal("15.0000")
    general_ledger.post_entry(ctx["company"].id, receipt["journal_entry_id"], ctx["user"], ctx["db"])



def test_ar_input_models_reject_whitespace_only_descriptions_units_and_references():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ar.InvoiceLineInput(description="   ", quantity=1, unit="hour", unit_price=1)
    with pytest.raises(ValidationError):
        ar.InvoiceLineInput(description="Service", quantity=1, unit="   ", unit_price=1)
    with pytest.raises(ValidationError):
        ar.PaymentCreate(
            payment_reference="   ", customer_id="customer-1",
            payment_date=date.today(), currency="AED", amount=1,
            allocations=[ar.PaymentAllocationInput(invoice_id="invoice-1", amount=1)],
        )
    with pytest.raises(ValidationError):
        ar.PaymentAllocationInput(invoice_id="   ", amount=1)


def test_sales_credit_note_requires_second_approval_and_posts_balanced_ar_journal(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="CN-001", name="Credit Note Customer"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="CN-INV-001",
            invoice_date=date.today(), currency="AED", exchange_rate=Decimal("1"),
            lines=[ar.InvoiceLineInput(description="Returned service", quantity=2,
                                       unit="hour", unit_price=100, tax_amount=10)],
        ),
        ctx["user"], ctx["db"],
    )
    issued_invoice = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    general_ledger.post_entry(ctx["company"].id, issued_invoice["journal_entry_id"], ctx["user"], ctx["db"])
    source_line = ctx["db"].scalar(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == ctx["company"].id,
        ARInvoiceLine.invoice_id == invoice["id"],
    ))
    approver = User(phone="+971500000078", full_name="AR Independent Approver",
                    hashed_password="test-password", role="client")
    ctx["db"].add(approver)
    ctx["db"].commit()
    credit = ar.create_credit_note(
        ctx["company"].id,
        ar.CreditNoteCreate(
            invoice_id=invoice["id"], credit_note_number="CN-001",
            credit_note_date=date.today(), reason="sales_return",
            lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=1)],
        ),
        ctx["user"], ctx["db"],
    )
    with pytest.raises(HTTPException) as self_approval:
        ar.issue_credit_note(ctx["company"].id, credit["id"], ctx["user"], ctx["db"])
    assert self_approval.value.status_code == 403
    approval_lock_order = []
    original_scalar = ctx["db"].scalar
    def track_approval_locks(statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is not None:
            descriptions = getattr(statement, "column_descriptions", [])
            entity = descriptions[0].get("entity") if descriptions else None
            if entity in (ARInvoice, ARCreditNote):
                approval_lock_order.append(entity.__name__)
        return original_scalar(statement, *args, **kwargs)
    ctx["db"].scalar = track_approval_locks
    issued_credit = ar.issue_credit_note(ctx["company"].id, credit["id"], approver, ctx["db"])
    ctx["db"].scalar = original_scalar
    assert approval_lock_order[:2] == ["ARInvoice", "ARCreditNote"]
    assert issued_credit["journal_status"] == "draft"
    lock_order = []
    original_scalar = ctx["db"].scalar
    def track_locked_entity(statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is not None:
            descriptions = getattr(statement, "column_descriptions", [])
            entity = descriptions[0].get("entity") if descriptions else None
            if entity in (ARInvoice, ARCreditNote):
                lock_order.append(entity.__name__)
        return original_scalar(statement, *args, **kwargs)
    ctx["db"].scalar = track_locked_entity
    posted = general_ledger.post_entry(
        ctx["company"].id, issued_credit["journal_entry_id"], approver, ctx["db"]
    )
    ctx["db"].scalar = original_scalar
    assert lock_order[:2] == ["ARInvoice", "ARCreditNote"]
    assert posted["status"] == "posted"
    source_credit = ctx["db"].get(ARCreditNote, credit["id"])
    assert source_credit.status == "posted"
    with pytest.raises(HTTPException) as direct_reversal:
        general_ledger.reverse_entry(
            ctx["company"].id, issued_credit["journal_entry_id"],
            general_ledger.ReverseEntryInput(
                period_id=ctx["period"].id, entry_date=date.today(),
                description="Attempted direct credit-note reversal",
            ), approver, ctx["db"],
        )
    assert direct_reversal.value.status_code == 409
    assert "desynchronize the subledger" in direct_reversal.value.detail
    assert Decimal(ar._invoice_out(ctx["db"], ctx["db"].get(ARInvoice, invoice["id"]))["outstanding_amount"]) == Decimal("105.0000")
    statement = ar.customer_statement(ctx["company"].id, customer["id"], user=ctx["user"], db=ctx["db"])
    assert any(row["document_type"] == "credit_note" for row in statement["transactions"])

    # A legacy posted reversal must release the old credit note's reserved capacity.
    credit_journal = ctx["db"].get(JournalEntry, issued_credit["journal_entry_id"])
    legacy_reversal = JournalEntry(
        company_id=ctx["company"].id, period_id=ctx["period"].id,
        entry_number="CN-LEGACY-REV-001", entry_date=date.today(),
        description="Legacy credit-note reversal", currency="AED",
        base_currency="AED", exchange_rate=Decimal("1"), status="posted",
        reference_type="reversal", reference_id=credit_journal.id,
        request_hash="b" * 64, created_by=approver.id,
    )
    ctx["db"].add(legacy_reversal)
    ctx["db"].commit()
    invoice_source = ctx["db"].get(ARInvoice, invoice["id"])
    assert ar._posted_credit_note_amount(ctx["db"], ctx["company"].id, invoice_source.id) == Decimal("0")
    assert Decimal(ar._invoice_out(ctx["db"], invoice_source)["outstanding_amount"]) == Decimal("210.0000")
    aging = ar.receivables_aging(ctx["company"].id, as_of=date.today(), user=ctx["user"], db=ctx["db"])
    assert aging["invoices"][0]["outstanding"] == "210.0000"
    assert ar._reserved_credit_notes(ctx["db"], ctx["company"].id, invoice_source.id) == []
    replacement = ar.create_credit_note(
        ctx["company"].id,
        ar.CreditNoteCreate(
            invoice_id=invoice["id"], credit_note_number="CN-002",
            credit_note_date=date.today(), reason="sales_return",
            lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=1)],
        ),
        ctx["user"], ctx["db"],
    )
    assert replacement["status"] == "draft"


def test_credit_note_posting_rejects_modified_draft_journal(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="CN-TAMPER", name="Tamper Test Customer"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="CN-TAMPER-INV",
            invoice_date=date.today(), currency="AED", exchange_rate=Decimal("1"),
            lines=[ar.InvoiceLineInput(description="Service", quantity=2, unit="ea",
                                       unit_price=Decimal("100"), tax_amount=Decimal("10"))],
        ),
        ctx["user"], ctx["db"],
    )
    issued_invoice = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    general_ledger.post_entry(ctx["company"].id, issued_invoice["journal_entry_id"], ctx["user"], ctx["db"])
    source_line = ctx["db"].scalar(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == ctx["company"].id,
        ARInvoiceLine.invoice_id == invoice["id"],
    ))
    approver = User(phone="+971500000075", full_name="CN Tamper Approver",
                    hashed_password="test-password", role="client")
    ctx["db"].add(approver)
    ctx["db"].commit()
    credit = ar.create_credit_note(
        ctx["company"].id,
        ar.CreditNoteCreate(
            invoice_id=invoice["id"], credit_note_number="CN-TAMPER-01",
            credit_note_date=date.today(), reason="sales_return",
            lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=1)],
        ),
        ctx["user"], ctx["db"],
    )
    issued_credit = ar.issue_credit_note(ctx["company"].id, credit["id"], approver, ctx["db"])
    sales_line = ctx["db"].scalar(select(JournalLine).where(
        JournalLine.entry_id == issued_credit["journal_entry_id"],
        JournalLine.debit > 0,
    ))
    sales_line.debit = Decimal(str(sales_line.debit)) + Decimal("1.0000")
    ctx["db"].flush()
    with pytest.raises(HTTPException) as exc:
        general_ledger.post_entry(
            ctx["company"].id, issued_credit["journal_entry_id"], approver, ctx["db"]
        )
    assert exc.value.status_code == 409
    ctx["db"].rollback()


def test_draft_credit_note_void_requires_reason_and_records_actor(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="CN-VOID", name="Void Test Customer"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="CN-VOID-INV",
            invoice_date=date.today(), currency="AED", exchange_rate=Decimal("1"),
            lines=[ar.InvoiceLineInput(description="Service", quantity=1, unit="ea",
                                       unit_price=Decimal("100"))],
        ),
        ctx["user"], ctx["db"],
    )
    issued_invoice = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    general_ledger.post_entry(ctx["company"].id, issued_invoice["journal_entry_id"], ctx["user"], ctx["db"])
    source_line = ctx["db"].scalar(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == ctx["company"].id,
        ARInvoiceLine.invoice_id == invoice["id"],
    ))
    credit = ar.create_credit_note(
        ctx["company"].id,
        ar.CreditNoteCreate(
            invoice_id=invoice["id"], credit_note_number="CN-VOID-01",
            credit_note_date=date.today(), reason="sales_return", reason_note="Customer cancellation",
            lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=1)],
        ),
        ctx["user"], ctx["db"],
    )
    result = ar.void_credit_note(
        ctx["company"].id, credit["id"],
        ar.CreditNoteVoid(reason="Duplicate draft entered in error"),
        ctx["user"], ctx["db"],
    )
    source = ctx["db"].get(ARCreditNote, credit["id"])
    assert result["status"] == "void"
    assert source.voided_by == ctx["user"].id
    assert source.void_reason == "Duplicate draft entered in error"


def test_credit_note_draft_reserves_quantity_and_invoice_value_against_receipts(ar_context):
    ctx = ar_context
    customer = ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code="CN-RES-001", name="Credit Reservation Customer"),
        ctx["user"], ctx["db"],
    )
    invoice = ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer["id"], invoice_number="CN-RES-INV",
            invoice_date=date.today(), currency="AED", exchange_rate=Decimal("1"),
            lines=[ar.InvoiceLineInput(description="Reserved item", quantity=2,
                                       unit="pcs", unit_price=100, tax_amount=10)],
        ),
        ctx["user"], ctx["db"],
    )
    issued = ar.issue_invoice(ctx["company"].id, invoice["id"], ctx["user"], ctx["db"])
    general_ledger.post_entry(ctx["company"].id, issued["journal_entry_id"], ctx["user"], ctx["db"])
    source_line = ctx["db"].scalar(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == ctx["company"].id,
        ARInvoiceLine.invoice_id == invoice["id"],
    ))
    ar.create_credit_note(
        ctx["company"].id,
        ar.CreditNoteCreate(
            invoice_id=invoice["id"], credit_note_number="CN-RES-001",
            credit_note_date=date.today(), reason="sales_return",
            lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=1)],
        ),
        ctx["user"], ctx["db"],
    )
    with pytest.raises(HTTPException) as over_quantity:
        ar.create_credit_note(
            ctx["company"].id,
            ar.CreditNoteCreate(
                invoice_id=invoice["id"], credit_note_number="CN-RES-002",
                credit_note_date=date.today(), reason="sales_return",
                lines=[ar.CreditNoteLineInput(invoice_line_id=source_line.id, quantity=2)],
            ),
            ctx["user"], ctx["db"],
        )
    assert over_quantity.value.status_code == 409
    with pytest.raises(HTTPException) as over_payment:
        ar.record_payment(
            ctx["company"].id,
            ar.PaymentCreate(
                payment_reference="CN-RES-RCPT", customer_id=customer["id"],
                payment_date=date.today(), currency="AED", amount=Decimal("106"),
                allocations=[ar.PaymentAllocationInput(invoice_id=invoice["id"], amount=Decimal("106"))],
            ),
            ctx["user"], ctx["db"],
        )
    assert over_payment.value.status_code == 409


def test_supplier_credit_note_reference_is_reserved_from_manual_journals(ar_context):
    ctx = ar_context
    payload = general_ledger.JournalEntryCreate(
        period_id=ctx["period"].id,
        entry_date=date.today(),
        description="Manual supplier credit note attempt",
        currency="AED",
        reference_type="supplier_credit_note",
        reference_id="unverified-source",
        lines=[
            general_ledger.JournalLineInput(
                account_id=ctx["cash_gl"].id,
                description="Debit",
                debit=Decimal("10"),
            ),
            general_ledger.JournalLineInput(
                account_id=ctx["bank_gl"].id,
                description="Credit",
                credit=Decimal("10"),
            ),
        ],
    )
    with pytest.raises(HTTPException) as exc:
        general_ledger.create_entry(
            ctx["company"].id, payload, ctx["user"], ctx["db"]
        )
    assert exc.value.status_code == 422
    assert "reserved for controlled source workflows" in str(exc.value.detail)
