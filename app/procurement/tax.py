"""Company-scoped generic tax setup endpoints."""
import csv
import io
import json
import re
from hashlib import sha256
from uuid import uuid5,NAMESPACE_URL
from datetime import date,datetime,time,timedelta,timezone
from decimal import Decimal
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select,or_,func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import User
from app.procurement.models import Company,CompanyMembership
from app.procurement.general_ledger_models import LedgerAccount,JournalEntry,JournalLine
from app.procurement.accounts_models import AccountsInvoice,AccountsInvoiceLine
from app.procurement.ar_models import ARInvoice,ARInvoiceLine,ARCreditNote,ARCreditNoteLine
from app.procurement.inventory_models import InventoryInvoiceCostSettlement,InventoryCostAdjustment,InventoryWACReplayAdjustment
from app.procurement.tax_models import CompanyTaxProfile,CompanyTaxCode,CompanyTaxRuleVersion,CompanyTaxAuditEvent,CompanyTaxReturn,CompanyTaxReturnLine
from app.procurement.tax_calculator import calculate_tax
from app.security import get_current_user

router=APIRouter(prefix="/procurement/companies/{company_id}/tax",tags=["Tax Configuration"])
READ={"company_admin","accounts_manager","accounts_clerk"}
WRITE={"company_admin","accounts_manager"}
REGIMES={"vat_gst","sales_tax","withholding","excise","other"}
TREATMENTS={"standard","reduced","zero_rated","exempt","out_of_scope","reverse_charge","import","export","withholding","custom"}

def access(db,company_id,user,write=False):
    company=db.get(Company,company_id)
    member=db.scalar(select(CompanyMembership).where(CompanyMembership.company_id==company_id,CompanyMembership.user_id==user.id,CompanyMembership.is_active.is_(True)))
    if company is None or not company.is_active: raise HTTPException(404,"Company not found")
    if member is None or member.role not in (WRITE if write else READ): raise HTTPException(403,"Insufficient company tax permissions")
    return company


def _assert_tax_maker_checker(db,company_id,user,makers,action):
    """Reviewer/approver must differ from creator and adjuster (and reviewer).

    Sole/small-operator waiver: if no active write-role member exists outside
    the maker set, a maker may proceed so small finance teams are not
    deadlocked. An empty roster fails closed (pre-existing hard SoD).
    """
    makers={m for m in makers if m is not None}
    if user.id not in makers:
        return
    eligible=set(db.scalars(
        select(CompanyMembership.user_id)
        .join(User,User.id==CompanyMembership.user_id)
        .where(CompanyMembership.company_id==company_id,
               CompanyMembership.is_active.is_(True),
               CompanyMembership.role.in_(WRITE),
               User.is_active.is_(True))
    ).all())
    if not eligible or (eligible-makers):
        raise HTTPException(403,f"The tax return {action} must be different from the creator and adjuster")

def audit(db,cid,uid,action,kind,eid,details=None):
    db.add(CompanyTaxAuditEvent(company_id=cid,actor_id=uid,action=action,entity_type=kind,entity_id=eid,details_json=json.dumps(details or {},sort_keys=True,default=str)))

def output(row,fields): return {f:getattr(row,f) for f in fields}
PF=("id","country_code","region_code","filing_currency","tax_calendar","filing_frequency","status","effective_from","effective_to")
CF=("id","code","name","regime_type","treatment","supply_direction","recoverability_percent","price_inclusive_default","tax_point_basis","input_tax_account_id","output_tax_account_id","withholding_payable_account_id","withholding_receivable_account_id","jurisdiction_notes","status")
RF=("id","tax_code_id","version_number","effective_from","effective_to","rate","calculation_method","currency","rounding_mode","rounding_precision","price_inclusive","compound","source_authority","source_url","source_effective_date","review_note","status","created_by","approved_by","approved_at")

class ProfileIn(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    country_code:str=Field(min_length=2,max_length=2,pattern=r"^[A-Za-z]{2}$")
    region_code:str|None=Field(default=None,max_length=12)
    filing_currency:str=Field(min_length=3,max_length=3,pattern=r"^[A-Za-z]{3}$")
    tax_calendar:str=Field(default="calendar",min_length=2,max_length=30)
    filing_frequency:str|None=Field(default=None,max_length=20)
    effective_from:date|None=None
    effective_to:date|None=None

class CodeIn(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    code:str=Field(min_length=1,max_length=40)
    name:str=Field(min_length=2,max_length=120)
    regime_type:str
    treatment:str
    supply_direction:str="both"
    recoverability_percent:Decimal=Field(default=Decimal("100"),ge=0,le=100,max_digits=7,decimal_places=4)
    price_inclusive_default:bool=False
    tax_point_basis:str="document_date"
    jurisdiction_notes:str|None=Field(default=None,max_length=4000)

class RuleIn(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    tax_code_id:str
    effective_from:date
    effective_to:date|None=None
    rate:Decimal=Field(ge=0,max_digits=18,decimal_places=8)
    calculation_method:str="percentage"
    currency:str|None=Field(default=None,min_length=3,max_length=3,pattern=r"^[A-Za-z]{3}$")
    rounding_mode:str="half_up"
    rounding_precision:int=Field(default=2,ge=0,le=6)
    price_inclusive:bool=False
    compound:bool=False
    source_authority:str|None=Field(default=None,max_length=180)
    source_url:str|None=Field(default=None,max_length=1000)
    source_effective_date:date|None=None
    review_note:str|None=Field(default=None,max_length=4000)

class CalculationIn(BaseModel):
    tax_code_id:str
    transaction_date:date
    amount:Decimal=Field(ge=0,max_digits=18,decimal_places=4)
    discount_amount:Decimal=Field(default=Decimal("0"),ge=0,max_digits=18,decimal_places=4)
    quantity:Decimal=Field(default=Decimal("1"),gt=0,max_digits=18,decimal_places=4)
    direction:str="sales"
    currency:str=Field(min_length=3,max_length=3,pattern=r"^[A-Za-z]{3}$")
    exchange_rate:Decimal=Field(default=Decimal("1"),gt=0,max_digits=18,decimal_places=8)
    price_inclusive:bool|None=None

class MappingIn(BaseModel):
    input_tax_account_id:str|None=None
    output_tax_account_id:str|None=None
    withholding_payable_account_id:str|None=None
    withholding_receivable_account_id:str|None=None

class TaxReturnDraftIn(BaseModel):
    period_start:date
    period_end:date
    adjustment_amount_base:Decimal=Field(default=Decimal("0"),max_digits=18,decimal_places=4)
    adjustment_reason:str|None=Field(default=None,max_length=2000)
    carry_forward_source_return_id:str|None=None

@router.get("/configuration")
def configuration(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    company=access(db,company_id,user)
    p=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id))
    codes=db.scalars(select(CompanyTaxCode).where(CompanyTaxCode.company_id==company_id).order_by(CompanyTaxCode.code)).all()
    rules=db.scalars(select(CompanyTaxRuleVersion).where(CompanyTaxRuleVersion.company_id==company_id).order_by(CompanyTaxRuleVersion.tax_code_id,CompanyTaxRuleVersion.version_number.desc())).all()
    profile=output(p,PF) if p else {"id":None,"country_code":(company.country or "").upper(),"region_code":None,"filing_currency":(company.currency or "").upper(),"tax_calendar":"calendar","filing_frequency":None,"status":"setup","effective_from":None,"effective_to":None}
    return {"profile":profile,"profile_configured":p is not None,"tax_codes":[output(x,CF) for x in codes],"rule_versions":[output(x,RF) for x in rules],"capabilities":{"calculation_engine":True,"ap_integration":False,"ar_integration":True,"returns":True,"return_adjustments":True,"return_maker_checker":True,"return_csv_export":True,"statutory_filing":False,"e_invoicing":False}}

@router.put("/profile")
def profile_upsert(company_id:str,payload:ProfileIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user,True)
    country,currency=payload.country_code.upper(),payload.filing_currency.upper()
    if not re.fullmatch(r"[A-Z]{2}", country) or not re.fullmatch(r"[A-Z]{3}", currency): raise HTTPException(422,"Country and currency must be alphabetic ISO-style codes")
    if payload.effective_to and payload.effective_from and payload.effective_to<payload.effective_from: raise HTTPException(422,"End date precedes start date")
    row=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id)); created=row is None
    if row is None:
        row=CompanyTaxProfile(company_id=company_id,country_code=country,filing_currency=currency,created_by=user.id,updated_by=user.id); db.add(row)
    else:
        if row.status=="active" and (row.country_code!=country or row.filing_currency!=currency): raise HTTPException(409,"An active tax jurisdiction cannot be changed; use a separately approved jurisdiction transition")
        row.country_code,row.filing_currency,row.updated_by=country,currency,user.id
    row.region_code=payload.region_code.upper() if payload.region_code else None
    row.tax_calendar,row.filing_frequency=payload.tax_calendar,payload.filing_frequency
    row.effective_from,row.effective_to=payload.effective_from,payload.effective_to
    try:
        db.flush(); audit(db,company_id,user.id,"profile_created" if created else "profile_updated","tax_profile",row.id,{"country_code":country,"filing_currency":currency}); db.commit(); db.refresh(row)
    except IntegrityError:
        db.rollback(); raise HTTPException(409,"Tax profile conflict")
    return output(row,PF)

@router.post("/codes",status_code=201)
def code_create(company_id:str,payload:CodeIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user,True)
    if payload.tax_point_basis not in {"document_date","invoice_date"}:
        raise HTTPException(422,"This workflow currently supports invoice/document-date tax points only; payment, delivery and manual tax points require dedicated source-date workflows")
    if db.scalar(select(CompanyTaxProfile.id).where(CompanyTaxProfile.company_id==company_id)) is None: raise HTTPException(409,"Configure tax jurisdiction first")
    profile=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id))
    if profile is None or profile.status=="suspended": raise HTTPException(409,"Tax profile is missing or suspended")
    regime,treatment,direction=payload.regime_type.lower(),payload.treatment.lower(),payload.supply_direction.lower()
    if regime not in REGIMES or treatment not in TREATMENTS or direction not in {"sales","purchase","both"}: raise HTTPException(422,"Invalid tax regime, treatment or supply direction")
    row=CompanyTaxCode(company_id=company_id,code=payload.code.upper(),name=payload.name,regime_type=regime,treatment=treatment,supply_direction=direction,recoverability_percent=payload.recoverability_percent,price_inclusive_default=payload.price_inclusive_default,tax_point_basis=payload.tax_point_basis,jurisdiction_notes=payload.jurisdiction_notes,created_by=user.id)
    db.add(row)
    try:
        db.flush(); audit(db,company_id,user.id,"code_created","tax_code",row.id,{"code":row.code,"regime_type":regime,"treatment":treatment}); db.commit(); db.refresh(row)
    except IntegrityError:
        db.rollback(); raise HTTPException(409,"Tax code already exists in this company")
    return output(row,CF)

@router.post("/rules",status_code=201)
def rule_create(company_id:str,payload:RuleIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user,True)
    profile=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id))
    if profile is None or profile.status=="suspended": raise HTTPException(409,"Tax profile is missing or suspended")
    if profile.effective_from and payload.effective_from < profile.effective_from: raise HTTPException(422,"Tax rule starts before the company tax profile effective date")
    if profile.effective_to and (payload.effective_to is None or payload.effective_to > profile.effective_to): raise HTTPException(422,"Tax rule extends beyond the company tax profile effective period")
    code=db.scalar(select(CompanyTaxCode).where(CompanyTaxCode.company_id==company_id,CompanyTaxCode.id==payload.tax_code_id,CompanyTaxCode.status=="active"))
    if code is None: raise HTTPException(404,"Active tax code not found in this company")
    method=payload.calculation_method.lower()
    if method not in {"percentage","fixed"} or (method=="percentage" and payload.rate>100): raise HTTPException(422,"Invalid calculation method or percentage rate")
    if method=="fixed" and not payload.currency: raise HTTPException(422,"Fixed tax amount requires a currency")
    if payload.effective_to and payload.effective_to<payload.effective_from: raise HTTPException(422,"Rule end date precedes start date")
    if payload.rounding_mode not in {"half_up","half_even","down","up"}: raise HTTPException(422,"Unsupported rounding mode")
    version=db.scalar(select(CompanyTaxRuleVersion.version_number).where(CompanyTaxRuleVersion.company_id==company_id,CompanyTaxRuleVersion.tax_code_id==code.id).order_by(CompanyTaxRuleVersion.version_number.desc()).limit(1)) or 0
    row=CompanyTaxRuleVersion(company_id=company_id,tax_code_id=code.id,version_number=version+1,effective_from=payload.effective_from,effective_to=payload.effective_to,rate=payload.rate,calculation_method=method,currency=payload.currency.upper() if payload.currency else None,rounding_mode=payload.rounding_mode,rounding_precision=payload.rounding_precision,price_inclusive=payload.price_inclusive,compound=payload.compound,source_authority=payload.source_authority,source_url=payload.source_url,source_effective_date=payload.source_effective_date,review_note=payload.review_note,created_by=user.id)
    db.add(row)
    try:
        db.flush(); audit(db,company_id,user.id,"rule_created","tax_rule",row.id,{"tax_code_id":code.id,"version":row.version_number,"effective_from":row.effective_from}); db.commit(); db.refresh(row)
    except IntegrityError:
        db.rollback(); raise HTTPException(409,"Tax rule version conflict; reload and retry")
    return output(row,RF)

@router.post("/rules/{rule_id}/activate")
def rule_activate(company_id:str,rule_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user,True)
    row=db.scalar(select(CompanyTaxRuleVersion).where(CompanyTaxRuleVersion.company_id==company_id,CompanyTaxRuleVersion.id==rule_id).with_for_update())
    if row is None: raise HTTPException(404,"Tax rule not found")
    if row.status!="draft": raise HTTPException(409,"Only draft rules can be activated")
    if row.created_by==user.id: raise HTTPException(403,"A second authorized finance user must approve this tax rule")
    # Serialize activations for this tax code. Locking only existing overlapping
    # rules is insufficient when no overlap exists yet: concurrent activations
    # could both pass the empty-result check and create ambiguous effective dates.
    code=db.scalar(select(CompanyTaxCode).where(
        CompanyTaxCode.company_id==company_id,
        CompanyTaxCode.id==row.tax_code_id,
    ).with_for_update())
    if code is None or code.status!="active":
        raise HTTPException(409,"Activate the tax code before activating one of its tax rules")
    overlap=db.scalar(select(CompanyTaxRuleVersion.id).where(CompanyTaxRuleVersion.company_id==company_id,CompanyTaxRuleVersion.tax_code_id==row.tax_code_id,CompanyTaxRuleVersion.status=="active",CompanyTaxRuleVersion.effective_from<=(row.effective_to or date.max),or_(CompanyTaxRuleVersion.effective_to.is_(None),CompanyTaxRuleVersion.effective_to>=row.effective_from)).limit(1))
    if overlap: raise HTTPException(409,"An active tax rule overlaps this effective date range")
    row.status,row.approved_by,row.approved_at="active",user.id,datetime.now(timezone.utc)
    profile=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id))
    if profile is not None:
        profile.status="active"
        profile.updated_by=user.id
    audit(db,company_id,user.id,"rule_activated","tax_rule",row.id,{"version":row.version_number,"effective_from":row.effective_from,"effective_to":row.effective_to})
    db.commit(); db.refresh(row); return output(row,RF)


@router.post("/calculate")
def calculate_preview(company_id:str,payload:CalculationIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    company=access(db,company_id,user)
    profile=db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id==company_id))
    if profile is None or profile.status!="active": raise HTTPException(409,"An active tax profile is required")
    if profile.effective_from and payload.transaction_date < profile.effective_from: raise HTTPException(409,"Transaction date precedes the tax profile effective date")
    if profile.effective_to and payload.transaction_date > profile.effective_to: raise HTTPException(409,"Transaction date is outside the tax profile effective period")
    code=db.scalar(select(CompanyTaxCode).where(CompanyTaxCode.company_id==company_id,CompanyTaxCode.id==payload.tax_code_id,CompanyTaxCode.status=="active"))
    if code is None: raise HTTPException(404,"Active tax code not found in this company")
    if payload.direction not in {"sales","purchase"}: raise HTTPException(422,"Direction must be sales or purchase")
    rule=db.scalar(select(CompanyTaxRuleVersion).where(
        CompanyTaxRuleVersion.company_id==company_id,CompanyTaxRuleVersion.tax_code_id==code.id,
        CompanyTaxRuleVersion.status=="active",CompanyTaxRuleVersion.effective_from<=payload.transaction_date,
        or_(CompanyTaxRuleVersion.effective_to.is_(None),CompanyTaxRuleVersion.effective_to>=payload.transaction_date)
    ).order_by(CompanyTaxRuleVersion.version_number.desc()).limit(1))
    if rule is None: raise HTTPException(409,"No active tax rule covers the transaction tax point")
    try:
        return calculate_tax(code=code,rule=rule,amount=payload.amount,discount=payload.discount_amount,
            quantity=payload.quantity,direction=payload.direction,currency=payload.currency,
            base_currency=company.currency,exchange_rate=payload.exchange_rate,price_inclusive=payload.price_inclusive)
    except ValueError as exc: raise HTTPException(422,str(exc))


@router.put("/codes/{tax_code_id}/accounts")
def mapping_update(company_id:str,tax_code_id:str,payload:MappingIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user,True)
    code=db.scalar(select(CompanyTaxCode).where(CompanyTaxCode.company_id==company_id,CompanyTaxCode.id==tax_code_id))
    if code is None: raise HTTPException(404,"Tax code not found")
    fields={"input_tax_account_id":(payload.input_tax_account_id,"asset"),"output_tax_account_id":(payload.output_tax_account_id,"liability"),"withholding_payable_account_id":(payload.withholding_payable_account_id,"liability"),"withholding_receivable_account_id":(payload.withholding_receivable_account_id,"asset")}
    for field,(aid,kind) in fields.items():
        if aid:
            acc=db.scalar(select(LedgerAccount).where(LedgerAccount.company_id==company_id,LedgerAccount.id==aid,LedgerAccount.is_active.is_(True)))
            if acc is None or acc.account_type!=kind: raise HTTPException(422,f"{field} must reference an active {kind} account in this company")
    if not any(v for v,_ in fields.values()): raise HTTPException(422,"At least one tax control account is required")
    for field,(value,_) in fields.items(): setattr(code,field,value)
    audit(db,company_id,user.id,"mapping_updated","tax_code",code.id,{k:v for k,(v,_) in fields.items()})
    db.commit(); db.refresh(code); return output(code,CF)

@router.get("/reconciliation/ap")
def ap_tax_reconciliation(company_id:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    """Read-only reconciliation of AP recoverable tax, withholding liabilities, and inventory capitalization."""
    access(db,company_id,user)
    invoices=db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id==company_id,
        AccountsInvoice.status.in_(("approved", "reversed")),
    ).order_by(AccountsInvoice.invoice_date,AccountsInvoice.invoice_number)).all()
    results=[]
    matched=0
    exceptions=0
    not_posted=0
    for invoice in invoices:
        lines=db.scalars(select(AccountsInvoiceLine).where(
            AccountsInvoiceLine.company_id==company_id,
            AccountsInvoiceLine.invoice_id==invoice.id,
            AccountsInvoiceLine.tax_code_id.is_not(None)
        )).all()
        if not lines:
            continue
        expected={}
        expected_withholding={}
        expected_reverse_charge={}
        for line in lines:
            amount=Decimal(str(line.recoverable_tax_amount or 0))
            account_id=line.tax_account_id_snapshot
            if amount>0 and not account_id:
                expected["__missing_account__"]=expected.get("__missing_account__",Decimal("0"))+amount
            elif amount>0:
                expected[account_id]=expected.get(account_id,Decimal("0"))+amount
            withheld=Decimal(str(line.withholding_amount or 0))
            withholding_account=line.withholding_payable_account_id_snapshot
            if withheld>0 and not withholding_account:
                expected_withholding["__missing_withholding_account__"]=expected_withholding.get("__missing_withholding_account__",Decimal("0"))+withheld
            elif withheld>0:
                expected_withholding[withholding_account]=expected_withholding.get(withholding_account,Decimal("0"))+withheld
            if line.tax_treatment == "reverse_charge":
                reverse_amount=Decimal(str(line.tax_amount or 0))
                output_account=line.output_tax_account_id_snapshot
                if reverse_amount>0 and not output_account:
                    expected_reverse_charge["__missing_reverse_charge_account__"]=expected_reverse_charge.get("__missing_reverse_charge_account__",Decimal("0"))+reverse_amount
                elif reverse_amount>0:
                    expected_reverse_charge[output_account]=expected_reverse_charge.get(output_account,Decimal("0"))+reverse_amount
        # Prefer the posted source journal for reconciliation. A newer draft
        # must not hide an already-posted invoice journal; if no posted journal
        # exists, retain the latest draft so the report can show not_posted.
        journal=db.scalar(select(JournalEntry).where(
            JournalEntry.company_id==company_id,
            JournalEntry.reference_type=="supplier_invoice",
            JournalEntry.reference_id==invoice.id,
            JournalEntry.status=="posted",
        ).order_by(JournalEntry.created_at.desc()).limit(1))
        if journal is None:
            journal=db.scalar(select(JournalEntry).where(
                JournalEntry.company_id==company_id,
                JournalEntry.reference_type=="supplier_invoice",
                JournalEntry.reference_id==invoice.id
            ).order_by(JournalEntry.created_at.desc()).limit(1))
        if journal is None:
            results.append({"invoice_id":invoice.id,"invoice_number":invoice.invoice_number,
                "status":"missing_journal","currency":invoice.currency,
                "expected_recoverable_tax":{k:str(v) for k,v in expected.items()},
                "actual_recoverable_tax_base":{},"differences_base":{}})
            exceptions+=1
            continue
        rate=Decimal(str(journal.exchange_rate or 1))
        expected_base={k:(v*rate).quantize(Decimal("0.0001")) for k,v in expected.items() if k!="__missing_account__"}
        expected_withholding_base={k:(v*rate).quantize(Decimal("0.0001")) for k,v in expected_withholding.items() if k!="__missing_withholding_account__"}
        expected_reverse_charge_base={k:(v*rate).quantize(Decimal("0.0001")) for k,v in expected_reverse_charge.items() if k!="__missing_reverse_charge_account__"}
        actual={}
        actual_withholding={}
        actual_reverse_charge={}
        if journal.status=="posted":
            account_ids=list(expected_base.keys())
            if account_ids:
                gl_lines=db.scalars(select(JournalLine).where(
                    JournalLine.company_id==company_id,
                    JournalLine.entry_id==journal.id,
                    JournalLine.account_id.in_(account_ids)
                )).all()
                for gl_line in gl_lines:
                    actual[gl_line.account_id]=actual.get(gl_line.account_id,Decimal("0"))+Decimal(str(gl_line.base_debit or 0))-Decimal(str(gl_line.base_credit or 0))
            withholding_ids=list(expected_withholding_base.keys())
            if withholding_ids:
                withholding_lines=db.scalars(select(JournalLine).where(
                    JournalLine.company_id==company_id,
                    JournalLine.entry_id==journal.id,
                    JournalLine.account_id.in_(withholding_ids)
                )).all()
                for gl_line in withholding_lines:
                    actual_withholding[gl_line.account_id]=actual_withholding.get(gl_line.account_id,Decimal("0"))+Decimal(str(gl_line.base_credit or 0))-Decimal(str(gl_line.base_debit or 0))
            reverse_ids=list(expected_reverse_charge_base.keys())
            if reverse_ids:
                reverse_lines=db.scalars(select(JournalLine).where(
                    JournalLine.company_id==company_id,
                    JournalLine.entry_id==journal.id,
                    JournalLine.account_id.in_(reverse_ids)
                )).all()
                for gl_line in reverse_lines:
                    actual_reverse_charge[gl_line.account_id]=actual_reverse_charge.get(gl_line.account_id,Decimal("0"))+Decimal(str(gl_line.base_credit or 0))-Decimal(str(gl_line.base_debit or 0))
        invoice_line_map={line.id:line for line in lines}
        settlements=db.scalars(select(InventoryInvoiceCostSettlement).where(
            InventoryInvoiceCostSettlement.company_id==company_id,
            InventoryInvoiceCostSettlement.invoice_id==invoice.id,
            InventoryInvoiceCostSettlement.is_reversed.is_(False)
        )).all()
        expected_inventory_tax=Decimal("0")
        inventory_settled_line_ids={settlement.invoice_line_id for settlement in settlements}
        for settlement in settlements:
            source_line=invoice_line_map.get(settlement.invoice_line_id)
            if source_line is not None:
                expected_inventory_tax += Decimal(str(source_line.nonrecoverable_tax_amount or 0))
        expected_inventory_tax_base=(expected_inventory_tax*rate).quantize(Decimal("0.0001"))
        expected_nonrecoverable_expense=sum(
            (Decimal(str(line.nonrecoverable_tax_amount or 0)) for line in lines
             if line.id not in inventory_settled_line_ids),Decimal("0")
        )
        expected_nonrecoverable_expense_base=(expected_nonrecoverable_expense*rate).quantize(Decimal("0.0001"))
        reversed_journal_ids=select(JournalEntry.reference_id).where(
            JournalEntry.company_id==company_id,
            JournalEntry.reference_type=="reversal",
            JournalEntry.status=="posted",
            JournalEntry.reference_id.is_not(None),
        )
        active_posted_adjustment_journal_ids=select(JournalEntry.id).where(
            JournalEntry.company_id==company_id,
            JournalEntry.status=="posted",
            JournalEntry.id.not_in(reversed_journal_ids),
        )
        adjustments=db.scalars(select(InventoryCostAdjustment).where(
            InventoryCostAdjustment.company_id==company_id,
            InventoryCostAdjustment.invoice_id==invoice.id,
            InventoryCostAdjustment.journal_entry_id.in_(active_posted_adjustment_journal_ids),
        )).all()
        replay_adjustments=db.scalars(select(InventoryWACReplayAdjustment).where(
            InventoryWACReplayAdjustment.company_id==company_id,
            InventoryWACReplayAdjustment.invoice_id==invoice.id,
            InventoryWACReplayAdjustment.journal_entry_id.in_(active_posted_adjustment_journal_ids),
        )).all()
        simple_capitalized=sum((Decimal(str(x.amount_base)) for x in adjustments),Decimal("0"))
        replay_tax=sum((Decimal(str(x.tax_amount_base)) for x in replay_adjustments),Decimal("0"))
        capitalized_inventory_tax=(simple_capitalized+replay_tax).quantize(Decimal("0.0001"))
        expected_inventory_asset_delta=(simple_capitalized+sum(
            (Decimal(str(x.inventory_delta_base)) for x in replay_adjustments),Decimal("0")
        )).quantize(Decimal("0.0001"))
        expected_replay_cogs=sum((Decimal(str(x.cogs_delta_base)) for x in replay_adjustments),Decimal("0")).quantize(Decimal("0.0001"))
        expected_replay_expense=sum((Decimal(str(x.adjustment_expense_delta_base)) for x in replay_adjustments),Decimal("0")).quantize(Decimal("0.0001"))
        expected_replay_income=sum((Decimal(str(x.adjustment_income_delta_base)) for x in replay_adjustments),Decimal("0")).quantize(Decimal("0.0001"))
        actual_inventory_tax=Decimal("0")
        actual_inventory_asset=Decimal("0")
        actual_nonrecoverable_expense=Decimal("0")
        actual_replay_cogs=Decimal("0")
        actual_replay_expense=Decimal("0")
        actual_replay_income=Decimal("0")
        if journal.status=="posted":
            journal_lines=db.scalars(select(JournalLine).where(
                JournalLine.company_id==company_id,
                JournalLine.entry_id==journal.id,
            )).all()
            for gl_line in journal_lines:
                net=Decimal(str(gl_line.base_debit or 0))-Decimal(str(gl_line.base_credit or 0))
                description=str(gl_line.description or "")
                if description.startswith("Capitalize nonrecoverable tax into inventory"):
                    actual_inventory_tax+=net
                    actual_inventory_asset+=net
                elif description.startswith("Nonrecoverable input tax allocation"):
                    actual_nonrecoverable_expense+=net
                elif description.startswith("Remaining inventory value after historical WAC replay"):
                    actual_inventory_tax+=net
                    actual_inventory_asset+=net
                elif description.startswith("Historical WAC tax impact on cost of goods sold"):
                    actual_inventory_tax+=net
                    actual_replay_cogs+=net
                elif description.startswith("Historical WAC tax impact on inventory adjustment expense"):
                    actual_inventory_tax+=net
                    actual_replay_expense+=net
                elif description.startswith("Historical WAC tax impact on inventory adjustment income"):
                    actual_inventory_tax+=net
                    actual_replay_income-=net
            actual_inventory_tax=actual_inventory_tax.quantize(Decimal("0.0001"))
            actual_inventory_asset=actual_inventory_asset.quantize(Decimal("0.0001"))
            actual_nonrecoverable_expense=actual_nonrecoverable_expense.quantize(Decimal("0.0001"))
            actual_replay_cogs=actual_replay_cogs.quantize(Decimal("0.0001"))
            actual_replay_expense=actual_replay_expense.quantize(Decimal("0.0001"))
            actual_replay_income=actual_replay_income.quantize(Decimal("0.0001"))
        nonrecoverable_expense_difference=(expected_nonrecoverable_expense_base-actual_nonrecoverable_expense).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        inventory_adjustment_difference=(expected_inventory_tax_base-capitalized_inventory_tax).quantize(Decimal("0.0001"))
        inventory_gl_difference=(expected_inventory_tax_base-actual_inventory_tax).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        inventory_asset_difference=(expected_inventory_asset_delta-actual_inventory_asset).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        replay_cogs_difference=(expected_replay_cogs-actual_replay_cogs).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        replay_expense_difference=(expected_replay_expense-actual_replay_expense).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        replay_income_difference=(expected_replay_income-actual_replay_income).quantize(Decimal("0.0001")) if journal.status=="posted" else Decimal("0")
        reversal=db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id==company_id,
            JournalEntry.reference_type=="reversal",
            JournalEntry.reference_id==journal.id,
            JournalEntry.status=="posted"
        ).limit(1)) if journal.status=="posted" else None
        differences={k:(expected_base.get(k,Decimal("0"))-actual.get(k,Decimal("0"))).quantize(Decimal("0.0001")) for k in expected_base}
        withholding_differences={k:(expected_withholding_base.get(k,Decimal("0"))-actual_withholding.get(k,Decimal("0"))).quantize(Decimal("0.0001")) for k in expected_withholding_base}
        reverse_charge_differences={k:(expected_reverse_charge_base.get(k,Decimal("0"))-actual_reverse_charge.get(k,Decimal("0"))).quantize(Decimal("0.0001")) for k in expected_reverse_charge_base}
        if "__missing_account__" in expected:
            status="missing_tax_account"
            exceptions+=1
        elif "__missing_withholding_account__" in expected_withholding:
            status="missing_withholding_account"
            exceptions+=1
        elif "__missing_reverse_charge_account__" in expected_reverse_charge:
            status="missing_reverse_charge_account"
            exceptions+=1
        elif reversal:
            status="reversed"
            exceptions+=1
        elif journal.status!="posted":
            status="not_posted"
            not_posted+=1
        elif (all(abs(v)<=Decimal("0.0001") for v in differences.values())
              and all(abs(v)<=Decimal("0.0001") for v in withholding_differences.values())
              and all(abs(v)<=Decimal("0.0001") for v in reverse_charge_differences.values())
              and abs(nonrecoverable_expense_difference)<=Decimal("0.0001")
              and abs(inventory_adjustment_difference)<=Decimal("0.0001")
              and abs(inventory_gl_difference)<=Decimal("0.0001")
              and abs(inventory_asset_difference)<=Decimal("0.0001")
              and abs(replay_cogs_difference)<=Decimal("0.0001")
              and abs(replay_expense_difference)<=Decimal("0.0001")
              and abs(replay_income_difference)<=Decimal("0.0001")):
            status="matched"
            matched+=1
        else:
            status="mismatch"
            exceptions+=1
        results.append({"invoice_id":invoice.id,"invoice_number":invoice.invoice_number,
            "journal_id":journal.id,"journal_status":journal.status,"status":status,
            "currency":invoice.currency,"base_currency":journal.base_currency,
            "exchange_rate":str(rate),
            "expected_recoverable_tax":{k:str(v) for k,v in expected_base.items()},
            "actual_recoverable_tax_base":{k:str(v) for k,v in actual.items()},
            "differences_base":{k:str(v) for k,v in differences.items()},
            "expected_withholding_payable_base":{k:str(v) for k,v in expected_withholding_base.items()},
            "actual_withholding_payable_base":{k:str(v) for k,v in actual_withholding.items()},
            "withholding_differences_base":{k:str(v) for k,v in withholding_differences.items()},
            "expected_withholding_total_base":str(sum(expected_withholding_base.values(),Decimal("0"))),
            "actual_withholding_total_base":str(sum(actual_withholding.values(),Decimal("0"))),
            "expected_reverse_charge_output_tax_base":{k:str(v) for k,v in expected_reverse_charge_base.items()},
            "actual_reverse_charge_output_tax_base":{k:str(v) for k,v in actual_reverse_charge.items()},
            "reverse_charge_output_tax_differences_base":{k:str(v) for k,v in reverse_charge_differences.items()},
            "expected_reverse_charge_total_base":str(sum(expected_reverse_charge_base.values(),Decimal("0"))),
            "actual_reverse_charge_total_base":str(sum(actual_reverse_charge.values(),Decimal("0"))),
            "expected_nonrecoverable_inventory_tax_base":str(expected_inventory_tax_base),
            "capitalized_inventory_tax_base":str(capitalized_inventory_tax),
            "expected_nonrecoverable_expense_tax_base":str(expected_nonrecoverable_expense_base),
            "gl_nonrecoverable_expense_tax_base":str(actual_nonrecoverable_expense),
            "nonrecoverable_expense_difference_base":str(nonrecoverable_expense_difference),
            "gl_inventory_tax_base":str(actual_inventory_asset),
            "gl_nonrecoverable_tax_allocation_base":str(actual_inventory_tax),
            "inventory_adjustment_difference_base":str(inventory_adjustment_difference),
            "inventory_gl_difference_base":str(inventory_gl_difference),
            "expected_inventory_asset_delta_base":str(expected_inventory_asset_delta),
            "gl_inventory_asset_delta_base":str(actual_inventory_asset),
            "inventory_asset_difference_base":str(inventory_asset_difference),
            "expected_replay_cogs_delta_base":str(expected_replay_cogs),
            "gl_replay_cogs_delta_base":str(actual_replay_cogs),
            "replay_cogs_difference_base":str(replay_cogs_difference),
            "expected_replay_adjustment_expense_base":str(expected_replay_expense),
            "gl_replay_adjustment_expense_base":str(actual_replay_expense),
            "replay_expense_difference_base":str(replay_expense_difference),
            "expected_replay_adjustment_income_base":str(expected_replay_income),
            "gl_replay_adjustment_income_base":str(actual_replay_income),
            "replay_income_difference_base":str(replay_income_difference)})
    return {"scope":"AP recoverable input tax, supplier withholding payable, reverse-charge output liability, and nonrecoverable inventory capitalization",
        "company_id":company_id,"invoice_count":len(results),"matched_count":matched,
        "exception_count":exceptions,"not_posted_count":not_posted,"invoices":results}


@router.get("/audit")
def audit_list(company_id:str,limit:int=100,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    access(db,company_id,user)
    rows=db.scalars(select(CompanyTaxAuditEvent).where(CompanyTaxAuditEvent.company_id==company_id).order_by(CompanyTaxAuditEvent.created_at.desc()).limit(max(1,min(limit,250)))).all()
    return [{"id":x.id,"actor_id":x.actor_id,"action":x.action,"entity_type":x.entity_type,"entity_id":x.entity_id,"details":json.loads(x.details_json or "{}"),"created_at":x.created_at} for x in rows]


class TaxReturnDraftIn(BaseModel):
    period_start: date
    period_end: date
    adjustment_amount_base: Decimal = Field(default=Decimal("0"), max_digits=18, decimal_places=4)
    adjustment_reason: str | None = Field(default=None, max_length=2000)
    carry_forward_source_return_id: str | None = None


class TaxReturnAdjustmentIn(BaseModel):
    adjustment_amount_base: Decimal = Field(default=Decimal("0"), max_digits=18, decimal_places=4)
    adjustment_reason: str | None = Field(default=None, max_length=2000)
    carry_forward_credit_applied_base: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    carry_forward_source_return_id: str | None = None


def _tax_return_out(row):
    return {
        "id": row.id, "company_id": row.company_id,
        "period_start": row.period_start, "period_end": row.period_end,
        "revision_number": row.revision_number, "filing_currency": row.filing_currency,
        "base_currency": row.base_currency, "status": row.status,
        "output_tax_base": str(row.output_tax_base),
        "recoverable_input_tax_base": str(row.recoverable_input_tax_base),
        "nonrecoverable_input_tax_base": str(row.nonrecoverable_input_tax_base),
        "withholding_payable_base": str(row.withholding_payable_base),
        "reverse_charge_output_tax_base": str(row.reverse_charge_output_tax_base),
        "adjustment_amount_base": str(row.adjustment_amount_base),
        "adjustment_reason": row.adjustment_reason,
        "carry_forward_credit_applied_base": str(row.carry_forward_credit_applied_base),
        "carry_forward_source_return_id": row.carry_forward_source_return_id,
        "carry_forward_credit_used_base": str(row.carry_forward_credit_used_base),
        "net_tax_payable_base": str(row.net_tax_payable_base),
        "credit_to_carry_forward_base": str(row.credit_to_carry_forward_base),
        "source_count": row.source_count, "snapshot_hash": row.snapshot_hash,
        "created_by": row.created_by, "reviewed_by": row.reviewed_by,
        "approved_by": row.approved_by, "created_at": row.created_at,
        "reviewed_at": row.reviewed_at, "approved_at": row.approved_at,
        "adjusted_by": row.adjusted_by, "adjusted_at": row.adjusted_at,
        "voided_by": row.voided_by, "voided_at": row.voided_at,
    }


def _tax_return_line_out(row):
    fields = (
        "id", "source_type", "source_id", "source_line_id", "source_number",
        "source_date", "source_currency", "exchange_rate", "tax_code_id",
        "tax_code", "tax_treatment", "taxable_base", "tax_amount",
        "output_tax_amount", "recoverable_tax_amount", "nonrecoverable_tax_amount",
        "withholding_amount", "reverse_charge_output_amount", "base_taxable_base",
        "base_tax_amount", "base_output_tax_amount", "base_recoverable_tax_amount",
        "base_nonrecoverable_tax_amount", "base_withholding_amount",
        "base_reverse_charge_output_amount", "snapshot_json",
    )
    result = {key: getattr(row, key) for key in fields}
    return result


def _tax_source_line(db, company_id, source_type, invoice, journal, line,
                     source_date, source_number, reversal=False):
    sign = Decimal("-1") if (reversal or source_type == "sales_credit_note") else Decimal("1")
    rate = Decimal(str(journal.exchange_rate or 1))
    if rate <= 0:
        raise HTTPException(409, "A source journal has an invalid exchange rate")
    treatment = line.tax_treatment
    tax_amount = Decimal(str(line.tax_amount or 0))
    taxable_base = Decimal(str(
        line.taxable_base if line.taxable_base is not None
        else getattr(line, "line_total", Decimal("0"))
    ))
    if source_type in ("sales_invoice", "sales_credit_note"):
        output_tax = tax_amount if treatment not in {"reverse_charge", "withholding"} else Decimal("0")
        recoverable = Decimal("0")
        nonrecoverable = Decimal("0")
        withholding = Decimal(str(getattr(line, "withholding_amount", 0) or 0))
        reverse_output = Decimal("0")
    else:
        output_tax = Decimal("0")
        recoverable = Decimal(str(getattr(line, "recoverable_tax_amount", 0) or 0))
        nonrecoverable = Decimal(str(getattr(line, "nonrecoverable_tax_amount", 0) or 0))
        withholding = Decimal(str(getattr(line, "withholding_amount", 0) or 0))
        reverse_output = tax_amount if treatment == "reverse_charge" else Decimal("0")

    values = {
        "taxable_base": taxable_base * sign,
        "tax_amount": tax_amount * sign,
        "output_tax_amount": output_tax * sign,
        "recoverable_tax_amount": recoverable * sign,
        "nonrecoverable_tax_amount": nonrecoverable * sign,
        "withholding_amount": withholding * sign,
        "reverse_charge_output_amount": reverse_output * sign,
    }
    base_values = {
        "base_taxable_base": (values["taxable_base"] * rate).quantize(Decimal("0.0001")),
        "base_tax_amount": (values["tax_amount"] * rate).quantize(Decimal("0.0001")),
        "base_output_tax_amount": (values["output_tax_amount"] * rate).quantize(Decimal("0.0001")),
        "base_recoverable_tax_amount": (values["recoverable_tax_amount"] * rate).quantize(Decimal("0.0001")),
        "base_nonrecoverable_tax_amount": (values["nonrecoverable_tax_amount"] * rate).quantize(Decimal("0.0001")),
        "base_withholding_amount": (values["withholding_amount"] * rate).quantize(Decimal("0.0001")),
        "base_reverse_charge_output_amount": (values["reverse_charge_output_amount"] * rate).quantize(Decimal("0.0001")),
    }
    code = db.scalar(select(CompanyTaxCode).where(CompanyTaxCode.company_id == company_id, CompanyTaxCode.id == line.tax_code_id)) if line.tax_code_id else None
    source_line_id = (
        str(uuid5(NAMESPACE_URL, f"nova-tax-return-reversal:{journal.id}:{line.id}"))
        if reversal else line.id
    )
    snapshot = {
        "source_type": source_type, "source_id": invoice.id,
        "source_line_id": line.id, "source_journal_id": journal.id,
        "reversal": reversal, "reversal_journal_id": journal.id if reversal else None,
        "tax_code_id": line.tax_code_id, "tax_code": code.code if code else None,
        "tax_treatment": treatment, "tax_snapshot_json": getattr(line, "tax_snapshot_json", None),
        **{key: str(value) for key, value in values.items()},
        **{key: str(value) for key, value in base_values.items()},
        "exchange_rate": str(rate), "source_currency": invoice.currency,
        "source_date": source_date.isoformat(), "source_number": source_number,
    }
    return {
        "company_id": company_id, "source_type": source_type,
        "source_id": invoice.id, "source_line_id": source_line_id,
        "source_number": source_number, "source_date": source_date,
        "source_currency": str(invoice.currency).upper(),
        "exchange_rate": rate, "tax_code_id": line.tax_code_id,
        "tax_code": code.code if code else None, "tax_treatment": treatment,
        **values, **base_values,
        "snapshot_json": json.dumps(snapshot, sort_keys=True, default=str),
    }


def _tax_return_detail(db, row):
    lines = db.scalars(select(CompanyTaxReturnLine).where(
        CompanyTaxReturnLine.company_id == row.company_id,
        CompanyTaxReturnLine.return_id == row.id,
    ).order_by(CompanyTaxReturnLine.source_date, CompanyTaxReturnLine.source_number,
               CompanyTaxReturnLine.source_line_id)).all()
    result = _tax_return_out(row)
    result["lines"] = [_tax_return_line_out(line) for line in lines]
    return result


@router.get("/returns")
def tax_return_list(company_id: str, limit: int = 100,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user)
    rows = db.scalars(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id,
    ).order_by(CompanyTaxReturn.period_end.desc(), CompanyTaxReturn.revision_number.desc())
      .limit(max(1, min(limit, 250)))).all()
    return [_tax_return_out(row) for row in rows]


@router.post("/returns/draft", status_code=201)
def tax_return_draft(company_id: str, payload: TaxReturnDraftIn,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    company = access(db, company_id, user, True)
    # Serialize revision-number allocation and open-return checks per company.
    # Without this lock, concurrent draft requests can both observe the same
    # latest revision and race the unique period/revision constraint.
    company = db.scalar(
        select(Company).where(Company.id == company_id).with_for_update()
    )
    if company is None:
        raise HTTPException(404, "Company not found")
    if payload.period_end < payload.period_start:
        raise HTTPException(422, "Tax return period end must not precede its start")
    if payload.adjustment_amount_base != 0 and not (payload.adjustment_reason or "").strip():
        raise HTTPException(422, "A reason is required for a manual tax-return adjustment")
    profile = db.scalar(select(CompanyTaxProfile).where(
        CompanyTaxProfile.company_id == company_id,
        CompanyTaxProfile.status == "active",
    ))
    if profile is None:
        raise HTTPException(409, "Activate the company's tax profile before preparing a return")
    base_currency = str(company.currency or "").upper()
    filing_currency = str(profile.filing_currency or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", base_currency) or not re.fullmatch(r"[A-Z]{3}", filing_currency) or filing_currency != base_currency:
        raise HTTPException(
            409,
            "Tax return filing currency must currently equal the company base currency; configure a supported filing-currency conversion before filing in another currency.",
        )
    if profile.effective_from and payload.period_start < profile.effective_from:
        raise HTTPException(409, "The tax return period begins before the active tax profile")
    if profile.effective_to and payload.period_end > profile.effective_to:
        raise HTTPException(409, "The tax return period extends beyond the active tax profile")

    latest = db.scalar(select(func.max(CompanyTaxReturn.revision_number)).where(
        CompanyTaxReturn.company_id == company_id,
        CompanyTaxReturn.period_start == payload.period_start,
        CompanyTaxReturn.period_end == payload.period_end,
    ))
    revision = int(latest or 0) + 1
    active_revision = db.scalar(select(CompanyTaxReturn.id).where(
        CompanyTaxReturn.company_id == company_id,
        CompanyTaxReturn.period_start == payload.period_start,
        CompanyTaxReturn.period_end == payload.period_end,
        CompanyTaxReturn.status.in_(("draft", "reviewed")),
    ).limit(1))
    if active_revision:
        raise HTTPException(409, "An open draft or reviewed return already exists for this period")

    source_rows = []
    totals = {
        "output_tax_base": Decimal("0"),
        "recoverable_input_tax_base": Decimal("0"),
        "nonrecoverable_input_tax_base": Decimal("0"),
        "withholding_payable_base": Decimal("0"),
        "reverse_charge_output_tax_base": Decimal("0"),
    }
    start_dt = datetime.combine(payload.period_start, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(payload.period_end + timedelta(days=1), time.min, tzinfo=timezone.utc)

    ar_invoices = db.scalars(select(ARInvoice).where(
        ARInvoice.company_id == company_id,
        ARInvoice.invoice_date >= payload.period_start,
        ARInvoice.invoice_date <= payload.period_end,
    )).all()
    for invoice in ar_invoices:
        if invoice.status == "void":
            continue
        lines = db.scalars(select(ARInvoiceLine).where(
            ARInvoiceLine.company_id == company_id,
            ARInvoiceLine.invoice_id == invoice.id,
            ARInvoiceLine.tax_code_id.is_not(None),
        )).all()
        if not lines:
            continue
        if invoice.status != "posted":
            raise HTTPException(409, f"Tax-coded sales invoice {invoice.invoice_number} is not posted")
        journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "ar_invoice",
            JournalEntry.reference_id == invoice.id,
            JournalEntry.status == "posted",
        ).order_by(JournalEntry.created_at.desc()).limit(1))
        if journal is None:
            raise HTTPException(409, f"Posted sales invoice {invoice.invoice_number} has no posted tax journal")
        for line in lines:
            row = _tax_source_line(db, company_id, "sales_invoice", invoice, journal, line,
                                   invoice.invoice_date, invoice.invoice_number)
            source_rows.append(row)
            totals["output_tax_base"] += Decimal(str(row["base_output_tax_amount"]))

    # Credit notes reduce output tax in the period in which they are issued.
    credit_notes = db.scalars(select(ARCreditNote).where(
        ARCreditNote.company_id == company_id,
        ARCreditNote.credit_note_date >= payload.period_start,
        ARCreditNote.credit_note_date <= payload.period_end,
        ARCreditNote.status == "posted",
    )).all()
    for credit_note in credit_notes:
        original_invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == credit_note.invoice_id
        ))
        if original_invoice is None or original_invoice.customer_id != credit_note.customer_id:
            raise HTTPException(409, f"Sales credit note {credit_note.credit_note_number} has no valid original invoice reference")
        journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "ar_credit_note",
            JournalEntry.reference_id == credit_note.id,
            JournalEntry.status == "posted",
        ).order_by(JournalEntry.created_at.desc()).limit(1))
        if journal is None:
            raise HTTPException(409, f"Posted sales credit note {credit_note.credit_note_number} has no posted tax journal")
        lines = db.scalars(select(ARCreditNoteLine).where(
            ARCreditNoteLine.company_id == company_id,
            ARCreditNoteLine.credit_note_id == credit_note.id,
            ARCreditNoteLine.tax_code_id.is_not(None),
        )).all()
        for line in lines:
            row = _tax_source_line(db, company_id, "sales_credit_note", credit_note, journal, line,
                                   credit_note.credit_note_date, credit_note.credit_note_number)
            snapshot = json.loads(row["snapshot_json"])
            snapshot["original_invoice_id"] = original_invoice.id
            snapshot["original_invoice_number"] = original_invoice.invoice_number
            row["snapshot_json"] = json.dumps(snapshot, sort_keys=True, default=str)
            source_rows.append(row)
            totals["output_tax_base"] += Decimal(str(row["base_output_tax_amount"]))

    ap_invoices = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.invoice_date >= start_dt,
        AccountsInvoice.invoice_date < end_dt,
        AccountsInvoice.status.in_(("approved", "reversed")),
    )).all()
    for invoice in ap_invoices:
        # Approved invoices and invoices reversed in this same filing period
        # both remain source documents: the original tax is included here and
        # the posted reversal is added below as a separate negative source.
        lines = db.scalars(select(AccountsInvoiceLine).where(
            AccountsInvoiceLine.company_id == company_id,
            AccountsInvoiceLine.invoice_id == invoice.id,
            AccountsInvoiceLine.tax_code_id.is_not(None),
        )).all()
        if not lines:
            continue
        journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id == invoice.id,
            JournalEntry.status == "posted",
        ).order_by(JournalEntry.created_at.desc()).limit(1))
        if journal is None:
            raise HTTPException(409, f"Tax-coded supplier invoice {invoice.invoice_number} has no posted tax journal")
        for line in lines:
            row = _tax_source_line(db, company_id, "supplier_invoice", invoice, journal, line,
                                   invoice.invoice_date.date(), invoice.invoice_number)
            source_rows.append(row)
            totals["recoverable_input_tax_base"] += Decimal(str(row["base_recoverable_tax_amount"]))
            totals["nonrecoverable_input_tax_base"] += Decimal(str(row["base_nonrecoverable_tax_amount"]))
            totals["withholding_payable_base"] += Decimal(str(row["base_withholding_amount"]))
            totals["reverse_charge_output_tax_base"] += Decimal(str(row["base_reverse_charge_output_amount"]))

    # Include posted reversals in the period as negative source snapshots, even when
    # the original invoice was filed in an earlier period.
    reversals = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.status == "posted",
        JournalEntry.entry_date >= payload.period_start,
        JournalEntry.entry_date <= payload.period_end,
    )).all()
    for reversal in reversals:
        original = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == reversal.reference_id,
            JournalEntry.status == "posted",
        ))
        if original is None or original.reference_type not in {"ar_invoice", "supplier_invoice"}:
            continue
        if original.reference_type == "ar_invoice":
            invoice = db.get(ARInvoice, original.reference_id)
            if invoice is None or invoice.company_id != company_id:
                continue
            source_type = "sales_invoice"
            lines = db.scalars(select(ARInvoiceLine).where(
                ARInvoiceLine.company_id == company_id, ARInvoiceLine.invoice_id == invoice.id,
                ARInvoiceLine.tax_code_id.is_not(None),
            )).all()
        else:
            invoice = db.get(AccountsInvoice, original.reference_id)
            if invoice is None or invoice.company_id != company_id:
                continue
            source_type = "supplier_invoice"
            lines = db.scalars(select(AccountsInvoiceLine).where(
                AccountsInvoiceLine.company_id == company_id, AccountsInvoiceLine.invoice_id == invoice.id,
                AccountsInvoiceLine.tax_code_id.is_not(None),
            )).all()
        for line in lines:
            row = _tax_source_line(db, company_id, source_type, invoice, reversal, line,
                                   reversal.entry_date, f"REV-{reversal.entry_number}", reversal=True)
            source_rows.append(row)
            if source_type == "sales_invoice":
                totals["output_tax_base"] += Decimal(str(row["base_output_tax_amount"]))
            else:
                totals["recoverable_input_tax_base"] += Decimal(str(row["base_recoverable_tax_amount"]))
                totals["nonrecoverable_input_tax_base"] += Decimal(str(row["base_nonrecoverable_tax_amount"]))
                totals["withholding_payable_base"] += Decimal(str(row["base_withholding_amount"]))
                totals["reverse_charge_output_tax_base"] += Decimal(str(row["base_reverse_charge_output_amount"]))

    for key in totals:
        totals[key] = totals[key].quantize(Decimal("0.0001"))
    adjustment = payload.adjustment_amount_base.quantize(Decimal("0.0001"))
    pre_credit = (
        totals["output_tax_base"] + totals["reverse_charge_output_tax_base"]
        + totals["withholding_payable_base"]
        - totals["recoverable_input_tax_base"] + adjustment
    ).quantize(Decimal("0.0001"))

    carry_source = None
    available_credit = Decimal("0")
    if payload.carry_forward_source_return_id:
        carry_source = db.scalar(select(CompanyTaxReturn).where(
            CompanyTaxReturn.company_id == company_id,
            CompanyTaxReturn.id == payload.carry_forward_source_return_id,
            CompanyTaxReturn.status == "approved",
        ).with_for_update())
        if carry_source is None:
            raise HTTPException(404, "Approved carry-forward source return not found in this company")
        if carry_source.filing_currency != filing_currency or carry_source.base_currency != base_currency:
            raise HTTPException(409, "Carry-forward source return uses a different filing or base currency")
        if carry_source.period_end >= payload.period_start:
            raise HTTPException(409, "Carry-forward credit must come from an earlier tax period")
        used = db.scalar(select(func.coalesce(func.sum(CompanyTaxReturn.carry_forward_credit_used_base), 0)).where(
            CompanyTaxReturn.company_id == company_id,
            CompanyTaxReturn.carry_forward_source_return_id == carry_source.id,
            CompanyTaxReturn.status != "void",
        ))
        available_credit = (
            Decimal(str(carry_source.credit_to_carry_forward_base))
            - Decimal(str(used or 0))
        ).quantize(Decimal("0.0001"))
        if available_credit <= 0:
            raise HTTPException(409, "The selected carry-forward credit has already been fully used")

    carry_applied = min(available_credit, max(Decimal("0"), pre_credit)).quantize(Decimal("0.0001"))
    if carry_source is not None and carry_applied <= 0:
        raise HTTPException(409, "Carry-forward credit cannot be applied when this return has no tax payable")
    if carry_applied <= 0:
        carry_source = None
    net_payable = max(Decimal("0"), pre_credit - carry_applied).quantize(Decimal("0.0001"))
    carry_credit = max(Decimal("0"), -pre_credit).quantize(Decimal("0.0001"))
    hash_payload = {
        "company_id": company_id, "period_start": payload.period_start.isoformat(),
        "period_end": payload.period_end.isoformat(), "revision_number": revision,
        "filing_currency": filing_currency, "base_currency": base_currency,
        "totals": {key: str(value) for key, value in totals.items()},
        "adjustment_amount_base": str(adjustment),
        "adjustment_reason": payload.adjustment_reason,
        "carry_forward_source_return_id": carry_source.id if carry_source else None,
        "carry_forward_credit_applied_base": str(carry_applied),
        "lines": source_rows,
    }
    snapshot_hash = sha256(json.dumps(hash_payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    row = CompanyTaxReturn(
        company_id=company_id, period_start=payload.period_start, period_end=payload.period_end,
        revision_number=revision, filing_currency=filing_currency, base_currency=base_currency,
        status="draft", output_tax_base=totals["output_tax_base"],
        recoverable_input_tax_base=totals["recoverable_input_tax_base"],
        nonrecoverable_input_tax_base=totals["nonrecoverable_input_tax_base"],
        withholding_payable_base=totals["withholding_payable_base"],
        reverse_charge_output_tax_base=totals["reverse_charge_output_tax_base"],
        adjustment_amount_base=adjustment, adjustment_reason=(payload.adjustment_reason or "").strip() or None,
        carry_forward_credit_applied_base=carry_applied,
        carry_forward_source_return_id=carry_source.id if carry_source else None,
        carry_forward_credit_used_base=carry_applied,
        net_tax_payable_base=net_payable, credit_to_carry_forward_base=carry_credit,
        source_count=len(source_rows), snapshot_hash=snapshot_hash, created_by=user.id,
        adjusted_by=user.id if adjustment != 0 or carry_applied > 0 else None,
        adjusted_at=datetime.now(timezone.utc) if adjustment != 0 or carry_applied > 0 else None,
    )
    db.add(row)
    try:
        db.flush()
        for item in source_rows:
            db.add(CompanyTaxReturnLine(return_id=row.id, **item))
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A tax return revision or source snapshot conflicts with an existing record")
    return _tax_return_detail(db, row)


@router.get("/returns/{return_id}")
def tax_return_get(company_id: str, return_id: str,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id, CompanyTaxReturn.id == return_id,
    ))
    if row is None:
        raise HTTPException(404, "Tax return not found")
    return _tax_return_detail(db, row)


@router.post("/returns/{return_id}/review")
def tax_return_review(company_id: str, return_id: str,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user, True)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id, CompanyTaxReturn.id == return_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Tax return not found")
    if row.status != "draft":
        raise HTTPException(409, "Only a draft tax return can be reviewed")
    _assert_tax_maker_checker(db, company_id, user,
                              {row.created_by, row.adjusted_by}, "reviewer")
    row.status = "reviewed"
    row.reviewed_by = user.id
    row.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return _tax_return_out(row)


@router.post("/returns/{return_id}/approve")
def tax_return_approve(company_id: str, return_id: str,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user, True)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id, CompanyTaxReturn.id == return_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Tax return not found")
    if row.status != "reviewed":
        raise HTTPException(409, "Only a reviewed tax return can be approved")
    _assert_tax_maker_checker(db, company_id, user,
                              {row.created_by, row.adjusted_by, row.reviewed_by}, "approver")
    row.status = "approved"
    row.approved_by = user.id
    row.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return _tax_return_out(row)


@router.post("/returns/{return_id}/void")
def tax_return_void(company_id: str, return_id: str,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user, True)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id, CompanyTaxReturn.id == return_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Tax return not found")
    if row.status not in {"draft", "reviewed"}:
        raise HTTPException(409, "Only draft or reviewed tax returns can be voided")
    row.status = "void"
    row.voided_by = user.id
    row.voided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return _tax_return_out(row)


@router.get("/returns/{return_id}/export")
def tax_return_export(company_id: str, return_id: str,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id, CompanyTaxReturn.id == return_id,
    ))
    if row is None:
        raise HTTPException(404, "Tax return not found")
    if row.status not in ("reviewed", "approved"):
        raise HTTPException(409, "Only reviewed or approved tax returns can be exported")
    lines = db.scalars(select(CompanyTaxReturnLine).where(
        CompanyTaxReturnLine.company_id == company_id,
        CompanyTaxReturnLine.return_id == row.id,
    ).order_by(CompanyTaxReturnLine.source_date, CompanyTaxReturnLine.source_number)).all()
    output_buffer = io.StringIO()
    writer = csv.writer(output_buffer)
    writer.writerow(["record_type", "source_type", "source_number", "source_date", "source_currency",
                     "exchange_rate", "tax_code", "tax_treatment", "taxable_base", "tax_amount",
                     "output_tax_amount", "recoverable_input_tax", "nonrecoverable_input_tax",
                     "withholding_amount", "reverse_charge_output_amount", "base_taxable_base",
                     "base_tax_amount", "base_output_tax_amount", "base_recoverable_input_tax",
                     "base_nonrecoverable_input_tax", "base_withholding_amount",
                     "base_reverse_charge_output_amount", "adjustment_amount_base",
                     "carry_forward_credit_applied_base", "net_tax_payable_base",
                     "credit_to_carry_forward_base", "snapshot_hash", "adjustment_reason", "carry_forward_source_return_id"])
    safe_text = lambda value: ("\'" + str(value)) if str(value or "").startswith(("=", "+", "-", "@")) else ("" if value is None else str(value))
    writer.writerow(["summary", "", "", "", row.filing_currency, "", "", "",
                     "", "", str(row.output_tax_base), str(row.recoverable_input_tax_base),
                     str(row.nonrecoverable_input_tax_base), str(row.withholding_payable_base),
                     str(row.reverse_charge_output_tax_base), "", "", "", "", "", "", "",
                     str(row.adjustment_amount_base), str(row.carry_forward_credit_applied_base),
                     str(row.net_tax_payable_base), str(row.credit_to_carry_forward_base),
                     row.snapshot_hash, safe_text(row.adjustment_reason), safe_text(row.carry_forward_source_return_id)])
    for line in lines:
        safe_text = lambda value: ("'" + str(value)) if str(value or "").startswith(("=", "+", "-", "@")) else ("" if value is None else str(value))
        writer.writerow(["source", line.source_type, safe_text(line.source_number), line.source_date,
            safe_text(line.source_currency), line.exchange_rate, safe_text(line.tax_code), safe_text(line.tax_treatment),
            line.taxable_base, line.tax_amount, line.output_tax_amount,
            line.recoverable_tax_amount, line.nonrecoverable_tax_amount, line.withholding_amount,
            line.reverse_charge_output_amount, line.base_taxable_base, line.base_tax_amount,
            line.base_output_tax_amount, line.base_recoverable_tax_amount,
            line.base_nonrecoverable_tax_amount, line.base_withholding_amount,
            line.base_reverse_charge_output_amount, "", "", "", "", "", "", ""])
    filename = f"tax-return-{row.period_start.isoformat()}-{row.period_end.isoformat()}-r{row.revision_number}.csv"
    return Response(
        content=output_buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _refresh_tax_return_hash(db, row):
    lines = db.scalars(select(CompanyTaxReturnLine).where(
        CompanyTaxReturnLine.company_id == row.company_id,
        CompanyTaxReturnLine.return_id == row.id,
    ).order_by(CompanyTaxReturnLine.source_date, CompanyTaxReturnLine.source_number,
               CompanyTaxReturnLine.source_line_id)).all()
    payload = {
        "company_id": row.company_id, "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(), "revision_number": row.revision_number,
        "filing_currency": row.filing_currency, "base_currency": row.base_currency,
        "output_tax_base": str(row.output_tax_base),
        "recoverable_input_tax_base": str(row.recoverable_input_tax_base),
        "nonrecoverable_input_tax_base": str(row.nonrecoverable_input_tax_base),
        "withholding_payable_base": str(row.withholding_payable_base),
        "reverse_charge_output_tax_base": str(row.reverse_charge_output_tax_base),
        "adjustment_amount_base": str(row.adjustment_amount_base),
        "adjustment_reason": row.adjustment_reason,
        "carry_forward_credit_applied_base": str(row.carry_forward_credit_applied_base),
        "carry_forward_source_return_id": row.carry_forward_source_return_id,
        "lines": [json.loads(line.snapshot_json) for line in lines],
    }
    row.snapshot_hash = sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode()).hexdigest()


@router.put("/returns/{return_id}/adjustments")
def update_tax_return_adjustments(company_id: str, return_id: str,
                                  payload: TaxReturnAdjustmentIn,
                                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    access(db, company_id, user, True)
    row = db.scalar(select(CompanyTaxReturn).where(
        CompanyTaxReturn.company_id == company_id,
        CompanyTaxReturn.id == return_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Tax return not found")
    if row.status != "draft":
        raise HTTPException(409, "Only draft tax returns can be adjusted")

    adjustment = payload.adjustment_amount_base.quantize(Decimal("0.0001"))
    reason = (payload.adjustment_reason or "").strip() or None
    carry = payload.carry_forward_credit_applied_base.quantize(Decimal("0.0001"))
    if adjustment != 0 and not reason:
        raise HTTPException(422, "A reason is required for a manual tax-return adjustment")
    pre_credit = (
        Decimal(str(row.output_tax_base))
        + Decimal(str(row.reverse_charge_output_tax_base))
        + Decimal(str(row.withholding_payable_base))
        - Decimal(str(row.recoverable_input_tax_base))
        + adjustment
    ).quantize(Decimal("0.0001"))
    if carry > max(pre_credit, Decimal("0")):
        raise HTTPException(422, "Carry-forward credit cannot exceed the tax payable before applying the credit")

    source = None
    if carry > 0:
        if not payload.carry_forward_source_return_id:
            raise HTTPException(422, "Select the approved prior return that carries this tax credit")
        source = db.scalar(select(CompanyTaxReturn).where(
            CompanyTaxReturn.company_id == company_id,
            CompanyTaxReturn.id == payload.carry_forward_source_return_id,
            CompanyTaxReturn.status == "approved",
        ).with_for_update())
        if source is None:
            raise HTTPException(404, "Approved carry-forward source return not found in this company")
        if source.period_end >= row.period_start:
            raise HTTPException(409, "Carry-forward credit must come from an earlier tax period")
        if source.filing_currency != row.filing_currency or source.base_currency != row.base_currency:
            raise HTTPException(409, "Carry-forward source return uses a different filing or base currency")
        used_elsewhere = db.scalar(select(func.coalesce(func.sum(
            CompanyTaxReturn.carry_forward_credit_used_base
        ), 0)).where(
            CompanyTaxReturn.company_id == company_id,
            CompanyTaxReturn.carry_forward_source_return_id == source.id,
            CompanyTaxReturn.status != "void",
            CompanyTaxReturn.id != row.id,
        ))
        available = (
            Decimal(str(source.credit_to_carry_forward_base))
            - Decimal(str(used_elsewhere or 0))
        ).quantize(Decimal("0.0001"))
        if carry > available:
            raise HTTPException(422, "Applied carry-forward credit exceeds the unused credit from the source return")
    elif payload.carry_forward_source_return_id:
        raise HTTPException(422, "A carry-forward source is not needed when no credit is applied")

    row.adjustment_amount_base = adjustment
    row.adjustment_reason = reason
    row.carry_forward_credit_applied_base = carry
    row.carry_forward_source_return_id = source.id if source else None
    row.carry_forward_credit_used_base = carry
    row.adjusted_by = user.id
    row.adjusted_at = datetime.now(timezone.utc)
    net = (pre_credit - carry).quantize(Decimal("0.0001"))
    row.net_tax_payable_base = max(net, Decimal("0"))
    row.credit_to_carry_forward_base = max(-pre_credit, Decimal("0"))
    _refresh_tax_return_hash(db, row)
    db.commit()
    db.refresh(row)
    return _tax_return_detail(db, row)
