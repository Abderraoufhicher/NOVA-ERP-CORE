from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4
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
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.bank_models import BankAccount, BankStatement
from app.procurement.accounts_models import ChequeRequest
from app.procurement import general_ledger, opening_balances


@pytest.fixture
def finance_context(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db=Session(engine,expire_on_commit=False)
    user=User(phone="+971500000201",full_name="Finance Creator",hashed_password="test",role="client")
    approver=User(phone="+971500000202",full_name="Finance Approver",hashed_password="test",role="client")
    company=Company(name="Finance Controls Test",country="AE",currency="AED")
    db.add_all([user,approver,company]);db.flush()
    member=CompanyMembership(company_id=company.id,user_id=user.id,role="company_admin",is_active=True)
    approver_member=CompanyMembership(company_id=company.id,user_id=approver.id,role="company_admin",is_active=True)
    db.add_all([member,approver_member]);db.flush()
    period=FiscalPeriod(company_id=company.id,name="FY2025",start_date=date(2025,1,1),end_date=date(2025,12,31),status="open")
    accounts={
      "cash":LedgerAccount(company_id=company.id,code="1000",name="Cash",account_type="asset",normal_balance="debit",system_key="cash",is_active=True),
      "equity":LedgerAccount(company_id=company.id,code="3000",name="Owner equity",account_type="equity",normal_balance="credit",system_key="equity",is_active=True),
      "revenue":LedgerAccount(company_id=company.id,code="4000",name="Sales",account_type="revenue",normal_balance="credit",system_key="sales",is_active=True),
      "expense":LedgerAccount(company_id=company.id,code="6000",name="Operating expense",account_type="expense",normal_balance="debit",system_key="operating_expenses",is_active=True),
      "receivable":LedgerAccount(company_id=company.id,code="1100",name="Receivables",account_type="asset",normal_balance="debit",system_key="accounts_receivable",is_active=True),
      "accrual":LedgerAccount(company_id=company.id,code="2200",name="Accrued expenses",account_type="liability",normal_balance="credit",system_key="accruals",is_active=True),
      "tax":LedgerAccount(company_id=company.id,code="2100",name="Tax payable",account_type="liability",normal_balance="credit",system_key="tax_payable",is_active=True),
      "vat":LedgerAccount(company_id=company.id,code="1400",name="Input VAT",account_type="asset",normal_balance="debit",system_key="vat_input",is_active=True),
    }
    db.add(period);db.add_all(accounts.values());db.commit()
    def member_lookup(session,company_id,actor,write=False):
        return session.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id==company_id,
            CompanyMembership.user_id==actor.id,
            CompanyMembership.is_active.is_(True)))
    monkeypatch.setattr(general_ledger,"require_company_access",member_lookup)
    monkeypatch.setattr(opening_balances,"require_company_access",member_lookup)
    yield {"db":db,"user":user,"approver":approver,"company":company,"member":member,
        "period":period,"accounts":accounts}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def add_posted_journal(c,description,lines,entry_date=date(2025,6,30)):
    db=c["db"];company=c["company"];period=c["period"];user=c["user"];entry_id=str(uuid4())
    row=JournalEntry(id=entry_id,company_id=company.id,period_id=period.id,
        entry_number="TEST-"+entry_id[:8],entry_date=entry_date,description=description,
        currency="AED",base_currency="AED",exchange_rate=Decimal("1"),status="posted",
        reference_type=None,reference_id=None,idempotency_key=None,request_hash="a"*64,
        created_by=user.id,posted_by=user.id,posted_at=datetime.now(timezone.utc))
    db.add(row);db.flush()
    for account,debit,credit in lines:
        db.add(JournalLine(company_id=company.id,entry_id=row.id,account_id=account.id,
            description=description,debit=Decimal(debit),credit=Decimal(credit),
            base_debit=Decimal(debit),base_credit=Decimal(credit)))
    db.commit()
    return row


def test_opening_batch_requires_second_approver_and_posts_controlled_journal(finance_context):
    c=finance_context
    batch=opening_balances.create_opening_batch(c["company"].id,
        opening_balances.OpeningBatchInput(batch_number="OB-2025",opening_date=date(2025,1,1),currency="AED",
            lines=[opening_balances.OpeningLineInput(account_id=c["accounts"]["cash"].id,debit=Decimal("1000")),
                opening_balances.OpeningLineInput(account_id=c["accounts"]["equity"].id,credit=Decimal("1000"))]),
        c["user"],c["db"])
    assert batch["status"]=="draft"
    with pytest.raises(HTTPException) as self_approval:
        opening_balances.approve_opening_batch(c["company"].id,batch["id"],c["user"],c["db"])
    assert self_approval.value.status_code==409
    approved=opening_balances.approve_opening_batch(c["company"].id,batch["id"],c["approver"],c["db"])
    assert approved["status"]=="approved"
    prepared=opening_balances.prepare_opening_journal(c["company"].id,batch["id"],
        opening_balances.PrepareInput(period_id=c["period"].id),c["approver"],c["db"])
    posted=general_ledger.post_entry(c["company"].id,prepared["journal_entry_id"],c["approver"],c["db"])
    assert posted["status"]=="posted"
    source=c["db"].get(opening_balances.OpeningBalanceBatch,batch["id"]);c["db"].refresh(source)
    assert source.status=="posted"
    lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==posted["id"])).all()
    assert sum(Decimal(str(x.debit)) for x in lines)==sum(Decimal(str(x.credit)) for x in lines)==Decimal("1000.0000")
    with pytest.raises(HTTPException) as duplicate:
        opening_balances.create_opening_batch(c["company"].id,
            opening_balances.OpeningBatchInput(batch_number="OB-2025-2",opening_date=date(2025,2,1),currency="AED",
                lines=[opening_balances.OpeningLineInput(account_id=c["accounts"]["cash"].id,debit=Decimal("1")),
                    opening_balances.OpeningLineInput(account_id=c["accounts"]["equity"].id,credit=Decimal("1"))]),
            c["user"],c["db"])
    assert duplicate.value.status_code==409


def test_opening_batch_rejects_subledger_accounts(finance_context):
    c=finance_context
    inventory=LedgerAccount(company_id=c["company"].id,code="1200",name="Inventory",
        account_type="asset",normal_balance="debit",system_key="inventory",is_active=True)
    c["db"].add(inventory);c["db"].commit()
    with pytest.raises(HTTPException) as exc:
        opening_balances.create_opening_batch(c["company"].id,
            opening_balances.OpeningBatchInput(batch_number="OB-BAD",opening_date=date(2025,1,1),currency="AED",
                lines=[opening_balances.OpeningLineInput(account_id=inventory.id,debit=Decimal("100")),
                    opening_balances.OpeningLineInput(account_id=c["accounts"]["equity"].id,credit=Decimal("100"))]),
            c["user"],c["db"])
    assert exc.value.status_code==422


def test_year_end_close_balances_pnl_and_closes_period(finance_context):
    c=finance_context;a=c["accounts"]
    add_posted_journal(c,"Sales",[(a["receivable"],"1100","0"),(a["revenue"],"0","1000"),(a["tax"],"0","100")])
    add_posted_journal(c,"Operating costs",[(a["expense"],"600","0"),(a["vat"],"40","0"),(a["accrual"],"0","640")])
    tax=general_ledger.tax_summary(c["company"].id,date(2025,1,1),date(2025,12,31),c["user"],c["db"])
    assert tax["output_tax_payable"]=="100.0000"
    assert tax["input_tax_recoverable"]=="40.0000"
    assert tax["net_tax_position"]=="60.0000"
    payload=general_ledger.YearEndCloseInput(start_date=date(2025,1,1),end_date=date(2025,12,31),period_id=c["period"].id)
    closing=general_ledger.prepare_year_end_close(c["company"].id,payload,c["user"],c["db"])
    assert closing["status"]=="draft"
    assert closing["net_income"]=="400.0000"
    assert closing["total_debit"]==closing["total_credit"]==Decimal("1000.0000")
    late_id=str(uuid4())
    late=JournalEntry(id=late_id,company_id=c["company"].id,period_id=c["period"].id,
        entry_number="LATE-"+late_id[:8],entry_date=date(2025,11,1),description="Late posting attempt",
        currency="AED",base_currency="AED",exchange_rate=Decimal("1"),status="draft",
        reference_type=None,reference_id=None,idempotency_key=None,request_hash="b"*64,created_by=c["user"].id)
    c["db"].add(late);c["db"].flush()
    c["db"].add_all([
        JournalLine(company_id=c["company"].id,entry_id=late.id,account_id=a["expense"].id,description="Late debit",debit=Decimal("1"),credit=Decimal("0"),base_debit=Decimal("1"),base_credit=Decimal("0")),
        JournalLine(company_id=c["company"].id,entry_id=late.id,account_id=a["accrual"].id,description="Late credit",debit=Decimal("0"),credit=Decimal("1"),base_debit=Decimal("0"),base_credit=Decimal("1")),
    ])
    c["db"].commit()
    with pytest.raises(HTTPException) as late_post:
        general_ledger.post_entry(c["company"].id,late.id,c["user"],c["db"])
    assert late_post.value.status_code==409
    c["db"].delete(late);c["db"].commit()
    posted=general_ledger.post_entry(c["company"].id,closing["id"],c["user"],c["db"])
    assert posted["status"]=="posted"
    with pytest.raises(HTTPException) as reverse:
        general_ledger.reverse_entry(c["company"].id,closing["id"],
            general_ledger.ReverseEntryInput(period_id=c["period"].id,entry_date=date(2025,12,31)),c["user"],c["db"])
    assert reverse.value.status_code==409
    finalized=general_ledger.finalize_year_end(c["company"].id,payload,c["user"],c["db"])
    assert finalized["closed_periods"]==1
    c["db"].refresh(c["period"])
    assert c["period"].status=="closed"


def test_open_bank_statement_spanning_period_boundary_blocks_close(finance_context):
    c=finance_context
    account=BankAccount(company_id=c["company"].id,account_code="BANK-CLOSE",
        bank_name="Close Guard Bank",display_name="Statement spanning year end",
        currency="AED",ledger_account_id=c["accounts"]["cash"].id,status="active")
    c["db"].add(account);c["db"].flush()
    spanning=BankStatement(company_id=c["company"].id,bank_account_id=account.id,
        statement_number="ST-SPAN",period_start=date(2025,12,20),period_end=date(2026,1,20),
        opening_balance=Decimal("100"),closing_balance=Decimal("150"),status="open")
    outside=BankStatement(company_id=c["company"].id,bank_account_id=account.id,
        statement_number="ST-AFTER",period_start=date(2026,2,1),period_end=date(2026,2,28),
        opening_balance=Decimal("150"),closing_balance=Decimal("150"),status="open")
    c["db"].add_all([spanning,outside]);c["db"].commit()

    assert general_ledger._count_open_bank_statements(
        c["db"],c["company"].id,date(2025,1,1),date(2025,12,31))==1


def test_supplier_invoice_reversal_rejects_active_cheque_request(finance_context, monkeypatch):
    c = finance_context
    invoice_id = str(uuid4())
    original = SimpleNamespace(
        id="supplier-invoice-journal",
        status="posted",
        entry_date=date(2025, 6, 30),
        reference_type="supplier_invoice",
        reference_id=invoice_id,
    )

    class FakeDB:
        def scalar(self, query):
            entity = query.column_descriptions[0]["entity"]
            if entity is JournalEntry:
                return original
            if entity is ChequeRequest:
                return "approved"
            return None

    monkeypatch.setattr(general_ledger, "_member", lambda *args, **kwargs: None)
    with pytest.raises(HTTPException) as exc:
        general_ledger.reverse_entry(
            c["company"].id,
            original.id,
            general_ledger.ReverseEntryInput(
                period_id=c["period"].id,
                entry_date=date(2025, 7, 1),
            ),
            c["user"],
            FakeDB(),
        )

    assert exc.value.status_code == 409
    assert "active cheque request" in exc.value.detail.lower()
