"""General-ledger opening balances; inventory quantities/costs remain in the inventory subledger."""
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.quotations import require_company_access
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.opening_balance_models import OpeningBalanceBatch, OpeningBalanceLine
from app.procurement.bank_models import BankAccount
from app.security import get_current_user

router=APIRouter(prefix="/procurement/companies/{company_id}/opening-balance-batches",tags=["Opening Balances"])
Q4=Decimal("0.0001")
READ_ROLES=("company_admin", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk")
WRITE_ROLES=("company_admin","finance_manager","accounts_manager")
BLOCKED_SYSTEM_KEYS={"inventory","accounts_receivable","accounts_payable","accruals",
    "payroll_payable","employee_reimbursements_payable","payroll_deductions_payable"}


def _member(db,company_id,user,write=False):
    member=require_company_access(db,company_id,user,write=False)
    if member.role not in (WRITE_ROLES if write else READ_ROLES):
        raise HTTPException(403,"You do not have permission to manage opening balances")
    return member


def _assert_opening_maker_checker(db, company_id, user, row):
    """Approver must differ from creator and last editor.

    Sole/small-operator waiver: if the active write-role roster contains
    nobody outside the maker set, a maker may approve (documented waiver so
    one-person finance teams are not deadlocked). An empty roster fails
    closed, preserving the pre-existing hard separation of duties.
    """
    makers = {row.created_by, getattr(row, "updated_by", None)} - {None}
    if user.id not in makers:
        return
    eligible = set(db.scalars(
        select(CompanyMembership.user_id)
        .join(User, User.id == CompanyMembership.user_id)
        .where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.is_active.is_(True),
            CompanyMembership.role.in_(WRITE_ROLES),
            User.is_active.is_(True),
        )
    ).all())
    if not eligible or (eligible - makers):
        raise HTTPException(409, "A different authorized user must approve the opening balance batch")


def _currency(db,company_id):
    company=db.get(Company,company_id)
    if company is None: raise HTTPException(404,"Company not found")
    value=str(company.currency or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", value): raise HTTPException(409,"Set a valid three-letter company base currency first")
    return value


class OpeningLineInput(BaseModel):
    account_id:str
    description:str|None=Field(default=None,max_length=300)
    debit:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)
    credit:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)


class OpeningBatchInput(BaseModel):
    batch_number:str=Field(min_length=2,max_length=60)
    opening_date:date
    currency:str=Field(min_length=3,max_length=3,pattern=r"^[A-Za-z]{3}$")
    exchange_rate:Decimal=Field(default=Decimal("1"),gt=0,max_digits=18,decimal_places=8)
    lines:list[OpeningLineInput]=Field(min_length=2,max_length=500)


class PrepareInput(BaseModel):
    period_id:str


class OpeningBatchVoid(BaseModel):
    reason:str=Field(min_length=5,max_length=500)


def _out(db,row):
    lines=db.scalars(select(OpeningBalanceLine).where(
        OpeningBalanceLine.company_id==row.company_id,
        OpeningBalanceLine.batch_id==row.id,
    ).order_by(OpeningBalanceLine.id)).all()
    return {"id":row.id,"batch_number":row.batch_number,"opening_date":row.opening_date,
        "currency":row.currency,"exchange_rate":str(row.exchange_rate),"total_debit":str(row.total_debit),
        "total_credit":str(row.total_credit),"status":row.status,
        "journal_entry_id":row.journal_entry_id,"created_by":row.created_by,"updated_by":getattr(row,"updated_by",None),"voided_by":row.voided_by,"voided_at":row.voided_at,"void_reason":row.void_reason,"lines":[{"account_id":x.account_id,
        "account_code":(db.get(LedgerAccount,x.account_id).code if db.get(LedgerAccount,x.account_id) else None),
        "account_name":(db.get(LedgerAccount,x.account_id).name if db.get(LedgerAccount,x.account_id) else None),
        "description":x.description,"debit":str(x.debit),"credit":str(x.credit)} for x in lines]}



@router.get("")
def list_opening_batches(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    _member(db,company_id,user)
    rows=db.scalars(select(OpeningBalanceBatch).where(
        OpeningBalanceBatch.company_id==company_id
    ).order_by(OpeningBalanceBatch.opening_date.desc(),OpeningBalanceBatch.created_at.desc()).limit(100)).all()
    return [_out(db,x) for x in rows]


@router.post("",status_code=201)
def create_opening_batch(company_id:str,payload:OpeningBatchInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    _member(db,company_id,user,write=True)
    company_lock=db.scalar(select(Company).where(Company.id==company_id).with_for_update())
    if company_lock is None: raise HTTPException(404,"Company not found")
    base_currency=_currency(db,company_id)
    currency=payload.currency.strip().upper()
    rate=payload.exchange_rate.quantize(Decimal("0.00000001"),rounding=ROUND_HALF_UP)
    if currency==base_currency and rate!=Decimal("1"):
        raise HTTPException(422,"Exchange rate must equal 1 for the company base currency")
    legacy_opening=db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id==company_id,JournalEntry.reference_type=="opening_balance"
    ).limit(1).with_for_update())
    if legacy_opening:
        raise HTTPException(409,"Legacy opening balances already exist; use the controlled correction workflow")
    existing_batch=db.scalar(select(OpeningBalanceBatch.id).where(
        OpeningBalanceBatch.company_id==company_id,
        OpeningBalanceBatch.currency==currency,
        OpeningBalanceBatch.status!="void",
    ).limit(1).with_for_update())
    if existing_batch:
        raise HTTPException(409,f"Opening balances for {currency} have already been initialized for this company")
    later_activity=db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id==company_id,
        JournalEntry.status=="posted",
        JournalEntry.entry_date>=payload.opening_date,
        JournalEntry.reference_type.is_distinct_from("opening_balance"),
        JournalEntry.reference_type.is_distinct_from("opening_balance_batch"),
    ).limit(1))
    if later_activity:
        raise HTTPException(409,"Opening balances must be initialized before posting transactions on or after the opening date")
    if len({x.account_id for x in payload.lines})!=len(payload.lines):
        raise HTTPException(422,"Each general-ledger account can appear only once in an opening batch")
    debit_total=Decimal("0");credit_total=Decimal("0");normalized=[]
    for item in payload.lines:
        debit=item.debit.quantize(Q4,rounding=ROUND_HALF_UP);credit=item.credit.quantize(Q4,rounding=ROUND_HALF_UP)
        if (debit>0)==(credit>0):
            raise HTTPException(422,"Each line must contain either a debit or a credit, not both or neither")
        account=db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id==company_id,LedgerAccount.id==item.account_id,
            LedgerAccount.is_active.is_(True),
        ))
        if account is None: raise HTTPException(404,"An opening balance account was not found in this company")
        if account.system_key in BLOCKED_SYSTEM_KEYS or account.code in {"1100","1200","2000","2200","2300","2310","2320"}:
            raise HTTPException(422,f"Account {account.code} is controlled by a subledger; use its dedicated opening balance workflow")
        linked_bank=db.scalar(select(BankAccount).where(
            BankAccount.company_id==company_id,BankAccount.ledger_account_id==account.id,
        ).limit(1))
        if linked_bank is not None and linked_bank.currency!=currency:
            raise HTTPException(422,f"Bank ledger {account.code} is linked to a {linked_bank.currency} bank account; create this opening batch in that currency")
        debit_total+=debit;credit_total+=credit
        normalized.append((account,item.description,debit,credit))
    if debit_total==0 and credit_total==0: raise HTTPException(422,"Opening balance batch cannot be zero")
    if debit_total != credit_total:
        raise HTTPException(422,"Opening balances must balance exactly. Add the correct equity or retained-earnings opening line; the system will not create an automatic balancing plug.")
    row=OpeningBalanceBatch(company_id=company_id,batch_number=payload.batch_number.strip(),
        opening_date=payload.opening_date,currency=currency,exchange_rate=rate,
        total_debit=debit_total,total_credit=credit_total,status="draft",created_by=user.id,updated_by=user.id,updated_at=datetime.now(timezone.utc))
    try:
        db.add(row);db.flush()
        for account,description,debit,credit in normalized:
            db.add(OpeningBalanceLine(company_id=company_id,batch_id=row.id,account_id=account.id,
                description=description,debit=debit,credit=credit))
        db.commit();db.refresh(row)
    except IntegrityError:
        db.rollback();raise HTTPException(409,"Opening batch number or currency/date already exists for this company")
    return _out(db,row)


@router.put("/{batch_id}")
def update_opening_batch(company_id:str,batch_id:str,payload:OpeningBatchInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    _member(db,company_id,user,write=True)
    company_lock=db.scalar(select(Company).where(Company.id==company_id).with_for_update())
    if company_lock is None: raise HTTPException(404,"Company not found")
    row=db.scalar(select(OpeningBalanceBatch).where(
        OpeningBalanceBatch.company_id==company_id,OpeningBalanceBatch.id==batch_id
    ).with_for_update())
    if row is None: raise HTTPException(404,"Opening balance batch not found")
    if row.status!="draft" or row.journal_entry_id:
        raise HTTPException(409,"Only a draft opening balance batch without a journal can be edited")
    base_currency=_currency(db,company_id)
    currency=payload.currency.strip().upper()
    rate=payload.exchange_rate.quantize(Decimal("0.00000001"),rounding=ROUND_HALF_UP)
    if currency==base_currency and rate!=Decimal("1"):
        raise HTTPException(422,"Exchange rate must equal 1 for the company base currency")
    existing_batch=db.scalar(select(OpeningBalanceBatch.id).where(
        OpeningBalanceBatch.company_id==company_id,OpeningBalanceBatch.currency==currency,
        OpeningBalanceBatch.id!=row.id,
        OpeningBalanceBatch.status!="void",
    ).limit(1).with_for_update())
    if existing_batch:
        raise HTTPException(409,f"Opening balances for {currency} have already been initialized for this company")
    later_activity=db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id==company_id,JournalEntry.status=="posted",
        JournalEntry.entry_date>=payload.opening_date,
        JournalEntry.reference_type.is_distinct_from("opening_balance"),
        JournalEntry.reference_type.is_distinct_from("opening_balance_batch"),
    ).limit(1))
    if later_activity:
        raise HTTPException(409,"Opening balances must be initialized before posting transactions on or after the opening date")
    if len({x.account_id for x in payload.lines})!=len(payload.lines):
        raise HTTPException(422,"Each general-ledger account can appear only once in an opening batch")
    debit_total=Decimal("0");credit_total=Decimal("0");normalized=[]
    for item in payload.lines:
        debit=item.debit.quantize(Q4,rounding=ROUND_HALF_UP);credit=item.credit.quantize(Q4,rounding=ROUND_HALF_UP)
        if (debit>0)==(credit>0):
            raise HTTPException(422,"Each line must contain either a debit or a credit, not both or neither")
        account=db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id==company_id,LedgerAccount.id==item.account_id,
            LedgerAccount.is_active.is_(True),
        ))
        if account is None: raise HTTPException(404,"An opening balance account was not found in this company")
        if account.system_key in BLOCKED_SYSTEM_KEYS or account.code in {"1100","1200","2000","2200","2300","2310","2320"}:
            raise HTTPException(422,f"Account {account.code} is controlled by a subledger; use its dedicated opening balance workflow")
        linked_bank=db.scalar(select(BankAccount).where(
            BankAccount.company_id==company_id,BankAccount.ledger_account_id==account.id,
        ).limit(1))
        if linked_bank is not None and linked_bank.currency!=currency:
            raise HTTPException(422,f"Bank ledger {account.code} is linked to a {linked_bank.currency} bank account; create this opening batch in that currency")
        debit_total+=debit;credit_total+=credit
        normalized.append((account,item.description,debit,credit))
    if debit_total==0 or debit_total!=credit_total:
        raise HTTPException(422,"Opening balances must contain at least two non-zero sides and balance exactly")
    old_lines=db.scalars(select(OpeningBalanceLine).where(
        OpeningBalanceLine.company_id==company_id,OpeningBalanceLine.batch_id==row.id
    ).with_for_update()).all()
    row.batch_number=payload.batch_number.strip();row.opening_date=payload.opening_date
    row.currency=currency;row.exchange_rate=rate;row.total_debit=debit_total;row.total_credit=credit_total
    row.updated_by=user.id;row.updated_at=datetime.now(timezone.utc)
    for old in old_lines: db.delete(old)
    db.flush()
    for account,description,debit,credit in normalized:
        db.add(OpeningBalanceLine(company_id=company_id,batch_id=row.id,account_id=account.id,
            description=description,debit=debit,credit=credit))
    try:
        db.commit();db.refresh(row)
    except IntegrityError:
        db.rollback();raise HTTPException(409,"Opening batch number or currency/date already exists for this company")
    return _out(db,row)


@router.post("/{batch_id}/void")
def void_opening_batch(company_id:str,batch_id:str,payload:OpeningBatchVoid,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    _member(db,company_id,user,write=True)
    row=db.scalar(select(OpeningBalanceBatch).where(
        OpeningBalanceBatch.company_id==company_id,OpeningBalanceBatch.id==batch_id
    ).with_for_update())
    if row is None: raise HTTPException(404,"Opening balance batch not found")
    if row.status=="void": return _out(db,row)
    if row.status not in ("draft","approved") or row.journal_entry_id:
        raise HTTPException(409,"Only draft or approved batches without a journal can be voided; remove a linked draft journal through General Ledger first")
    row.status="void";row.voided_by=user.id;row.voided_at=datetime.now(timezone.utc);row.void_reason=payload.reason
    db.commit();db.refresh(row);return _out(db,row)


@router.post("/{batch_id}/approve")
def approve_opening_batch(company_id:str,batch_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user,write=True)
    row=db.scalar(select(OpeningBalanceBatch).where(
        OpeningBalanceBatch.company_id==company_id,OpeningBalanceBatch.id==batch_id
    ).with_for_update())
    if row is None: raise HTTPException(404,"Opening balance batch not found")
    if row.status=="approved": return _out(db,row)
    if row.status!="draft": raise HTTPException(409,"Only draft opening balance batches can be approved")
    _assert_opening_maker_checker(db,company_id,user,row)
    row.status="approved";row.approved_by=user.id;row.approved_at=datetime.now(timezone.utc)
    db.commit();db.refresh(row);return _out(db,row)


@router.post("/{batch_id}/prepare-journal",status_code=201)
def prepare_opening_journal(company_id:str,batch_id:str,payload:PrepareInput,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    member=_member(db,company_id,user,write=True)
    row=db.scalar(select(OpeningBalanceBatch).where(
        OpeningBalanceBatch.company_id==company_id,OpeningBalanceBatch.id==batch_id
    ).with_for_update())
    if row is None: raise HTTPException(404,"Opening balance batch not found")
    if row.status=="pending_post" and row.journal_entry_id:
        return {"batch":_out(db,row),"journal_entry_id":row.journal_entry_id}
    if row.status!="approved": raise HTTPException(409,"Approve the opening balance batch before preparing its journal")
    period=db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id==company_id,FiscalPeriod.id==payload.period_id
    ).with_for_update())
    if period is None or period.status!="open" or not(period.start_date<=row.opening_date<=period.end_date):
        raise HTTPException(409,"Select an open fiscal period containing the opening date")
    lines=db.scalars(select(OpeningBalanceLine).where(
        OpeningBalanceLine.company_id==company_id,OpeningBalanceLine.batch_id==row.id
    ).with_for_update()).all()
    if not lines: raise HTTPException(409,"Opening balance batch has no lines")
    base_currency=_currency(db,company_id)
    rate=Decimal(str(row.exchange_rate)).quantize(Decimal("0.00000001"),rounding=ROUND_HALF_UP)
    journal_lines=[];base_debit=Decimal("0");base_credit=Decimal("0")
    for item in lines:
        account=db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id==company_id,LedgerAccount.id==item.account_id,
            LedgerAccount.is_active.is_(True),
        ))
        if account is None: raise HTTPException(409,"An opening balance account is no longer active")
        linked_bank=db.scalar(select(BankAccount).where(
            BankAccount.company_id==company_id,BankAccount.ledger_account_id==account.id,
        ).limit(1))
        if linked_bank is not None and linked_bank.currency!=row.currency:
            raise HTTPException(409,"The bank ledger currency no longer matches the opening batch currency")
        debit=Decimal(str(item.debit));credit=Decimal(str(item.credit))
        base_line_debit=(debit*rate).quantize(Q4,rounding=ROUND_HALF_UP)
        base_line_credit=(credit*rate).quantize(Q4,rounding=ROUND_HALF_UP)
        journal_lines.append([account,debit,credit,base_line_debit,base_line_credit])
        base_debit+=base_line_debit;base_credit+=base_line_credit
    if len(journal_lines)<2: raise HTTPException(422,"Opening balance journal requires at least two lines")
    rounding_delta=base_debit-base_credit
    if rounding_delta:
        if abs(rounding_delta)>Q4*len(journal_lines):
            raise HTTPException(422,"Base-currency opening balance rounding exceeds the permitted precision")
        if rounding_delta<0:
            target=next((item for item in reversed(journal_lines) if item[1]>0),None)
            if target is None: raise HTTPException(422,"Unable to balance opening debit rounding")
            target[3]+=abs(rounding_delta)
        else:
            target=next((item for item in reversed(journal_lines) if item[2]>0),None)
            if target is None: raise HTTPException(422,"Unable to balance opening credit rounding")
            target[4]+=abs(rounding_delta)
    entry_id=str(uuid4())
    canonical={"company_id":company_id,"batch_id":row.id,"opening_date":row.opening_date.isoformat(),
        "currency":row.currency,"exchange_rate":str(rate),
        "lines":[{"account_id":a.id,"debit":str(d),"credit":str(c)} for a,d,c,_,_ in journal_lines]}
    request_hash=sha256(json.dumps(canonical,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    journal=JournalEntry(id=entry_id,company_id=company_id,period_id=period.id,
        entry_number=f"OB-{row.opening_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=row.opening_date,description=f"Opening balances {row.batch_number}",
        currency=row.currency,base_currency=base_currency,exchange_rate=rate,
        status="draft",reference_type="opening_balance_batch",reference_id=row.id,
        idempotency_key=f"opening_balance_batch:{row.id}",request_hash=request_hash,created_by=user.id)
    db.add(journal);db.flush()
    for account,debit,credit,base_line_debit,base_line_credit in journal_lines:
        db.add(JournalLine(company_id=company_id,entry_id=journal.id,account_id=account.id,
            description=f"Opening balance {row.batch_number}",debit=debit,credit=credit,
            base_debit=base_line_debit,base_credit=base_line_credit))
    row.status="pending_post";row.journal_entry_id=journal.id
    db.commit();db.refresh(row)
    return {"batch":_out(db,row),"journal_entry_id":journal.id,"journal_status":"draft"}
