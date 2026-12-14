"""Company-scoped bank accounts and multi-currency statement reconciliation.

Each bank ledger account is dedicated to one transaction currency. Statement matching
uses posted journal transaction-currency amounts; base-currency valuation remains in GL.
Reconciliation never creates or edits financial journals.
"""
import csv
import io
import re
from hashlib import sha256
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func, exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.models import User
from app.procurement.models import Company
from app.procurement.quotations import require_company_access
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.bank_models import BankAccount, BankStatement, BankStatementLine
from app.security import get_current_user
from app.procurement.router import require_company_module_access, has_company_module_permission

router = APIRouter(prefix="/procurement/companies/{company_id}/banking", tags=["Banking & Reconciliation"])
READ_ROLES = ("company_admin", "accounts_manager", "accounts_clerk")
WRITE_ROLES = ("company_admin", "accounts_manager")
Q4 = Decimal("0.0001")


def _member(db: Session, company_id: str, user: User, write: bool = False):
    member = require_company_access(db, company_id, user, write=False)
    if member.role not in (WRITE_ROLES if write else READ_ROLES) and not has_company_module_permission(member, "banking"):
        raise HTTPException(403, "You do not have permission to access banking")
    return member


def _posted_reversal_exists(company_id: str, entry_id):
    reversal = aliased(JournalEntry)
    return select(reversal.id).where(
        reversal.company_id == company_id,
        reversal.reference_type == "reversal",
        reversal.reference_id == entry_id,
        reversal.status == "posted",
    ).exists()


def _base_currency(db: Session, company_id: str):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    currency = str(getattr(company, "currency", "") or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(409, "Set a valid three-letter company base currency first")
    return currency


class BankAccountCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    account_code: str = Field(min_length=1, max_length=32)
    bank_name: str = Field(min_length=2, max_length=120)
    display_name: str = Field(min_length=2, max_length=120)
    account_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    ledger_account_id: str


class StatementLineInput(BaseModel):
    transaction_date: date
    description: str = Field(min_length=2, max_length=300)
    external_reference: str | None = Field(default=None, max_length=100)
    direction: str
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class BankStatementCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    bank_account_id: str
    statement_number: str = Field(min_length=1, max_length=80)
    period_start: date
    period_end: date
    opening_balance: Decimal = Field(max_digits=18, decimal_places=4)
    closing_balance: Decimal = Field(max_digits=18, decimal_places=4)
    lines: list[StatementLineInput] = Field(default_factory=list, max_length=2000)


class MatchInput(BaseModel):
    journal_line_id: str


class BankLineJournalInput(BaseModel):
    period_id: str = Field(min_length=1, max_length=36)
    counter_account_id: str = Field(min_length=1, max_length=36)
    category: str = Field(pattern=r"^(bank_fee|bank_interest|other)$")
    exchange_rate: Decimal = Field(gt=0, max_digits=18, decimal_places=8)

class BankTransferInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    source_bank_account_id: str = Field(min_length=1, max_length=36)
    destination_bank_account_id: str = Field(min_length=1, max_length=36)
    period_id: str = Field(min_length=1, max_length=36)
    transfer_date: date
    reference: str = Field(min_length=2, max_length=100)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    fee: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    fee_account_id: str | None = Field(default=None, max_length=36)
    exchange_rate: Decimal = Field(gt=0, max_digits=18, decimal_places=8)


def _assert_bank_currency_ledger(db: Session, company_id: str, account: BankAccount):
    mismatch = db.scalar(
        select(JournalEntry.id)
        .join(JournalLine, (JournalLine.company_id == JournalEntry.company_id)
              & (JournalLine.entry_id == JournalEntry.id))
        .where(
            JournalEntry.company_id == company_id,
            JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency != account.currency,
        ).limit(1)
    )
    if mismatch:
        raise HTTPException(
            409,
            "The linked bank ledger contains entries in another currency. Use a dedicated general-ledger account for each bank currency.",
        )


def _account_out(row):
    return {"id":row.id,"account_code":row.account_code,"bank_name":row.bank_name,
            "display_name":row.display_name,"account_last4":row.account_last4,
            "currency":row.currency,"ledger_account_id":row.ledger_account_id,"status":row.status}


def _line_out(row):
    return {"id":row.id,"transaction_date":row.transaction_date,"description":row.description,
            "external_reference":row.external_reference,"direction":row.direction,
            "amount":str(row.amount),"status":row.status,
            "matched_journal_line_id":row.matched_journal_line_id}

def _bank_ledger_line_amounts(debit, credit):
    """Return the direction and amount for a valid one-sided bank GL line."""
    debit = Decimal(str(debit or 0))
    credit = Decimal(str(credit or 0))
    if (not debit.is_finite() or not credit.is_finite()
            or (debit > 0 and credit > 0)
            or (debit <= 0 and credit <= 0)):
        raise HTTPException(422, "The posted ledger line must contain exactly one positive debit or credit amount")
    return ("inflow", debit) if debit > 0 else ("outflow", credit)


def _bank_journal_not_reversed():
    reversal = aliased(JournalEntry)
    return ~exists(select(1).select_from(reversal).where(
        reversal.company_id == JournalEntry.company_id,
        reversal.reference_type == "reversal",
        reversal.reference_id == JournalEntry.id,
        reversal.status == "posted",
    ))




def _statement_out(db, row):
    lines = db.scalars(select(BankStatementLine).where(
        BankStatementLine.company_id == row.company_id,
        BankStatementLine.statement_id == row.id,
    ).order_by(BankStatementLine.transaction_date, BankStatementLine.id)).all()
    return {"id":row.id,"bank_account_id":row.bank_account_id,"statement_number":row.statement_number,
            "period_start":row.period_start,"period_end":row.period_end,
            "opening_balance":str(row.opening_balance),"closing_balance":str(row.closing_balance),
            "status":row.status,"reconciled_at":row.reconciled_at,
            "lines":[_line_out(x) for x in lines],
            "matched_count":sum(1 for x in lines if x.status=="matched"),
            "unmatched_count":sum(1 for x in lines if x.status=="unmatched")}


@router.get("/accounts")
def list_bank_accounts(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(BankAccount).where(
        BankAccount.company_id == company_id
    ).order_by(BankAccount.account_code)).all()
    return [_account_out(x) for x in rows]


@router.post("/accounts", status_code=201)
def create_bank_account(company_id: str, payload: BankAccountCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    _base_currency(db, company_id)
    currency = payload.currency.upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(422, "Enter a valid three-letter bank-account currency")
    ledger = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == payload.ledger_account_id,
        LedgerAccount.is_active.is_(True),
    ).with_for_update())
    if ledger is None or ledger.account_type != "asset" or ledger.normal_balance != "debit":
        raise HTTPException(422, "Select an active debit-balance asset account from this company")
    existing = db.scalar(select(BankAccount.id).where(
        BankAccount.company_id == company_id,
        BankAccount.ledger_account_id == payload.ledger_account_id,
        BankAccount.status == "active",
    ))
    if existing:
        raise HTTPException(409, "This general-ledger account is already linked to an active bank account")
    mismatch = db.scalar(
        select(JournalEntry.id)
        .join(JournalLine, (JournalLine.company_id == JournalEntry.company_id)
              & (JournalLine.entry_id == JournalEntry.id))
        .where(
            JournalEntry.company_id == company_id,
            JournalLine.account_id == ledger.id,
            JournalEntry.currency != currency,
        ).limit(1)
    )
    if mismatch:
        raise HTTPException(409, "Use a dedicated general-ledger account whose existing entries all use the selected bank currency")
    row = BankAccount(company_id=company_id, account_code=payload.account_code.strip(),
        bank_name=payload.bank_name.strip(), display_name=payload.display_name.strip(),
        account_last4=payload.account_last4, currency=currency, ledger_account_id=ledger.id)
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Bank account code already exists in this company")
    return _account_out(row)


@router.post("/transfers/prepare", status_code=201)
def prepare_bank_transfer(company_id: str, payload: BankTransferInput,
                          user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Prepare a same-currency bank transfer as a reviewable GL draft."""
    _member(db, company_id, user, write=True)
    base_currency = _base_currency(db, company_id)
    if payload.source_bank_account_id == payload.destination_bank_account_id:
        raise HTTPException(422, "Source and destination bank accounts must be different")
    rows = db.scalars(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id.in_((payload.source_bank_account_id, payload.destination_bank_account_id)),
        BankAccount.status == "active",
    ).order_by(BankAccount.id).with_for_update()).all()
    by_id = {item.id: item for item in rows}
    source, destination = by_id.get(payload.source_bank_account_id), by_id.get(payload.destination_bank_account_id)
    if source is None or destination is None:
        raise HTTPException(404, "Both active bank accounts must belong to this company")
    if source.ledger_account_id == destination.ledger_account_id:
        raise HTTPException(422, "Source and destination must use different general-ledger accounts")
    if source.currency != destination.currency:
        raise HTTPException(422, "Cross-currency transfers require a separate realized-FX workflow and are not supported here")
    _assert_bank_currency_ledger(db, company_id, source)
    _assert_bank_currency_ledger(db, company_id, destination)
    amount, fee = payload.amount.quantize(Q4), payload.fee.quantize(Q4)
    if amount <= 0 or (payload.fee > 0 and fee <= 0):
        raise HTTPException(422, "Transfer and fee amounts must be representable to four decimal places")
    rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
    if source.currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must equal 1 for transfers in the company base currency")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= payload.transfer_date <= period.end_date):
        raise HTTPException(409, "Select an open fiscal period containing the transfer date")
    lines = [
        {"account_id": destination.ledger_account_id, "description": f"Bank transfer in · {payload.reference}"[:300], "debit": amount, "credit": Decimal("0")},
        {"account_id": source.ledger_account_id, "description": f"Bank transfer out · {payload.reference}"[:300], "debit": Decimal("0"), "credit": amount},
    ]
    if fee:
        if not payload.fee_account_id:
            raise HTTPException(422, "Select an expense account when a bank transfer fee is entered")
        fee_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.id == payload.fee_account_id,
            LedgerAccount.is_active.is_(True),
        ))
        if fee_account is None or fee_account.account_type != "expense":
            raise HTTPException(422, "The transfer fee must use an active expense account from this company")
        lines.extend([
            {"account_id": fee_account.id, "description": f"Bank transfer fee · {payload.reference}"[:300], "debit": fee, "credit": Decimal("0")},
            {"account_id": source.ledger_account_id, "description": f"Bank transfer fee paid · {payload.reference}"[:300], "debit": Decimal("0"), "credit": fee},
        ])
    key = sha256(f"bank-transfer:{company_id}:{source.id}:{destination.id}:{payload.reference.strip()}".encode()).hexdigest()
    from app.procurement import general_ledger
    journal = general_ledger._create_entry(
        company_id,
        general_ledger.JournalEntryCreate(
            period_id=period.id, entry_date=payload.transfer_date,
            description=f"Bank transfer {source.display_name} to {destination.display_name} · {payload.reference}"[:500],
            currency=source.currency, exchange_rate=rate, reference_type="bank_transfer",
            reference_id=payload.reference.strip(), idempotency_key=f"bank-transfer:{key}",
            lines=[general_ledger.JournalLineInput(**item) for item in lines],
        ), user, db, allow_bank_transfer=True,
    )
    return {"journal_entry_id": journal["id"], "entry_number": journal["entry_number"],
            "status": journal["status"], "currency": source.currency,
            "transfer_amount": str(amount), "fee": str(fee),
            "message": "A same-currency bank transfer draft was prepared. Review and post it in General Ledger before matching both bank statements."}


@router.get("/statements")
def list_statements(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(BankStatement).where(
        BankStatement.company_id == company_id
    ).order_by(BankStatement.period_end.desc(), BankStatement.created_at.desc()).limit(200)).all()
    return [_statement_out(db, x) for x in rows]


@router.post("/statements", status_code=201)
def create_statement(company_id: str, payload: BankStatementCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    _base_currency(db, company_id)
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == payload.bank_account_id,
        BankAccount.status == "active",
    ).with_for_update())
    if account is None:
        raise HTTPException(404, "Active bank account not found in this company")
    _assert_bank_currency_ledger(db, company_id, account)
    if payload.period_end < payload.period_start:
        raise HTTPException(422, "Statement end date must not precede its start date")
    overlapping_statement = db.scalar(select(BankStatement.id).where(
        BankStatement.company_id == company_id,
        BankStatement.bank_account_id == account.id,
        BankStatement.period_start <= payload.period_end,
        BankStatement.period_end >= payload.period_start,
    ).limit(1))
    if overlapping_statement:
        raise HTTPException(
            409,
            "This bank account already has a statement covering part or all of the selected period",
        )
    external_references = [
        item.external_reference.strip()
        for item in payload.lines
        if item.external_reference and item.external_reference.strip()
    ]
    if len(external_references) != len(set(external_references)):
        raise HTTPException(409, "A bank statement cannot contain the same external transaction reference more than once")
    if external_references:
        previously_imported = db.scalar(
            select(BankStatementLine.id)
            .join(
                BankStatement,
                (BankStatement.company_id == BankStatementLine.company_id)
                & (BankStatement.id == BankStatementLine.statement_id),
            )
            .where(
                BankStatementLine.company_id == company_id,
                BankStatement.bank_account_id == account.id,
                BankStatementLine.external_reference.in_(external_references),
            )
            .limit(1)
        )
        if previously_imported:
            raise HTTPException(
                409,
                "One or more external transaction references have already been imported for this bank account",
            )
    for line in payload.lines:
        if line.direction not in ("inflow", "outflow"):
            raise HTTPException(422, "Each bank statement line direction must be inflow or outflow")
        if not (payload.period_start <= line.transaction_date <= payload.period_end):
            raise HTTPException(422, "Every statement transaction must fall within the statement period")
    row = BankStatement(company_id=company_id, bank_account_id=account.id,
        statement_number=payload.statement_number.strip(), period_start=payload.period_start,
        period_end=payload.period_end, opening_balance=payload.opening_balance.quantize(Q4),
        closing_balance=payload.closing_balance.quantize(Q4), status="open")
    try:
        db.add(row)
        db.flush()
        for item in payload.lines:
            db.add(BankStatementLine(company_id=company_id, statement_id=row.id,
                transaction_date=item.transaction_date, description=item.description.strip(),
                external_reference=item.external_reference.strip() if item.external_reference else None,
                direction=item.direction, amount=item.amount.quantize(Q4), status="unmatched"))
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Statement number or external transaction reference already exists")
    return _statement_out(db, row)


@router.get("/statements/{statement_id}")
def get_statement(company_id: str, statement_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    row = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id, BankStatement.id == statement_id
    ))
    if row is None:
        raise HTTPException(404, "Bank statement not found")
    return _statement_out(db, row)


@router.get("/statements/{statement_id}/candidates")
def reconciliation_candidates(company_id: str, statement_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id, BankStatement.id == statement_id
    ))
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id, BankAccount.id == statement.bank_account_id
    ).with_for_update())
    _assert_bank_currency_ledger(db, company_id, account)
    rows = db.execute(
        select(JournalLine, JournalEntry).join(JournalEntry,
            (JournalEntry.company_id == JournalLine.company_id) & (JournalEntry.id == JournalLine.entry_id)
        ).where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"),
            JournalEntry.status == "posted",
            _bank_journal_not_reversed(),
            JournalEntry.entry_date >= statement.period_start,
            JournalEntry.entry_date <= statement.period_end,
        ).order_by(JournalEntry.entry_date, JournalEntry.entry_number)
    ).all()
    used = set(db.scalars(select(BankStatementLine.matched_journal_line_id).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.matched_journal_line_id.is_not(None),
    )).all())
    result=[]
    for line, entry in rows:
        if line.id in used:
            continue
        debit = Decimal(str(line.debit or 0))
        credit = Decimal(str(line.credit or 0))
        # Keep the candidate list consistent with manual/automatic matching:
        # a bank journal line must have exactly one positive, non-negative side.
        if debit < 0 or credit < 0 or (debit > 0 and credit > 0) or (debit == 0 and credit == 0):
            continue
        amount = debit if debit > 0 else credit
        direction = "inflow" if debit > 0 else "outflow"
        result.append({"journal_line_id":line.id,"entry_id":entry.id,"entry_number":entry.entry_number,
            "entry_date":entry.entry_date,"description":line.description,
            "direction":direction,"amount":str(amount),"currency":entry.currency})
    return result


@router.post("/statements/{statement_id}/auto-match")
def auto_match_statement(company_id: str, statement_id: str,
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Match only one-to-one exact date, direction, and amount pairs; ambiguous rows stay open."""
    _member(db, company_id, user, write=True)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id,
        BankStatement.id == statement_id,
    ).with_for_update())
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    if statement.status != "open":
        raise HTTPException(409, "A reconciled statement is immutable")
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == statement.bank_account_id,
        BankAccount.status == "active",
    ))
    if account is None:
        raise HTTPException(409, "Active bank account not found")
    _assert_bank_currency_ledger(db, company_id, account)

    statement_lines = db.scalars(select(BankStatementLine).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.statement_id == statement.id,
        BankStatementLine.status == "unmatched",
    ).with_for_update()).all()
    used_ids = set(db.scalars(select(BankStatementLine.matched_journal_line_id).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.matched_journal_line_id.is_not(None),
    )).all())
    journal_rows = db.execute(
        select(JournalLine, JournalEntry).join(
            JournalEntry,
            (JournalEntry.company_id == JournalLine.company_id)
            & (JournalEntry.id == JournalLine.entry_id),
        ).where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"),
            JournalEntry.status == "posted",
            _bank_journal_not_reversed(),
            JournalEntry.entry_date >= statement.period_start,
            JournalEntry.entry_date <= statement.period_end,
        ).with_for_update()
    ).all()

    def journal_key(line, entry):
        debit = Decimal(str(line.debit or 0))
        credit = Decimal(str(line.credit or 0))
        # Auto-match must apply the same single-sided positive-amount rule as
        # manual matching and statement-close validation. Otherwise malformed
        # negative-sided ledger rows can be matched but never reconciled.
        if (debit < 0 or credit < 0 or (debit > 0 and credit > 0)
                or (debit == 0 and credit == 0)):
            return None
        return (
            entry.entry_date,
            "inflow" if debit > 0 else "outflow",
            debit if debit > 0 else credit,
        )

    statement_by_key = {}
    for line in statement_lines:
        key = (line.transaction_date, line.direction, Decimal(str(line.amount)))
        statement_by_key.setdefault(key, []).append(line)
    journal_by_key = {}
    for line, entry in journal_rows:
        if line.id in used_ids:
            continue
        key = journal_key(line, entry)
        if key is not None:
            journal_by_key.setdefault(key, []).append(line)

    matched_count = 0
    for key, statement_group in statement_by_key.items():
        journal_group = journal_by_key.get(key, [])
        if len(statement_group) != 1 or len(journal_group) != 1:
            continue
        bank_line = statement_group[0]
        journal_line = journal_group[0]
        bank_line.matched_journal_line_id = journal_line.id
        bank_line.status = "matched"
        bank_line.matched_at = datetime.now(timezone.utc)
        bank_line.matched_by = user.id
        matched_count += 1

    if matched_count:
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                409,
                "A concurrent reconciliation already matched one or more of these ledger transactions; refresh and retry",
            ) from exc
    else:
        db.rollback()
    refreshed = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id,
        BankStatement.id == statement_id,
    ))
    result = _statement_out(db, refreshed)
    return {
        "matched_count": matched_count,
        "unmatched_count": result["unmatched_count"],
        "statement": result,
    }


@router.post("/statements/{statement_id}/lines/{line_id}/match")
def match_statement_line(company_id: str, statement_id: str, line_id: str, payload: MatchInput,
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id, BankStatement.id == statement_id
    ).with_for_update())
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    if statement.status != "open":
        raise HTTPException(409, "A reconciled statement is immutable")
    bank_line = db.scalar(select(BankStatementLine).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.statement_id == statement.id,
        BankStatementLine.id == line_id,
    ).with_for_update())
    if bank_line is None:
        raise HTTPException(404, "Statement transaction not found")
    if bank_line.status == "matched":
        if bank_line.matched_journal_line_id == payload.journal_line_id:
            still_eligible = db.scalar(select(JournalEntry.id).join(
                JournalLine, (JournalLine.company_id == JournalEntry.company_id)
                & (JournalLine.entry_id == JournalEntry.id),
            ).where(
                JournalEntry.company_id == company_id,
                JournalLine.id == bank_line.matched_journal_line_id,
                JournalEntry.status == "posted",
                _bank_journal_not_reversed(),
            ))
            if still_eligible is None:
                raise HTTPException(409, "The previously matched ledger journal is no longer eligible; unmatch and select a current posted transaction")
            return _line_out(bank_line)
        raise HTTPException(409, "Statement transaction is already matched")
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id, BankAccount.id == statement.bank_account_id
    ))
    _assert_bank_currency_ledger(db, company_id, account)
    # Distinguish a reversed source from a nonexistent journal line.
    # Reversed postings must be rejected as a conflict, not hidden as a 404.
    reversed_candidate_id = db.scalar(
        select(JournalEntry.id).join(
            JournalLine,
            (JournalLine.company_id == JournalEntry.company_id)
            & (JournalLine.entry_id == JournalEntry.id),
        ).where(
            JournalEntry.company_id == company_id,
            JournalLine.id == payload.journal_line_id,
            JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"),
            JournalEntry.status == "posted",
            JournalEntry.entry_date >= statement.period_start,
            JournalEntry.entry_date <= statement.period_end,
        )
    )
    if bank_line.external_reference and reversed_candidate_id is not None:
        reversal_exists = db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == reversed_candidate_id,
            JournalEntry.status == "posted",
        ))
        if reversal_exists is not None:
            raise HTTPException(409, "This journal entry has already been reversed and cannot be matched to a bank statement")

    pair = db.execute(select(JournalLine, JournalEntry).join(JournalEntry,
        (JournalEntry.company_id == JournalLine.company_id) & (JournalEntry.id == JournalLine.entry_id)
    ).where(
        JournalLine.company_id == company_id,
        JournalLine.id == payload.journal_line_id,
        JournalLine.account_id == account.ledger_account_id,
        JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"),
        JournalEntry.status == "posted",
        _bank_journal_not_reversed(),
        JournalEntry.entry_date >= statement.period_start,
        JournalEntry.entry_date <= statement.period_end,
    ).with_for_update()).first()
    if pair is None:
        raise HTTPException(404, "Posted journal line for this bank ledger account and statement period not found")
    journal_line, journal = pair
    existing_match = db.scalar(select(BankStatementLine.id).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.matched_journal_line_id == journal_line.id,
    ))
    if existing_match:
        raise HTTPException(409, "This posted journal line is already reconciled to another bank transaction")
    expected_direction, expected_amount = _bank_ledger_line_amounts(
        journal_line.debit, journal_line.credit,
    )
    if expected_direction != bank_line.direction or expected_amount != Decimal(str(bank_line.amount)):
        raise HTTPException(422, "Bank transaction direction or amount does not exactly match the posted ledger line")
    bank_line.matched_journal_line_id = journal_line.id
    bank_line.status = "matched"
    bank_line.matched_at = datetime.now(timezone.utc)
    bank_line.matched_by = user.id
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409,
            "A concurrent reconciliation already matched this ledger transaction; refresh and retry",
        ) from exc
    db.refresh(bank_line)
    return _line_out(bank_line)


@router.post("/statements/{statement_id}/lines/{line_id}/prepare-journal", status_code=201)
def prepare_statement_line_journal(
    company_id: str,
    statement_id: str,
    line_id: str,
    payload: BankLineJournalInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Prepare (but never post) a balanced GL journal for a bank-originated transaction."""
    _member(db, company_id, user, write=True)
    base_currency = _base_currency(db, company_id)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id,
        BankStatement.id == statement_id,
    ).with_for_update())
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    if statement.status != "open":
        raise HTTPException(409, "A reconciled bank statement is immutable")
    line = db.scalar(select(BankStatementLine).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.statement_id == statement.id,
        BankStatementLine.id == line_id,
    ).with_for_update())
    if line is None:
        raise HTTPException(404, "Bank statement line not found")
    if line.status == "matched" or line.matched_journal_line_id:
        raise HTTPException(409, "This bank transaction is already matched")
    bank_account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == statement.bank_account_id,
        BankAccount.status == "active",
    ).with_for_update())
    if bank_account is None:
        raise HTTPException(409, "The linked bank account is no longer active")
    _assert_bank_currency_ledger(db, company_id, bank_account)

    counter = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == payload.counter_account_id,
        LedgerAccount.is_active.is_(True),
    ))
    if counter is None:
        raise HTTPException(422, "Select an active counter-account from this company")
    if counter.id == bank_account.ledger_account_id:
        raise HTTPException(422, "The counter-account must differ from the linked bank account")
    expected = {
        "bank_fee": ("outflow", "expense"),
        "bank_interest": ("inflow", "revenue"),
    }
    if payload.category in expected:
        direction, account_type = expected[payload.category]
        if line.direction != direction:
            raise HTTPException(422, f"{payload.category.replace('_', ' ')} must be recorded as a bank {direction}")
        if counter.account_type != account_type:
            raise HTTPException(422, f"{payload.category.replace('_', ' ')} requires a {account_type} counter-account")
    elif line.direction == "outflow":
        if counter.account_type not in ("asset", "liability", "equity", "expense"):
            raise HTTPException(422, "An outgoing bank transaction requires an asset, liability, equity or expense account")
    elif counter.account_type not in ("asset", "liability", "equity", "revenue"):
        raise HTTPException(422, "An incoming bank transaction requires an asset, liability, equity or revenue account")

    rate = payload.exchange_rate.quantize(Decimal("0.00000001"))
    if bank_account.currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must be 1 when the bank-account currency equals the company base currency")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= line.transaction_date <= period.end_date):
        raise HTTPException(409, "Select an open fiscal period containing the bank transaction date")

    amount = Decimal(str(line.amount)).quantize(Q4)
    bank_line = {
        "account_id": bank_account.ledger_account_id,
        "description": f"Bank {line.direction} · {line.description}"[:300],
        "debit": amount if line.direction == "inflow" else Decimal("0"),
        "credit": amount if line.direction == "outflow" else Decimal("0"),
    }
    counter_line = {
        "account_id": counter.id,
        "description": f"{payload.category.replace('_', ' ').title()} · {line.description}"[:300],
        "debit": amount if line.direction == "outflow" else Decimal("0"),
        "credit": amount if line.direction == "inflow" else Decimal("0"),
    }
    from app.procurement import general_ledger
    journal = general_ledger.create_entry(
        company_id,
        general_ledger.JournalEntryCreate(
            period_id=period.id,
            entry_date=line.transaction_date,
            description=f"Bank {payload.category.replace('_', ' ')} · {line.description}"[:500],
            currency=bank_account.currency,
            exchange_rate=rate,
            reference_type="bank_statement_line",
            reference_id=line.id,
            idempotency_key=f"bank-statement-line:{line.id}",
            lines=[general_ledger.JournalLineInput(**bank_line),
                   general_ledger.JournalLineInput(**counter_line)],
        ),
        user,
        db,
    )
    return {
        "journal_entry_id": journal["id"],
        "entry_number": journal["entry_number"],
        "status": journal["status"],
        "category": payload.category,
        "message": "A balanced draft journal was created. Review and post it in General Ledger, then match the posted bank line.",
    }


@router.post("/statements/{statement_id}/lines/{line_id}/unmatch")
def unmatch_statement_line(company_id: str, statement_id: str, line_id: str,
                           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id,
        BankStatement.id == statement_id,
    ).with_for_update())
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    if statement.status != "open":
        raise HTTPException(409, "A reconciled statement is immutable")
    line = db.scalar(select(BankStatementLine).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.statement_id == statement.id,
        BankStatementLine.id == line_id,
    ).with_for_update())
    if line is None:
        raise HTTPException(404, "Bank statement line not found")
    if line.status != "matched" or not line.matched_journal_line_id:
        return _line_out(line)
    line.matched_journal_line_id = None
    line.status = "unmatched"
    line.matched_at = None
    line.matched_by = None
    db.commit()
    db.refresh(line)
    return _line_out(line)


@router.post("/statements/{statement_id}/reconcile")
def reconcile_statement(company_id: str, statement_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    statement = db.scalar(select(BankStatement).where(
        BankStatement.company_id == company_id, BankStatement.id == statement_id
    ).with_for_update())
    if statement is None:
        raise HTTPException(404, "Bank statement not found")
    if statement.status == "reconciled":
        return _statement_out(db, statement)
    lines = db.scalars(select(BankStatementLine).where(
        BankStatementLine.company_id == company_id,
        BankStatementLine.statement_id == statement.id,
    ).with_for_update()).all()
    unmatched = [x for x in lines if x.status != "matched"]
    if unmatched:
        raise HTTPException(409, f"{len(unmatched)} bank statement transaction(s) remain unmatched")
    calculated = Decimal(str(statement.opening_balance))
    for line in lines:
        amount = Decimal(str(line.amount))
        calculated += amount if line.direction == "inflow" else -amount
    if calculated != Decimal(str(statement.closing_balance)):
        raise HTTPException(409, "Statement opening balance plus transaction lines does not equal its closing balance")
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id, BankAccount.id == statement.bank_account_id
    ))
    _assert_bank_currency_ledger(db, company_id, account)

    # A match is not sufficient if its posted journal was reversed afterwards.
    # Revalidate every matched source immediately before locking the statement.
    matched_ids = [item.matched_journal_line_id for item in lines if item.matched_journal_line_id]
    matched_rows = db.execute(
        select(BankStatementLine, JournalLine, JournalEntry)
        .join(JournalLine, (JournalLine.company_id == BankStatementLine.company_id)
              & (JournalLine.id == BankStatementLine.matched_journal_line_id))
        .join(JournalEntry, (JournalEntry.company_id == JournalLine.company_id)
              & (JournalEntry.id == JournalLine.entry_id))
        .where(
            BankStatementLine.company_id == company_id,
            BankStatementLine.statement_id == statement.id,
            BankStatementLine.status == "matched",
            BankStatementLine.matched_journal_line_id.in_(matched_ids),
        )
        .with_for_update()
    ).all() if matched_ids else []
    if len(matched_rows) != len(lines):
        raise HTTPException(409, "A matched bank transaction no longer has a valid linked ledger journal line")
    source_entry_ids = []
    for bank_line, journal_line, journal_entry in matched_rows:
        debit = Decimal(str(journal_line.debit or 0))
        credit = Decimal(str(journal_line.credit or 0))
        expected_direction = "inflow" if debit > 0 and credit == 0 else "outflow" if credit > 0 and debit == 0 else None
        expected_amount = debit if expected_direction == "inflow" else credit
        if (journal_entry.status != "posted"
                or journal_entry.reference_type == "bank_fx_revaluation"
                or journal_entry.currency != account.currency
                or journal_line.account_id != account.ledger_account_id
                or expected_direction != bank_line.direction
                or expected_amount != Decimal(str(bank_line.amount))):
            raise HTTPException(409, "A matched ledger transaction is no longer eligible for bank reconciliation")
        source_entry_ids.append(journal_entry.id)
    reversed_sources = db.scalars(select(JournalEntry.reference_id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id.in_(source_entry_ids),
        JournalEntry.status == "posted",
    )).all() if source_entry_ids else []
    if reversed_sources:
        raise HTTPException(409, "A matched bank ledger journal has been reversed; correct the match before reconciling")

    opening_ledger = db.scalar(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
        .select_from(JournalLine).join(JournalEntry,
            (JournalEntry.company_id == JournalLine.company_id) & (JournalEntry.id == JournalLine.entry_id)
        ).where(
            JournalLine.company_id == company_id, JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"), JournalEntry.status == "posted", JournalEntry.entry_date < statement.period_start,
        ))
    closing_ledger = db.scalar(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
        .select_from(JournalLine).join(JournalEntry,
            (JournalEntry.company_id == JournalLine.company_id) & (JournalEntry.id == JournalLine.entry_id)
        ).where(
            JournalLine.company_id == company_id, JournalLine.account_id == account.ledger_account_id,
            JournalEntry.currency == account.currency,
            JournalEntry.reference_type.is_distinct_from("bank_fx_revaluation"), JournalEntry.status == "posted", JournalEntry.entry_date <= statement.period_end,
        ))
    if Decimal(str(opening_ledger or 0)).quantize(Q4) != Decimal(str(statement.opening_balance)):
        raise HTTPException(409, "Statement opening balance does not agree with the posted general-ledger opening balance")
    if Decimal(str(closing_ledger or 0)).quantize(Q4) != Decimal(str(statement.closing_balance)):
        raise HTTPException(409, "Statement closing balance does not agree with the posted general-ledger closing balance")
    statement.status = "reconciled"
    statement.reconciled_at = datetime.now(timezone.utc)
    statement.reconciled_by = user.id
    db.commit()
    db.refresh(statement)
    return _statement_out(db, statement)


def _parse_statement_csv(raw: bytes) -> list[StatementLineInput]:
    """Parse a bounded, explicit CSV schema; never infer direction from a signed amount."""
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "CSV must use UTF-8 encoding") from exc
    reader = csv.DictReader(
        io.StringIO(source), restkey="__nova_extra_columns__", restval=None, strict=True,
    )
    if not reader.fieldnames:
        raise HTTPException(422, "CSV file must contain a header row")
    normalized_headers = [
        str(name or "").strip().lower().replace(" ", "_")
        for name in reader.fieldnames
    ]
    if any(not name or name == "__nova_extra_columns__" for name in normalized_headers):
        raise HTTPException(422, "CSV contains an empty or reserved column header")
    if len(set(normalized_headers)) != len(normalized_headers):
        raise HTTPException(422, "CSV contains duplicate column headers")
    headers = dict(zip(normalized_headers, reader.fieldnames))
    date_key = next((headers[x] for x in ("transaction_date", "date", "booking_date") if x in headers), None)
    description_key = next((headers[x] for x in ("description", "narrative", "details", "memo") if x in headers), None)
    direction_key = next((headers[x] for x in ("direction", "type", "debit_credit") if x in headers), None)
    amount_key = headers.get("amount")
    debit_key, credit_key = headers.get("debit"), headers.get("credit")
    reference_key = next((headers[x] for x in ("external_reference", "reference", "bank_reference", "transaction_id") if x in headers), None)
    if not date_key or not description_key or not ((direction_key and amount_key) or (debit_key and credit_key)):
        raise HTTPException(
            422,
            "CSV requires date, description, and either direction plus amount columns or separate debit and credit columns",
        )
    result = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if "__nova_extra_columns__" in row:
                raise HTTPException(422, f"CSV row {row_number} has more values than its header")
            if any(value is None for value in row.values()):
                raise HTTPException(422, f"CSV row {row_number} has fewer values than its header")
            if not any(str(value or "").strip() for value in row.values()):
                continue
            if len(result) >= 2000:
                raise HTTPException(413, "CSV exceeds the 2,000 transaction limit")
            raw_date = str(row.get(date_key) or "").strip()
            try:
                try:
                    transaction_date = date.fromisoformat(raw_date)
                except ValueError:
                    transaction_date = datetime.strptime(raw_date, "%d/%m/%Y").date()
            except ValueError as exc:
                raise HTTPException(422, f"Invalid transaction date on CSV row {row_number}; use YYYY-MM-DD or DD/MM/YYYY") from exc
            description = str(row.get(description_key) or "").strip()
            if len(description) < 2 or len(description) > 300:
                raise HTTPException(422, f"Invalid description on CSV row {row_number}")
            if debit_key and credit_key:
                try:
                    debit = Decimal(str(row.get(debit_key) or "0").replace(",", "").strip() or "0")
                    credit = Decimal(str(row.get(credit_key) or "0").replace(",", "").strip() or "0")
                except InvalidOperation as exc:
                    raise HTTPException(422, f"Invalid debit or credit amount on CSV row {row_number}") from exc
                if debit < 0 or credit < 0 or (debit > 0 and credit > 0) or (debit == 0 and credit == 0):
                    raise HTTPException(422, f"CSV row {row_number} must have exactly one positive debit or credit amount")
                direction, amount = ("outflow", debit) if debit > 0 else ("inflow", credit)
            else:
                try:
                    amount = Decimal(str(row.get(amount_key) or "").replace(",", "").strip())
                except InvalidOperation as exc:
                    raise HTTPException(422, f"Invalid amount on CSV row {row_number}") from exc
                raw_direction = str(row.get(direction_key) or "").strip().lower()
                directions = {
                    "inflow": "inflow", "credit": "inflow", "cr": "inflow", "c": "inflow",
                    "deposit": "inflow", "incoming": "inflow",
                    "outflow": "outflow", "debit": "outflow", "dr": "outflow", "d": "outflow",
                    "withdrawal": "outflow", "outgoing": "outflow",
                }
                direction = directions.get(raw_direction)
                if direction is None:
                    raise HTTPException(422, f"Invalid direction on CSV row {row_number}; use inflow/credit or outflow/debit")
            if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -4:
                raise HTTPException(422, f"Amount on CSV row {row_number} must be positive with at most four decimal places")
            reference = str(row.get(reference_key) or "").strip() if reference_key else ""
            result.append(StatementLineInput(
                transaction_date=transaction_date, description=description,
                external_reference=reference or None, direction=direction, amount=amount,
            ))
    except csv.Error as exc:
        raise HTTPException(422, "CSV contains malformed quoting or row structure") from exc
    if not result:
        raise HTTPException(422, "CSV contains no bank transactions")
    return result


@router.post("/statements/import-csv", status_code=201)
async def import_statement_csv(
    company_id: str,
    bank_account_id: str = Form(...),
    statement_number: str = Form(...),
    period_start: date = Form(...),
    period_end: date = Form(...),
    opening_balance: Decimal = Form(...),
    closing_balance: Decimal = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = (file.filename or "").lower()
    if not filename.endswith(".csv"):
        raise HTTPException(415, "Upload a CSV bank statement file")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV file exceeds the 5 MB upload limit")
    lines = _parse_statement_csv(raw)
    payload = BankStatementCreate(
        bank_account_id=bank_account_id, statement_number=statement_number,
        period_start=period_start, period_end=period_end,
        opening_balance=opening_balance, closing_balance=closing_balance, lines=lines,
    )
    return create_statement(company_id, payload, user, db)


def _parse_statement_ofx(raw: bytes) -> list[StatementLineInput]:
    try:
        source = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "OFX file must use UTF-8 encoding") from exc
    blocks = re.findall(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>|</BANKTRANLIST>))", source, flags=re.IGNORECASE | re.DOTALL)
    if not blocks:
        raise HTTPException(422, "OFX file contains no STMTTRN bank transactions")
    result = []
    seen_fitids = set()
    credit_types = {"CREDIT", "INT", "DIV", "DEP", "DIRECTDEP"}
    debit_types = {"DEBIT", "FEE", "SRVCHG", "ATM", "POS", "CHECK", "PAYMENT",
                   "CASH", "DIRECTDEBIT", "REPEATPMT"}
    supported_types = credit_types | debit_types | {"XFER", "OTHER"}
    def value(block, tag):
        match = re.search(r"<" + tag + r">\s*([^<\r\n]+)", block, flags=re.IGNORECASE)
        return match.group(1).strip() if match else ""
    for index, block in enumerate(blocks, start=1):
        posted = value(block, "DTPOSTED")
        amount_text = value(block, "TRNAMT")
        transaction_type = value(block, "TRNTYPE").upper()
        fitid = value(block, "FITID")
        if transaction_type not in supported_types:
            raise HTTPException(422, f"Unsupported or missing OFX transaction type in transaction {index}")
        if fitid and fitid in seen_fitids:
            raise HTTPException(422, f"Duplicate OFX FITID in transaction {index}")
        if fitid:
            seen_fitids.add(fitid)
        if len(posted) < 8 or not posted[:8].isdigit():
            raise HTTPException(422, f"Invalid OFX posted date in transaction {index}")
        try:
            transaction_date = date(int(posted[:4]), int(posted[4:6]), int(posted[6:8]))
            signed_amount = Decimal(amount_text)
        except (ValueError, InvalidOperation) as exc:
            raise HTTPException(422, f"Invalid OFX date or amount in transaction {index}") from exc
        if not signed_amount.is_finite() or signed_amount == 0 or signed_amount.copy_abs().as_tuple().exponent < -4:
            raise HTTPException(422, f"OFX transaction {index} must have a non-zero amount with at most four decimal places")
        if ((transaction_type in credit_types and signed_amount < 0)
                or (transaction_type in debit_types and signed_amount > 0)):
            raise HTTPException(422, f"OFX transaction sign conflicts with TRNTYPE in transaction {index}")
        description = " ".join(x for x in (value(block, "NAME"), value(block, "MEMO"), transaction_type) if x)
        description = description[:300] or f"OFX transaction {index}"
        result.append(StatementLineInput(
            transaction_date=transaction_date, description=description,
            external_reference=value(block, "FITID")[:100] or None,
            direction="inflow" if signed_amount > 0 else "outflow",
            amount=signed_amount.copy_abs(),
        ))
        if len(result) > 2000:
            raise HTTPException(413, "OFX exceeds the 2,000 transaction limit")
    return result


def _parse_statement_mt940(raw: bytes) -> list[StatementLineInput]:
    try:
        source = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "MT940 file must use UTF-8 encoding") from exc
    rows = source.splitlines()
    result = []
    pending = None
    in_narrative = False
    for row in rows:
        if row.startswith(":61:"):
            in_narrative = False
            if pending:
                result.append(pending)
            match = re.match(r"^:61:(\d{6})(?:\d{4})?([CD])([A-Z]?)([0-9]+(?:[,.][0-9]+)?)(.*)$", row.strip())
            if not match:
                raise HTTPException(422, f"Invalid MT940 transaction line: {row[:80]}")
            yymmdd, sign, _funds_code, amount_text, remainder = match.groups()
            yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
            year = 2000 + yy if yy < 70 else 1900 + yy
            try:
                transaction_date = date(year, mm, dd)
                amount = Decimal(amount_text.replace(",", "."))
            except (ValueError, InvalidOperation) as exc:
                raise HTTPException(422, "Invalid MT940 transaction date or amount") from exc
            if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -4:
                raise HTTPException(422, "MT940 transaction amount must be positive with at most four decimal places")
            reference_match = re.search(r"//([^\s]+)", remainder)
            pending = {
                "transaction_date": transaction_date,
                "description": (remainder.strip() or "MT940 bank transaction")[:300],
                "external_reference": reference_match.group(1)[:100] if reference_match else None,
                "direction": "inflow" if sign == "C" else "outflow",
                "amount": amount,
            }
        elif row.startswith(":86:") and pending:
            narrative = row[4:].strip()
            pending["description"] = (narrative or pending["description"])[:300]
            in_narrative = True
        elif in_narrative and pending and row.strip() and not row.startswith(":"):
            pending["description"] = (pending["description"] + " " + row.strip())[:300]
    if pending:
        result.append(pending)
    if not result:
        raise HTTPException(422, "MT940 file contains no :61: bank transactions")
    if len(result) > 2000:
        raise HTTPException(413, "MT940 exceeds the 2,000 transaction limit")
    return [StatementLineInput(**item) for item in result]


def _create_imported_statement(company_id, bank_account_id, statement_number,
                               period_start, period_end, opening_balance, closing_balance,
                               lines, user, db):
    payload = BankStatementCreate(
        bank_account_id=bank_account_id, statement_number=statement_number,
        period_start=period_start, period_end=period_end,
        opening_balance=opening_balance, closing_balance=closing_balance, lines=lines,
    )
    return create_statement(company_id, payload, user, db)


@router.post("/statements/import-ofx", status_code=201)
async def import_statement_ofx(
    company_id: str,
    bank_account_id: str = Form(...),
    statement_number: str = Form(...),
    period_start: date = Form(...),
    period_end: date = Form(...),
    opening_balance: Decimal = Form(...),
    closing_balance: Decimal = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not (file.filename or "").lower().endswith(".ofx"):
        raise HTTPException(415, "Upload an OFX bank statement file")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "OFX file exceeds the 5 MB upload limit")
    lines = _parse_statement_ofx(raw)
    return _create_imported_statement(company_id, bank_account_id, statement_number,
        period_start, period_end, opening_balance, closing_balance, lines, user, db)


@router.post("/statements/import-mt940", status_code=201)
async def import_statement_mt940(
    company_id: str,
    bank_account_id: str = Form(...),
    statement_number: str = Form(...),
    period_start: date = Form(...),
    period_end: date = Form(...),
    opening_balance: Decimal = Form(...),
    closing_balance: Decimal = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = (file.filename or "").lower()
    if not (filename.endswith(".sta") or filename.endswith(".mt940") or filename.endswith(".940")):
        raise HTTPException(415, "Upload an MT940 bank statement file (.sta, .mt940 or .940)")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "MT940 file exceeds the 5 MB upload limit")
    lines = _parse_statement_mt940(raw)
    return _create_imported_statement(company_id, bank_account_id, statement_number,
        period_start, period_end, opening_balance, closing_balance, lines, user, db)


router.dependencies.append(Depends(require_company_module_access("banking")))
