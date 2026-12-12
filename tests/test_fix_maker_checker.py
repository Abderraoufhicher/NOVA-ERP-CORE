"""Batch-3 maker-checker (segregation of duties) with sole-operator waiver."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.procurement.accounts_models import AccountsInvoice, ChequeRequest
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement import accounts, general_ledger


@pytest.fixture
def ctx():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    maker = User(phone="+971500000401", full_name="Maker", hashed_password="x", role="client")
    checker = User(phone="+971500000402", full_name="Checker", hashed_password="x", role="client")
    admin = User(phone="+971500000403", full_name="Admin", hashed_password="x", role="client")
    company = Company(name="SoD Co", country="AE", currency="AED")
    sole_company = Company(name="Sole Co", country="AE", currency="AED")
    db.add_all([maker, checker, admin, company, sole_company])
    db.flush()
    db.add_all([
        CompanyMembership(company_id=company.id, user_id=maker.id, role="accounts_manager", is_active=True),
        CompanyMembership(company_id=company.id, user_id=checker.id, role="accounts_manager", is_active=True),
        CompanyMembership(company_id=company.id, user_id=admin.id, role="company_admin", is_active=True),
        # Sole-operator company: maker is the only eligible finance member.
        CompanyMembership(company_id=sole_company.id, user_id=maker.id, role="accounts_manager", is_active=True),
    ])
    supplier = ProcurementSupplier(company_id=company.id, name="SoD Supplier", supplier_code="SOD-01")
    sole_supplier = ProcurementSupplier(company_id=sole_company.id, name="Sole Supplier", supplier_code="SOD-02")
    db.add_all([supplier, sole_supplier])
    db.flush()

    def invoice(company_id, supplier_id, number, uploaded_by):
        row = AccountsInvoice(
            company_id=company_id, supplier_id=supplier_id, invoice_number=number,
            invoice_date=datetime.now(timezone.utc), currency="AED",
            subtotal=Decimal("100"), tax_amount=Decimal("0"), total_amount=Decimal("100"),
            status="pending_review", match_status="exception",
            original_filename="inv.pdf", content_type="application/pdf",
            file_size=4, file_data=b"test", uploaded_by=uploaded_by,
        )
        db.add(row)
        db.flush()
        return row

    inv = invoice(company.id, supplier.id, "SOD-INV-1", maker.id)
    sole_inv = invoice(sole_company.id, sole_supplier.id, "SOD-INV-2", maker.id)

    def ledger(company_id):
        period = FiscalPeriod(company_id=company_id, name="FY",
                              start_date=date.today() - timedelta(days=30),
                              end_date=date.today() + timedelta(days=30), status="open")
        cash = LedgerAccount(company_id=company_id, code="1000", name="Cash",
                             account_type="asset", normal_balance="debit",
                             system_key="cash", is_active=True)
        equity = LedgerAccount(company_id=company_id, code="3000", name="Equity",
                               account_type="equity", normal_balance="credit",
                               system_key="equity", is_active=True)
        db.add_all([period, cash, equity])
        db.flush()
        return period, cash, equity

    period, cash, equity = ledger(company.id)
    sole_period, sole_cash, sole_equity = ledger(sole_company.id)
    db.commit()
    yield {
        "db": db, "maker": maker, "checker": checker, "admin": admin,
        "company": company, "sole_company": sole_company,
        "invoice": inv, "sole_invoice": sole_inv,
        "period": period, "cash": cash, "equity": equity,
        "sole_period": sole_period, "sole_cash": sole_cash, "sole_equity": sole_equity,
    }
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _journal_payload(period, cash, equity, **kw):
    return general_ledger.JournalEntryCreate(
        period_id=period.id, entry_date=date.today(), description="Manual journal",
        currency="AED",
        lines=[
            general_ledger.JournalLineInput(account_id=cash.id, description="Debit", debit=Decimal("10")),
            general_ledger.JournalLineInput(account_id=equity.id, description="Credit", credit=Decimal("10")),
        ],
        **kw,
    )


def test_invoice_maker_cannot_review_own_invoice(ctx):
    c = ctx
    for action in (accounts.approve_invoice, accounts.reject_invoice):
        with pytest.raises(HTTPException) as exc:
            action(c["company"].id, c["invoice"].id,
                   accounts.InvoiceReview(note="self"), c["db"], c["maker"])
        assert exc.value.status_code == 403
    # Another eligible manager can review it.
    result = accounts.reject_invoice(
        c["company"].id, c["invoice"].id,
        accounts.InvoiceReview(note="checked"), c["db"], c["checker"],
    )
    assert result["status"] == "rejected"
    assert result["reviewed_by"] == c["checker"].id


def test_sole_operator_can_review_own_invoice(ctx):
    c = ctx
    result = accounts.reject_invoice(
        c["sole_company"].id, c["sole_invoice"].id,
        accounts.InvoiceReview(note="sole operator"), c["db"], c["maker"],
    )
    assert result["status"] == "rejected"


def test_journal_maker_cannot_post_own_manual_journal(ctx):
    c = ctx
    entry = general_ledger.create_entry(
        c["company"].id, _journal_payload(c["period"], c["cash"], c["equity"]),
        c["maker"], c["db"],
    )
    with pytest.raises(HTTPException) as exc:
        general_ledger.post_entry(c["company"].id, entry["id"], c["maker"], c["db"])
    assert exc.value.status_code == 403
    posted = general_ledger.post_entry(c["company"].id, entry["id"], c["checker"], c["db"])
    assert posted["status"] == "posted"


def test_sole_operator_can_post_own_journal(ctx):
    c = ctx
    entry = general_ledger.create_entry(
        c["sole_company"].id,
        _journal_payload(c["sole_period"], c["sole_cash"], c["sole_equity"]),
        c["maker"], c["db"],
    )
    posted = general_ledger.post_entry(c["sole_company"].id, entry["id"], c["maker"], c["db"])
    assert posted["status"] == "posted"


@pytest.mark.parametrize("key", [
    "reversal:some-entry-id", "year-end-close:co:2025:0", "bank-transfer:1",
    "bank-statement-line:1", "inventory_cost:1", "ap-payment:1",
    "Reversal:upper-case",
])
def test_manual_journal_reserved_idempotency_namespaces_rejected(ctx, key):
    c = ctx
    with pytest.raises(HTTPException) as exc:
        general_ledger.create_entry(
            c["company"].id,
            _journal_payload(c["period"], c["cash"], c["equity"], idempotency_key=key),
            c["maker"], c["db"],
        )
    assert exc.value.status_code == 422
    c["db"].rollback()


def test_manual_journal_arbitrary_idempotency_key_still_allowed(ctx):
    c = ctx
    entry = general_ledger.create_entry(
        c["company"].id,
        _journal_payload(c["period"], c["cash"], c["equity"], idempotency_key="my-own-key-1"),
        c["maker"], c["db"],
    )
    assert entry["status"] == "draft"


def test_delete_draft_only_creator_or_admin(ctx):
    c = ctx
    entry = general_ledger.create_entry(
        c["company"].id, _journal_payload(c["period"], c["cash"], c["equity"]),
        c["maker"], c["db"],
    )
    # Non-creator accounts_manager cannot delete someone else's draft.
    with pytest.raises(HTTPException) as exc:
        general_ledger.delete_draft_entry(c["company"].id, entry["id"], c["checker"], c["db"])
    assert exc.value.status_code == 403
    c["db"].rollback()
    # Company admin can.
    general_ledger.delete_draft_entry(c["company"].id, entry["id"], c["admin"], c["db"])
    # Creator can delete their own draft.
    entry2 = general_ledger.create_entry(
        c["company"].id, _journal_payload(c["period"], c["cash"], c["equity"]),
        c["maker"], c["db"],
    )
    general_ledger.delete_draft_entry(c["company"].id, entry2["id"], c["maker"], c["db"])


def test_cheque_executor_cannot_be_creator_or_reviewer(ctx):
    c = ctx
    # Admin created and checker reviewed; admin executing is maker==executor
    # while checker (accounts_manager) is another eligible executor.
    request = ChequeRequest(
        company_id=c["company"].id, invoice_id=c["invoice"].id, installment_id=None,
        request_number="CHQ-SOD-1", supplier_name_snapshot="SoD Supplier",
        invoice_number_snapshot=c["invoice"].invoice_number, amount=Decimal("100"),
        currency="AED", reason="Supplier payment", status="approved",
        created_by=c["admin"].id, reviewed_by=c["checker"].id,
    )
    c["db"].add(request)
    c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        accounts.execute_cheque_request(
            c["company"].id, request.id,
            accounts.ChequeRequestExecution(cheque_number="9001"),
            c["db"], c["admin"],
        )
    assert exc.value.status_code == 403
