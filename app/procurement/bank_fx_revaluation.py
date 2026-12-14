"""Controlled unrealized FX revaluation for foreign-currency bank accounts."""
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import Company
from app.procurement.quotations import require_company_access
from app.procurement.bank_models import BankAccount, BankFXRevaluation
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.security import get_current_user
from app.procurement.router import has_company_module_permission
from app.procurement.router import require_company_module_access

router = APIRouter(
    prefix="/procurement/companies/{company_id}/banking/fx-revaluations",
    tags=["Bank FX Revaluation"],
)
WRITE_ROLES = ("company_admin", "accounts_manager")
Q4 = Decimal("0.0001")
Q8 = Decimal("0.00000001")
MAX_FX_AMOUNT = Decimal("99999999999999.9999")
MAX_FX_RATE = Decimal("9999999999.99999999")


def _member(db: Session, company_id: str, user: User, write: bool = False):
    member = require_company_access(db, company_id, user, write=False)
    allowed = WRITE_ROLES if write else ("company_admin", "accounts_manager", "accounts_clerk")
    if member.role not in allowed and not has_company_module_permission(member, "banking"):
        raise HTTPException(403, "You do not have permission to access bank FX revaluation")
    return member


def _company_currency(db: Session, company_id: str) -> str:
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    currency = str(getattr(company, "currency", "") or "").upper()
    if len(currency) != 3 or not all("A" <= char <= "Z" for char in currency):
        raise HTTPException(409, "Set a valid ISO-style company base currency before revaluation")
    return currency


class RevaluationVoid(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=5, max_length=500)


class RevaluationPrepare(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    bank_account_id: str = Field(min_length=1, max_length=36)
    valuation_date: date
    closing_rate: Decimal = Field(gt=0, max_digits=18, decimal_places=8)
    rate_source: str = Field(pattern=r"^approved_manual$")
    rate_reference: str = Field(min_length=2, max_length=160)


def _company_journal(db: Session, company_id: str, journal_id: str | None):
    if not journal_id:
        return None
    return db.scalar(select(JournalEntry).where(
        JournalEntry.id == journal_id,
        JournalEntry.company_id == company_id,
    ))


def _out(row: BankFXRevaluation, journal: JournalEntry | None = None):
    return {
        "id": row.id,
        "bank_account_id": row.bank_account_id,
        "valuation_date": row.valuation_date,
        "bank_currency": row.bank_currency,
        "base_currency": row.base_currency,
        "foreign_balance": str(row.foreign_balance),
        "carrying_value_before": str(row.carrying_value_before),
        "closing_rate": str(row.closing_rate),
        "target_carrying_value": str(row.target_carrying_value),
        "delta_base": str(row.delta_base),
        "rate_source": row.rate_source,
        "rate_reference": row.rate_reference,
        "status": row.status,
        "journal_entry_id": row.journal_entry_id,
        "reversal_entry_id": row.reversal_entry_id,
        "journal_status": journal.status if journal else None,
        "created_at": row.created_at,
        "posted_at": row.posted_at,
        "voided_by": row.voided_by,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason,
    }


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
        raise HTTPException(409, "The linked bank ledger contains entries in another currency; reconcile it before FX revaluation")


def _calculate(db: Session, company_id: str, account: BankAccount, valuation_date: date):
    ledger_id = account.ledger_account_id
    rows = db.execute(
        select(
            func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0),
            func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0),
        )
        .join(JournalEntry, and_(
            JournalEntry.company_id == JournalLine.company_id,
            JournalEntry.id == JournalLine.entry_id,
        ))
        .where(
            JournalLine.company_id == company_id,
            JournalLine.account_id == ledger_id,
            JournalEntry.status == "posted",
            JournalEntry.entry_date <= valuation_date,
        )
    ).one()
    foreign_balance = Decimal(str(rows[0]))
    carrying_value = Decimal(str(rows[1]))
    if not foreign_balance.is_finite() or not carrying_value.is_finite():
        raise HTTPException(409, "The bank ledger contains non-finite posted balances")
    with localcontext() as context:
        context.prec = 60
        foreign_balance = foreign_balance.quantize(Q4, rounding=ROUND_HALF_UP)
        carrying_value = carrying_value.quantize(Q4, rounding=ROUND_HALF_UP)
    if abs(foreign_balance) > MAX_FX_AMOUNT or abs(carrying_value) > MAX_FX_AMOUNT:
        raise HTTPException(409, "The bank ledger balance exceeds the supported FX revaluation precision")
    return foreign_balance, carrying_value


def _calculate_target(foreign_balance: Decimal, carrying: Decimal, closing_rate: Decimal):
    rate = Decimal(str(closing_rate))
    if not rate.is_finite() or rate <= 0 or rate > MAX_FX_RATE:
        raise HTTPException(422, "The closing rate exceeds the supported FX revaluation precision")
    with localcontext() as context:
        context.prec = 60
        rate = rate.quantize(Q8, rounding=ROUND_HALF_UP)
        target = (foreign_balance * rate).quantize(Q4, rounding=ROUND_HALF_UP)
        delta = (target - carrying).quantize(Q4, rounding=ROUND_HALF_UP)
    if (
        not target.is_finite()
        or not delta.is_finite()
        or target < 0
        or target > MAX_FX_AMOUNT
        or abs(delta) > MAX_FX_AMOUNT
    ):
        raise HTTPException(422, "The target carrying value or FX adjustment exceeds the supported ledger precision")
    return rate, target, delta


@router.get("")
def list_revaluations(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user)
    rows = db.scalars(
        select(BankFXRevaluation)
        .where(BankFXRevaluation.company_id == company_id)
        .order_by(BankFXRevaluation.valuation_date.desc(), BankFXRevaluation.created_at.desc())
        .limit(200)
    ).all()
    return [_out(row, _company_journal(db, company_id, row.journal_entry_id) if row.journal_entry_id else None) for row in rows]


@router.post("/preview")
def preview_revaluation(
    company_id: str,
    payload: RevaluationPrepare,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user)
    base_currency = _company_currency(db, company_id)
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == payload.bank_account_id,
        BankAccount.status == "active",
    ))
    if account is None:
        raise HTTPException(404, "Active bank account not found in this company")
    if account.currency == base_currency:
        raise HTTPException(422, "Base-currency bank accounts do not require FX revaluation")
    ledger = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == account.ledger_account_id,
        LedgerAccount.is_active.is_(True),
    ))
    if ledger is None or ledger.account_type != "asset" or ledger.normal_balance != "debit":
        raise HTTPException(409, "The linked bank ledger must be an active debit-balance asset")
    _assert_bank_currency_ledger(db, company_id, account)
    foreign_balance, carrying = _calculate(db, company_id, account, payload.valuation_date)
    if foreign_balance < 0 or carrying < 0:
        raise HTTPException(409, "The bank ledger has an abnormal credit balance; reconcile it before revaluation")
    if foreign_balance == 0 and carrying != 0:
        raise HTTPException(409, "The bank ledger has a base-currency residual with zero foreign balance; reconcile it before revaluation")
    rate, target, delta = _calculate_target(
        foreign_balance, carrying, Decimal(payload.closing_rate),
    )
    return {
        "bank_account_id": account.id,
        "valuation_date": payload.valuation_date,
        "bank_currency": account.currency,
        "base_currency": base_currency,
        "foreign_balance": str(foreign_balance),
        "carrying_value_before": str(carrying),
        "closing_rate": str(rate),
        "target_carrying_value": str(target),
        "delta_base": str(delta),
        "result": "no_change" if delta == 0 else ("gain" if delta > 0 else "loss"),
        "rate_source": payload.rate_source,
        "rate_reference": payload.rate_reference,
    }


@router.post("", status_code=201)
def prepare_revaluation(
    company_id: str,
    payload: RevaluationPrepare,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user, write=True)
    base_currency = _company_currency(db, company_id)
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == payload.bank_account_id,
        BankAccount.status == "active",
    ).with_for_update())
    if account is None:
        raise HTTPException(404, "Active bank account not found in this company")
    if account.currency == base_currency:
        raise HTTPException(422, "Base-currency bank accounts do not require FX revaluation")
    ledger = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == account.ledger_account_id,
        LedgerAccount.is_active.is_(True),
    ).with_for_update())
    if ledger is None or ledger.account_type != "asset" or ledger.normal_balance != "debit":
        raise HTTPException(409, "The linked bank ledger must be an active debit-balance asset")
    _assert_bank_currency_ledger(db, company_id, account)
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.start_date <= payload.valuation_date,
        FiscalPeriod.end_date >= payload.valuation_date,
        FiscalPeriod.status == "open",
    ).with_for_update())
    if period is None:
        raise HTTPException(409, "Choose a valuation date inside an open fiscal period")
    fx_gain = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "fx_gain",
        LedgerAccount.is_active.is_(True),
    ).with_for_update())
    fx_loss = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "fx_loss",
        LedgerAccount.is_active.is_(True),
    ).with_for_update())
    if (
        fx_gain is None or fx_gain.account_type not in ("income", "revenue") or fx_gain.normal_balance != "credit"
        or fx_loss is None or fx_loss.account_type != "expense" or fx_loss.normal_balance != "debit"
    ):
        raise HTTPException(409, "Configure correctly classified active FX gain and FX loss ledger accounts before revaluation")

    foreign_balance, carrying = _calculate(db, company_id, account, payload.valuation_date)
    if foreign_balance < 0 or carrying < 0:
        raise HTTPException(409, "The bank ledger has an abnormal credit balance; reconcile it before revaluation")
    if foreign_balance == 0 and carrying != 0:
        raise HTTPException(409, "The bank ledger has a base-currency residual with zero foreign balance; reconcile it before revaluation")
    rate, target, delta = _calculate_target(
        foreign_balance, carrying, Decimal(payload.closing_rate),
    )
    rate_identity = sha256(
        f"{payload.rate_source}|{payload.rate_reference}|{rate}".encode()
    ).hexdigest()
    balance_identity = sha256(
        f"{foreign_balance}|{carrying}".encode()
    ).hexdigest()[:16]
    base_idem = (
        f"bank-fx:{account.id}:{payload.valuation_date.isoformat()}:"
        f"{rate_identity[:24]}:{balance_identity}"
    )

    active = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.bank_account_id == account.id,
        BankFXRevaluation.valuation_date == payload.valuation_date,
        BankFXRevaluation.status.in_(("prepared", "posted")),
    ).with_for_update())
    if active is not None:
        if (
            active.rate_identity == rate_identity
            and Decimal(str(active.foreign_balance)) == foreign_balance
            and Decimal(str(active.carrying_value_before)) == carrying
            and Decimal(str(active.closing_rate)) == rate
        ):
            journal = _company_journal(db, company_id, active.journal_entry_id) if active.journal_entry_id else None
            return _out(active, journal)
        raise HTTPException(409, "An active revaluation already exists for this bank account and date")

    idem = base_idem
    existing = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.idempotency_key == idem,
    ))
    latest_retry = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.idempotency_key.like(f"{base_idem}:retry:%"),
    ).order_by(BankFXRevaluation.created_at.desc()).limit(1))
    if latest_retry is not None and latest_retry.status not in ("void", "reversed"):
        journal = _company_journal(db, company_id, latest_retry.journal_entry_id) if latest_retry.journal_entry_id else None
        return _out(latest_retry, journal)
    if existing is not None and existing.status not in ("void", "reversed"):
        journal = _company_journal(db, company_id, existing.journal_entry_id) if existing.journal_entry_id else None
        return _out(existing, journal)
    if (
        (existing is not None and existing.status in ("void", "reversed"))
        or (latest_retry is not None and latest_retry.status in ("void", "reversed"))
    ):
        retry_count = db.scalar(select(func.count(BankFXRevaluation.id)).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.idempotency_key.like(f"{base_idem}:retry:%"),
        )) or 0
        idem = f"{base_idem}:retry:{retry_count + 1}"
        existing = db.scalar(select(BankFXRevaluation).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.idempotency_key == idem,
        ))
    if existing:
        journal = _company_journal(db, company_id, existing.journal_entry_id) if existing.journal_entry_id else None
        return _out(existing, journal)

    row_id = str(uuid4())
    audit = BankFXRevaluation(
        id=row_id, company_id=company_id, bank_account_id=account.id,
        valuation_date=payload.valuation_date, bank_currency=account.currency,
        base_currency=base_currency, foreign_balance=foreign_balance,
        carrying_value_before=carrying, closing_rate=rate,
        target_carrying_value=target, delta_base=delta,
        rate_source=payload.rate_source, rate_reference=payload.rate_reference,
        rate_identity=rate_identity, idempotency_key=idem,
        status="no_change" if delta == 0 else "prepared", created_by=user.id,
    )
    db.add(audit)
    if delta == 0:
        try:
            db.commit()
            db.refresh(audit)
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.idempotency_key == idem,
            ))
            if existing:
                return _out(existing)
            active = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.bank_account_id == account.id,
                BankFXRevaluation.valuation_date == payload.valuation_date,
                BankFXRevaluation.status.in_(("prepared", "posted")),
            ))
            if active:
                return _out(active, _company_journal(db, company_id, active.journal_entry_id) if active.journal_entry_id else None)
            raise HTTPException(409, "A revaluation for this bank account and date already exists")
        return _out(audit)

    entry_id = str(uuid4())
    request_hash = sha256(json.dumps({
        "company_id": company_id, "bank_account_id": account.id,
        "valuation_date": payload.valuation_date.isoformat(),
        "rate": str(rate), "rate_source": payload.rate_source,
        "rate_reference": payload.rate_reference, "delta": str(delta),
    }, sort_keys=True).encode()).hexdigest()
    entry = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{payload.valuation_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=payload.valuation_date,
        description=f"Unrealized FX revaluation - {account.display_name}",
        currency=account.currency, base_currency=base_currency,
        exchange_rate=rate, status="draft",
        reference_type="bank_fx_revaluation", reference_id=row_id,
        idempotency_key=f"bank-fx-entry:{row_id}", request_hash=request_hash,
        created_by=user.id,
    )
    db.add(entry)
    if delta > 0:
        lines = [
            JournalLine(company_id=company_id, entry_id=entry_id,
                account_id=account.ledger_account_id, description="Bank FX revaluation gain",
                debit=0, credit=0, base_debit=delta, base_credit=0,
                is_base_only_valuation=True),
            JournalLine(company_id=company_id, entry_id=entry_id,
                account_id=fx_gain.id, description="Unrealized foreign exchange gain",
                debit=0, credit=0, base_debit=0, base_credit=delta,
                is_base_only_valuation=True),
        ]
    else:
        loss = abs(delta)
        lines = [
            JournalLine(company_id=company_id, entry_id=entry_id,
                account_id=fx_loss.id, description="Unrealized foreign exchange loss",
                debit=0, credit=0, base_debit=loss, base_credit=0,
                is_base_only_valuation=True),
            JournalLine(company_id=company_id, entry_id=entry_id,
                account_id=account.ledger_account_id, description="Bank FX revaluation loss",
                debit=0, credit=0, base_debit=0, base_credit=loss,
                is_base_only_valuation=True),
        ]
    db.add_all(lines)
    audit.journal_entry_id = entry_id
    try:
        db.commit()
        db.refresh(audit)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(BankFXRevaluation).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.idempotency_key == idem,
        ))
        if existing:
            return _out(existing, _company_journal(db, company_id, existing.journal_entry_id) if existing.journal_entry_id else None)
        active = db.scalar(select(BankFXRevaluation).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.bank_account_id == account.id,
            BankFXRevaluation.valuation_date == payload.valuation_date,
            BankFXRevaluation.status.in_(("prepared", "posted")),
        ))
        if active:
            return _out(active, _company_journal(db, company_id, active.journal_entry_id) if active.journal_entry_id else None)
        raise HTTPException(409, "A revaluation for this bank account and date already exists")
    return _out(audit, entry)


@router.post("/{revaluation_id}/post")
def post_revaluation(
    company_id: str,
    revaluation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.id == revaluation_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Bank FX revaluation not found")
    if row.status == "posted":
        return _out(row, _company_journal(db, company_id, row.journal_entry_id))
    if row.status != "prepared" or not row.journal_entry_id:
        raise HTTPException(409, "Only a prepared revaluation with a draft journal can be posted")
    account = db.scalar(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.id == row.bank_account_id,
        BankAccount.status == "active",
    ).with_for_update())
    if account is None:
        raise HTTPException(409, "The bank account is no longer active; review the valuation before posting")
    current_foreign, current_carrying = _calculate(db, company_id, account, row.valuation_date)
    if (current_foreign != Decimal(str(row.foreign_balance)).quantize(Q4)
            or current_carrying != Decimal(str(row.carrying_value_before)).quantize(Q4)):
        raise HTTPException(
            409,
            "The bank ledger changed after this valuation was prepared. Prepare a new valuation using the current posted balance.",
        )
    from app.procurement.general_ledger import post_entry
    posted = post_entry(company_id, row.journal_entry_id, user, db)
    if posted.get("status") != "posted":
        raise HTTPException(409, "The GL journal was not posted; the revaluation remains prepared")
    row.status = "posted"
    row.posted_by = user.id
    row.posted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return _out(row, _company_journal(db, company_id, row.journal_entry_id))


@router.post("/{revaluation_id}/void")
def void_prepared_revaluation(
    company_id: str,
    revaluation_id: str,
    payload: RevaluationVoid,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Void a prepared valuation and remove only its linked draft journal."""
    _member(db, company_id, user, write=True)
    row = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.id == revaluation_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Bank FX revaluation not found")
    if row.status == "void":
        return _out(row)
    if row.status != "prepared" or not row.journal_entry_id:
        raise HTTPException(409, "Only a prepared valuation with its linked draft journal can be voided")
    journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.id == row.journal_entry_id,
    ).with_for_update())
    if (journal is None or journal.status != "draft"
            or journal.reference_type != "bank_fx_revaluation"
            or journal.reference_id != row.id):
        raise HTTPException(409, "The linked valuation journal is not a deletable draft; preserve it and use the controlled GL workflow")
    journal_lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id,
        JournalLine.entry_id == journal.id,
    ).with_for_update()).all()
    row.journal_entry_id = None
    row.status = "void"
    row.voided_by = user.id
    row.voided_at = datetime.now(timezone.utc)
    row.void_reason = payload.reason
    db.flush()
    for journal_line in journal_lines:
        db.delete(journal_line)
    db.delete(journal)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/{revaluation_id}/reverse", status_code=201)
def prepare_revaluation_reversal(
    company_id: str,
    revaluation_id: str,
    period_id: str,
    reversal_date: date,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Prepare a base-only reversal; the reversal must be posted through the GL."""
    _member(db, company_id, user, write=True)
    row = db.scalar(select(BankFXRevaluation).where(
        BankFXRevaluation.company_id == company_id,
        BankFXRevaluation.id == revaluation_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Bank FX revaluation not found")
    if row.status == "reversed" and row.reversal_entry_id:
        return _out(row, _company_journal(db, company_id, row.reversal_entry_id))
    if row.status != "posted" or not row.journal_entry_id:
        raise HTTPException(409, "Only a posted bank FX revaluation can be reversed")
    from app.procurement.general_ledger import ReverseEntryInput, reverse_entry
    reversal = reverse_entry(
        company_id,
        row.journal_entry_id,
        ReverseEntryInput(
            period_id=period_id,
            entry_date=reversal_date,
            description=f"Controlled reversal of bank FX revaluation {row.id}",
        ),
        user,
        db,
    )
    row.reversal_entry_id = reversal["id"]
    db.commit()
    db.refresh(row)
    return _out(row, _company_journal(db, company_id, row.reversal_entry_id))


router.dependencies.append(Depends(require_company_module_access("banking")))
