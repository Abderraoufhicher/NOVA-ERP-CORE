"""Batch-3 maker-checker: editor/adjuster exclusion, sole-operator waiver,
and authorize-before-parse on bank statement imports."""
import asyncio
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement.tax_models import CompanyTaxReturn
from app.procurement import ar, banking, opening_balances, tax

_counter = [0]


def _user(db, name):
    _counter[0] += 1
    user = User(phone=f"+971500009{_counter[0]:03d}", full_name=name,
                hashed_password="x", role="client", email_verified=True)
    db.add(user)
    db.flush()
    return user


def _company(db, name, members):
    company = Company(name=name, country="AE", currency="AED")
    db.add(company)
    db.flush()
    for user, role in members:
        db.add(CompanyMembership(company_id=company.id, user_id=user.id,
                                 role=role, is_active=True))
    db.flush()
    return company


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _opening_accounts(db, company):
    cash = LedgerAccount(company_id=company.id, code="1001", name="Cash",
                         account_type="asset", normal_balance="debit", is_active=True)
    loan = LedgerAccount(company_id=company.id, code="2050", name="Loan",
                         account_type="liability", normal_balance="credit", is_active=True)
    db.add_all([cash, loan])
    db.commit()
    return cash, loan


def _opening_payload(cash, loan, amount):
    return opening_balances.OpeningBatchInput(
        batch_number="OB-MC-001", opening_date=date.today(), currency="AED",
        lines=[opening_balances.OpeningLineInput(account_id=cash.id, debit=Decimal(amount)),
               opening_balances.OpeningLineInput(account_id=loan.id, credit=Decimal(amount))])


def test_opening_editor_and_creator_cannot_approve(db):
    creator, editor, approver = _user(db, "Creator"), _user(db, "Editor"), _user(db, "Approver")
    company = _company(db, "Opening MC", [(creator, "accounts_manager"),
                                          (editor, "accounts_manager"),
                                          (approver, "company_admin")])
    cash, loan = _opening_accounts(db, company)
    batch = opening_balances.create_opening_batch(
        company.id, _opening_payload(cash, loan, "500"), creator, db)
    # Editor rewrites the draft: they become a maker too.
    updated = opening_balances.update_opening_batch(
        company.id, batch["id"], _opening_payload(cash, loan, "900"), editor, db)
    assert updated["updated_by"] == editor.id
    assert updated["created_by"] == creator.id
    for maker in (editor, creator):
        with pytest.raises(HTTPException) as exc:
            opening_balances.approve_opening_batch(company.id, batch["id"], maker, db)
        assert exc.value.status_code == 409
    approved = opening_balances.approve_opening_batch(company.id, batch["id"], approver, db)
    assert approved["status"] == "approved"


def test_opening_sole_operator_can_approve_own_batch(db):
    sole = _user(db, "Sole")
    company = _company(db, "Opening Sole", [(sole, "company_admin")])
    cash, loan = _opening_accounts(db, company)
    batch = opening_balances.create_opening_batch(
        company.id, _opening_payload(cash, loan, "100"), sole, db)
    approved = opening_balances.approve_opening_batch(company.id, batch["id"], sole, db)
    assert approved["status"] == "approved"


def _tax_return(db, company, creator):
    row = CompanyTaxReturn(
        company_id=company.id, period_start=date.today() - timedelta(days=90),
        period_end=date.today(), revision_number=1, filing_currency="AED",
        base_currency="AED", status="draft", created_by=creator.id,
        snapshot_hash="a" * 64)
    db.add(row)
    db.commit()
    return row


def test_tax_adjuster_cannot_review_or_approve(db):
    creator, adjuster, reviewer, approver = (
        _user(db, "TCreator"), _user(db, "TAdjuster"),
        _user(db, "TReviewer"), _user(db, "TApprover"))
    company = _company(db, "Tax MC", [(creator, "company_admin"),
                                      (adjuster, "accounts_manager"),
                                      (reviewer, "accounts_manager"),
                                      (approver, "company_admin")])
    row = _tax_return(db, company, creator)
    tax.update_tax_return_adjustments(
        company.id, row.id,
        tax.TaxReturnAdjustmentIn(adjustment_amount_base=Decimal("10"),
                                  adjustment_reason="Correction"),
        adjuster, db)
    db.refresh(row)
    assert row.adjusted_by == adjuster.id
    with pytest.raises(HTTPException) as exc:
        tax.tax_return_review(company.id, row.id, adjuster, db)
    assert exc.value.status_code == 403
    reviewed = tax.tax_return_review(company.id, row.id, reviewer, db)
    assert reviewed["status"] == "reviewed"
    with pytest.raises(HTTPException) as exc:
        tax.tax_return_approve(company.id, row.id, adjuster, db)
    assert exc.value.status_code == 403
    approved = tax.tax_return_approve(company.id, row.id, approver, db)
    assert approved["status"] == "approved"


def test_tax_sole_operator_can_review_and_approve(db):
    sole = _user(db, "TaxSole")
    company = _company(db, "Tax Sole", [(sole, "company_admin")])
    row = _tax_return(db, company, sole)
    tax.update_tax_return_adjustments(
        company.id, row.id,
        tax.TaxReturnAdjustmentIn(adjustment_amount_base=Decimal("5"),
                                  adjustment_reason="Correction"),
        sole, db)
    assert tax.tax_return_review(company.id, row.id, sole, db)["status"] == "reviewed"
    assert tax.tax_return_approve(company.id, row.id, sole, db)["status"] == "approved"


def _ar_invoice(db, company, creator, number):
    today = date.today()
    db.add(FiscalPeriod(company_id=company.id, name="P",
                        start_date=today - timedelta(days=30),
                        end_date=today + timedelta(days=30), status="open"))
    db.commit()
    customer = ar.create_customer(
        company.id, ar.CustomerCreate(customer_code=f"C-{number}", name="Cust"),
        creator, db)
    return ar.create_invoice(
        company.id,
        ar.InvoiceCreate(customer_id=customer["id"], invoice_number=number,
                         invoice_date=today, currency="AED",
                         lines=[ar.InvoiceLineInput(description="Work", quantity=1,
                                                    unit="ea", unit_price=100)]),
        creator, db)


def test_ar_invoice_issuer_must_differ_from_creator(db):
    creator, issuer = _user(db, "ARCreator"), _user(db, "ARIssuer")
    company = _company(db, "AR MC", [(creator, "accounts_manager"),
                                     (issuer, "company_admin")])
    invoice = _ar_invoice(db, company, creator, "S-MC-1")
    with pytest.raises(HTTPException) as exc:
        ar.issue_invoice(company.id, invoice["id"], creator, db)
    assert exc.value.status_code == 403
    issued = ar.issue_invoice(company.id, invoice["id"], issuer, db)
    assert issued["journal_status"] == "draft"


def test_ar_invoice_sole_operator_can_issue_own(db):
    sole = _user(db, "ARSole")
    company = _company(db, "AR Sole", [(sole, "company_admin")])
    invoice = _ar_invoice(db, company, sole, "S-MC-2")
    issued = ar.issue_invoice(company.id, invoice["id"], sole, db)
    assert issued["journal_status"] == "draft"


@pytest.mark.parametrize("endpoint,filename", [
    (banking.import_statement_csv, "statement.csv"),
    (banking.import_statement_ofx, "statement.ofx"),
    (banking.import_statement_mt940, "statement.sta"),
])
def test_statement_import_authorizes_before_parsing(db, endpoint, filename):
    owner, outsider = _user(db, "BankOwner"), _user(db, "Outsider")
    company = _company(db, "Bank MC", [(owner, "company_admin")])
    db.commit()
    # Malformed content: a non-member must get 403, never a parse error.
    upload = UploadFile(filename=filename, file=BytesIO(b"\xff\xfe not a statement {{{"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(endpoint(
            company.id, bank_account_id="missing", statement_number="ST-1",
            period_start=date.today() - timedelta(days=30), period_end=date.today(),
            opening_balance=Decimal("0"), closing_balance=Decimal("0"),
            file=upload, user=outsider, db=db))
    assert exc.value.status_code == 403
