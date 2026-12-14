"""Payroll and employee expense workflows with controlled GL draft posting."""
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.quotations import require_company_access
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.payroll_models import PayrollCompensation, PayrollRun, PayrollRunLine, ExpenseClaim
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_permission

router = APIRouter(prefix="/procurement/companies/{company_id}/people-finance", tags=["Payroll & Employee Expenses"])
Q4 = Decimal("0.0001")
PAYROLL_ROLES = ("company_admin", "hr_manager", "accounts_manager")
FINANCE_ROLES = ("company_admin", "hr_manager", "accounts_manager", "accounts_clerk")
APPROVER_ROLES = ("company_admin", "hr_manager", "accounts_manager")
EXPENSE_APPROVER_ROLES = ("company_admin", "accounts_manager")
POSTER_ROLES = ("company_admin", "accounts_manager")

SYSTEM_ACCOUNTS = {
    "payroll_expense": ("6200", "Salaries and wages", "expense", "debit"),
    "payroll_payable": ("2300", "Payroll payable", "liability", "credit"),
    "payroll_deductions_payable": ("2320", "Payroll deductions payable", "liability", "credit"),
    "employee_reimbursements_payable": ("2310", "Employee reimbursements payable", "liability", "credit"),
    "vat_input": ("1400", "Input VAT recoverable", "asset", "debit"),
}


def _member(db, company_id, user):
    member = require_company_access(db, company_id, user, write=False)
    return member


def _company_currency(db, company_id):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    currency = str(company.currency or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(409, "Set a valid company base currency before payroll or expense accounting")
    return currency


def _require(member, roles, message="You do not have permission for this action"):
    if member.role not in roles and not has_company_module_permission(member, "payroll"):
        raise HTTPException(403, message)


def _system_account(db, company_id, key):
    row = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.system_key == key
    ).with_for_update())
    if row:
        if not row.is_active:
            raise HTTPException(409, f"The mapped {key} account is inactive")
        return row
    code, name, kind, normal = SYSTEM_ACCOUNTS[key]
    existing = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.code == code
    ).with_for_update())
    if existing:
        if existing.account_type != kind or existing.normal_balance != normal or not existing.is_active:
            raise HTTPException(409, f"Default account code {code} conflicts with the required {key} mapping")
        if existing.system_key not in (None, key):
            raise HTTPException(409, f"Default account code {code} is assigned to another system mapping")
        existing.system_key = key
        return existing
    row = LedgerAccount(company_id=company_id, code=code, name=name,
        account_type=kind, normal_balance=normal, system_key=key, is_active=True)
    db.add(row)
    db.flush()
    return row


def _period(db, company_id, period_id, entry_date):
    row = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == period_id
    ).with_for_update())
    if row is None or row.status != "open" or not (row.start_date <= entry_date <= row.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the transaction date")
    return row


def _journal(db, company_id, user, period, entry_date, description, reference_type, reference_id, lines):
    entry_id = str(uuid4())
    canonical = {"company_id":company_id,"entry_date":entry_date.isoformat(),
        "reference_type":reference_type,"reference_id":reference_id,
        "lines":[{"account_id":a.id,"debit":str(d),"credit":str(c)} for a,d,c in lines]}
    request_hash = sha256(json.dumps(canonical,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == reference_type,
        JournalEntry.reference_id == reference_id,
    ).with_for_update())
    if existing:
        return existing
    total_debit=sum((d for _,d,_ in lines),Decimal("0"))
    total_credit=sum((c for _,_,c in lines),Decimal("0"))
    if total_debit <= 0 or total_debit != total_credit:
        raise HTTPException(422,"The generated journal is not balanced")
    row=JournalEntry(id=entry_id,company_id=company_id,period_id=period.id,
        entry_number=f"JE-{entry_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=entry_date,description=description[:500],
        currency=_company_currency(db,company_id),base_currency=_company_currency(db,company_id),
        exchange_rate=Decimal("1"),status="draft",reference_type=reference_type,
        reference_id=reference_id,idempotency_key=f"{reference_type}:{reference_id}",
        request_hash=request_hash,created_by=user.id)
    db.add(row)
    db.flush()
    for account,debit,credit in lines:
        db.add(JournalLine(company_id=company_id,entry_id=row.id,account_id=account.id,
            description=description[:300],debit=debit,credit=credit,
            base_debit=debit,base_credit=credit))
    return row


def _run_out(db, row):
    lines=db.scalars(select(PayrollRunLine).where(
        PayrollRunLine.company_id==row.company_id,PayrollRunLine.run_id==row.id
    ).order_by(PayrollRunLine.employee_name)).all()
    return {"id":row.id,"run_number":row.run_number,"period_start":row.period_start,
        "period_end":row.period_end,"pay_date":row.pay_date,"currency":row.currency,
        "gross_total":str(row.gross_total),"deductions_total":str(row.deductions_total),
        "net_total":str(row.net_total),"status":row.status,"journal_entry_id":row.journal_entry_id,
        "lines":[{"membership_id":x.membership_id,"employee_name":x.employee_name,
            "department":x.department,"base_salary":str(x.base_salary),
            "allowances":str(x.allowances),"deductions":str(x.deductions),
            "net_amount":str(x.net_amount)} for x in lines]}


def _claim_out(row):
    return {"id":row.id,"membership_id":row.membership_id,"claim_number":row.claim_number,
        "expense_date":row.expense_date,"category":row.category,"description":row.description,
        "vendor_name":row.vendor_name,"receipt_reference":row.receipt_reference,
        "currency":row.currency,"amount":str(row.amount),"tax_amount":str(row.tax_amount),
        "total_amount":str(row.total_amount),"expense_account_id":row.expense_account_id,
        "status":row.status,"journal_entry_id":row.journal_entry_id,
        "submitted_by":row.submitted_by,"approved_by":row.approved_by}


class CompensationInput(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    membership_id:str=Field(min_length=1,max_length=36)
    currency:str=Field(min_length=3,max_length=3,pattern=r"^[A-Za-z]{3}$")
    base_salary:Decimal=Field(ge=0,max_digits=18,decimal_places=4)
    allowances:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)
    fixed_deductions:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)
    effective_from:date


class PayrollRunInput(BaseModel):
    run_number:str=Field(min_length=2,max_length=60)
    period_start:date
    period_end:date
    pay_date:date


class ExpenseClaimInput(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    claim_number:str=Field(min_length=2,max_length=60)
    expense_date:date
    category:str=Field(min_length=2,max_length=100)
    description:str=Field(min_length=3,max_length=2000)
    vendor_name:str|None=Field(default=None,max_length=160)
    receipt_reference:str|None=Field(default=None,max_length=100)
    currency:str=Field(min_length=3,max_length=3)
    amount:Decimal=Field(gt=0,max_digits=18,decimal_places=4)
    tax_amount:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)


class ExpenseApproval(BaseModel):
    expense_account_id:str|None=None
    decision:str=Field(pattern=r"^(approve|reject)$")
    note:str|None=Field(default=None,max_length=1000)


class PrepareJournal(BaseModel):
    period_id:str


@router.get("/compensations")
def list_compensations(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,PAYROLL_ROLES)
    rows=db.scalars(select(PayrollCompensation).where(
        PayrollCompensation.company_id==company_id
    ).order_by(PayrollCompensation.membership_id)).all()
    result=[]
    for x in rows:
        m=db.scalar(select(CompanyMembership).where(CompanyMembership.company_id==company_id,CompanyMembership.id==x.membership_id))
        person=db.get(User,m.user_id) if m else None
        result.append({"id":x.id,"membership_id":x.membership_id,"employee_name":person.full_name if person else None,
            "currency":x.currency,"base_salary":str(x.base_salary),"allowances":str(x.allowances),
            "fixed_deductions":str(x.fixed_deductions),"effective_from":x.effective_from})
    return result


@router.post("/compensations",status_code=201)
def upsert_compensation(company_id:str,payload:CompensationInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,("company_admin","hr_manager"))
    currency=_company_currency(db,company_id)
    if payload.currency.upper()!=currency:
        raise HTTPException(422,"Payroll compensation must use the company base currency")
    employee=db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id==company_id,CompanyMembership.id==payload.membership_id,
        CompanyMembership.is_active.is_(True),
    ).with_for_update())
    if employee is None: raise HTTPException(404,"Active employee membership not found in this company")
    if payload.base_salary+payload.allowances < payload.fixed_deductions:
        raise HTTPException(422,"Payroll deductions cannot exceed gross compensation")
    row=db.scalar(select(PayrollCompensation).where(
        PayrollCompensation.company_id==company_id,PayrollCompensation.membership_id==employee.id
    ).with_for_update())
    if row is None:
        row=PayrollCompensation(company_id=company_id,membership_id=employee.id,updated_by=user.id,**payload.model_dump(exclude={"membership_id","currency","base_salary","allowances","fixed_deductions"}))
        row.currency=currency;row.base_salary=payload.base_salary;row.allowances=payload.allowances;row.fixed_deductions=payload.fixed_deductions
        db.add(row)
    else:
        row.currency=currency;row.base_salary=payload.base_salary;row.allowances=payload.allowances
        row.fixed_deductions=payload.fixed_deductions;row.effective_from=payload.effective_from;row.updated_by=user.id
    db.commit();db.refresh(row)
    return {"id":row.id,"membership_id":row.membership_id,"currency":row.currency,
        "base_salary":str(row.base_salary),"allowances":str(row.allowances),
        "fixed_deductions":str(row.fixed_deductions),"effective_from":row.effective_from}


@router.get("/payroll-runs")
def list_payroll_runs(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,PAYROLL_ROLES)
    rows=db.scalars(select(PayrollRun).where(PayrollRun.company_id==company_id).order_by(PayrollRun.period_start.desc())).all()
    return [_run_out(db,x) for x in rows]


@router.post("/payroll-runs",status_code=201)
def create_payroll_run(company_id:str,payload:PayrollRunInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,("company_admin","hr_manager"))
    currency=_company_currency(db,company_id)
    if payload.period_end<payload.period_start or not(payload.period_start<=payload.pay_date<=payload.period_end):
        raise HTTPException(422,"Payroll period must be valid and contain the pay date")
    existing=db.scalar(select(PayrollRun.id).where(
        PayrollRun.company_id==company_id,PayrollRun.period_start==payload.period_start,
        PayrollRun.period_end==payload.period_end,
    ))
    if existing: raise HTTPException(409,"A payroll run already exists for this period")
    compensations=db.scalars(select(PayrollCompensation).join(CompanyMembership,
        (CompanyMembership.company_id==PayrollCompensation.company_id)&(CompanyMembership.id==PayrollCompensation.membership_id)
    ).where(
        PayrollCompensation.company_id==company_id,CompanyMembership.is_active.is_(True),
        PayrollCompensation.currency==currency,PayrollCompensation.effective_from<=payload.period_start,
    ).order_by(PayrollCompensation.membership_id).with_for_update()).all()
    if not compensations: raise HTTPException(422,"No active employee compensation is configured for this payroll period")
    run=PayrollRun(company_id=company_id,run_number=payload.run_number.strip(),
        period_start=payload.period_start,period_end=payload.period_end,pay_date=payload.pay_date,
        currency=currency,status="draft",created_by=user.id)
    gross_total=Decimal("0");deductions_total=Decimal("0");net_total=Decimal("0")
    db.add(run);db.flush()
    for comp in compensations:
        membership=db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id==company_id,CompanyMembership.id==comp.membership_id
        ))
        person=db.get(User,membership.user_id) if membership else None
        profile=db.scalar(select(EmployeeProfile).where(
            EmployeeProfile.company_id==company_id,EmployeeProfile.membership_id==comp.membership_id
        ))
        salary=Decimal(str(comp.base_salary));allow=Decimal(str(comp.allowances));ded=Decimal(str(comp.fixed_deductions))
        gross=(salary+allow).quantize(Q4,rounding=ROUND_HALF_UP);net=(gross-ded).quantize(Q4,rounding=ROUND_HALF_UP)
        if net<0: raise HTTPException(422,"A payroll line has deductions greater than gross compensation")
        gross_total+=gross;deductions_total+=ded;net_total+=net
        db.add(PayrollRunLine(company_id=company_id,run_id=run.id,membership_id=comp.membership_id,
            employee_name=(person.full_name if person else "Employee")[:200],
            department=profile.department if profile else None,base_salary=salary,
            allowances=allow,deductions=ded,net_amount=net))
    run.gross_total=gross_total;run.deductions_total=deductions_total;run.net_total=net_total
    try:
        db.commit();db.refresh(run)
    except IntegrityError:
        db.rollback();raise HTTPException(409,"Payroll run number or period already exists")
    return _run_out(db,run)


@router.post("/payroll-runs/{run_id}/approve")
def approve_payroll_run(company_id:str,run_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,("company_admin","hr_manager"))
    row=db.scalar(select(PayrollRun).where(PayrollRun.company_id==company_id,PayrollRun.id==run_id).with_for_update())
    if row is None: raise HTTPException(404,"Payroll run not found")
    if row.status=="approved": return _run_out(db,row)
    if row.status!="draft": raise HTTPException(409,"Only draft payroll runs can be approved")
    if row.created_by==user.id: raise HTTPException(409,"A different authorized manager must approve this payroll run")
    if not row.net_total and row.gross_total: raise HTTPException(409,"Payroll net total is invalid")
    row.status="approved";row.approved_by=user.id;row.approved_at=datetime.now(timezone.utc)
    db.commit();db.refresh(row);return _run_out(db,row)


@router.post("/payroll-runs/{run_id}/prepare-journal",status_code=201)
def prepare_payroll_journal(company_id:str,run_id:str,payload:PrepareJournal,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,POSTER_ROLES)
    row=db.scalar(select(PayrollRun).where(PayrollRun.company_id==company_id,PayrollRun.id==run_id).with_for_update())
    if row is None: raise HTTPException(404,"Payroll run not found")
    if row.status=="pending_post" and row.journal_entry_id:
        return {"payroll_run":_run_out(db,row),"journal_entry_id":row.journal_entry_id}
    if row.status!="approved": raise HTTPException(409,"Approve the payroll run before preparing its journal")
    period=_period(db,company_id,payload.period_id,row.pay_date)
    gross=Decimal(str(row.gross_total));net=Decimal(str(row.net_total));ded=Decimal(str(row.deductions_total))
    payroll_expense=_system_account(db,company_id,"payroll_expense")
    payroll_payable=_system_account(db,company_id,"payroll_payable")
    lines=[(payroll_expense,gross,Decimal("0")),(payroll_payable,Decimal("0"),net)]
    if ded>0:
        deductions=_system_account(db,company_id,"payroll_deductions_payable")
        lines.append((deductions,Decimal("0"),ded))
    journal=_journal(db,company_id,user,period,row.pay_date,
        f"Payroll {row.run_number} — {row.period_start} to {row.period_end}",
        "payroll_run",row.id,lines)
    row.status="pending_post";row.journal_entry_id=journal.id
    db.commit();db.refresh(row)
    return {"payroll_run":_run_out(db,row),"journal_entry_id":journal.id,"journal_status":journal.status}


@router.get("/expense-claims")
def list_expense_claims(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user)
    stmt=select(ExpenseClaim).where(ExpenseClaim.company_id==company_id)
    if member.role not in FINANCE_ROLES and not has_company_module_permission(member, "payroll"):
        stmt=stmt.where(ExpenseClaim.membership_id==member.id)
    rows=db.scalars(stmt.order_by(ExpenseClaim.expense_date.desc(),ExpenseClaim.created_at.desc()).limit(250)).all()
    return [_claim_out(x) for x in rows]


@router.post("/expense-claims",status_code=201)
def create_expense_claim(company_id:str,payload:ExpenseClaimInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);currency=_company_currency(db,company_id)
    if payload.currency.upper()!=currency: raise HTTPException(422,"Expense claims must use the company base currency in this release")
    amount=payload.amount.quantize(Q4,rounding=ROUND_HALF_UP);tax=payload.tax_amount.quantize(Q4,rounding=ROUND_HALF_UP)
    total=amount+tax
    row=ExpenseClaim(company_id=company_id,membership_id=member.id,claim_number=payload.claim_number.strip(),
        expense_date=payload.expense_date,category=payload.category.strip(),description=payload.description.strip(),
        vendor_name=payload.vendor_name,receipt_reference=payload.receipt_reference,currency=currency,
        amount=amount,tax_amount=tax,total_amount=total,status="submitted",submitted_by=user.id)
    db.add(row)
    try: db.commit();db.refresh(row)
    except IntegrityError: db.rollback();raise HTTPException(409,"Expense claim number already exists")
    return _claim_out(row)


@router.post("/expense-claims/{claim_id}/decision")
def decide_expense_claim(company_id:str,claim_id:str,payload:ExpenseApproval,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,EXPENSE_APPROVER_ROLES)
    row=db.scalar(select(ExpenseClaim).where(ExpenseClaim.company_id==company_id,ExpenseClaim.id==claim_id).with_for_update())
    if row is None: raise HTTPException(404,"Expense claim not found")
    if row.status!="submitted": raise HTTPException(409,"Only submitted expense claims can be approved or rejected")
    if row.submitted_by==user.id: raise HTTPException(409,"A different authorized manager must review this expense claim")
    if payload.decision=="reject":
        row.status="rejected";row.approved_by=user.id;row.approved_at=datetime.now(timezone.utc)
    else:
        if not payload.expense_account_id:
            raise HTTPException(422,"Choose an expense account before approving this claim")
        account=db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id==company_id,LedgerAccount.id==payload.expense_account_id,
            LedgerAccount.is_active.is_(True),LedgerAccount.account_type=="expense",
        ))
        if account is None: raise HTTPException(422,"Select an active expense account from this company")
        row.expense_account_id=account.id;row.status="approved"
        row.approved_by=user.id;row.approved_at=datetime.now(timezone.utc)
    db.commit();db.refresh(row);return _claim_out(row)


@router.post("/expense-claims/{claim_id}/prepare-journal",status_code=201)
def prepare_expense_journal(company_id:str,claim_id:str,payload:PrepareJournal,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user);_require(member,POSTER_ROLES)
    row=db.scalar(select(ExpenseClaim).where(ExpenseClaim.company_id==company_id,ExpenseClaim.id==claim_id).with_for_update())
    if row is None: raise HTTPException(404,"Expense claim not found")
    if row.status=="pending_post" and row.journal_entry_id:
        return {"expense_claim":_claim_out(row),"journal_entry_id":row.journal_entry_id}
    if row.status!="approved" or not row.expense_account_id: raise HTTPException(409,"Approve and code the expense claim before preparing its journal")
    period=_period(db,company_id,payload.period_id,row.expense_date)
    expense=db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id==company_id,LedgerAccount.id==row.expense_account_id,
        LedgerAccount.is_active.is_(True),LedgerAccount.account_type=="expense",
    ))
    if expense is None: raise HTTPException(409,"The approved expense account is no longer active")
    payable=_system_account(db,company_id,"employee_reimbursements_payable")
    total=Decimal(str(row.total_amount))
    # Until company tax treatment is configured, book the gross claim to its
    # approved expense category rather than assuming input-tax recoverability.
    lines=[(expense,total,Decimal("0")),(payable,Decimal("0"),total)]
    journal=_journal(db,company_id,user,period,row.expense_date,
        f"Employee expense {row.claim_number} — {row.category}","expense_claim",row.id,lines)
    row.status="pending_post";row.journal_entry_id=journal.id
    db.commit();db.refresh(row)
    return {"expense_claim":_claim_out(row),"journal_entry_id":journal.id,"journal_status":journal.status}


router.dependencies.append(Depends(require_company_module_access("payroll")))
