"""Accounts receivable: company-scoped customer, sales invoice and receipt workflows.

Invoices and receipts create balanced GL drafts; finance must review and post them.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.quotations import require_company_access
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.ar_models import ARCustomer, ARInvoice, ARInvoiceLine, ARPayment, ARPaymentAllocation, ARCreditNote, ARCreditNoteLine
from app.procurement.bank_models import BankAccount
from app.procurement.tax_models import CompanyTaxProfile, CompanyTaxCode, CompanyTaxRuleVersion
from app.procurement.tax_calculator import calculate_tax
from app.security import get_current_user

router = APIRouter(prefix="/procurement/companies/{company_id}/receivables", tags=["Accounts Receivable"])
# finance_manager included per the enterprise permission matrix
# (finance operate/approve); sales invoice issue/post delegates here.
# Batch 7: GM/board/auditor read (matrix finance read); sales_manager
# reads receivables for customer context. HR/procurement denied.
READ_ROLES = ("company_admin", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk", "sales_manager")
WRITE_ROLES = ("company_admin", "finance_manager", "accounts_manager")
Q4 = Decimal("0.0001")
Q8 = Decimal("0.00000001")


def _member(db, company_id, user, write=False):
    member = require_company_access(db, company_id, user, write=False)
    allowed = WRITE_ROLES if write else READ_ROLES
    if member.role not in allowed:
        raise HTTPException(403, "You do not have permission to access accounts receivable")
    return member


def _assert_invoice_issue_sod(db, company_id, user, row):
    """Issuer must differ from invoice creator when another eligible
    write-role member exists. Sole-operator waiver: with no other eligible
    member the creator may issue (the GL journal still needs posting, which
    is the downstream checker step). Receipt recording has no approval step
    in AR (it creates a draft journal pending GL posting), so no SoD is
    applied there; credit-note issue already enforces hard SoD.
    """
    if row.created_by != user.id:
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
    if eligible - {row.created_by}:
        raise HTTPException(403, "A different authorized finance user must issue this invoice")


def _base_currency(db, company_id):
    company = db.get(Company, company_id)
    currency = str(getattr(company, "currency", "") or "").upper() if company else ""
    if not company:
        raise HTTPException(404, "Company not found")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(409, "Set the company base currency before using receivables")
    return currency


def _system_account(db, company_id, key):
    defaults = {
        "accounts_receivable": ("1100", "Trade receivables", "asset", "debit"),
        "sales": ("4000", "Sales revenue", "revenue", "credit"),
        "tax_payable": ("2100", "Tax payable", "liability", "credit"),
        "bank": ("1010", "Bank accounts", "asset", "debit"),
        "fx_gain": ("7090", "Foreign exchange gains", "revenue", "credit"),
        "fx_loss": ("6090", "Foreign exchange losses", "expense", "debit"),
    }
    code, name, kind, normal = defaults[key]
    row = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.system_key == key
    ))
    if row:
        if not row.is_active or row.account_type != kind or row.normal_balance != normal:
            raise HTTPException(409, f"The {key} ledger mapping is inactive or invalid")
        return row
    conflict = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.code == code
    ))
    if conflict:
        raise HTTPException(409, f"Assign a valid {key} system mapping in the chart of accounts")
    row = LedgerAccount(company_id=company_id, code=code, name=name,
                        account_type=kind, normal_balance=normal, system_key=key)
    db.add(row)
    db.flush()
    return row


def _period(db, company_id, on_date):
    row = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.status == "open",
        FiscalPeriod.start_date <= on_date,
        FiscalPeriod.end_date >= on_date,
    ).with_for_update())
    if not row:
        raise HTTPException(409, "Create or open a fiscal period covering the transaction date")
    return row


def _journal(db, company_id, user_id, on_date, currency, base_currency, rate,
             description, reference_type, reference_id, lines, idempotency_key):
    period = _period(db, company_id, on_date)
    total_debit = sum((x[1] for x in lines), Decimal("0"))
    total_credit = sum((x[2] for x in lines), Decimal("0"))
    if total_debit <= 0 or total_debit != total_credit:
        raise HTTPException(422, "Generated journal is not balanced")
    request_hash = sha256(json.dumps({
        "date": on_date.isoformat(), "currency": currency, "rate": str(rate),
        "description": description, "reference_type": reference_type,
        "reference_id": reference_id,
        "lines": [[a.id, str(d), str(c)] for a, d, c in lines],
    }, sort_keys=True).encode()).hexdigest()
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.idempotency_key == idempotency_key,
    ))
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Journal idempotency key conflicts with another request")
        return existing
    entry_id = str(uuid4())
    row = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{on_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=on_date, description=description, currency=currency,
        base_currency=base_currency, exchange_rate=rate, status="draft",
        reference_type=reference_type, reference_id=reference_id,
        idempotency_key=idempotency_key, request_hash=request_hash,
        created_by=user_id,
    )
    db.add(row)
    normalized = []
    base_debit_total = Decimal("0")
    base_credit_total = Decimal("0")
    for account, debit, credit in lines:
        base_debit = (debit * rate).quantize(Q4, rounding=ROUND_HALF_UP)
        base_credit = (credit * rate).quantize(Q4, rounding=ROUND_HALF_UP)
        base_debit_total += base_debit
        base_credit_total += base_credit
        normalized.append([account, debit, credit, base_debit, base_credit])
    delta = base_debit_total - base_credit_total
    if delta:
        if abs(delta) > Q4 * len(normalized):
            raise HTTPException(422, "Base-currency rounding difference exceeds permitted precision")
        if delta < 0:
            target = next((x for x in reversed(normalized) if x[1] > 0), None)
            if target is None:
                raise HTTPException(422, "Unable to balance base-currency debit rounding")
            target[3] += abs(delta)
        else:
            target = next((x for x in reversed(normalized) if x[2] > 0), None)
            if target is None:
                raise HTTPException(422, "Unable to balance base-currency credit rounding")
            target[4] += abs(delta)
    for account, debit, credit, base_debit, base_credit in normalized:
        db.add(JournalLine(
            company_id=company_id, entry_id=entry_id, account_id=account.id,
            description=description[:300], debit=debit, credit=credit,
            base_debit=base_debit, base_credit=base_credit,
        ))
    db.flush()
    return row


def _posted_receipt_allocations(db, company_id, invoice_id, as_of=None):
    """Return allocations backed by posted receipts not reversed as of the cutoff."""
    receipt_journal = aliased(JournalEntry)
    reversal_journal = aliased(JournalEntry)
    reversal_exists = select(reversal_journal.id).where(
        reversal_journal.company_id == company_id,
        reversal_journal.reference_type == "reversal",
        reversal_journal.reference_id == receipt_journal.id,
        reversal_journal.status == "posted",
    )
    if as_of is not None:
        reversal_exists = reversal_exists.where(reversal_journal.entry_date <= as_of)
    query = select(func.coalesce(func.sum(ARPaymentAllocation.amount), 0)).select_from(
        ARPaymentAllocation
    ).join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id).join(
        receipt_journal, receipt_journal.id == ARPayment.journal_entry_id
    ).where(
        ARPaymentAllocation.company_id == company_id,
        ARPaymentAllocation.invoice_id == invoice_id,
        ARPayment.status == "posted",
        receipt_journal.company_id == company_id,
        receipt_journal.reference_type == "ar_payment",
        receipt_journal.status == "posted",
    )
    if as_of is not None:
        query = query.where(receipt_journal.entry_date <= as_of)
    return Decimal(str(db.scalar(query.where(~reversal_exists.exists())) or 0))

def _assert_credit_limit(db, company_id, row):
    """Block issuing an invoice that would exceed the customer's credit limit.

    Enforced at issue (the commitment point; drafts are harmless). A limit
    of 0 means unlimited. Exposure is the customer's outstanding balance on
    posted and pending-post invoices in the SAME currency as this invoice
    (total less posted receipts and posted credit notes, floored per
    invoice) plus this invoice's total. Other-currency exposure is not
    counted: the limit carries no currency of its own and no FX conversion
    is applied, so multi-currency customers need a limit per the currency
    they are billed in. There is no admin override; collect payment, issue
    a credit note, or raise the customer's limit first.
    """
    customer = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == row.customer_id
    ).with_for_update())
    if customer is None:
        raise HTTPException(404, "Customer not found")
    limit = Decimal(str(customer.credit_limit or 0))
    if limit <= 0:
        return
    outstanding = Decimal("0")
    others = db.scalars(select(ARInvoice).where(
        ARInvoice.company_id == company_id,
        ARInvoice.customer_id == row.customer_id,
        ARInvoice.currency == row.currency,
        ARInvoice.status.in_(("posted", "pending_post")),
        ARInvoice.id != row.id,
    )).all()
    for other in others:
        paid = _posted_receipt_allocations(db, company_id, other.id)
        credited = Decimal(str(db.scalar(select(func.coalesce(func.sum(ARCreditNote.total_amount), 0)).where(
            ARCreditNote.company_id == company_id, ARCreditNote.invoice_id == other.id,
            ARCreditNote.status == "posted")) or 0))
        outstanding += max(Decimal("0"), Decimal(str(other.total_amount)) - paid - credited)
    total = Decimal(str(row.total_amount))
    if outstanding + total > limit:
        raise HTTPException(
            409,
            f"Credit limit exceeded for customer {customer.customer_code}: "
            f"outstanding {outstanding} {row.currency} plus this invoice {total} "
            f"{row.currency} exceeds the credit limit of {limit} {row.currency}. "
            "Collect payment, issue a credit note, or raise the customer's credit limit first.",
        )

def _invoice_out(db, row):
    lines = db.scalars(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == row.company_id, ARInvoiceLine.invoice_id == row.id
    ).order_by(ARInvoiceLine.id)).all()
    paid = _posted_receipt_allocations(db, row.company_id, row.id)
    credited = Decimal(str(db.scalar(select(func.coalesce(func.sum(ARCreditNote.total_amount), 0)).where(ARCreditNote.company_id == row.company_id, ARCreditNote.invoice_id == row.id, ARCreditNote.status == "posted")) or 0))
    outstanding = max(Decimal("0"), Decimal(str(row.total_amount)) - paid - credited)
    return {
        "id": row.id, "customer_id": row.customer_id, "invoice_number": row.invoice_number,
        "invoice_date": row.invoice_date, "due_date": row.due_date, "currency": row.currency,
        "exchange_rate": str(row.exchange_rate), "subtotal": str(row.subtotal),
        "tax_amount": str(row.tax_amount), "total_amount": str(row.total_amount),
        "paid_amount": str(paid), "outstanding_amount": str(outstanding),
        "status": row.status, "journal_entry_id": row.journal_entry_id, "notes": row.notes,
        "lines": [{"id": x.id, "description": x.description, "quantity": str(x.quantity),
                   "unit": x.unit, "unit_price": str(x.unit_price),
                   "tax_amount": str(x.tax_amount), "line_total": str(x.line_total), "discount_amount": str(x.discount_amount),
                   "taxable_base": str(x.taxable_base) if x.taxable_base is not None else None,
                   "tax_rate": str(x.tax_rate) if x.tax_rate is not None else None,
                   "tax_treatment": x.tax_treatment, "tax_code_id": x.tax_code_id,
                   "tax_rule_version_id": x.tax_rule_version_id,
                   "tax_account_id_snapshot": x.tax_account_id_snapshot,
                   "tax_snapshot": json.loads(x.tax_snapshot_json) if x.tax_snapshot_json else None} for x in lines],
    }


class CustomerCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    customer_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=50)
    billing_address: str | None = Field(default=None, max_length=4000)
    tax_number: str | None = Field(default=None, max_length=80)
    credit_limit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    payment_terms_days: int = Field(default=30, ge=0, le=3650)


class CustomerStatus(BaseModel):
    status: str


class InvoiceLineInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    description: str = Field(min_length=1, max_length=2000)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=30)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    tax_code_id: str | None = None
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    price_inclusive: bool | None = None


class InvoiceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    customer_id: str
    invoice_number: str = Field(min_length=1, max_length=60)
    invoice_date: date
    due_date: date | None = None
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    notes: str | None = Field(default=None, max_length=4000)
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=200)


class CreditNoteLineInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_line_id: str = Field(min_length=1, max_length=36)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class CreditNoteVoid(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=5, max_length=1000)


class CreditNoteCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_id: str = Field(min_length=1, max_length=36)
    credit_note_number: str = Field(min_length=1, max_length=60)
    credit_note_date: date
    reason: str
    reason_note: str | None = Field(default=None, max_length=4000)
    lines: list[CreditNoteLineInput] = Field(min_length=1, max_length=200)


class PaymentAllocationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_id: str = Field(min_length=1, max_length=36)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class PaymentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    payment_reference: str = Field(min_length=1, max_length=80)
    customer_id: str
    payment_date: date
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    allocations: list[PaymentAllocationInput] = Field(min_length=1, max_length=200)
    settlement_account_id: str | None = None
    notes: str | None = Field(default=None, max_length=4000)


@router.get("/customers")
def list_customers(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(ARCustomer).where(
        ARCustomer.company_id == company_id
    ).order_by(ARCustomer.name)).all()
    return [{"id": x.id, "customer_code": x.customer_code, "name": x.name,
             "email": x.email, "phone": x.phone, "billing_address": x.billing_address,
             "tax_number": x.tax_number, "credit_limit": str(x.credit_limit),
             "payment_terms_days": x.payment_terms_days, "status": x.status} for x in rows]


@router.post("/customers", status_code=201)
def create_customer(company_id: str, payload: CustomerCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    row = ARCustomer(company_id=company_id, customer_code=payload.customer_code.strip().upper(),
                     name=payload.name.strip(), email=payload.email, phone=payload.phone,
                     billing_address=payload.billing_address, tax_number=payload.tax_number,
                     credit_limit=payload.credit_limit, payment_terms_days=payload.payment_terms_days)
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Customer code already exists in this company")
    return {"id": row.id, "customer_code": row.customer_code, "name": row.name, "status": row.status}


@router.patch("/customers/{customer_id}/status")
def set_customer_status(company_id: str, customer_id: str, payload: CustomerStatus,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    if payload.status not in ("active", "inactive"):
        raise HTTPException(422, "Customer status must be active or inactive")
    row = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == customer_id
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Customer not found")
    row.status = payload.status
    db.commit()
    return {"id": row.id, "status": row.status}


@router.get("/invoices")
def list_invoices(company_id: str, status: str | None = None,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    stmt = select(ARInvoice).where(ARInvoice.company_id == company_id)
    if status in ("draft", "pending_post", "posted", "void"):
        stmt = stmt.where(ARInvoice.status == status)
    rows = db.scalars(stmt.order_by(ARInvoice.invoice_date.desc(), ARInvoice.created_at.desc()).limit(500)).all()
    return [_invoice_out(db, x) for x in rows]


@router.post("/invoices", status_code=201)
def create_invoice(company_id: str, payload: InvoiceCreate,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    return create_invoice_record(company_id, payload, user, db)


def create_invoice_record(company_id: str, payload: InvoiceCreate,
                          user: User, db: Session, commit: bool = True):
    """AR invoice creation without the endpoint role check.

    Callers must enforce their own authorization first (the AR
    endpoint checks finance write roles; the sales module checks
    sales/finance roles). ``commit=False`` lets the caller link the
    invoice to its source document in the same transaction.
    """
    base = _base_currency(db, company_id)
    customer = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == payload.customer_id
    ).with_for_update())
    if not customer or customer.status != "active":
        raise HTTPException(404, "Active customer not found in this company")
    currency = payload.currency.upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(422, "Currency must be a three-letter ISO code")
    rate = payload.exchange_rate.quantize(Q8, rounding=ROUND_HALF_UP)
    if currency == base and rate != 1:
        raise HTTPException(422, "Exchange rate must equal 1 for the company base currency")
    if payload.due_date and payload.due_date < payload.invoice_date:
        raise HTTPException(422, "Due date cannot precede invoice date")

    profile = db.scalar(select(CompanyTaxProfile).where(CompanyTaxProfile.company_id == company_id))
    if profile and profile.status == "suspended":
        raise HTTPException(409, "The company's tax profile is suspended")
    if profile and profile.status == "active":
        if profile.effective_from and payload.invoice_date < profile.effective_from:
            raise HTTPException(409, "Invoice date precedes the active tax profile")
        if profile.effective_to and payload.invoice_date > profile.effective_to:
            raise HTTPException(409, "Invoice date is outside the active tax profile period")
        if any(not line.tax_code_id for line in payload.lines):
            raise HTTPException(422, "Every invoice line must use a configured tax code while the tax profile is active")
    has_codes = any(line.tax_code_id for line in payload.lines)
    if has_codes and not all(line.tax_code_id for line in payload.lines):
        raise HTTPException(422, "Do not mix configured tax-code lines with manual-tax lines")
    if has_codes and (profile is None or profile.status != "active"):
        raise HTTPException(409, "Activate the company's tax profile before using tax codes on sales invoices")

    normalized = []
    subtotal = Decimal("0")
    tax = Decimal("0")
    total = Decimal("0")
    for line in payload.lines:
        raw_amount = (line.quantity * line.unit_price).quantize(Q4, rounding=ROUND_HALF_UP)
        if line.tax_code_id:
            if line.tax_amount != 0:
                raise HTTPException(422, "Do not supply a manual tax amount when a tax code is selected")
            code = db.scalar(select(CompanyTaxCode).where(
                CompanyTaxCode.company_id == company_id,
                CompanyTaxCode.id == line.tax_code_id,
                CompanyTaxCode.status == "active",
            ))
            if code is None:
                raise HTTPException(404, "Active tax code not found in this company")
            if code.treatment in {"withholding", "reverse_charge"}:
                raise HTTPException(422, "Withholding and reverse-charge sales require their dedicated settlement workflow")
            rule = db.scalar(select(CompanyTaxRuleVersion).where(
                CompanyTaxRuleVersion.company_id == company_id,
                CompanyTaxRuleVersion.tax_code_id == code.id,
                CompanyTaxRuleVersion.status == "active",
                CompanyTaxRuleVersion.effective_from <= payload.invoice_date,
                (CompanyTaxRuleVersion.effective_to.is_(None)) | (CompanyTaxRuleVersion.effective_to >= payload.invoice_date),
            ).order_by(CompanyTaxRuleVersion.version_number.desc()).limit(1))
            if rule is None:
                raise HTTPException(409, "No active tax rule covers this invoice date")
            try:
                result = calculate_tax(
                    code=code, rule=rule, amount=raw_amount, discount=line.discount_amount,
                    quantity=line.quantity, direction="sales", currency=currency,
                    base_currency=base, exchange_rate=rate, price_inclusive=line.price_inclusive,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            line_subtotal = Decimal(result["taxable_base"])
            line_tax = Decimal(result["tax_amount"])
            line_total = Decimal(result["gross_amount"])
            tax_account_id = code.output_tax_account_id
            if line_tax > 0:
                account = db.scalar(select(LedgerAccount).where(
                    LedgerAccount.company_id == company_id,
                    LedgerAccount.id == tax_account_id,
                    LedgerAccount.is_active.is_(True),
                )) if tax_account_id else None
                if account is None or account.account_type != "liability":
                    raise HTTPException(422, f"Configure an active output-tax liability account for tax code {code.code}")
            snapshot = json.dumps(result, sort_keys=True)
            tax_snapshot = {
                "tax_code_id": code.id, "tax_rule_version_id": rule.id,
                "taxable_base": line_subtotal, "tax_rate": rule.rate,
                "tax_treatment": code.treatment, "tax_account_id_snapshot": tax_account_id,
                "recoverable_tax_amount": Decimal("0"), "nonrecoverable_tax_amount": Decimal("0"),
                "withholding_amount": Decimal("0"), "tax_snapshot_json": snapshot,
            }
        else:
            # Manual-tax lines support an explicit discount: the
            # taxable base is the discounted amount (sales orders
            # carry discounts without a configured tax code).
            if line.discount_amount > raw_amount:
                raise HTTPException(422, "Line discount cannot exceed the line amount")
            line_subtotal = raw_amount - line.discount_amount
            line_tax = line.tax_amount.quantize(Q4, rounding=ROUND_HALF_UP)
            line_total = line_subtotal + line_tax
            tax_snapshot = {
                "tax_code_id": None, "tax_rule_version_id": None,
                "taxable_base": line_subtotal,
                "tax_rate": None, "tax_treatment": None, "tax_account_id_snapshot": None,
                "recoverable_tax_amount": Decimal("0"), "nonrecoverable_tax_amount": Decimal("0"),
                "withholding_amount": Decimal("0"), "tax_snapshot_json": None,
            }
        subtotal += line_subtotal
        tax += line_tax
        total += line_total
        normalized.append((line, line_subtotal, line_tax, line_total, tax_snapshot))

    row = ARInvoice(
        company_id=company_id, customer_id=customer.id, invoice_number=payload.invoice_number.strip(),
        invoice_date=payload.invoice_date, due_date=payload.due_date or payload.invoice_date + timedelta(days=customer.payment_terms_days),
        currency=currency, exchange_rate=rate, subtotal=subtotal, tax_amount=tax,
        total_amount=total, status="draft", notes=payload.notes, created_by=user.id,
    )
    db.add(row)
    db.flush()
    for line, line_subtotal, line_tax, line_total, snap in normalized:
        db.add(ARInvoiceLine(
            company_id=company_id, invoice_id=row.id, description=line.description.strip(),
            quantity=line.quantity, unit=line.unit.strip(), unit_price=line.unit_price,
            discount_amount=line.discount_amount, tax_amount=line_tax, line_total=line_total,
            taxable_base=snap["taxable_base"], tax_rate=snap["tax_rate"], tax_treatment=snap["tax_treatment"],
            tax_code_id=snap["tax_code_id"], tax_rule_version_id=snap["tax_rule_version_id"],
            tax_account_id_snapshot=snap["tax_account_id_snapshot"],
            recoverable_tax_amount=snap["recoverable_tax_amount"],
            nonrecoverable_tax_amount=snap["nonrecoverable_tax_amount"],
            withholding_amount=snap["withholding_amount"], tax_snapshot_json=snap["tax_snapshot_json"],
        ))
    if commit:
        try:
            db.commit()
            db.refresh(row)
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Invoice number or tax snapshot conflicts with existing company data")
    else:
        db.flush()
    return _invoice_out(db, row)


@router.post("/invoices/{invoice_id}/issue")
def issue_invoice(company_id: str, invoice_id: str,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(ARInvoice).where(
        ARInvoice.company_id == company_id, ARInvoice.id == invoice_id
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Invoice not found")
    if row.status == "pending_post":
        return _invoice_out(db, row)
    if row.status != "draft":
        raise HTTPException(409, "Only draft invoices can be issued")
    _assert_invoice_issue_sod(db, company_id, user, row)
    _assert_credit_limit(db, company_id, row)
    base = _base_currency(db, company_id)
    rate = Decimal(str(row.exchange_rate))
    ar_account = _system_account(db, company_id, "accounts_receivable")
    sales = _system_account(db, company_id, "sales")
    lines = [(ar_account, Decimal(str(row.total_amount)), Decimal("0")),
             (sales, Decimal("0"), Decimal(str(row.subtotal)))]
    invoice_lines = db.scalars(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == company_id, ARInvoiceLine.invoice_id == row.id
    ).order_by(ARInvoiceLine.id)).all()
    coded = [x for x in invoice_lines if x.tax_code_id]
    if coded and len(coded) != len(invoice_lines):
        raise HTTPException(409, "Invoice contains mixed manual and configured tax lines")
    if coded:
        grouped = {}
        for line in coded:
            amount = Decimal(str(line.tax_amount))
            if amount <= 0:
                continue
            account_id = line.tax_account_id_snapshot
            account = db.scalar(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id, LedgerAccount.id == account_id,
                LedgerAccount.is_active.is_(True),
            )) if account_id else None
            if account is None or account.account_type != "liability":
                raise HTTPException(409, "The output-tax account snapshot is no longer active or valid")
            grouped[account.id] = (account, grouped.get(account.id, (account, Decimal("0")))[1] + amount)
        if sum((v[1] for v in grouped.values()), Decimal("0")) != Decimal(str(row.tax_amount)):
            raise HTTPException(409, "Invoice tax snapshots do not reconcile to the invoice tax total")
        for account, amount in grouped.values():
            lines.append((account, Decimal("0"), amount))
    elif Decimal(str(row.tax_amount)) > 0:
        tax_account = _system_account(db, company_id, "tax_payable")
        lines.append((tax_account, Decimal("0"), Decimal(str(row.tax_amount))))
    journal = _journal(db, company_id, user.id, row.invoice_date, row.currency, base, rate,
        f"Sales invoice {row.invoice_number}", "ar_invoice", row.id,
        lines, f"ar-invoice:{row.id}")
    row.journal_entry_id = journal.id
    row.status = "pending_post"
    db.commit()
    db.refresh(row)
    return {"invoice": _invoice_out(db, row), "journal_entry_id": journal.id,
            "journal_status": journal.status, "message": "Invoice journal is a draft. Review and post it in General Ledger."}


@router.get("/credit-notes")
def list_credit_notes(company_id: str, status: str | None = None,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    stmt = select(ARCreditNote).where(ARCreditNote.company_id == company_id)
    if status in ("draft", "pending_post", "posted", "void"):
        stmt = stmt.where(ARCreditNote.status == status)
    rows = db.scalars(stmt.order_by(ARCreditNote.credit_note_date.desc(), ARCreditNote.created_at.desc()).limit(500)).all()
    note_ids = [x.id for x in rows]
    line_rows = db.scalars(select(ARCreditNoteLine).where(
        ARCreditNoteLine.company_id == company_id,
        ARCreditNoteLine.credit_note_id.in_(note_ids or ["__none__"]),
    ).order_by(ARCreditNoteLine.credit_note_id, ARCreditNoteLine.id)).all()
    lines_by_note = {}
    for line in line_rows:
        lines_by_note.setdefault(line.credit_note_id, []).append({
            "id": line.id, "invoice_line_id": line.invoice_line_id,
            "description": line.description, "quantity": str(line.quantity),
            "unit": line.unit, "taxable_base": str(line.taxable_base),
            "tax_amount": str(line.tax_amount), "line_total": str(line.line_total),
        })
    return [{
        "id": x.id, "credit_note_number": x.credit_note_number, "invoice_id": x.invoice_id,
        "customer_id": x.customer_id, "credit_note_date": x.credit_note_date,
        "currency": x.currency, "subtotal": str(x.subtotal), "tax_amount": str(x.tax_amount),
        "total_amount": str(x.total_amount), "reason": x.reason, "reason_note": x.reason_note,
        "status": x.status, "journal_entry_id": x.journal_entry_id, "created_by": x.created_by,
        "approved_by": x.approved_by, "approved_at": x.approved_at,
        "voided_by": x.voided_by, "voided_at": x.voided_at, "void_reason": x.void_reason,
        "lines": lines_by_note.get(x.id, []),
    } for x in rows]


@router.post("/credit-notes", status_code=201)
def create_credit_note(company_id: str, payload: CreditNoteCreate,
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    if payload.reason != "sales_return":
        raise HTTPException(422, "This workflow currently supports quantity-based sales returns only; value-only price adjustments and rebates require a separate calculation workflow")
    invoice = db.scalar(select(ARInvoice).where(
        ARInvoice.company_id == company_id, ARInvoice.id == payload.invoice_id
    ).with_for_update())
    if invoice is None or invoice.status != "posted":
        raise HTTPException(409, "A credit note must reference a posted invoice in this company")
    source_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.id == (invoice.journal_entry_id if invoice else "__missing__"),
        JournalEntry.reference_type == "ar_invoice",
        JournalEntry.status == "posted",
    ))
    if source_journal is None or db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == source_journal.id,
        JournalEntry.status == "posted",
    )) is not None:
        raise HTTPException(409, "A credit note requires an unreversed posted invoice journal")
    if payload.credit_note_date < invoice.invoice_date:
        raise HTTPException(422, "Credit-note date cannot precede the original invoice date")
    if len({line.invoice_line_id for line in payload.lines}) != len(payload.lines):
        raise HTTPException(422, "Each original invoice line may appear only once in a credit note")
    # Reserve remaining quantity/value against all live credit notes so concurrent
    # drafts cannot over-credit the same source invoice line.
    existing_notes = db.scalars(select(ARCreditNote).where(
        ARCreditNote.company_id == company_id, ARCreditNote.invoice_id == invoice.id,
        ARCreditNote.status.in_(("draft", "pending_post", "posted")),
    ).with_for_update()).all()
    existing_note_ids = [note.id for note in existing_notes]
    prior_lines = db.scalars(select(ARCreditNoteLine).where(
        ARCreditNoteLine.company_id == company_id,
        ARCreditNoteLine.credit_note_id.in_(existing_note_ids or ["__none__"]),
    )).all()
    prior_by_line = {}
    for prior in prior_lines:
        prior_by_line[prior.invoice_line_id] = prior_by_line.get(prior.invoice_line_id, {
            "quantity": Decimal("0"), "subtotal": Decimal("0"), "tax": Decimal("0"),
            "discount": Decimal("0"),
        })
        prior_by_line[prior.invoice_line_id]["quantity"] += Decimal(str(prior.quantity))
        prior_by_line[prior.invoice_line_id]["subtotal"] += Decimal(str(prior.taxable_base))
        prior_by_line[prior.invoice_line_id]["tax"] += Decimal(str(prior.tax_amount))
        prior_by_line[prior.invoice_line_id]["discount"] = prior_by_line[prior.invoice_line_id].get("discount", Decimal("0")) + Decimal(str(prior.discount_amount))
    original_lines = db.scalars(select(ARInvoiceLine).where(
        ARInvoiceLine.company_id == company_id, ARInvoiceLine.invoice_id == invoice.id
    ).with_for_update()).all()
    original_by_id = {line.id: line for line in original_lines}
    subtotal = Decimal("0")
    tax_total = Decimal("0")
    prepared = []
    for requested in payload.lines:
        original = original_by_id.get(requested.invoice_line_id)
        if original is None:
            raise HTTPException(422, "A credit-note line does not belong to the referenced invoice")
        if original.tax_treatment in ("reverse_charge", "withholding") and Decimal(str(original.tax_amount or 0)) > 0:
            raise HTTPException(409, "Credit notes for positive reverse-charge or withholding tax lines are not supported until their dedicated tax settlement workflow is enabled")
        prior = prior_by_line.get(original.id, {"quantity": Decimal("0"), "subtotal": Decimal("0"), "tax": Decimal("0"), "discount": Decimal("0")})
        original_qty = Decimal(str(original.quantity))
        remaining_qty = original_qty - prior["quantity"]
        if requested.quantity > remaining_qty:
            raise HTTPException(409, f"Credit quantity exceeds the remaining quantity for invoice line {original.id}")
        original_subtotal = Decimal(str(original.taxable_base if original.taxable_base is not None else Decimal(str(original.line_total)) - Decimal(str(original.tax_amount))))
        remaining_subtotal = original_subtotal - prior["subtotal"]
        remaining_tax = Decimal(str(original.tax_amount)) - prior["tax"]
        remaining_discount = Decimal(str(original.discount_amount or 0)) - prior["discount"]
        ratio = requested.quantity / remaining_qty
        line_subtotal = (remaining_subtotal * ratio).quantize(Q4, rounding=ROUND_HALF_UP)
        line_tax = (remaining_tax * ratio).quantize(Q4, rounding=ROUND_HALF_UP)
        line_discount = (remaining_discount * ratio).quantize(Q4, rounding=ROUND_HALF_UP)
        if requested.quantity == remaining_qty:
            line_subtotal, line_tax, line_discount = remaining_subtotal, remaining_tax, remaining_discount
        line_total = line_subtotal + line_tax
        if line_total <= 0:
            raise HTTPException(422, "Credit-note lines must have a positive gross value")
        subtotal += line_subtotal
        tax_total += line_tax
        prepared.append((original, requested.quantity, line_subtotal, line_tax, line_discount, line_total))
    total = subtotal + tax_total
    pending_receipts = Decimal(str(db.scalar(select(func.coalesce(func.sum(ARPaymentAllocation.amount), 0))
        .join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id)
        .where(ARPaymentAllocation.company_id == company_id,
               ARPaymentAllocation.invoice_id == invoice.id,
               ARPayment.status == "pending_post")) or 0))
    # Posted receipts are counted only when their source journal remains posted
    # and has no posted reversal; pending receipts reserve capacity temporarily.
    paid_or_reserved = _posted_receipt_allocations(db, company_id, invoice.id) + pending_receipts
    reserved_credit = sum((Decimal(str(note.total_amount)) for note in existing_notes), Decimal("0"))
    if total + reserved_credit + Decimal(str(paid_or_reserved)) > Decimal(str(invoice.total_amount)):
        raise HTTPException(409, "Credit note exceeds the invoice balance after receipts and other credit notes; customer-credit/refund workflow is not enabled")
    row = ARCreditNote(
        company_id=company_id, customer_id=invoice.customer_id, invoice_id=invoice.id,
        credit_note_number=payload.credit_note_number.strip(), credit_note_date=payload.credit_note_date,
        currency=invoice.currency, exchange_rate=invoice.exchange_rate, reason=payload.reason,
        reason_note=(payload.reason_note or "").strip() or None,
        subtotal=subtotal, tax_amount=tax_total, total_amount=total,
        status="draft", created_by=user.id,
    )
    db.add(row)
    db.flush()
    for original, quantity, line_subtotal, line_tax, line_discount, line_total in prepared:
        db.add(ARCreditNoteLine(
            company_id=company_id, credit_note_id=row.id, invoice_line_id=original.id,
            description=original.description, quantity=quantity, unit=original.unit,
            unit_price=original.unit_price, discount_amount=line_discount,
            taxable_base=line_subtotal, tax_amount=line_tax, tax_rate=original.tax_rate,
            tax_treatment=original.tax_treatment, tax_code_id=original.tax_code_id,
            tax_rule_version_id=original.tax_rule_version_id,
            tax_account_id_snapshot=original.tax_account_id_snapshot,
            tax_snapshot_json=json.dumps({
                "source_invoice_line_id": original.id,
                "original_tax_snapshot_json": original.tax_snapshot_json,
                "original_quantity": str(original.quantity),
                "credited_quantity": str(quantity),
                "credit_taxable_base": str(line_subtotal),
                "credit_tax_amount": str(line_tax),
                "credit_discount_amount": str(line_discount),
                "rounding": "Q4 half-up; final remaining quantity receives exact residual",
            }, sort_keys=True),
            line_total=line_total,
        ))
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Credit-note number already exists in this company")
    return {"id": row.id, "credit_note_number": row.credit_note_number,
            "status": row.status, "subtotal": str(row.subtotal),
            "tax_amount": str(row.tax_amount), "total_amount": str(row.total_amount),
            "message": "Draft credit note created; independent approval is required before journal preparation."}


@router.post("/credit-notes/{credit_note_id}/issue")
def issue_credit_note(company_id: str, credit_note_id: str,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(ARCreditNote).where(
        ARCreditNote.company_id == company_id, ARCreditNote.id == credit_note_id
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Credit note not found")
    if row.status == "pending_post":
        return {"id": row.id, "status": row.status, "journal_entry_id": row.journal_entry_id}
    if row.status != "draft":
        raise HTTPException(409, "Only draft credit notes can be issued")
    if row.created_by == user.id:
        raise HTTPException(403, "A different authorized finance user must approve the credit note")
    invoice = db.scalar(select(ARInvoice).where(
        ARInvoice.company_id == company_id, ARInvoice.id == row.invoice_id
    ).with_for_update())
    if invoice is None or invoice.status != "posted" or invoice.customer_id != row.customer_id:
        raise HTTPException(409, "The original posted invoice is no longer valid")
    # Revalidate capacity at approval time; draft credit notes reserve quantity and value.
    other_notes = db.scalars(select(ARCreditNote).where(
        ARCreditNote.company_id == company_id, ARCreditNote.invoice_id == invoice.id,
        ARCreditNote.id != row.id, ARCreditNote.status.in_(("draft", "pending_post", "posted")),
    ).with_for_update()).all()
    pending_receipts = Decimal(str(db.scalar(select(func.coalesce(func.sum(ARPaymentAllocation.amount), 0))
        .join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id)
        .where(ARPaymentAllocation.company_id == company_id,
               ARPaymentAllocation.invoice_id == invoice.id,
               ARPayment.status == "pending_post")) or 0))
    paid = _posted_receipt_allocations(db, company_id, invoice.id) + pending_receipts
    prior_credit = sum((Decimal(str(note.total_amount)) for note in other_notes), Decimal("0"))
    if prior_credit + Decimal(str(row.total_amount)) + Decimal(str(paid)) > Decimal(str(invoice.total_amount)):
        raise HTTPException(409, "The invoice balance has changed; credit note cannot be issued")
    base = _base_currency(db, company_id)
    if row.currency == base and Decimal(str(row.exchange_rate)) != 1:
        raise HTTPException(409, "Credit-note base-currency rate snapshot is invalid")
    ar = _system_account(db, company_id, "accounts_receivable")
    sales = _system_account(db, company_id, "sales")
    # Debit sales and the exact historical output-tax accounts; credit AR.
    journal_lines = []
    if Decimal(str(row.subtotal)) > 0:
        journal_lines.append((sales, Decimal(str(row.subtotal)), Decimal("0")))
    credit_lines = db.scalars(select(ARCreditNoteLine).where(
        ARCreditNoteLine.company_id == company_id, ARCreditNoteLine.credit_note_id == row.id
    ).order_by(ARCreditNoteLine.id)).all()
    grouped_tax = {}
    for line in credit_lines:
        amount = Decimal(str(line.tax_amount))
        if amount <= 0:
            continue
        if line.tax_code_id:
            account = db.scalar(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id,
                LedgerAccount.id == line.tax_account_id_snapshot,
                LedgerAccount.is_active.is_(True),
            )) if line.tax_account_id_snapshot else None
            if account is None or account.account_type != "liability":
                raise HTTPException(409, "The original output-tax account snapshot is no longer active or valid")
        else:
            account = _system_account(db, company_id, "tax_payable")
        grouped_tax[account.id] = (account, grouped_tax.get(account.id, (account, Decimal("0")))[1] + amount)
    if sum((v[1] for v in grouped_tax.values()), Decimal("0")) != Decimal(str(row.tax_amount)):
        if row.tax_amount != 0:
            raise HTTPException(409, "Credit-note tax snapshots do not reconcile to the credit-note tax total")
    for account, amount in grouped_tax.values():
        journal_lines.append((account, amount, Decimal("0")))
    journal_lines.append((ar, Decimal("0"), Decimal(str(row.total_amount))))
    journal = _journal(db, company_id, user.id, row.credit_note_date, row.currency, base,
        Decimal(str(row.exchange_rate)), f"Sales credit note {row.credit_note_number}",
        "ar_credit_note", row.id, journal_lines, f"ar-credit-note:{row.id}")
    row.journal_entry_id = journal.id
    row.approved_by = user.id
    row.approved_at = datetime.now(timezone.utc)
    row.status = "pending_post"
    db.commit()
    db.refresh(row)
    return {"id": row.id, "status": row.status, "journal_entry_id": journal.id,
            "journal_status": journal.status,
            "message": "Credit note independently approved; review and post its draft journal in General Ledger."}


@router.post("/credit-notes/{credit_note_id}/void")
def void_credit_note(company_id: str, credit_note_id: str, payload: CreditNoteVoid,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(ARCreditNote).where(
        ARCreditNote.company_id == company_id, ARCreditNote.id == credit_note_id
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Credit note not found")
    if row.status != "draft":
        raise HTTPException(409, "Only unissued draft credit notes can be voided")
    row.status = "void"
    row.voided_by = user.id
    row.voided_at = datetime.now(timezone.utc)
    row.void_reason = payload.reason.strip()
    db.commit()
    return {"id": row.id, "status": row.status, "voided_at": row.voided_at, "void_reason": row.void_reason}


@router.get("/payments")
def list_payments(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(ARPayment).where(
        ARPayment.company_id == company_id
    ).order_by(ARPayment.payment_date.desc(), ARPayment.created_at.desc()).limit(500)).all()
    return [{"id": x.id, "customer_id": x.customer_id, "payment_reference": x.payment_reference,
             "payment_date": x.payment_date, "currency": x.currency, "amount": str(x.amount),
             "status": x.status, "journal_entry_id": x.journal_entry_id} for x in rows]


@router.post("/payments", status_code=201)
def record_payment(company_id: str, payload: PaymentCreate,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    base = _base_currency(db, company_id)
    customer = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == payload.customer_id
    ).with_for_update())
    if not customer:
        raise HTTPException(404, "Customer not found")
    currency = payload.currency.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(422, "Currency must be a three-letter ISO code")
    rate = payload.exchange_rate.quantize(Q8, rounding=ROUND_HALF_UP)
    if currency == base and rate != 1:
        raise HTTPException(422, "Exchange rate must equal 1 for the company base currency")
    if len({x.invoice_id for x in payload.allocations}) != len(payload.allocations):
        raise HTTPException(422, "Each invoice can appear only once in a receipt allocation")
    allocated = sum((x.amount for x in payload.allocations), Decimal("0"))
    if allocated != payload.amount:
        raise HTTPException(422, "Allocate the full receipt amount to posted invoices; unapplied receipts are not supported yet")
    row = ARPayment(company_id=company_id, customer_id=customer.id,
        payment_reference=payload.payment_reference.strip(), payment_date=payload.payment_date,
        currency=currency, exchange_rate=rate, amount=payload.amount,
        status="pending_post", notes=payload.notes, created_by=user.id)
    db.add(row)
    db.flush()
    for allocation in payload.allocations:
        invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == allocation.invoice_id
        ).with_for_update())
        if not invoice or invoice.customer_id != customer.id or invoice.status != "posted":
            raise HTTPException(409, "Allocations require a posted invoice belonging to this customer")
        if invoice.currency != currency:
            raise HTTPException(422, "Payment and allocated invoices must use the same currency")
        pending_allocations = db.scalar(select(func.coalesce(func.sum(ARPaymentAllocation.amount), 0))
            .join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id)
            .where(ARPaymentAllocation.company_id == company_id,
                   ARPaymentAllocation.invoice_id == invoice.id,
                   ARPayment.status == "pending_post")) or 0
        # Reversed posted receipts must release their invoice allocation capacity.
        already = _posted_receipt_allocations(db, company_id, invoice.id) + Decimal(str(pending_allocations))
        reserved_credits = db.scalar(select(func.coalesce(func.sum(ARCreditNote.total_amount), 0)).where(
            ARCreditNote.company_id == company_id,
            ARCreditNote.invoice_id == invoice.id,
            ARCreditNote.status.in_(("draft", "pending_post", "posted")),
        )) or 0
        if Decimal(str(already)) + allocation.amount + Decimal(str(reserved_credits)) > Decimal(str(invoice.total_amount)):
            raise HTTPException(409, "Payment allocation exceeds the invoice balance after reserved or posted credit notes")
        db.add(ARPaymentAllocation(company_id=company_id, payment_id=row.id,
                                  invoice_id=invoice.id, amount=allocation.amount))
    if payload.settlement_account_id:
        settlement = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.id == payload.settlement_account_id,
        ).with_for_update())
        if (settlement is None or not settlement.is_active
                or settlement.system_key not in ("cash", "bank")
                or settlement.account_type != "asset"
                or settlement.normal_balance != "debit"):
            raise HTTPException(422, "Select an active configured cash or bank asset account")
    else:
        settlement = _system_account(db, company_id, "bank")
    if settlement.system_key == "bank":
        active_bank_accounts = db.scalars(select(BankAccount).where(
            BankAccount.company_id == company_id,
            BankAccount.ledger_account_id == settlement.id,
            BankAccount.status == "active",
        )).all()
        if not active_bank_accounts:
            raise HTTPException(
                409,
                "Link the selected bank GL account to an active Bank Account before recording customer receipts",
            )
        if not any(str(account.currency).strip().upper() == currency for account in active_bank_accounts):
            raise HTTPException(
                422,
                "The selected bank GL account has no active bank account in the customer receipt currency",
            )
    ar = _system_account(db, company_id, "accounts_receivable")
    journal = _journal(db, company_id, user.id, row.payment_date, currency, base, rate,
        f"Customer receipt {row.payment_reference}", "ar_payment", row.id,
        [(settlement, payload.amount, Decimal("0")), (ar, Decimal("0"), payload.amount)],
        f"ar-payment:{row.id}")
    payment_lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id, JournalLine.entry_id == journal.id
    ).order_by(JournalLine.id)).all()
    bank_line = next((x for x in payment_lines if x.account_id == settlement.id), None)
    ar_line = next((x for x in payment_lines if x.account_id == ar.id), None)
    if bank_line is None or ar_line is None:
        raise HTTPException(409, "The customer receipt journal is incomplete")
    carrying_value = Decimal("0")
    for allocation in payload.allocations:
        invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == allocation.invoice_id
        ))
        carrying_value += (allocation.amount * Decimal(str(invoice.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP)
    cash_value = (payload.amount * rate).quantize(Q4, rounding=ROUND_HALF_UP)
    if carrying_value <= 0 or cash_value <= 0:
        raise HTTPException(422, "Receipt and receivable carrying values must be representable in company base currency")
    fx_delta = (cash_value - carrying_value).quantize(Q4, rounding=ROUND_HALF_UP)
    bank_line.base_debit = cash_value
    ar_line.base_credit = carrying_value
    if fx_delta > 0:
        gain = _system_account(db, company_id, "fx_gain")
        db.add(JournalLine(company_id=company_id, entry_id=journal.id, account_id=gain.id,
            description=f"Realized FX gain on customer receipt {row.payment_reference}",
            debit=0, credit=0, base_debit=0, base_credit=fx_delta,
            is_base_only_valuation=True))
    elif fx_delta < 0:
        loss = _system_account(db, company_id, "fx_loss")
        db.add(JournalLine(company_id=company_id, entry_id=journal.id, account_id=loss.id,
            description=f"Realized FX loss on customer receipt {row.payment_reference}",
            debit=0, credit=0, base_debit=abs(fx_delta), base_credit=0,
            is_base_only_valuation=True))
    row.journal_entry_id = journal.id
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Payment reference already exists or payment could not be saved")
    return {"id": row.id, "payment_reference": row.payment_reference, "amount": str(row.amount),
            "currency": row.currency, "status": row.status, "journal_entry_id": journal.id,
            "message": "Receipt and allocations are pending GL review and posting."}


@router.get("/aging")
def receivables_aging(company_id: str, as_of: date | None = None,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    cutoff = as_of or date.today()
    invoices = db.scalars(
        select(ARInvoice)
        .join(JournalEntry, JournalEntry.id == ARInvoice.journal_entry_id)
        .where(
            ARInvoice.company_id == company_id,
            ARInvoice.status == "posted",
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "ar_invoice",
            JournalEntry.status == "posted",
            JournalEntry.entry_date <= cutoff,
        )
        .order_by(ARInvoice.due_date, ARInvoice.invoice_number)
    ).all()
    reversed_invoice_journal_ids = set(db.scalars(select(JournalEntry.reference_id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
    )).all())
    buckets = {}
    details = []
    for invoice in invoices:
        # Historical aging must exclude an invoice only when its posted reversal
        # existed by the report cutoff; later reversals must not rewrite history.
        if invoice.journal_entry_id in reversed_invoice_journal_ids:
            continue
        paid = _posted_receipt_allocations(db, company_id, invoice.id, as_of=cutoff)
        credited = Decimal(str(db.scalar(select(func.coalesce(func.sum(ARCreditNote.total_amount), 0)).join(JournalEntry, JournalEntry.id == ARCreditNote.journal_entry_id).where(ARCreditNote.company_id == company_id, ARCreditNote.invoice_id == invoice.id, ARCreditNote.status == "posted", ARCreditNote.credit_note_date <= cutoff, JournalEntry.company_id == company_id, JournalEntry.status == "posted", JournalEntry.entry_date <= cutoff)) or 0))
        outstanding = max(Decimal("0"), Decimal(str(invoice.total_amount)) - paid - credited)
        if outstanding == 0:
            continue
        days = max(0, (cutoff - invoice.due_date).days)
        bucket = "current" if invoice.due_date >= cutoff else "1_30" if days <= 30 else "31_60" if days <= 60 else "61_90" if days <= 90 else "over_90"
        key = (invoice.currency, bucket)
        buckets[key] = buckets.get(key, Decimal("0")) + outstanding
        customer = db.scalar(select(ARCustomer).where(
            ARCustomer.id == invoice.customer_id,
            ARCustomer.company_id == company_id,
        ))
        details.append({"invoice_id": invoice.id, "invoice_number": invoice.invoice_number,
            "customer_id": invoice.customer_id, "customer_name": customer.name if customer else None,
            "currency": invoice.currency, "due_date": invoice.due_date,
            "days_overdue": days, "bucket": bucket, "outstanding": str(outstanding)})
    return {"as_of": cutoff, "totals": [{"currency": c, "bucket": b, "amount": str(v)}
        for (c, b), v in sorted(buckets.items())], "invoices": details}


@router.get("/reconciliation")
def receivables_gl_reconciliation(
    company_id: str,
    as_of: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reconcile the AR control-account GL balance to posted customer source journals."""
    _member(db, company_id, user)
    cutoff = as_of or date.today()
    ar_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "accounts_receivable",
    ))
    if ar_account is None:
        raise HTTPException(409, "The company has no configured Accounts Receivable control account")

    source_journal_ids = list(db.scalars(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
        JournalEntry.reference_type.in_(("ar_invoice", "ar_payment", "ar_credit_note")),
    )).all())
    reversal_journal_ids = list(db.scalars(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id.in_(source_journal_ids),
    )).all()) if source_journal_ids else []
    source_and_reversal_ids = source_journal_ids + reversal_journal_ids

    gl_balance = Decimal(str(db.scalar(select(
        func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0)
    ).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).where(
        JournalLine.company_id == company_id,
        JournalLine.account_id == ar_account.id,
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= cutoff,
    )) or 0)).quantize(Q4, rounding=ROUND_HALF_UP)

    subledger_balance = Decimal("0")
    if source_and_reversal_ids:
        subledger_balance = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0)
        ).where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == ar_account.id,
            JournalLine.entry_id.in_(source_and_reversal_ids),
        )) or 0)).quantize(Q4, rounding=ROUND_HALF_UP)
    difference = (gl_balance - subledger_balance).quantize(Q4, rounding=ROUND_HALF_UP)
    return {
        "as_of": cutoff,
        "status": "matched" if difference == 0 else "mismatch",
        "basis": "posted ar_invoice, ar_payment and ar_credit_note source journals plus posted reversals",
        "control_account_id": ar_account.id,
        "control_account_code": ar_account.code,
        "control_account_name": ar_account.name,
        "base_currency": _base_currency(db, company_id),
        "gl_control_balance_base": str(gl_balance),
        "customer_subledger_balance_base": str(subledger_balance),
        "difference_base": str(difference),
        "source_journal_count": len(source_journal_ids),
        "source_reversal_count": len(reversal_journal_ids),
        "note": "This is a control-total reconciliation. Differences represent AR control-account activity not linked to posted invoice, receipt, credit-note, or reversal source journals; investigate before posting corrections.",
    }


@router.get("/customers/{customer_id}/statement")
def customer_statement(company_id: str, customer_id: str, from_date: date | None = None,
                       to_date: date | None = None, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _member(db, company_id, user)
    customer = db.scalar(select(ARCustomer).where(
        ARCustomer.company_id == company_id, ARCustomer.id == customer_id))
    if not customer:
        raise HTTPException(404, "Customer not found")
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "End date cannot precede start date")

    # A customer statement is a posted-ledger report: source document dates and
    # current subledger statuses are not reliable historical posting dates.
    # Historical reports must continue to read posted entries even if the
    # control account was later deactivated in the chart of accounts.
    ar_account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "accounts_receivable",
    ))
    if ar_account is None:
        raise HTTPException(409, "The accounts receivable control account is not configured")

    entries = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date <= (to_date or date.max),
        JournalEntry.reference_type.in_(("ar_invoice", "ar_payment", "ar_credit_note", "reversal")),
    ).order_by(JournalEntry.entry_date, JournalEntry.id)).all()

    transactions = []
    for entry in entries:
        source_entry = entry
        source_type = entry.reference_type
        if source_type == "reversal":
            source_entry = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.id == entry.reference_id,
                JournalEntry.status == "posted",
            ))
            if source_entry is None or source_entry.reference_type not in ("ar_invoice", "ar_payment", "ar_credit_note"):
                continue
            source_type = source_entry.reference_type

        if source_type == "ar_invoice":
            source = db.scalar(select(ARInvoice).where(
                ARInvoice.company_id == company_id,
                ARInvoice.id == source_entry.reference_id,
                ARInvoice.customer_id == customer_id,
            ))
            if source is None:
                continue
            document_number = source.invoice_number
            transaction_kind = "invoice" if entry.id == source_entry.id else "invoice_reversal"
        elif source_type == "ar_payment":
            source = db.scalar(select(ARPayment).where(
                ARPayment.company_id == company_id,
                ARPayment.id == source_entry.reference_id,
                ARPayment.customer_id == customer_id,
            ))
            if source is None:
                continue
            document_number = source.payment_reference
            transaction_kind = "receipt" if entry.id == source_entry.id else "receipt_reversal"
        else:
            source = db.scalar(select(ARCreditNote).where(
                ARCreditNote.company_id == company_id,
                ARCreditNote.id == source_entry.reference_id,
                ARCreditNote.customer_id == customer_id,
            ))
            if source is None:
                continue
            document_number = source.credit_note_number
            transaction_kind = "credit_note" if entry.id == source_entry.id else "credit_note_reversal"

        ar_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == entry.id,
            JournalLine.account_id == ar_account.id,
            JournalLine.is_base_only_valuation.is_(False),
        )).all()
        debit = sum((Decimal(str(x.debit)) for x in ar_lines), Decimal("0"))
        credit = sum((Decimal(str(x.credit)) for x in ar_lines), Decimal("0"))
        if debit == 0 and credit == 0:
            continue
        transactions.append({
            "entry_id": entry.id,
            "entry_number": entry.entry_number,
            "entry_date": entry.entry_date,
            "document_type": transaction_kind,
            "document_reference": document_number,
            "currency": entry.currency,
            "debit": debit,
            "credit": credit,
            "amount": debit - credit,
            "description": entry.description,
        })

    currencies = sorted({x["currency"] for x in transactions})
    balances = {}
    for currency in currencies:
        opening = sum((x["amount"] for x in transactions
                       if x["currency"] == currency and from_date is not None
                       and x["entry_date"] < from_date), Decimal("0"))
        period_rows = [x for x in transactions if x["currency"] == currency
                       and (from_date is None or x["entry_date"] >= from_date)
                       and (to_date is None or x["entry_date"] <= to_date)]
        running = opening
        for row in period_rows:
            running += row["amount"]
            row["running_balance"] = str(running)
        balances[currency] = {
            "opening_balance": str(opening),
            "period_debits": str(sum((x["debit"] for x in period_rows), Decimal("0"))),
            "period_credits": str(sum((x["credit"] for x in period_rows), Decimal("0"))),
            "closing_balance": str(running),
        }

    visible = [x for x in transactions
               if (from_date is None or x["entry_date"] >= from_date)
               and (to_date is None or x["entry_date"] <= to_date)]
    visible.sort(key=lambda x: (x["entry_date"], x["entry_id"]))
    return {
        "customer": {"id": customer.id, "code": customer.customer_code, "name": customer.name},
        "basis": "posted_accounts_receivable_control_account_source_journals_including_credit_notes",
        "date_basis": "general_ledger_entry_date",
        "from_date": from_date,
        "to_date": to_date,
        "balances_by_currency": balances,
        "transactions": [{
            **x,
            "debit": str(x["debit"]),
            "credit": str(x["credit"]),
            "amount": str(x["amount"]),
        } for x in visible],
        "note": "Opening and closing balances are reported separately by transaction currency. Posted invoices, receipts, credit notes and their posted reversals are included.",
    }
