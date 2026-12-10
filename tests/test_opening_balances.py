from datetime import date, timedelta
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
from app.procurement.models import Company
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.opening_balance_models import OpeningBalanceBatch
from app.procurement import opening_balances, general_ledger


@pytest.fixture
def opening_context(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine);db=Session(engine,expire_on_commit=False)
    maker=User(phone="+971500000201",full_name="Accounts Maker",hashed_password="test",role="client")
    approver=User(phone="+971500000202",full_name="Company Approver",hashed_password="test",role="client")
    company=Company(name="Opening Test Company",country="AE",currency="AED")
    db.add_all([maker,approver,company]);db.flush()
    today=date.today()
    period=FiscalPeriod(company_id=company.id,name="Opening Period",start_date=today-timedelta(days=30),
        end_date=today+timedelta(days=30),status="open")
    cash=LedgerAccount(company_id=company.id,code="1001",name="Cash on hand",
        account_type="asset",normal_balance="debit",system_key=None,is_active=True)
    loan=LedgerAccount(company_id=company.id,code="2050",name="Opening loan",
        account_type="liability",normal_balance="credit",system_key=None,is_active=True)
    inventory=LedgerAccount(company_id=company.id,code="1200",name="Inventory",
        account_type="asset",normal_balance="debit",system_key="inventory",is_active=True)
    db.add_all([period,cash,loan,inventory]);db.commit()
    monkeypatch.setattr(opening_balances,"require_company_access",lambda *args,**kwargs:SimpleNamespace(role="accounts_manager"))
    monkeypatch.setattr(general_ledger,"require_company_access",lambda *args,**kwargs:SimpleNamespace(role="company_admin"))
    yield {"db":db,"company":company,"maker":maker,"approver":approver,"period":period,"cash":cash,"loan":loan,"inventory":inventory}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def test_opening_batch_creates_balanced_gl_journal_and_posts( opening_context):
    c=opening_context;today=date.today()
    batch=opening_balances.create_opening_batch(c["company"].id,opening_balances.OpeningBatchInput(
        batch_number="OB-START-001",opening_date=today,currency="AED",lines=[
            opening_balances.OpeningLineInput(account_id=c["cash"].id,debit=Decimal("5000")),
            opening_balances.OpeningLineInput(account_id=c["loan"].id,credit=Decimal("5000")),
            opening_balances.OpeningLineInput(account_id=c["cash"].id,credit=Decimal("2000")),
        ]),c["maker"],c["db"])
    assert batch["total_debit"]=="5000.0000"
    assert batch["total_credit"]=="5000.0000"
    approved=opening_balances.approve_opening_batch(c["company"].id,batch["id"],c["approver"],c["db"])
    assert approved["status"]=="approved"
    prepared=opening_balances.prepare_opening_journal(c["company"].id,batch["id"],
        opening_balances.PrepareInput(period_id=c["period"].id),c["approver"],c["db"])
    assert prepared["journal_status"]=="draft"
    posted=general_ledger.post_entry(c["company"].id,prepared["journal_entry_id"],c["approver"],c["db"])
    assert posted["status"]=="posted"
    source=c["db"].get(OpeningBalanceBatch,batch["id"]);c["db"].refresh(source)
    assert source.status=="posted"
    lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==posted["id"])).all()
    assert sum(Decimal(str(x.debit)) for x in lines)==Decimal("5000.0000")
    assert sum(Decimal(str(x.credit)) for x in lines)==Decimal("5000.0000")


def test_opening_batch_rejects_inventory_subledger_account(opening_context):
    c=opening_context
    with pytest.raises(HTTPException) as exc:
        opening_balances.create_opening_batch(c["company"].id,opening_balances.OpeningBatchInput(
            batch_number="OB-BLOCKED",opening_date=date.today(),currency="AED",lines=[
                opening_balances.OpeningLineInput(account_id=c["inventory"].id,debit=Decimal("100")),
                opening_balances.OpeningLineInput(account_id=c["loan"].id,credit=Decimal("100")),
            ]),c["maker"],c["db"])
    assert exc.value.status_code==422


def test_opening_batch_requires_separate_approval(opening_context):
    c=opening_context
    batch=opening_balances.create_opening_batch(c["company"].id,opening_balances.OpeningBatchInput(
        batch_number="OB-SELF-001",opening_date=date.today(),currency="AED",lines=[
            opening_balances.OpeningLineInput(account_id=c["cash"].id,debit=Decimal("250")),
            opening_balances.OpeningLineInput(account_id=c["loan"].id,credit=Decimal("250")),
        ]),c["maker"],c["db"])
    with pytest.raises(HTTPException) as exc:
        opening_balances.approve_opening_batch(c["company"].id,batch["id"],c["maker"],c["db"])
    assert exc.value.status_code==409

def test_period_cannot_close_while_opening_batch_is_unposted(opening_context):
    c=opening_context
    batch=opening_balances.create_opening_batch(c["company"].id,opening_balances.OpeningBatchInput(
        batch_number="OB-PERIOD-GUARD",opening_date=date.today(),currency="AED",lines=[
            opening_balances.OpeningLineInput(account_id=c["cash"].id,debit=Decimal("100")),
            opening_balances.OpeningLineInput(account_id=c["loan"].id,credit=Decimal("100")),
        ]),c["maker"],c["db"])
    with pytest.raises(HTTPException) as exc:
        general_ledger.close_period(c["company"].id,c["period"].id,c["approver"],c["db"])
    assert exc.value.status_code==409
    assert "opening balance batch" in exc.value.detail.lower()
    assert c["db"].get(FiscalPeriod,c["period"].id).status=="open"


def test_period_closes_after_opening_batch_is_posted(opening_context):
    c=opening_context
    batch=opening_balances.create_opening_batch(c["company"].id,opening_balances.OpeningBatchInput(
        batch_number="OB-PERIOD-POSTED",opening_date=date.today(),currency="AED",lines=[
            opening_balances.OpeningLineInput(account_id=c["cash"].id,debit=Decimal("100")),
            opening_balances.OpeningLineInput(account_id=c["loan"].id,credit=Decimal("100")),
        ]),c["maker"],c["db"])
    opening_balances.approve_opening_batch(c["company"].id,batch["id"],c["approver"],c["db"])
    prepared=opening_balances.prepare_opening_journal(c["company"].id,batch["id"],
        opening_balances.PrepareInput(period_id=c["period"].id),c["approver"],c["db"])
    general_ledger.post_entry(c["company"].id,prepared["journal_entry_id"],c["approver"],c["db"])
    closed=general_ledger.close_period(c["company"].id,c["period"].id,c["approver"],c["db"])
    assert closed["status"]=="closed"


def test_year_end_close_posts_net_income_to_retained_earnings(opening_context):
    c = opening_context
    year = date.today().year
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    c["period"].start_date = start_date
    c["period"].end_date = end_date

    revenue = LedgerAccount(company_id=c["company"].id, code="4000", name="Sales revenue",
        account_type="revenue", normal_balance="credit", is_active=True)
    expense = LedgerAccount(company_id=c["company"].id, code="5000", name="Operating expense",
        account_type="expense", normal_balance="debit", is_active=True)
    source = JournalEntry(company_id=c["company"].id, period_id=c["period"].id,
        entry_number="YE-SOURCE-001", entry_date=end_date, description="Year-end source activity",
        currency="AED", base_currency="AED", exchange_rate=Decimal("1"), status="posted",
        request_hash="YE-SOURCE-001".ljust(64, "0"), created_by=c["approver"].id)
    c["db"].add_all([revenue, expense, source])
    c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id, entry_id=source.id, account_id=c["cash"].id,
            description="Cash receipts", debit=Decimal("1000"), credit=Decimal("0"),
            base_debit=Decimal("1000"), base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id, entry_id=source.id, account_id=revenue.id,
            description="Revenue", debit=Decimal("0"), credit=Decimal("1000"),
            base_debit=Decimal("0"), base_credit=Decimal("1000")),
        JournalLine(company_id=c["company"].id, entry_id=source.id, account_id=expense.id,
            description="Expense", debit=Decimal("400"), credit=Decimal("0"),
            base_debit=Decimal("400"), base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id, entry_id=source.id, account_id=c["cash"].id,
            description="Cash payment", debit=Decimal("0"), credit=Decimal("400"),
            base_debit=Decimal("0"), base_credit=Decimal("400")),
    ])
    c["db"].commit()

    payload = general_ledger.YearEndCloseInput(
        start_date=start_date, end_date=end_date, period_id=c["period"].id)
    prepared = general_ledger.prepare_year_end_close(
        c["company"].id, payload, c["approver"], c["db"])
    assert prepared["status"] == "draft"
    close_lines = c["db"].scalars(select(JournalLine).where(
        JournalLine.entry_id == prepared["id"])).all()
    retained = c["db"].scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == c["company"].id,
        LedgerAccount.system_key == "retained_earnings"))
    assert retained is not None
    retained_line = next(line for line in close_lines if line.account_id == retained.id)
    assert Decimal(str(retained_line.credit)) == Decimal("600.0000")
    assert sum(Decimal(str(line.debit)) for line in close_lines) == Decimal("1000.0000")
    assert sum(Decimal(str(line.credit)) for line in close_lines) == Decimal("1000.0000")

    with pytest.raises(HTTPException) as exc:
        general_ledger.finalize_year_end(c["company"].id, payload, c["approver"], c["db"])
    assert exc.value.status_code == 409

    posted = general_ledger.post_entry(
        c["company"].id, prepared["id"], c["approver"], c["db"])
    assert posted["status"] == "posted"
    result = general_ledger.finalize_year_end(
        c["company"].id, payload, c["approver"], c["db"])
    assert result["closed_periods"] == 1
    assert c["db"].get(FiscalPeriod, c["period"].id).status == "closed"
