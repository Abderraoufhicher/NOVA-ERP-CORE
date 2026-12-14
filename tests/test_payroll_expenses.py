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
from app.procurement.models import Company, CompanyMembership
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.payroll_models import PayrollCompensation, PayrollRun, ExpenseClaim
from app.procurement import payroll, general_ledger


@pytest.fixture
def people_finance_context(monkeypatch):
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db=Session(engine,expire_on_commit=False)
    hr_user=User(phone="+971500000101",full_name="HR Manager",hashed_password="test",role="client")
    admin_user=User(phone="+971500000102",full_name="Company Admin",hashed_password="test",role="client")
    employee_user=User(phone="+971500000103",full_name="Test Employee",hashed_password="test",role="client")
    company=Company(name="People Finance Test",country="AE",currency="AED")
    db.add_all([hr_user,admin_user,employee_user,company]);db.flush()
    hr=CompanyMembership(company_id=company.id,user_id=hr_user.id,role="hr_manager",is_active=True)
    admin=CompanyMembership(company_id=company.id,user_id=admin_user.id,role="company_admin",is_active=True)
    employee=CompanyMembership(company_id=company.id,user_id=employee_user.id,role="requester",is_active=True)
    db.add_all([hr,admin,employee]);db.flush()
    today=date.today()
    period=FiscalPeriod(company_id=company.id,name="People Finance Period",
        start_date=today-timedelta(days=30),end_date=today+timedelta(days=30),status="open")
    expense=LedgerAccount(company_id=company.id,code="6100",name="Travel expense",
        account_type="expense",normal_balance="debit",system_key=None,is_active=True)
    db.add_all([period,expense]);db.commit()
    def member_lookup(session,company_id,user,write=False):
        return session.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id==company_id,CompanyMembership.user_id==user.id,
            CompanyMembership.is_active.is_(True)))
    monkeypatch.setattr(payroll,"require_company_access",member_lookup)
    monkeypatch.setattr(general_ledger,"require_company_access",lambda *args,**kwargs:SimpleNamespace(role="company_admin"))
    yield {"db":db,"company":company,"hr":hr_user,"admin":admin_user,"employee":employee_user,
           "hr_member":hr,"admin_member":admin,"employee_member":employee,"period":period,"expense":expense}
    db.close();Base.metadata.drop_all(engine);engine.dispose()


def test_payroll_run_snapshots_compensation_and_posts_accrual_journal(people_finance_context):
    c=people_finance_context;today=date.today()
    payroll.upsert_compensation(c["company"].id,payroll.CompensationInput(
        membership_id=c["employee_member"].id,currency="AED",base_salary=Decimal("5000"),
        allowances=Decimal("500"),fixed_deductions=Decimal("300"),effective_from=today-timedelta(days=90)),
        c["hr"],c["db"])
    run=payroll.create_payroll_run(c["company"].id,payroll.PayrollRunInput(
        run_number="PAY-TEST-001",period_start=today-timedelta(days=1),
        period_end=today,pay_date=today),c["hr"],c["db"])
    assert run["gross_total"]=="5500.0000"
    assert run["deductions_total"]=="300.0000"
    assert run["net_total"]=="5200.0000"
    approved=payroll.approve_payroll_run(c["company"].id,run["id"],c["admin"],c["db"])
    assert approved["status"]=="approved"
    prepared=payroll.prepare_payroll_journal(c["company"].id,run["id"],
        payroll.PrepareJournal(period_id=c["period"].id),c["admin"],c["db"])
    assert prepared["journal_status"]=="draft"
    posted=general_ledger.post_entry(c["company"].id,prepared["journal_entry_id"],c["admin"],c["db"])
    assert posted["status"]=="posted"
    source=c["db"].get(PayrollRun,run["id"]);c["db"].refresh(source)
    assert source.status=="posted"
    lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==posted["id"])).all()
    assert sum(Decimal(str(x.debit)) for x in lines)==Decimal("5500.0000")
    assert sum(Decimal(str(x.credit)) for x in lines)==Decimal("5500.0000")


def test_expense_claim_requires_separate_approval_and_posts_to_gl(people_finance_context):
    c=people_finance_context;today=date.today()
    claim=payroll.create_expense_claim(c["company"].id,payroll.ExpenseClaimInput(
        claim_number="EXP-TEST-001",expense_date=today,category="Travel",
        description="Taxi to supplier site",vendor_name="Taxi",receipt_reference="R-1",
        currency="AED",amount=Decimal("100"),tax_amount=Decimal("5")),
        c["employee"],c["db"])
    with pytest.raises(HTTPException) as self_approval:
        payroll.decide_expense_claim(c["company"].id,claim["id"],payroll.ExpenseApproval(
            decision="approve",expense_account_id=c["expense"].id),c["employee"],c["db"])
    assert self_approval.value.status_code==403
    approved=payroll.decide_expense_claim(c["company"].id,claim["id"],payroll.ExpenseApproval(
        decision="approve",expense_account_id=c["expense"].id),c["admin"],c["db"])
    assert approved["status"]=="approved"
    prepared=payroll.prepare_expense_journal(c["company"].id,claim["id"],
        payroll.PrepareJournal(period_id=c["period"].id),c["admin"],c["db"])
    posted=general_ledger.post_entry(c["company"].id,prepared["journal_entry_id"],c["admin"],c["db"])
    assert posted["status"]=="posted"
    source=c["db"].get(ExpenseClaim,claim["id"]);c["db"].refresh(source)
    assert source.status=="posted"
    lines=c["db"].scalars(select(JournalLine).where(JournalLine.entry_id==posted["id"])).all()
    assert sum(Decimal(str(x.debit)) for x in lines)==Decimal("105.0000")
    assert sum(Decimal(str(x.credit)) for x in lines)==Decimal("105.0000")


def test_payroll_compensation_and_claims_are_company_scoped(people_finance_context):
    c=people_finance_context
    with pytest.raises(HTTPException) as exc:
        payroll.upsert_compensation(c["company"].id,payroll.CompensationInput(
            membership_id="not-a-member",currency="AED",base_salary=Decimal("1"),
            effective_from=date.today()),c["hr"],c["db"])
    assert exc.value.status_code==404
