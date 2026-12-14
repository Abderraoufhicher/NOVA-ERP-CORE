from datetime import date, timedelta
import asyncio
from io import BytesIO
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401
from app.db import Base
from app.models import User
from app.procurement.models import Company
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.bank_models import BankAccount, BankStatement, BankStatementLine
from app.procurement import banking, general_ledger, bank_fx_revaluation
from app.procurement import accounts
from app.procurement.accounts_models import AccountsInvoice, AccountsInstallment, AccountsInstallmentPayment, ChequeRequest


@pytest.fixture
def bank_context(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    user = User(phone="+971500000088", full_name="Bank Test", hashed_password="test-password", role="client")
    company = Company(name="Bank Test Company", country="AE", currency="AED")
    other = Company(name="Other Bank Company", country="AE", currency="AED")
    db.add_all([user, company, other])
    db.flush()
    today = date.today()
    period = FiscalPeriod(company_id=company.id, name="Bank Test Period",
        start_date=today-timedelta(days=20), end_date=today+timedelta(days=20), status="open")
    bank_gl = LedgerAccount(company_id=company.id,code="1011",name="Test Bank",account_type="asset",normal_balance="debit",system_key=None,is_active=True)
    revenue = LedgerAccount(company_id=company.id,code="4010",name="Test Revenue",account_type="revenue",normal_balance="credit",system_key=None,is_active=True)
    expense = LedgerAccount(company_id=company.id,code="6200",name="Bank Charges",account_type="expense",normal_balance="debit",system_key=None,is_active=True)
    fx_gain = LedgerAccount(company_id=company.id,code="7000",name="Foreign Exchange Gain",account_type="revenue",normal_balance="credit",system_key="fx_gain",is_active=True)
    db.add_all([period,bank_gl,revenue,expense,fx_gain]);db.flush()
    entry=JournalEntry(company_id=company.id,period_id=period.id,entry_number="JE-BANK-1",
        entry_date=today,description="Customer deposit",currency="AED",base_currency="AED",
        exchange_rate=Decimal("1"),status="posted",reference_type="manual",reference_id=None,
        idempotency_key=None,request_hash="a"*64,created_by=user.id,posted_by=user.id)
    db.add(entry);db.flush()
    db.add_all([
        JournalLine(company_id=company.id,entry_id=entry.id,account_id=bank_gl.id,description="Deposit",debit=100,credit=0,base_debit=100,base_credit=0),
        JournalLine(company_id=company.id,entry_id=entry.id,account_id=revenue.id,description="Revenue",debit=0,credit=100,base_debit=0,base_credit=100),
    ])
    db.commit()
    monkeypatch.setattr(banking,"require_company_access",lambda *args,**kwargs:SimpleNamespace(role="company_admin"))
    monkeypatch.setattr(general_ledger,"require_company_access",lambda *args,**kwargs:SimpleNamespace(role="company_admin"))
    yield {"db":db,"user":user,"company":company,"other":other,"period":period,"bank_gl":bank_gl,"revenue":revenue,"expense":expense,"fx_gain":fx_gain}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def test_deleting_draft_bank_fx_reversal_clears_audit_link(bank_context):
    from app.procurement.bank_models import BankAccount, BankFXRevaluation

    c = bank_context
    bank = BankAccount(
        company_id=c["company"].id, account_code="USD-001",
        bank_name="Test Bank", display_name="USD Account",
        currency="USD", ledger_account_id=c["bank_gl"].id, status="active",
    )
    c["db"].add(bank)
    c["db"].flush()
    original = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-FX-ORIGINAL", entry_date=date.today(),
        description="Posted FX valuation", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.67"), status="posted",
        reference_type="bank_fx_revaluation", reference_id="fx-audit-delete",
        idempotency_key="bank-fx-entry:fx-audit-delete",
        request_hash="d" * 64, created_by=c["user"].id,
    )
    c["db"].add(original)
    c["db"].flush()
    reversal = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-FX-REVERSAL", entry_date=date.today(),
        description="Draft FX reversal", currency="USD", base_currency="AED",
        exchange_rate=Decimal("3.67"), status="draft",
        reference_type="reversal", reference_id=original.id,
        idempotency_key=f"reversal:{original.id}",
        request_hash="e" * 64, created_by=c["user"].id,
    )
    c["db"].add(reversal)
    c["db"].flush()
    audit = BankFXRevaluation(
        id="fx-audit-delete", company_id=c["company"].id,
        bank_account_id=bank.id, valuation_date=date.today(),
        bank_currency="USD", base_currency="AED",
        foreign_balance=Decimal("100"), carrying_value_before=Decimal("367"),
        closing_rate=Decimal("3.70"), target_carrying_value=Decimal("370"),
        delta_base=Decimal("3"), rate_source="approved_manual",
        rate_reference="Test rate source", rate_identity="f" * 64,
        idempotency_key="bank-fx:test-delete", status="posted",
        journal_entry_id=original.id, reversal_entry_id=reversal.id,
        created_by=c["user"].id,
    )
    c["db"].add(audit)
    c["db"].commit()

    general_ledger.delete_draft_entry(
        c["company"].id, reversal.id, c["user"], c["db"],
    )

    c["db"].refresh(audit)
    assert audit.status == "posted"
    assert audit.reversal_entry_id is None
    assert c["db"].get(JournalEntry, reversal.id) is None


def test_posted_bank_fx_reversal_updates_revaluation_audit_status(bank_context, monkeypatch):
    from app.procurement.bank_models import BankAccount, BankFXRevaluation
    from app.procurement.bank_fx_revaluation import RevaluationPrepare

    c = bank_context
    monkeypatch.setattr(
        bank_fx_revaluation, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"),
    )
    usd_ledger = LedgerAccount(
        company_id=c["company"].id, code="1013", name="USD Bank",
        account_type="asset", normal_balance="debit", system_key=None, is_active=True,
    )
    fx_loss = LedgerAccount(
        company_id=c["company"].id, code="7011", name="FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True,
    )
    c["db"].add_all([usd_ledger, fx_loss])
    c["db"].flush()
    bank = BankAccount(
        company_id=c["company"].id, account_code="USD-POST",
        bank_name="Test Bank", display_name="USD Operating",
        currency="USD", ledger_account_id=usd_ledger.id, status="active",
    )
    c["db"].add(bank)
    c["db"].flush()
    source = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-USD-POST", entry_date=date.today(),
        description="USD bank opening balance", currency="USD",
        base_currency="AED", exchange_rate=Decimal("3.67"),
        status="posted", reference_type="manual", reference_id=None,
        idempotency_key=None, request_hash="8" * 64, created_by=c["user"].id,
    )
    c["db"].add(source)
    c["db"].flush()
    c["db"].add_all([
        JournalLine(
            company_id=c["company"].id, entry_id=source.id,
            account_id=usd_ledger.id, description="USD bank debit",
            debit=Decimal("100"), credit=Decimal("0"),
            base_debit=Decimal("367"), base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=c["company"].id, entry_id=source.id,
            account_id=c["revenue"].id, description="Opening offset",
            debit=Decimal("0"), credit=Decimal("100"),
            base_debit=Decimal("0"), base_credit=Decimal("367"),
        ),
    ])
    c["db"].commit()

    prepared = bank_fx_revaluation.prepare_revaluation(
        c["company"].id,
        RevaluationPrepare(
            bank_account_id=bank.id, valuation_date=date.today(),
            closing_rate=Decimal("3.70"), rate_source="approved_manual",
            rate_reference="Approved month-end rate",
        ),
        c["user"], c["db"],
    )
    posted = bank_fx_revaluation.post_revaluation(
        c["company"].id, prepared["id"], c["user"], c["db"],
    )
    assert posted["status"] == "posted"

    reversal = bank_fx_revaluation.prepare_revaluation_reversal(
        c["company"].id, prepared["id"], c["period"].id,
        date.today(), c["user"], c["db"],
    )
    reversal_result = general_ledger.post_entry(
        c["company"].id, reversal["reversal_entry_id"], c["user"], c["db"],
    )
    audit = c["db"].scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == c["company"].id,
        BankFXRevaluation.id == prepared["id"],
    ))
    assert reversal_result["status"] == "posted"
    assert audit.status == "reversed"
    assert audit.reversed_at is not None


def test_bank_fx_revaluation_can_be_reprepared_after_void(bank_context, monkeypatch):
    from app.procurement.bank_models import BankAccount
    from app.procurement.bank_fx_revaluation import RevaluationPrepare, RevaluationVoid

    c = bank_context
    monkeypatch.setattr(
        bank_fx_revaluation, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"),
    )
    usd_ledger = LedgerAccount(
        company_id=c["company"].id, code="1012", name="USD Bank",
        account_type="asset", normal_balance="debit", system_key=None, is_active=True,
    )
    fx_loss = LedgerAccount(
        company_id=c["company"].id, code="7010", name="FX Loss",
        account_type="expense", normal_balance="debit", system_key="fx_loss", is_active=True,
    )
    c["db"].add_all([usd_ledger, fx_loss])
    c["db"].flush()
    bank = BankAccount(
        company_id=c["company"].id, account_code="USD-REVAL",
        bank_name="Test Bank", display_name="USD Operating",
        currency="USD", ledger_account_id=usd_ledger.id, status="active",
    )
    c["db"].add(bank)
    c["db"].flush()
    source = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-USD-OPEN", entry_date=date.today(),
        description="USD bank opening balance", currency="USD",
        base_currency="AED", exchange_rate=Decimal("3.67"),
        status="posted", reference_type="manual", reference_id=None,
        idempotency_key=None, request_hash="9" * 64, created_by=c["user"].id,
    )
    c["db"].add(source)
    c["db"].flush()
    c["db"].add_all([
        JournalLine(
            company_id=c["company"].id, entry_id=source.id,
            account_id=usd_ledger.id, description="USD bank debit",
            debit=Decimal("100"), credit=Decimal("0"),
            base_debit=Decimal("367"), base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=c["company"].id, entry_id=source.id,
            account_id=c["revenue"].id, description="Opening offset",
            debit=Decimal("0"), credit=Decimal("100"),
            base_debit=Decimal("0"), base_credit=Decimal("367"),
        ),
    ])
    c["db"].commit()
    payload = RevaluationPrepare(
        bank_account_id=bank.id, valuation_date=date.today(),
        closing_rate=Decimal("3.70"), rate_source="approved_manual",
        rate_reference="Approved closing rate",
    )

    first = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, payload, c["user"], c["db"],
    )
    assert first["status"] == "prepared"
    bank_fx_revaluation.void_prepared_revaluation(
        c["company"].id, first["id"],
        RevaluationVoid(reason="Incorrect reference rate"),
        c["user"], c["db"],
    )
    second = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, payload, c["user"], c["db"],
    )
    third = bank_fx_revaluation.prepare_revaluation(
        c["company"].id, payload, c["user"], c["db"],
    )

    assert second["status"] == "prepared"
    assert second["id"] != first["id"]
    assert third["id"] == second["id"]


def test_bank_fx_revaluation_draft_journal_cannot_be_deleted_directly(bank_context):
    c = bank_context
    journal = JournalEntry(
        company_id=c["company"].id,
        period_id=c["period"].id,
        entry_number="JE-FX-DRAFT-DELETE",
        entry_date=date.today(),
        description="Prepared bank FX valuation",
        currency="USD",
        base_currency="AED",
        exchange_rate=Decimal("3.67"),
        status="draft",
        reference_type="bank_fx_revaluation",
        reference_id="fx-audit-record",
        idempotency_key="bank-fx-entry:fx-audit-record",
        request_hash="c" * 64,
        created_by=c["user"].id,
    )
    c["db"].add(journal)
    c["db"].commit()

    with pytest.raises(HTTPException) as error:
        general_ledger.delete_draft_entry(
            c["company"].id, journal.id, c["user"], c["db"],
        )
    assert error.value.status_code == 409
    assert "controlled bank FX revaluation workflow" in error.value.detail


def test_bank_fx_revaluation_rejects_target_over_numeric_precision():
    with pytest.raises(HTTPException, match="supported ledger precision"):
        bank_fx_revaluation._calculate_target(
            Decimal("90000000000000"),
            Decimal("0"),
            Decimal("2"),
        )


def test_bank_fx_revaluation_calculates_target_at_high_decimal_precision():
    rate, target, delta = bank_fx_revaluation._calculate_target(
        Decimal("123456789.1234"),
        Decimal("100.0000"),
        Decimal("1.12345678"),
    )
    assert rate == Decimal("1.12345678")
    assert target == Decimal("138698366.7777")
    assert delta == Decimal("138698266.7777")


def test_general_ledger_rejects_reserved_inventory_and_closing_reference_types(bank_context):
    c=bank_context
    for reference_type in ("inventory_cost","opening_balance","year_end_close","ar_credit_note"):
        payload=general_ledger.JournalEntryCreate(
            period_id=c["period"].id,entry_date=date.today(),
            description="Reserved source journal",currency="AED",
            exchange_rate=Decimal("1"),reference_type=reference_type,
            reference_id="not-a-controlled-source",
            lines=[
                general_ledger.JournalLineInput(
                    account_id=c["bank_gl"].id,description="Debit",debit=Decimal("10"),
                ),
                general_ledger.JournalLineInput(
                    account_id=c["revenue"].id,description="Credit",credit=Decimal("10"),
                ),
            ],
        )
        with pytest.raises(HTTPException) as error:
            general_ledger.create_entry(c["company"].id,payload,c["user"],c["db"])
        assert error.value.status_code==422
        assert "reserved for controlled source workflows" in error.value.detail


def test_general_ledger_rejects_bank_fx_idempotency_namespace(bank_context):
    c = bank_context
    payload = general_ledger.JournalEntryCreate(
        period_id=c["period"].id,
        entry_date=date.today(),
        description="Attempt to reuse bank FX key",
        currency="AED",
        exchange_rate=Decimal("1"),
        reference_type="manual",
        idempotency_key="bank-fx-entry:fx-123",
        lines=[
            general_ledger.JournalLineInput(
                account_id=c["bank_gl"].id, description="Debit", debit=Decimal("10"),
            ),
            general_ledger.JournalLineInput(
                account_id=c["revenue"].id, description="Credit", credit=Decimal("10"),
            ),
        ],
    )
    with pytest.raises(HTTPException) as error:
        general_ledger.create_entry(c["company"].id, payload, c["user"], c["db"])
    assert error.value.status_code == 422
    assert "controlled inventory or bank FX workflow" in error.value.detail


def test_general_ledger_rejects_inventory_cost_idempotency_namespace(bank_context):
    c = bank_context
    payload = general_ledger.JournalEntryCreate(
        period_id=c["period"].id,
        entry_date=date.today(),
        description="Attempt to reuse controlled inventory key",
        currency="AED",
        exchange_rate=Decimal("1"),
        reference_type="manual",
        idempotency_key="inventory_cost:movement-123",
        lines=[
            general_ledger.JournalLineInput(
                account_id=c["bank_gl"].id, description="Debit", debit=Decimal("10"),
            ),
            general_ledger.JournalLineInput(
                account_id=c["revenue"].id, description="Credit", credit=Decimal("10"),
            ),
        ],
    )
    with pytest.raises(HTTPException) as error:
        general_ledger.create_entry(c["company"].id, payload, c["user"], c["db"])
    assert error.value.status_code == 422
    assert "inventory_cost idempotency namespace" in error.value.detail


def test_inventory_cost_journal_cannot_post_without_valuation_source(bank_context):
    c = bank_context
    journal = JournalEntry(
        company_id=c["company"].id,
        period_id=c["period"].id,
        entry_number="JE-INVENTORY-MISSING-SOURCE",
        entry_date=date.today(),
        description="Orphan inventory valuation journal",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="draft",
        reference_type="inventory_cost",
        reference_id="missing-inventory-movement",
        idempotency_key="inventory_cost:missing-inventory-movement",
        request_hash="b" * 64,
        created_by=c["user"].id,
    )
    c["db"].add(journal)
    c["db"].commit()

    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(
            c["company"].id, journal.id, c["user"], c["db"],
        )

    assert error.value.status_code == 409
    assert "no matching immutable stock movement and valuation record" in error.value.detail



def test_bank_transfer_is_company_scoped_balanced_and_idempotent(bank_context, monkeypatch):
    c = bank_context
    today = date.today()
    destination_gl = LedgerAccount(
        company_id=c["company"].id, code="1012", name="Destination Bank",
        account_type="asset", normal_balance="debit", is_active=True,
    )
    c["db"].add(destination_gl)
    c["db"].flush()
    source = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="TRANSFER-SRC", bank_name="Bank A",
            display_name="Source account", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ), c["user"], c["db"],
    )
    destination = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="TRANSFER-DST", bank_name="Bank B",
            display_name="Destination account", currency="AED",
            ledger_account_id=destination_gl.id,
        ), c["user"], c["db"],
    )
    payload = banking.BankTransferInput(
        source_bank_account_id=source["id"],
        destination_bank_account_id=destination["id"],
        period_id=c["period"].id, transfer_date=today,
        reference="TRANSFER-UNIQUE-01", amount=Decimal("25.00"),
        fee=Decimal("2.50"), fee_account_id=c["expense"].id,
        exchange_rate=Decimal("1"),
    )

    result = banking.prepare_bank_transfer(
        c["company"].id, payload, c["user"], c["db"],
    )
    journal = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.id == result["journal_entry_id"],
    ))
    lines = c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == journal.id,
    )).all()
    assert journal.reference_type == "bank_transfer"
    assert journal.status == "draft"
    assert sum((Decimal(str(line.debit)) for line in lines), Decimal("0")) == Decimal("27.50")
    assert sum((Decimal(str(line.credit)) for line in lines), Decimal("0")) == Decimal("27.50")
    assert {line.account_id for line in lines} == {
        c["bank_gl"].id, destination_gl.id, c["expense"].id,
    }

    repeated = banking.prepare_bank_transfer(
        c["company"].id, payload, c["user"], c["db"],
    )
    assert repeated["journal_entry_id"] == result["journal_entry_id"]
    assert c["db"].scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "bank_transfer",
    )) == 1

    monkeypatch.setattr(general_ledger, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    posted = general_ledger.post_entry(
        c["company"].id, journal.id, c["user"], c["db"],
    )
    assert posted["status"] == "posted"



def test_bank_transfer_posting_rejects_tampered_destination_bank_line(bank_context, monkeypatch):
    c = bank_context
    today = date.today()
    destination_gl = LedgerAccount(
        company_id=c["company"].id, code="1013", name="Transfer destination",
        account_type="asset", normal_balance="debit", is_active=True,
    )
    c["db"].add(destination_gl)
    c["db"].flush()
    source = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="TRANSFER-POST-SRC", bank_name="Bank A",
            display_name="Transfer source", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ), c["user"], c["db"],
    )
    destination = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="TRANSFER-POST-DST", bank_name="Bank B",
            display_name="Transfer destination", currency="AED",
            ledger_account_id=destination_gl.id,
        ), c["user"], c["db"],
    )
    prepared = banking.prepare_bank_transfer(
        c["company"].id,
        banking.BankTransferInput(
            source_bank_account_id=source["id"],
            destination_bank_account_id=destination["id"],
            period_id=c["period"].id, transfer_date=today,
            reference="TRANSFER-TAMPER-01", amount=Decimal("25"),
            exchange_rate=Decimal("1"),
        ), c["user"], c["db"],
    )
    journal = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.id == prepared["journal_entry_id"],
    ))
    destination_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == journal.id,
        JournalLine.account_id == destination_gl.id,
    ))
    destination_line.account_id = c["revenue"].id
    c["db"].commit()
    monkeypatch.setattr(general_ledger, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"))

    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(c["company"].id, journal.id, c["user"], c["db"])

    assert error.value.status_code == 409
    assert "exactly two distinct bank accounts" in error.value.detail
    assert c["db"].get(JournalEntry, journal.id).status == "draft"


def test_manual_general_ledger_cannot_forge_bank_transfer_reference(bank_context):
    c = bank_context
    payload = general_ledger.JournalEntryCreate(
        period_id=c["period"].id, entry_date=date.today(),
        description="Forged bank transfer reference", currency="AED",
        exchange_rate=Decimal("1"), reference_type="bank_transfer",
        reference_id="FORGED-TRANSFER",
        lines=[
            general_ledger.JournalLineInput(
                account_id=c["bank_gl"].id, description="Debit", debit=Decimal("10"), credit=Decimal("0"),
            ),
            general_ledger.JournalLineInput(
                account_id=c["revenue"].id, description="Credit", debit=Decimal("0"), credit=Decimal("10"),
            ),
        ],
    )
    with pytest.raises(HTTPException) as error:
        general_ledger.create_entry(c["company"].id, payload, c["user"], c["db"])
    assert error.value.status_code == 422
    assert "controlled bank-transfer workflow" in error.value.detail


def test_bank_transfer_rejects_foreign_company_destination_account(bank_context):
    c = bank_context
    today = date.today()
    foreign_gl = LedgerAccount(
        company_id=c["other"].id, code="1011", name="Foreign Bank",
        account_type="asset", normal_balance="debit", is_active=True,
    )
    c["db"].add(foreign_gl)
    c["db"].flush()
    foreign_bank = BankAccount(
        company_id=c["other"].id, account_code="FOREIGN-BANK",
        bank_name="Foreign Bank", display_name="Other tenant account",
        currency="AED", ledger_account_id=foreign_gl.id, status="active",
    )
    c["db"].add(foreign_bank)
    source = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="OWN-TRANSFER-SRC", bank_name="Own Bank",
            display_name="Own source", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ), c["user"], c["db"],
    )
    c["db"].commit()
    payload = banking.BankTransferInput(
        source_bank_account_id=source["id"],
        destination_bank_account_id=foreign_bank.id,
        period_id=c["period"].id, transfer_date=today,
        reference="CROSS-TENANT-TRANSFER", amount=Decimal("10"),
        exchange_rate=Decimal("1"),
    )
    with pytest.raises(HTTPException) as error:
        banking.prepare_bank_transfer(
            c["company"].id, payload, c["user"], c["db"],
        )
    assert error.value.status_code == 404
    assert c["db"].scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "bank_transfer",
    )) == 0


def test_bank_statement_matches_posted_gl_and_reconciles(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-01",bank_name="Example Bank",display_name="Operating account",
        account_last4="1234",currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-001",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Deposit",
            external_reference="EXT-1",direction="inflow",amount=Decimal("100"))]),
        c["user"],c["db"])
    line=statement["lines"][0]
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    matched=banking.match_statement_line(c["company"].id,statement["id"],line["id"],
        banking.MatchInput(journal_line_id=journal_line.id),c["user"],c["db"])
    assert matched["status"]=="matched"
    done=banking.reconcile_statement(c["company"].id,statement["id"],c["user"],c["db"])
    assert done["status"]=="reconciled"
    assert done["matched_count"]==1


def test_bank_matching_rejects_amount_mismatch_and_cross_company(bank_context):
    c=bank_context;today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-02",bank_name="Example Bank",display_name="Payroll account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    # A ledger account cannot be assigned to a second active bank account.
    assert account["currency"]=="AED"
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-002",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("90"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Wrong amount",
            direction="inflow",amount=Decimal("90"))]),c["user"],c["db"])
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    with pytest.raises(HTTPException) as exc:
        banking.match_statement_line(c["company"].id,statement["id"],statement["lines"][0]["id"],
            banking.MatchInput(journal_line_id=journal_line.id),c["user"],c["db"])
    assert exc.value.status_code==422
    with pytest.raises(HTTPException) as missing:
        banking.get_statement(c["other"].id,statement["id"],c["user"],c["db"])
    assert missing.value.status_code==404


def test_manual_bank_match_rejects_journal_line_with_both_sides_positive(bank_context):
    c=bank_context
    today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-MALFORMED",bank_name="Example Bank",display_name="Malformed posting account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-MALFORMED",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Deposit",
            direction="inflow",amount=Decimal("100"))]),c["user"],c["db"])
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=ON")
    journal_line.debit=Decimal("100")
    journal_line.credit=Decimal("1")
    c["db"].flush()
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    with pytest.raises(HTTPException) as exc:
        banking.match_statement_line(c["company"].id,statement["id"],statement["lines"][0]["id"],
            banking.MatchInput(journal_line_id=journal_line.id),c["user"],c["db"])
    assert exc.value.status_code==422
    assert "exactly one positive debit or credit" in exc.value.detail


def test_bank_reconciliation_cannot_close_with_unmatched_transactions(bank_context):
    c=bank_context;today=date.today()
    account=BankAccount(company_id=c["company"].id,account_code="BANK-03",bank_name="Bank",
        display_name="Test account",currency="AED",ledger_account_id=c["bank_gl"].id,status="active")
    c["db"].add(account);c["db"].commit();c["db"].refresh(account)
    statement=BankStatement(company_id=c["company"].id,bank_account_id=account.id,
        statement_number="ST-003",period_start=today,period_end=today,opening_balance=0,
        closing_balance=100,status="open")
    c["db"].add(statement);c["db"].flush()
    c["db"].add(BankStatementLine(company_id=c["company"].id,statement_id=statement.id,
        transaction_date=today,description="Unmatched",direction="inflow",amount=100,status="unmatched"))
    c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        banking.reconcile_statement(c["company"].id,statement.id,c["user"],c["db"])
    assert exc.value.status_code==409


def test_bank_auto_match_only_matches_unique_exact_pairs(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-AUTO",bank_name="Example Bank",display_name="Auto match account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-AUTO",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Unique deposit",
            external_reference="AUTO-1",direction="inflow",amount=Decimal("100"))]),
        c["user"],c["db"])
    result=banking.auto_match_statement(c["company"].id,statement["id"],c["user"],c["db"])
    assert result["matched_count"]==1
    assert result["unmatched_count"]==0
    assert result["statement"]["lines"][0]["status"]=="matched"




def test_reconciliation_candidates_exclude_negative_sided_journal_lines(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-CAND-NEG",bank_name="Example Bank",display_name="Candidate negative-side account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-CAND-NEG",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("-100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Malformed debit",
            direction="outflow",amount=Decimal("100"))]),c["user"],c["db"])
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=ON")
    journal_line.debit=Decimal("-1")
    journal_line.credit=Decimal("100")
    c["db"].flush()
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=OFF")

    candidates=banking.reconciliation_candidates(
        c["company"].id,statement["id"],c["user"],c["db"],
    )

    assert all(candidate["journal_line_id"] != journal_line.id for candidate in candidates)


def test_bank_auto_match_ignores_journal_lines_with_negative_side(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-AUTO-NEG",bank_name="Example Bank",display_name="Negative-side account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-AUTO-NEG",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("-100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Malformed debit",
            direction="outflow",amount=Decimal("100"))]),c["user"],c["db"])
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=ON")
    journal_line.debit=Decimal("-1")
    journal_line.credit=Decimal("100")
    c["db"].flush()
    c["db"].connection().exec_driver_sql("PRAGMA ignore_check_constraints=OFF")

    result=banking.auto_match_statement(c["company"].id,statement["id"],c["user"],c["db"])

    assert result["matched_count"]==0
    assert result["unmatched_count"]==1
    assert result["statement"]["lines"][0]["status"]=="unmatched"

def test_bank_auto_match_leaves_ambiguous_statement_rows_unmatched(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-AMB",bank_name="Example Bank",display_name="Ambiguous account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-AMB",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("200"),
        lines=[
            banking.StatementLineInput(transaction_date=today,description="Duplicate deposit A",
                external_reference="AMB-1",direction="inflow",amount=Decimal("100")),
            banking.StatementLineInput(transaction_date=today,description="Duplicate deposit B",
                external_reference="AMB-2",direction="inflow",amount=Decimal("100")),
        ]),c["user"],c["db"])
    result=banking.auto_match_statement(c["company"].id,statement["id"],c["user"],c["db"])
    assert result["matched_count"]==0
    assert result["unmatched_count"]==2
    assert all(line["status"]=="unmatched" for line in result["statement"]["lines"])


def test_foreign_currency_bank_account_reconciles_transaction_currency_not_base(bank_context):
    c=bank_context;today=date.today()
    usd_bank_gl=LedgerAccount(company_id=c["company"].id,code="1020",name="USD Bank",
        account_type="asset",normal_balance="debit",system_key="bank",is_active=True)
    db=c["db"]
    revenue=db.scalar(select(LedgerAccount).where(LedgerAccount.company_id==c["company"].id,LedgerAccount.code=="4010"))
    db.add(usd_bank_gl);db.flush()
    entry=JournalEntry(company_id=c["company"].id,period_id=c["period"].id,
        entry_number="JE-BANK-USD-1",entry_date=today,description="USD customer deposit",
        currency="USD",base_currency="AED",exchange_rate=Decimal("3.67"),
        status="posted",reference_type="manual",reference_id=None,
        idempotency_key=None,request_hash="b"*64,created_by=c["user"].id,posted_by=c["user"].id)
    db.add(entry);db.flush()
    db.add_all([
        JournalLine(company_id=c["company"].id,entry_id=entry.id,account_id=usd_bank_gl.id,
            description="USD deposit",debit=Decimal("100"),credit=Decimal("0"),
            base_debit=Decimal("367"),base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id,entry_id=entry.id,account_id=revenue.id,
            description="USD revenue",debit=Decimal("0"),credit=Decimal("100"),
            base_debit=Decimal("0"),base_credit=Decimal("367")),
    ])
    db.commit()

    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-USD",bank_name="International Bank",display_name="USD operating",
        currency="USD",ledger_account_id=usd_bank_gl.id),c["user"],db)
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-USD-01",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="USD deposit",
            direction="inflow",amount=Decimal("100"))]),c["user"],db)
    candidates=banking.reconciliation_candidates(c["company"].id,statement["id"],c["user"],db)
    assert candidates[0]["amount"]=="100.0000"
    assert candidates[0]["currency"]=="USD"
    result=banking.auto_match_statement(c["company"].id,statement["id"],c["user"],db)
    assert result["matched_count"]==1
    done=banking.reconcile_statement(c["company"].id,statement["id"],c["user"],db)
    assert done["status"]=="reconciled"


def test_foreign_currency_bank_account_rejects_mixed_currency_gl_history(bank_context):
    c=bank_context
    with pytest.raises(HTTPException) as error:
        banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
            account_code="BANK-USD-BAD",bank_name="Bank",display_name="Wrong currency ledger",
            currency="USD",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    assert error.value.status_code==409


def test_bank_csv_import_parser_accepts_direction_and_amount_columns():
    raw = """transaction_date,description,reference,direction,amount
2026-12-01,Customer deposit,REF-1,credit,1250.50
02/12/2026,Supplier payment,REF-2,debit,250.25
2026-12-03,Incoming transfer,REF-3,CR,75.00
2026-12-04,Outgoing transfer,REF-4,DR,10.00
""".encode("utf-8")
    lines = banking._parse_statement_csv(raw)
    assert len(lines) == 4
    assert lines[0].direction == "inflow"
    assert lines[0].amount == Decimal("1250.50")
    assert lines[1].direction == "outflow"
    assert lines[1].transaction_date == date(2026, 12, 2)
    assert lines[2].direction == "inflow"
    assert lines[3].direction == "outflow"


def test_bank_csv_import_parser_accepts_debit_credit_columns_and_rejects_ambiguous_rows():
    raw = """date,description,debit,credit
2026-12-01,Customer deposit,,100.00
2026-12-02,Supplier payment,25.00,
""".encode("utf-8")
    lines = banking._parse_statement_csv(raw)
    assert [line.direction for line in lines] == ["inflow", "outflow"]
    assert [line.amount for line in lines] == [Decimal("100.00"), Decimal("25.00")]

    invalid = """date,description,debit,credit
2026-12-01,Ambiguous,10.00,10.00
""".encode("utf-8")
    with pytest.raises(HTTPException) as error:
        banking._parse_statement_csv(invalid)
    assert error.value.status_code == 422


def test_bank_csv_import_rejects_duplicate_and_ragged_headers():
    duplicate = """date,description,amount,amount,direction
2026-12-01,Deposit,100,200,credit
""".encode("utf-8")
    with pytest.raises(HTTPException) as duplicate_error:
        banking._parse_statement_csv(duplicate)
    assert duplicate_error.value.status_code == 422
    assert "duplicate column headers" in duplicate_error.value.detail

    extra = """date,description,direction,amount
2026-12-01,Deposit,credit,100,unexpected
""".encode("utf-8")
    with pytest.raises(HTTPException) as extra_error:
        banking._parse_statement_csv(extra)
    assert extra_error.value.status_code == 422
    assert "more values than its header" in extra_error.value.detail

    missing = """date,description,direction,amount
2026-12-01,Deposit,credit
""".encode("utf-8")
    with pytest.raises(HTTPException) as missing_error:
        banking._parse_statement_csv(missing)
    assert missing_error.value.status_code == 422
    assert "fewer values than its header" in missing_error.value.detail


def test_mt940_parser_rejects_invalid_utf8_instead_of_silently_replacing():
    raw = b":61:261201C100,00NTRFNONREF\xff\n"
    with pytest.raises(HTTPException) as error:
        banking._parse_statement_mt940(raw)
    assert error.value.status_code == 422
    assert "UTF-8 encoding" in error.value.detail


def test_ofx_statement_parser_reads_signed_transactions_and_references():
    raw = b"""<OFX>
<BANKTRANLIST>
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>20261201000000[-4:GMT]
<TRNAMT>100.50
<FITID>OFX-1
<NAME>Customer deposit
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261202000000[-4:GMT]
<TRNAMT>-25.25
<FITID>OFX-2
<MEMO>Supplier payment
</STMTTRN>
</BANKTRANLIST>
</OFX>"""
    lines = banking._parse_statement_ofx(raw)
    assert [line.direction for line in lines] == ["inflow", "outflow"]
    assert [line.amount for line in lines] == [Decimal("100.50"), Decimal("25.25")]
    assert lines[0].external_reference == "OFX-1"
    assert lines[1].description.startswith("Supplier payment")


def test_ofx_parser_rejects_duplicate_fitid_and_conflicting_transaction_sign():
    duplicate = b"""<OFX><BANKTRANLIST>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261201000000<TRNAMT>10.00<FITID>DUP-1</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261202000000<TRNAMT>20.00<FITID>DUP-1</STMTTRN>
</BANKTRANLIST></OFX>"""
    with pytest.raises(HTTPException) as duplicate_error:
        banking._parse_statement_ofx(duplicate)
    assert duplicate_error.value.status_code == 422
    assert "Duplicate OFX FITID" in duplicate_error.value.detail

    conflicting = b"""<OFX><BANKTRANLIST>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261201000000<TRNAMT>-10.00<FITID>NEG-CREDIT</STMTTRN>
</BANKTRANLIST></OFX>"""
    with pytest.raises(HTTPException) as sign_error:
        banking._parse_statement_ofx(conflicting)
    assert sign_error.value.status_code == 422
    assert "sign conflicts with TRNTYPE" in sign_error.value.detail


def test_mt940_statement_parser_reads_credit_and_debit_lines():
    raw = b""":20:STATEMENT-1
:25:ACCOUNT-123
:60F:C261201AED0,00
:61:261202C100,50NTRFNONREF//MT-1
:86:Customer deposit
:61:261203D25,25NTRFNONREF//MT-2
:86:Supplier payment
:62F:C261203AED75,25
"""
    lines = banking._parse_statement_mt940(raw)
    assert [line.direction for line in lines] == ["inflow", "outflow"]
    assert [line.amount for line in lines] == [Decimal("100.50"), Decimal("25.25")]
    assert [line.external_reference for line in lines] == ["MT-1", "MT-2"]
    assert lines[0].description == "Customer deposit"


def test_posting_rejects_wrong_currency_on_linked_bank_ledger(bank_context, monkeypatch):
    c=bank_context;today=date.today()
    account=BankAccount(company_id=c["company"].id,account_code="BANK-CUR",
        bank_name="Currency Bank",display_name="AED bank account",currency="AED",
        ledger_account_id=c["bank_gl"].id,status="active")
    c["db"].add(account)
    entry=JournalEntry(company_id=c["company"].id,period_id=c["period"].id,
        entry_number="JE-BANK-USD",entry_date=today,description="Wrong currency test",
        currency="USD",base_currency="AED",exchange_rate=Decimal("3.67"),
        status="draft",reference_type="manual",reference_id=None,
        idempotency_key="bank-currency-mismatch",request_hash="d"*64,
        created_by=c["user"].id)
    c["db"].add(entry);c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id,entry_id=entry.id,account_id=c["bank_gl"].id,
            description="Bank debit",debit=Decimal("100"),credit=Decimal("0"),
            base_debit=Decimal("367"),base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id,entry_id=entry.id,account_id=c["revenue"].id,
            description="Revenue credit",debit=Decimal("0"),credit=Decimal("100"),
            base_debit=Decimal("0"),base_credit=Decimal("367")),
    ])
    c["db"].commit()
    monkeypatch.setattr(general_ledger,"require_company_access",
        lambda *args,**kwargs:SimpleNamespace(role="company_admin"))
    with pytest.raises(HTTPException) as exc:
        general_ledger.post_entry(c["company"].id,entry.id,c["user"],c["db"])
    assert exc.value.status_code==422
    assert c["db"].get(JournalEntry,entry.id).status=="draft"


def test_bank_csv_upload_creates_company_scoped_statement(bank_context):
    c=bank_context;today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-UPLOAD",bank_name="Upload Bank",display_name="Uploaded statement",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    raw=f"date,description,reference,direction,amount\n{today.isoformat()},Customer deposit,CSV-1,CR,100.00\n".encode("utf-8")
    upload=UploadFile(filename="statement.csv",file=BytesIO(raw))
    result=asyncio.run(banking.import_statement_csv(
        company_id=c["company"].id,bank_account_id=account["id"],
        statement_number="CSV-UPLOAD-01",period_start=today,period_end=today,
        opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        file=upload,user=c["user"],db=c["db"]))
    assert result["status"]=="open"
    assert result["unmatched_count"]==1
    assert result["lines"][0]["external_reference"]=="CSV-1"
    assert result["lines"][0]["direction"]=="inflow"



def test_bank_fee_prepares_balanced_idempotent_draft_journal(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-FEE",bank_name="Example Bank",display_name="Operating account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-FEE",period_start=today,
        period_end=today,opening_balance=Decimal("100"),closing_balance=Decimal("95"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Monthly bank fee",
            external_reference="FEE-1",direction="outflow",amount=Decimal("5"))]),
        c["user"],c["db"])
    line=statement["lines"][0]
    payload=banking.BankLineJournalInput(
        period_id=c["period"].id,counter_account_id=c["expense"].id,
        category="bank_fee",exchange_rate=Decimal("1"))
    prepared=banking.prepare_statement_line_journal(
        c["company"].id,statement["id"],line["id"],payload,c["user"],c["db"])
    assert prepared["status"]=="draft"
    entry=c["db"].get(JournalEntry,prepared["journal_entry_id"])
    lines=c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.entry_id==entry.id)).all()
    fee=next(x for x in lines if x.account_id==c["expense"].id)
    bank=next(x for x in lines if x.account_id==c["bank_gl"].id)
    assert fee.debit==Decimal("5.0000") and fee.credit==Decimal("0.0000")
    assert bank.credit==Decimal("5.0000") and bank.debit==Decimal("0.0000")
    assert entry.status=="draft"
    repeated=banking.prepare_statement_line_journal(
        c["company"].id,statement["id"],line["id"],payload,c["user"],c["db"])
    assert repeated["journal_entry_id"]==entry.id
    assert c["db"].scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id==c["company"].id,
        JournalEntry.reference_type=="bank_statement_line",
        JournalEntry.reference_id==line["id"]))==1


def test_bank_fee_category_rejects_incoming_transaction(bank_context):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-FEE-IN",bank_name="Example Bank",display_name="Operating account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-FEE-IN",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("5"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Incoming transfer",
            direction="inflow",amount=Decimal("5"))]),c["user"],c["db"])
    with pytest.raises(HTTPException) as error:
        banking.prepare_statement_line_journal(
            c["company"].id,statement["id"],statement["lines"][0]["id"],
            banking.BankLineJournalInput(period_id=c["period"].id,
                counter_account_id=c["expense"].id,category="bank_fee",
                exchange_rate=Decimal("1")),c["user"],c["db"])
    assert error.value.status_code==422



def test_bank_statement_journal_rejects_unsupported_fx_gain_category():
    # Realized FX belongs to the controlled AR/AP settlement workflows.
    # The generic statement-line journal must not book the full foreign amount
    # as an FX gain/loss; only bank_fee, bank_interest, and other are supported.
    with pytest.raises(ValidationError):
        banking.BankLineJournalInput(
            period_id="period-id",
            counter_account_id="fx-account-id",
            category="fx_gain",
            exchange_rate=Decimal("3.67"),
        )


def test_manual_match_concurrency_conflict_returns_409(bank_context, monkeypatch):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-RACE",bank_name="Example Bank",display_name="Race account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-RACE",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Deposit",
            direction="inflow",amount=Decimal("100"))]),c["user"],c["db"])
    journal_line=c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id==c["company"].id,JournalLine.account_id==c["bank_gl"].id))
    def conflict():
        raise banking.IntegrityError("unique match", {}, RuntimeError("concurrent match"))
    monkeypatch.setattr(c["db"],"commit",conflict)
    with pytest.raises(HTTPException) as exc:
        banking.match_statement_line(c["company"].id,statement["id"],
            statement["lines"][0]["id"],banking.MatchInput(journal_line_id=journal_line.id),
            c["user"],c["db"])
    assert exc.value.status_code==409


def test_auto_match_concurrency_conflict_returns_409(bank_context, monkeypatch):
    c=bank_context; today=date.today()
    account=banking.create_bank_account(c["company"].id,banking.BankAccountCreate(
        account_code="BANK-RACE-AUTO",bank_name="Example Bank",display_name="Race auto account",
        currency="AED",ledger_account_id=c["bank_gl"].id),c["user"],c["db"])
    statement=banking.create_statement(c["company"].id,banking.BankStatementCreate(
        bank_account_id=account["id"],statement_number="ST-RACE-AUTO",period_start=today,
        period_end=today,opening_balance=Decimal("0"),closing_balance=Decimal("100"),
        lines=[banking.StatementLineInput(transaction_date=today,description="Deposit",
            direction="inflow",amount=Decimal("100"))]),c["user"],c["db"])
    def conflict():
        raise banking.IntegrityError("unique match", {}, RuntimeError("concurrent match"))
    monkeypatch.setattr(c["db"],"commit",conflict)
    with pytest.raises(HTTPException) as exc:
        banking.auto_match_statement(c["company"].id,statement["id"],c["user"],c["db"])
    assert exc.value.status_code==409


def test_bank_statement_line_rejects_inconsistent_match_state(bank_context):
    c=bank_context; today=date.today(); db=c["db"]
    account=BankAccount(company_id=c["company"].id,account_code="BANK-STATE",
        bank_name="State Bank",display_name="State account",currency="AED",
        ledger_account_id=c["bank_gl"].id,status="active")
    db.add(account); db.flush()
    statement=BankStatement(company_id=c["company"].id,bank_account_id=account.id,
        statement_number="ST-STATE",period_start=today,period_end=today,
        opening_balance=Decimal("0"),closing_balance=Decimal("0"),status="open")
    db.add(statement); db.flush()
    db.add(BankStatementLine(company_id=c["company"].id,statement_id=statement.id,
        transaction_date=today,description="Invalid matched state",direction="inflow",
        amount=Decimal("1"),status="matched",matched_journal_line_id=None))
    with pytest.raises(banking.IntegrityError):
        db.flush()
    db.rollback()


def test_posting_reversal_rejects_balanced_but_non_inverse_lines(bank_context):
    c = bank_context
    db = c["db"]
    original = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.status == "posted",
        JournalEntry.entry_number == "JE-BANK-1",
    ))
    reversal = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-REV-TAMPER", entry_date=date.today(),
        description="Tampered reversal", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="draft", reference_type="reversal",
        reference_id=original.id, idempotency_key=f"reversal:{original.id}",
        request_hash="b" * 64, created_by=c["user"].id,
    )
    db.add(reversal)
    db.flush()
    # Balanced, but it repeats the original direction instead of inverting it.
    db.add_all([
        JournalLine(company_id=c["company"].id, entry_id=reversal.id,
            account_id=c["bank_gl"].id, description="Wrong bank side",
            debit=100, credit=0, base_debit=100, base_credit=0),
        JournalLine(company_id=c["company"].id, entry_id=reversal.id,
            account_id=c["revenue"].id, description="Wrong revenue side",
            debit=0, credit=100, base_debit=0, base_credit=100),
    ])
    db.commit()
    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(c["company"].id, reversal.id, c["user"], db)
    assert error.value.status_code == 409
    assert "exactly and completely invert" in error.value.detail
    assert db.get(JournalEntry, reversal.id).status == "draft"


def test_fee_transfer_rejects_credit_split_across_two_bank_accounts(bank_context, monkeypatch):
    c = bank_context
    today = date.today()
    destination_gl = LedgerAccount(
        company_id=c["company"].id, code="1014", name="Fee transfer destination",
        account_type="asset", normal_balance="debit", is_active=True,
    )
    c["db"].add(destination_gl)
    c["db"].flush()
    source = banking.create_bank_account(c["company"].id, banking.BankAccountCreate(
        account_code="FEE-TRANSFER-SRC", bank_name="Bank A",
        display_name="Fee transfer source", currency="AED", ledger_account_id=c["bank_gl"].id,
    ), c["user"], c["db"])
    destination = banking.create_bank_account(c["company"].id, banking.BankAccountCreate(
        account_code="FEE-TRANSFER-DST", bank_name="Bank B",
        display_name="Fee transfer destination", currency="AED", ledger_account_id=destination_gl.id,
    ), c["user"], c["db"])
    prepared = banking.prepare_bank_transfer(c["company"].id, banking.BankTransferInput(
        source_bank_account_id=source["id"], destination_bank_account_id=destination["id"],
        period_id=c["period"].id, transfer_date=today, reference="FEE-TRANSFER-TAMPER",
        amount=Decimal("25"), fee=Decimal("2"), fee_account_id=c["expense"].id,
        exchange_rate=Decimal("1"),
    ), c["user"], c["db"])
    journal = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id, JournalEntry.id == prepared["journal_entry_id"],
    ))
    fee_credit = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id, JournalLine.entry_id == journal.id,
        JournalLine.account_id == c["bank_gl"].id, JournalLine.credit == Decimal("2"),
    ))
    assert fee_credit is not None
    # A forged journal splits source-bank credits between the source and destination banks.
    fee_credit.account_id = destination_gl.id
    c["db"].commit()
    monkeypatch.setattr(general_ledger, "require_company_access",
        lambda *args, **kwargs: SimpleNamespace(role="company_admin"))
    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(c["company"].id, journal.id, c["user"], c["db"])
    assert error.value.status_code == 409
    assert "distinct source bank" in error.value.detail
    assert c["db"].get(JournalEntry, journal.id).status == "draft"




def test_reversal_cannot_post_after_source_is_locked_by_reconciled_bank_statement(bank_context):
    c = bank_context
    today = date.today()
    original = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.entry_number == "JE-BANK-1",
        JournalEntry.status == "posted",
    ))
    reversal = general_ledger.reverse_entry(
        c["company"].id,
        original.id,
        general_ledger.ReverseEntryInput(
            period_id=c["period"].id,
            entry_date=today,
            description="Pending reversal before bank close",
        ),
        c["user"],
        c["db"],
    )
    assert reversal["status"] == "draft"

    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-REV-LOCK",
            bank_name="Example Bank",
            display_name="Reversal lock account",
            currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"],
        c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"],
            statement_number="ST-REV-LOCK",
            period_start=today,
            period_end=today,
            opening_balance=Decimal("0"),
            closing_balance=Decimal("100"),
            lines=[
                banking.StatementLineInput(
                    transaction_date=today,
                    description="Deposit later reversed",
                    external_reference="REV-LOCK-1",
                    direction="inflow",
                    amount=Decimal("100"),
                )
            ],
        ),
        c["user"],
        c["db"],
    )
    journal_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == original.id,
        JournalLine.account_id == c["bank_gl"].id,
    ))
    banking.match_statement_line(
        c["company"].id,
        statement["id"],
        statement["lines"][0]["id"],
        banking.MatchInput(journal_line_id=journal_line.id),
        c["user"],
        c["db"],
    )
    reconciled = banking.reconcile_statement(
        c["company"].id, statement["id"], c["user"], c["db"]
    )
    assert reconciled["status"] == "reconciled"

    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(
            c["company"].id, reversal["id"], c["user"], c["db"]
        )
    assert error.value.status_code == 409
    assert "reconciled bank statement" in error.value.detail
    assert c["db"].get(JournalEntry, reversal["id"]).status == "draft"


def test_bank_statement_unmatch_clears_match_metadata_and_reconciled_statement_is_immutable(bank_context):
    c = bank_context
    today = date.today()
    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-UNMATCH",
            bank_name="Example Bank",
            display_name="Unmatch lifecycle account",
            currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"],
        c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"],
            statement_number="ST-UNMATCH",
            period_start=today,
            period_end=today,
            opening_balance=Decimal("0"),
            closing_balance=Decimal("100"),
            lines=[
                banking.StatementLineInput(
                    transaction_date=today,
                    description="Lifecycle deposit",
                    external_reference="UNMATCH-1",
                    direction="inflow",
                    amount=Decimal("100"),
                )
            ],
        ),
        c["user"],
        c["db"],
    )
    line_id = statement["lines"][0]["id"]
    journal_line = c["db"].scalar(
        select(JournalLine).where(
            JournalLine.company_id == c["company"].id,
            JournalLine.account_id == c["bank_gl"].id,
        )
    )

    matched = banking.match_statement_line(
        c["company"].id,
        statement["id"],
        line_id,
        banking.MatchInput(journal_line_id=journal_line.id),
        c["user"],
        c["db"],
    )
    assert matched["status"] == "matched"
    assert matched["matched_journal_line_id"] == journal_line.id

    unmatched = banking.unmatch_statement_line(
        c["company"].id, statement["id"], line_id, c["user"], c["db"]
    )
    assert unmatched["status"] == "unmatched"
    assert unmatched["matched_journal_line_id"] is None
    persisted = c["db"].get(BankStatementLine, line_id)
    assert persisted.matched_at is None
    assert persisted.matched_by is None

    rematched = banking.match_statement_line(
        c["company"].id,
        statement["id"],
        line_id,
        banking.MatchInput(journal_line_id=journal_line.id),
        c["user"],
        c["db"],
    )
    assert rematched["status"] == "matched"
    reconciled = banking.reconcile_statement(
        c["company"].id, statement["id"], c["user"], c["db"]
    )
    assert reconciled["status"] == "reconciled"

    with pytest.raises(HTTPException) as error:
        banking.unmatch_statement_line(
            c["company"].id, statement["id"], line_id, c["user"], c["db"]
        )
    assert error.value.status_code == 409
    assert c["db"].get(BankStatementLine, line_id).status == "matched"

def test_bank_statement_cannot_match_journal_already_reversed(bank_context):
    c = bank_context
    today = date.today()
    original = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.entry_number == "JE-BANK-1",
        JournalEntry.status == "posted",
    ))
    reversal = general_ledger.reverse_entry(
        c["company"].id,
        original.id,
        general_ledger.ReverseEntryInput(
            period_id=c["period"].id,
            entry_date=today,
            description="Reverse before statement matching",
        ),
        c["user"],
        c["db"],
    )
    posted_reversal = general_ledger.post_entry(
        c["company"].id, reversal["id"], c["user"], c["db"]
    )
    assert posted_reversal["status"] == "posted"

    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-ALREADY-REVERSED",
            bank_name="Example Bank",
            display_name="Already reversed source account",
            currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"],
        c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"],
            statement_number="ST-REVERSED-SOURCE",
            period_start=today,
            period_end=today,
            opening_balance=Decimal("0"),
            closing_balance=Decimal("100"),
            lines=[
                banking.StatementLineInput(
                    transaction_date=today,
                    description="Original transaction already reversed",
                    external_reference="REVERSED-SOURCE-1",
                    direction="inflow",
                    amount=Decimal("100"),
                )
            ],
        ),
        c["user"],
        c["db"],
    )
    original_bank_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == original.id,
        JournalLine.account_id == c["bank_gl"].id,
    ))
    with pytest.raises(HTTPException) as error:
        banking.match_statement_line(
            c["company"].id,
            statement["id"],
            statement["lines"][0]["id"],
            banking.MatchInput(journal_line_id=original_bank_line.id),
            c["user"],
            c["db"],
        )
    assert error.value.status_code == 409
    assert "already been reversed" in error.value.detail
    persisted = c["db"].get(BankStatementLine, statement["lines"][0]["id"])
    assert persisted.status == "unmatched"
    assert persisted.matched_journal_line_id is None

def test_posted_supplier_payment_idempotency_rejects_missing_or_foreign_source(bank_context):
    c = bank_context
    orphan = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-ORPHAN-AP-PAYMENT", entry_date=date.today(),
        description="Orphan supplier payment", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="supplier_payment", reference_id="not-a-company-installment",
        request_hash="b" * 64, created_by=c["user"].id,
    )
    c["db"].add(orphan)
    c["db"].commit()

    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(c["company"].id, orphan.id, c["user"], c["db"])
    assert error.value.status_code == 409
    assert "no source payment" in error.value.detail


def test_posted_reversal_idempotency_requires_company_owned_posted_original(bank_context):
    c = bank_context
    orphan = JournalEntry(
        company_id=c["company"].id, period_id=c["period"].id,
        entry_number="JE-ORPHAN-REVERSAL", entry_date=date.today(),
        description="Orphan reversal", currency="AED", base_currency="AED",
        exchange_rate=Decimal("1"), status="posted",
        reference_type="reversal", reference_id="missing-original-entry",
        request_hash="c" * 64, created_by=c["user"].id,
    )
    c["db"].add(orphan)
    c["db"].commit()

    with pytest.raises(HTTPException) as error:
        general_ledger.post_entry(c["company"].id, orphan.id, c["user"], c["db"])
    assert error.value.status_code == 409
    assert "no posted original entry" in error.value.detail

def test_auto_match_and_candidates_exclude_journals_with_posted_reversals(bank_context):
    c = bank_context
    today = date.today()
    original = c["db"].scalar(select(JournalEntry).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.entry_number == "JE-BANK-1",
    ))
    reversal = general_ledger.reverse_entry(
        c["company"].id, original.id,
        general_ledger.ReverseEntryInput(
            period_id=c["period"].id, entry_date=today,
            description="Reverse before auto-match",
        ),
        c["user"], c["db"],
    )
    posted = general_ledger.post_entry(
        c["company"].id, reversal["id"], c["user"], c["db"]
    )
    assert posted["status"] == "posted"

    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-AUTO-REV", bank_name="Example Bank",
            display_name="Auto-match reversed source", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"], c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"], statement_number="ST-AUTO-REV",
            period_start=today, period_end=today,
            opening_balance=Decimal("0"), closing_balance=Decimal("100"),
            lines=[banking.StatementLineInput(
                transaction_date=today, description="Reversed deposit",
                external_reference="AUTO-REV-1", direction="inflow",
                amount=Decimal("100"),
            )],
        ),
        c["user"], c["db"],
    )
    candidates = banking.reconciliation_candidates(
        c["company"].id, statement["id"], c["user"], c["db"]
    )
    assert all(item["entry_id"] != original.id for item in candidates)
    result = banking.auto_match_statement(
        c["company"].id, statement["id"], c["user"], c["db"]
    )
    assert result["matched_count"] == 0
    persisted = c["db"].get(BankStatementLine, statement["lines"][0]["id"])
    assert persisted.status == "unmatched"
    assert persisted.matched_journal_line_id is None



def test_bank_statement_rejects_duplicate_external_reference_across_periods(bank_context):
    from datetime import timedelta

    c = bank_context
    today = date.today()
    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-DUP-FITID",
            bank_name="Example Bank",
            display_name="Duplicate reference guard",
            currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"],
        c["db"],
    )
    first = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"],
            statement_number="ST-DUP-1",
            period_start=today,
            period_end=today,
            opening_balance=Decimal("0"),
            closing_balance=Decimal("10"),
            lines=[
                banking.StatementLineInput(
                    transaction_date=today,
                    description="First import",
                    external_reference="FITID-DUP-001",
                    direction="inflow",
                    amount=Decimal("10"),
                )
            ],
        ),
        c["user"],
        c["db"],
    )
    assert first["lines"][0]["external_reference"] == "FITID-DUP-001"

    with pytest.raises(HTTPException) as exc:
        banking.create_statement(
            c["company"].id,
            banking.BankStatementCreate(
                bank_account_id=account["id"],
                statement_number="ST-DUP-2",
                period_start=today + timedelta(days=1),
                period_end=today + timedelta(days=1),
                opening_balance=Decimal("10"),
                closing_balance=Decimal("20"),
                lines=[
                    banking.StatementLineInput(
                        transaction_date=today + timedelta(days=1),
                        description="Repeated import",
                        external_reference="FITID-DUP-001",
                        direction="inflow",
                        amount=Decimal("10"),
                    )
                ],
            ),
            c["user"],
            c["db"],
        )
    assert exc.value.status_code == 409
    assert "already been imported" in exc.value.detail


@pytest.mark.parametrize(
    ("debit", "credit"),
    [
        (Decimal("5"), Decimal("5")),
        (Decimal("0"), Decimal("0")),
        (Decimal("-5"), Decimal("0")),
        (Decimal("0"), Decimal("-5")),
    ],
)
def test_manual_bank_match_rejects_ledger_lines_with_both_or_neither_sides(debit, credit):
    with pytest.raises(HTTPException) as error:
        banking._bank_ledger_line_amounts(debit, credit)
    assert error.value.status_code == 422


def test_manual_bank_match_derives_direction_from_exactly_one_positive_side():
    assert banking._bank_ledger_line_amounts(Decimal("5"), Decimal("0")) == (
        "inflow", Decimal("5"),
    )
    assert banking._bank_ledger_line_amounts(Decimal("0"), Decimal("7")) == (
        "outflow", Decimal("7"),
    )


def _add_posted_bank_test_reversal(context, original_entry, suffix):
    reversal = JournalEntry(
        company_id=context["company"].id,
        period_id=context["period"].id,
        entry_number=f"JE-BANK-REV-{suffix}",
        entry_date=date.today(),
        description="Test posted reversal",
        currency="AED",
        base_currency="AED",
        exchange_rate=Decimal("1"),
        status="posted",
        reference_type="reversal",
        reference_id=original_entry.id,
        idempotency_key=None,
        request_hash=("b" * 64),
        created_by=context["user"].id,
        posted_by=context["user"].id,
    )
    context["db"].add(reversal)
    context["db"].commit()
    return reversal


def test_reversed_posted_journal_is_not_offered_or_matched(bank_context):
    c = bank_context
    today = date.today()
    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-REV-01", bank_name="Example Bank",
            display_name="Reversed source account", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"], c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"], statement_number="ST-REV-01",
            period_start=today, period_end=today,
            opening_balance=Decimal("0"), closing_balance=Decimal("100"),
            lines=[banking.StatementLineInput(
                transaction_date=today, description="Reversed deposit",
                direction="inflow", amount=Decimal("100"),
            )],
        ),
        c["user"], c["db"],
    )
    source_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id == c["bank_gl"].id,
    ))
    source_entry = c["db"].get(JournalEntry, source_line.entry_id)
    _add_posted_bank_test_reversal(c, source_entry, "01")

    assert banking.reconciliation_candidates(
        c["company"].id, statement["id"], c["user"], c["db"],
    ) == []
    auto_result = banking.auto_match_statement(
        c["company"].id, statement["id"], c["user"], c["db"],
    )
    assert auto_result["matched_count"] == 0
    with pytest.raises(HTTPException) as error:
        banking.match_statement_line(
            c["company"].id, statement["id"], statement["lines"][0]["id"],
            banking.MatchInput(journal_line_id=source_line.id), c["user"], c["db"],
        )
    assert error.value.status_code == 404
    refreshed = c["db"].get(BankStatementLine, statement["lines"][0]["id"])
    assert refreshed.status == "unmatched"


def test_idempotent_manual_match_rejects_journal_reversed_after_matching(bank_context):
    c = bank_context
    today = date.today()
    account = banking.create_bank_account(
        c["company"].id,
        banking.BankAccountCreate(
            account_code="BANK-REV-02", bank_name="Example Bank",
            display_name="Previously matched account", currency="AED",
            ledger_account_id=c["bank_gl"].id,
        ),
        c["user"], c["db"],
    )
    statement = banking.create_statement(
        c["company"].id,
        banking.BankStatementCreate(
            bank_account_id=account["id"], statement_number="ST-REV-02",
            period_start=today, period_end=today,
            opening_balance=Decimal("0"), closing_balance=Decimal("100"),
            lines=[banking.StatementLineInput(
                transaction_date=today, description="Deposit later reversed",
                direction="inflow", amount=Decimal("100"),
            )],
        ),
        c["user"], c["db"],
    )
    source_line = c["db"].scalar(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.account_id == c["bank_gl"].id,
    ))
    banking.match_statement_line(
        c["company"].id, statement["id"], statement["lines"][0]["id"],
        banking.MatchInput(journal_line_id=source_line.id), c["user"], c["db"],
    )
    source_entry = c["db"].get(JournalEntry, source_line.entry_id)
    _add_posted_bank_test_reversal(c, source_entry, "02")
    with pytest.raises(HTTPException) as error:
        banking.match_statement_line(
            c["company"].id, statement["id"], statement["lines"][0]["id"],
            banking.MatchInput(journal_line_id=source_line.id), c["user"], c["db"],
        )
    assert error.value.status_code == 409


def test_mt940_statement_parser_rejects_invalid_utf8():
    raw = b":20:STATEMENT-1\n:61:261202C100,50NTRFNONREF//MT-1\n:86:Customer deposit\n"
    with pytest.raises(HTTPException) as error:
        banking._parse_statement_mt940(raw + b"\xff")
    assert error.value.status_code == 422


def test_mt940_statement_parser_preserves_multiline_narrative():
    raw = b""":20:STATEMENT-2
:61:261202C100,50NTRFNONREF//MT-3
:86:Customer deposit
Additional transfer details
:61:261203D25,25NTRFNONREF//MT-4
:86:Supplier payment
:62F:C261203AED75,25
"""
    lines = banking._parse_statement_mt940(raw)
    assert lines[0].description == "Customer deposit Additional transfer details"
    assert lines[1].description == "Supplier payment"


def test_mt940_multiline_narrative_respects_description_limit():
    narrative = "A" * 290
    continuation = "B" * 40
    raw = f""":20:STATEMENT-3
:61:261202C100,50NTRFNONREF//MT-5
:86:{narrative}
{continuation}
:62F:C261203AED100,50
""".encode("utf-8")
    lines = banking._parse_statement_mt940(raw)
    assert len(lines[0].description) == 300
    assert lines[0].description == (narrative + " " + continuation)[:300]


def test_cheque_execution_locks_invoice_journal_before_invoice_and_installment(monkeypatch):
    company_id = "company-1"
    invoice_id = "invoice-1"
    installment_id = "installment-1"
    request_id = "cheque-1"
    request_probe = SimpleNamespace(
        id=request_id, company_id=company_id, invoice_id=invoice_id,
        installment_id=installment_id, status="approved",
        currency="AED", amount=Decimal("100"),
    )
    request_row = SimpleNamespace(**vars(request_probe))
    invoice = SimpleNamespace(
        id=invoice_id, company_id=company_id, status="approved", currency="AED",
    )
    installment = SimpleNamespace(
        id=installment_id, invoice_id=invoice_id, status="planned",
        amount=Decimal("100"),
    )
    invoice_journal = SimpleNamespace(id="invoice-journal")
    locked_models = []

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class FakeDB:
        def scalar(self, query):
            entity = query.column_descriptions[0]["entity"]
            if query._for_update_arg is not None:
                locked_models.append(entity)
            if entity is ChequeRequest:
                if query._for_update_arg is not None:
                    return request_row
                if len(getattr(query, "_where_criteria", ())) >= 3:
                    return None
                return request_probe
            if entity is AccountsInvoice:
                return invoice
            if entity is AccountsInstallment:
                return installment
            return None

        def scalars(self, query):
            entity = query.column_descriptions[0]["entity"]
            if query._for_update_arg is not None:
                locked_models.append(entity)
            is_invoice_journal_query = entity is JournalEntry and "supplier_invoice" in query.compile().params.values()
            return Result([invoice_journal] if is_invoice_journal_query else [])

        def commit(self):
            pass

        def refresh(self, row):
            pass

    db = FakeDB()
    monkeypatch.setattr(accounts, "_cheque_member", lambda *args, **kwargs: None)
    monkeypatch.setattr(accounts, "_invoice_net_payable_amount", lambda *args, **kwargs: Decimal("1000"))
    monkeypatch.setattr(accounts, "_cheque_out", lambda session, row: {"id": row.id, "status": row.status})
    result = accounts.execute_cheque_request(
        company_id, request_id,
        accounts.ChequeRequestExecution(cheque_number="CHQ-100"),
        db, SimpleNamespace(id=7),
    )

    assert result == {"id": request_id, "status": "executed"}
    assert locked_models == [JournalEntry, AccountsInvoice, AccountsInstallment, ChequeRequest]


def test_bank_transfer_prepares_balanced_fee_journal_and_is_idempotent(bank_context):
    c = bank_context
    today = date.today()
    destination_gl = LedgerAccount(
        company_id=c["company"].id, code="1012", name="Destination Bank",
        account_type="asset", normal_balance="debit", system_key=None, is_active=True,
    )
    source = BankAccount(
        company_id=c["company"].id, account_code="BANK-TRANSFER-SRC",
        bank_name="Source Bank", display_name="Source account", currency="AED",
        ledger_account_id=c["bank_gl"].id, status="active",
    )
    c["db"].add(destination_gl)
    c["db"].flush()
    destination = BankAccount(
        company_id=c["company"].id, account_code="BANK-TRANSFER-DST",
        bank_name="Destination Bank", display_name="Destination account", currency="AED",
        ledger_account_id=destination_gl.id, status="active",
    )
    c["db"].add_all([source, destination])
    c["db"].commit()
    payload = banking.BankTransferInput(
        source_bank_account_id=source.id,
        destination_bank_account_id=destination.id,
        period_id=c["period"].id,
        transfer_date=today,
        reference="TRANSFER-TEST-001",
        amount=Decimal("25"),
        fee=Decimal("2"),
        fee_account_id=c["expense"].id,
        exchange_rate=Decimal("1"),
    )

    prepared = banking.prepare_bank_transfer(
        c["company"].id, payload, c["user"], c["db"],
    )
    assert prepared["status"] == "draft"
    assert prepared["transfer_amount"] == "25.0000"
    assert prepared["fee"] == "2.0000"
    journal = c["db"].get(JournalEntry, prepared["journal_entry_id"])
    assert journal.reference_type == "bank_transfer"
    lines = c["db"].scalars(select(JournalLine).where(
        JournalLine.company_id == c["company"].id,
        JournalLine.entry_id == journal.id,
    )).all()
    assert len(lines) == 4
    assert sum((Decimal(str(line.debit)) for line in lines), Decimal("0")) == Decimal("27.0000")
    assert sum((Decimal(str(line.credit)) for line in lines), Decimal("0")) == Decimal("27.0000")
    assert sum((Decimal(str(line.debit)) for line in lines if line.account_id == destination_gl.id), Decimal("0")) == Decimal("25.0000")
    assert sum((Decimal(str(line.debit)) for line in lines if line.account_id == c["expense"].id), Decimal("0")) == Decimal("2.0000")

    repeated = banking.prepare_bank_transfer(
        c["company"].id, payload, c["user"], c["db"],
    )
    assert repeated["journal_entry_id"] == journal.id
    assert c["db"].scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == c["company"].id,
        JournalEntry.reference_type == "bank_transfer",
        JournalEntry.reference_id == "TRANSFER-TEST-001",
    )) == 1

def test_bank_transfer_rejects_cross_currency_accounts(bank_context):
    c = bank_context
    today = date.today()
    foreign_gl = LedgerAccount(
        company_id=c["company"].id, code="1013", name="Foreign Bank",
        account_type="asset", normal_balance="debit", system_key=None, is_active=True,
    )
    source = BankAccount(
        company_id=c["company"].id, account_code="BANK-XFER-AED",
        bank_name="AED Bank", display_name="AED account", currency="AED",
        ledger_account_id=c["bank_gl"].id, status="active",
    )
    c["db"].add(foreign_gl)
    c["db"].flush()
    destination = BankAccount(
        company_id=c["company"].id, account_code="BANK-XFER-USD",
        bank_name="USD Bank", display_name="USD account", currency="USD",
        ledger_account_id=foreign_gl.id, status="active",
    )
    c["db"].add_all([source, destination])
    c["db"].commit()
    payload = banking.BankTransferInput(
        source_bank_account_id=source.id, destination_bank_account_id=destination.id,
        period_id=c["period"].id, transfer_date=today, reference="CROSS-CURRENCY-001",
        amount=Decimal("10"), exchange_rate=Decimal("3.67"),
    )
    with pytest.raises(HTTPException) as error:
        banking.prepare_bank_transfer(c["company"].id, payload, c["user"], c["db"])
    assert error.value.status_code == 422
