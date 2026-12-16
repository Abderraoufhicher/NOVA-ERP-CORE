"""Enterprise batch 5: finance (supplier advances, unified
payables/receivables) + fixed assets.

Accounting model, extending -- not replacing -- the existing AP/AR/GL
workflows:

* A supplier advance is a debit balance (asset). Creating one prepares
  a draft journal Dr Supplier advances / Cr Cash-or-bank. Applying it
  to an approved, GL-posted AP invoice prepares Dr Accounts payable /
  Cr Supplier advances: the payable falls, and no expense is recorded
  a second time (the invoice journal already recognised it).
* Journals are drafts posted through the existing General Ledger
  endpoint, which only finance roles (company_admin, finance_manager,
  accounts_manager) may use. Procurement roles cannot post.
* Fixed-asset depreciation / impairment / disposal prepare draft
  journals the same way. Capitalising from an AP invoice creates the
  register entry only -- the invoice journal already debited the cost
  allocation account, so capitalisation must not debit it again.
* The unified payables/receivables view is operational (approved AP
  installments and posted AR invoices, less active settlements); the
  existing AP/AR aging endpoints remain the posted-journal reports.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit
from app.models import User
from app.permissions import require_module_access
from app.procurement.accounts_models import (
    AccountsInstallment, AccountsInstallmentPayment, AccountsInvoice,
    AccountsInvoiceLine,
)
from app.procurement.ar_models import ARCreditNote, ARCustomer, ARInvoice
from app.procurement.finance_models import (
    FixedAsset, FixedAssetDepreciationRun, FixedAssetDocument,
    FixedAssetEvent, FixedAssetMaintenance, FixedAssetUsageRecord, SupplierAdvance,
    SupplierAdvanceApplication,
)
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.manual_purchase_orders import ManualPurchaseOrder
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.procurement.project_finance_models import ProjectExpense
from app.procurement.project_models import (
    CostCenter, Project, ProjectTeamAssignment, validate_project_id,
)
from app.procurement.purchase_orders import PurchaseOrder
from app.procurement.telematics import registry as telematics_registry
from app.security import get_current_user

finance_router = APIRouter(
    prefix="/procurement/companies/{company_id}/finance", tags=["Finance"])
assets_router = APIRouter(
    prefix="/procurement/companies/{company_id}/fixed-assets",
    tags=["Fixed Assets"])

Q4 = Decimal("0.0001")


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _q4(value) -> Decimal:
    return _d(value).quantize(Q4, rounding=ROUND_HALF_UP)


def _s(value) -> str:
    return str(_q4(value))


def _access(db, company_id, user, module, action):
    return require_module_access(db, company_id, user, module, action)


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _audit(db, company_id, membership, user, module, action, record_type,
           record_id, before=None, after=None, reason=None):
    log_audit(
        db, company_id=company_id, module=module, action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id,
        before_state=_jsonable(before), after_state=_jsonable(after),
        reason=reason)


def _commit(db, conflict):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _company_currency(db, company_id) -> str:
    company = db.get(Company, company_id)
    currency = str(getattr(company, "currency", "") or "").strip().upper()
    if company is None or not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(
            409, "Set a valid three-letter company base currency first")
    return currency


def _check_rate(currency, base_currency, rate):
    rate = _d(rate).quantize(Decimal("0.00000001"))
    if currency == base_currency and rate != Decimal("1"):
        raise HTTPException(
            422, "Exchange rate must be 1 when currency equals company "
                 "base currency")
    return rate


def _resolve_account(db, company_id, *, account_id=None, system_key=None,
                     code=None, name_contains=None, account_type=None,
                     label="account"):
    """Explicit id wins; then system_key, then code, then name.

    Never guesses across types: a found account of the wrong type is
    a configuration error, not a fallback.
    """
    row = None
    if account_id:
        row = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.id == account_id,
            LedgerAccount.is_active.is_(True)))
        if row is None:
            raise HTTPException(
                422, f"The selected {label} is inactive or outside "
                     "this company")
    if row is None and system_key:
        row = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.system_key == system_key,
            LedgerAccount.is_active.is_(True)))
    if row is None and code:
        row = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.code == code,
            LedgerAccount.is_active.is_(True)))
    if row is None and name_contains:
        candidates = db.scalars(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.is_active.is_(True),
            LedgerAccount.name.ilike(f"%{name_contains}%"),
        ).order_by(LedgerAccount.code)).all()
        row = candidates[0] if candidates else None
    if row is None:
        raise HTTPException(
            422,
            f"Configure a {label} account (system_key "
            f"'{system_key}') or pass its account id explicitly")
    if account_type and row.account_type != account_type:
        raise HTTPException(
            422, f"The {label} account must be an {account_type} account")
    return row


def _period_for(db, company_id, on_date, period_id=None):
    if period_id:
        row = db.scalar(select(FiscalPeriod).where(
            FiscalPeriod.company_id == company_id,
            FiscalPeriod.id == period_id).with_for_update())
        if row is None or row.status != "open" or not (
                row.start_date <= on_date <= row.end_date):
            raise HTTPException(
                409, "Select an open fiscal period containing the date")
        return row
    row = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.status == "open",
        FiscalPeriod.start_date <= on_date,
        FiscalPeriod.end_date >= on_date).with_for_update())
    if row is None:
        raise HTTPException(
            409, "Create or open a fiscal period covering the date")
    return row


def _draft_journal(db, *, company_id, user_id, on_date, currency,
                   base_currency, rate, description, reference_type,
                   reference_id, lines, idempotency_key, period_id=None):
    """Prepare a balanced draft journal (existing GL posting flow).

    ``lines``: (account, debit, credit, project_id) tuples; zero lines
    are dropped, at least one debit and one credit must remain.
    """
    lines = [(a, _q4(dr), _q4(cr), pid) for a, dr, cr, pid in lines
             if _q4(dr) > 0 or _q4(cr) > 0]
    total_debit = sum((x[1] for x in lines), Decimal("0"))
    total_credit = sum((x[2] for x in lines), Decimal("0"))
    if not lines or total_debit <= 0 or total_debit != total_credit:
        raise HTTPException(422, "Generated journal is not balanced")
    period = _period_for(db, company_id, on_date, period_id)
    request_hash = sha256(json.dumps({
        "date": on_date.isoformat(), "currency": currency,
        "rate": str(rate), "description": description,
        "reference_type": reference_type, "reference_id": reference_id,
        "lines": [[a.id, str(dr), str(cr), pid] for a, dr, cr, pid in lines],
    }, sort_keys=True).encode()).hexdigest()
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.request_hash != request_hash:
            raise HTTPException(
                409, "Journal idempotency key conflicts with another request")
        return existing
    entry_id = str(uuid4())
    row = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{on_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=on_date, description=description[:500],
        currency=currency, base_currency=base_currency, exchange_rate=rate,
        status="draft", reference_type=reference_type,
        reference_id=reference_id, idempotency_key=idempotency_key,
        request_hash=request_hash, created_by=user_id)
    db.add(row)
    db.flush()
    normalized = []
    base_debit_total = base_credit_total = Decimal("0")
    for account, debit, credit, project_id in lines:
        base_debit = _q4(debit * rate)
        base_credit = _q4(credit * rate)
        if (debit > 0 and base_debit <= 0) or (credit > 0 and base_credit <= 0):
            raise HTTPException(
                422, "Journal line is too small to represent in company "
                     "base currency")
        base_debit_total += base_debit
        base_credit_total += base_credit
        normalized.append([account, debit, credit, base_debit, base_credit,
                           project_id])
    delta = base_debit_total - base_credit_total
    if delta:
        if abs(delta) > Q4 * len(normalized):
            raise HTTPException(
                422, "Base-currency rounding difference exceeds permitted "
                     "precision")
        if delta < 0:
            target = next((x for x in reversed(normalized) if x[1] > 0), None)
            target[3] += abs(delta)
        else:
            target = next((x for x in reversed(normalized) if x[2] > 0), None)
            target[4] += abs(delta)
    for account, debit, credit, base_debit, base_credit, project_id in normalized:
        db.add(JournalLine(
            company_id=company_id, entry_id=entry_id, account_id=account.id,
            project_id=project_id, description=description[:300],
            debit=debit, credit=credit, base_debit=base_debit,
            base_credit=base_credit))
    db.flush()
    return row


def _reversal_journal(db, *, company_id, user_id, original, on_date,
                      description, period_id=None):
    """Draft reversal of a posted journal (reference_type='reversal')."""
    if original.status != "posted":
        raise HTTPException(409, "Only a posted journal can be reversed")
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == original.id))
    if existing is not None:
        return existing
    period = _period_for(db, company_id, on_date, period_id)
    entry_id = str(uuid4())
    row = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{on_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=on_date, description=description[:500],
        currency=original.currency, base_currency=original.base_currency,
        exchange_rate=original.exchange_rate, status="draft",
        reference_type="reversal", reference_id=original.id,
        idempotency_key=f"reversal:{original.id}",
        request_hash=sha256(
            f"reversal:{original.id}:{period.id}:{on_date}".encode()
        ).hexdigest(),
        created_by=user_id)
    db.add(row)
    db.flush()
    for line in db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == original.id)).all():
        db.add(JournalLine(
            company_id=company_id, entry_id=entry_id,
            account_id=line.account_id, project_id=line.project_id,
            description=f"Reversal: {line.description}"[:300],
            debit=line.credit, credit=line.debit,
            base_debit=line.base_credit, base_credit=line.base_debit,
            is_base_only_valuation=line.is_base_only_valuation))
    db.flush()
    return row


def _journal_status(db, company_id, journal_id):
    if not journal_id:
        return None
    row = db.scalar(select(JournalEntry.status).where(
        JournalEntry.company_id == company_id, JournalEntry.id == journal_id))
    return row


def _supplier(db, company_id, supplier_id):
    row = db.scalar(select(ProcurementSupplier).where(
        ProcurementSupplier.company_id == company_id,
        ProcurementSupplier.id == supplier_id))
    if row is None:
        raise HTTPException(404, "Supplier not found in this company")
    return row


def _validate_po(db, company_id, purchase_order_id, manual_purchase_order_id,
                 supplier_id=None):
    if purchase_order_id and manual_purchase_order_id:
        raise HTTPException(
            422, "Link at most one purchase order (award or manual)")
    po = None
    if purchase_order_id:
        po = db.scalar(select(PurchaseOrder).where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.id == purchase_order_id))
    elif manual_purchase_order_id:
        po = db.scalar(select(ManualPurchaseOrder).where(
            ManualPurchaseOrder.company_id == company_id,
            ManualPurchaseOrder.id == manual_purchase_order_id))
    if (purchase_order_id or manual_purchase_order_id) and po is None:
        raise HTTPException(404, "Purchase order not found in this company")
    if po is not None and supplier_id and po.supplier_id != supplier_id:
        raise HTTPException(
            422, "Purchase order supplier does not match the supplier")
    return po


def _validate_membership_ref(db, company_id, membership_id):
    if not membership_id:
        return None
    row = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.id == membership_id,
        CompanyMembership.is_active.is_(True)))
    if row is None:
        raise HTTPException(
            422, "Responsible employee is not an active member of "
                 "this company")
    return row


def _validate_cost_center(db, company_id, cost_center_id):
    if not cost_center_id:
        return None
    row = db.scalar(select(CostCenter).where(
        CostCenter.company_id == company_id,
        CostCenter.id == cost_center_id))
    if row is None:
        raise HTTPException(422, "Cost center not found in this company")
    return row


# ---------------------------------------------------------------------
# Supplier advances
# ---------------------------------------------------------------------

class AdvanceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    supplier_id: str = Field(min_length=1, max_length=36)
    purchase_order_id: str | None = Field(default=None, max_length=36)
    manual_purchase_order_id: str | None = Field(default=None, max_length=36)
    project_id: str | None = Field(default=None, max_length=36)
    reference: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    currency: str = Field(min_length=3, max_length=3)
    exchange_rate: Decimal = Field(
        default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    paid_date: date
    advance_account_id: str | None = Field(default=None, max_length=36)
    cash_account_id: str | None = Field(default=None, max_length=36)
    period_id: str | None = Field(default=None, max_length=36)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("currency must be a three-letter code")
        return value


class AdvanceApply(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    invoice_id: str = Field(min_length=1, max_length=36)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    application_date: date | None = None
    period_id: str | None = Field(default=None, max_length=36)
    idempotency_key: str | None = Field(default=None, max_length=120)


class FixedAssetUsageCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    usage_date: date
    project_id: str | None = Field(default=None, max_length=36)
    engine_hours_start: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    engine_hours_end: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    fuel_quantity: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4)
    fuel_unit_price: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4)
    notes: str | None = Field(default=None, max_length=2000)


class ReasonPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=2000)
    reversal_date: date | None = None
    period_id: str | None = Field(default=None, max_length=36)


def _advance_out(db, row: SupplierAdvance):
    remaining = _q4(_d(row.amount) - _d(row.applied_amount))
    return {
        "id": row.id, "company_id": row.company_id,
        "supplier_id": row.supplier_id,
        "purchase_order_id": row.purchase_order_id,
        "manual_purchase_order_id": row.manual_purchase_order_id,
        "project_id": row.project_id, "reference": row.reference,
        "amount": _s(row.amount), "applied_amount": _s(row.applied_amount),
        "remaining_amount": _s(remaining), "currency": row.currency,
        "exchange_rate": str(row.exchange_rate),
        "paid_date": row.paid_date, "status": row.status,
        "advance_account_id": row.advance_account_id,
        "cash_account_id": row.cash_account_id,
        "journal_entry_id": row.journal_entry_id,
        "journal_status": _journal_status(db, row.company_id,
                                          row.journal_entry_id),
        "reversal_entry_id": row.reversal_entry_id,
        "notes": row.notes, "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _application_out(db, row: SupplierAdvanceApplication):
    return {
        "id": row.id, "advance_id": row.advance_id,
        "invoice_id": row.invoice_id, "installment_id": row.installment_id,
        "amount": _s(row.amount), "currency": row.currency,
        "application_date": row.application_date, "status": row.status,
        "journal_entry_id": row.journal_entry_id,
        "journal_status": _journal_status(db, row.company_id,
                                          row.journal_entry_id),
        "reversal_entry_id": row.reversal_entry_id,
        "applied_by": row.applied_by, "created_at": row.created_at,
    }


def _get_advance(db, company_id, advance_id, lock=False):
    stmt = select(SupplierAdvance).where(
        SupplierAdvance.company_id == company_id,
        SupplierAdvance.id == advance_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Supplier advance not found")
    return row


def _refresh_advance_status(row: SupplierAdvance):
    if row.status == "cancelled":
        return
    applied = _q4(row.applied_amount)
    if applied <= 0:
        row.status = "open"
    elif applied >= _q4(row.amount):
        row.status = "applied"
    else:
        row.status = "partially_applied"


@finance_router.get("/supplier-advances")
def list_advances(company_id: str, status: str | None = None,
                  supplier_id: str | None = None,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    _access(db, company_id, user, "finance", "read")
    stmt = select(SupplierAdvance).where(
        SupplierAdvance.company_id == company_id)
    if status:
        stmt = stmt.where(SupplierAdvance.status == status)
    if supplier_id:
        stmt = stmt.where(SupplierAdvance.supplier_id == supplier_id)
    rows = db.scalars(stmt.order_by(
        SupplierAdvance.paid_date.desc(), SupplierAdvance.created_at.desc()
    )).all()
    return [_advance_out(db, row) for row in rows]


@finance_router.get("/supplier-advances/outstanding")
def advances_outstanding(company_id: str, supplier_id: str | None = None,
                         as_of: date | None = None,
                         db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Open debit balances by supplier (what suppliers still owe us
    in goods/services or refunds)."""
    _access(db, company_id, user, "finance", "read")
    cutoff = as_of or date.today()
    stmt = select(SupplierAdvance).where(
        SupplierAdvance.company_id == company_id,
        SupplierAdvance.status.in_(("open", "partially_applied")),
        SupplierAdvance.paid_date <= cutoff)
    if supplier_id:
        stmt = stmt.where(SupplierAdvance.supplier_id == supplier_id)
    rows = db.scalars(stmt.order_by(
        SupplierAdvance.supplier_id, SupplierAdvance.paid_date)).all()
    details, totals = [], {}
    for row in rows:
        remaining = _q4(_d(row.amount) - _d(row.applied_amount))
        if remaining <= 0:
            continue
        supplier = db.scalar(select(ProcurementSupplier).where(
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.id == row.supplier_id))
        age = max(0, (cutoff - row.paid_date).days)
        bucket = ("current" if age <= 30 else "31_60" if age <= 60
                  else "61_90" if age <= 90 else "over_90")
        key = (row.supplier_id, row.currency)
        totals[key] = totals.get(key, Decimal("0")) + remaining
        details.append({
            **_advance_out(db, row),
            "supplier_name": supplier.name if supplier else None,
            "age_days": age, "bucket": bucket,
        })
    return {
        "as_of": cutoff,
        "totals": [
            {"supplier_id": sid, "currency": cur, "amount": _s(amount)}
            for (sid, cur), amount in sorted(totals.items())],
        "advances": details,
    }


@finance_router.post("/supplier-advances", status_code=201)
def create_advance(company_id: str, payload: AdvanceCreate,
                   db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "finance", "create")
    supplier = _supplier(db, company_id, payload.supplier_id)
    po = _validate_po(db, company_id, payload.purchase_order_id,
                      payload.manual_purchase_order_id, payload.supplier_id)
    if payload.project_id and po is not None and po.project_id \
            and payload.project_id != po.project_id:
        raise HTTPException(
            422, "Project must match the purchase order project")
    project_id = payload.project_id or (po.project_id if po else None)
    validate_project_id(db, company_id, project_id)
    if db.scalar(select(SupplierAdvance.id).where(
            SupplierAdvance.company_id == company_id,
            SupplierAdvance.reference == payload.reference)):
        raise HTTPException(
            409, "A supplier advance with this reference already exists "
                 "in this company")
    base_currency = _company_currency(db, company_id)
    rate = _check_rate(payload.currency, base_currency, payload.exchange_rate)
    advance_account = _resolve_account(
        db, company_id, account_id=payload.advance_account_id,
        system_key="supplier_advances", code="1350",
        name_contains="supplier advance", account_type="asset",
        label="supplier-advances")
    cash_account = _resolve_account(
        db, company_id, account_id=payload.cash_account_id,
        system_key="cash", code="1000", account_type="asset",
        label="cash/bank")
    if cash_account.system_key not in ("cash", "bank", None):
        raise HTTPException(
            422, "The paying account must be a cash or bank account")
    row = SupplierAdvance(
        company_id=company_id, supplier_id=payload.supplier_id,
        purchase_order_id=payload.purchase_order_id,
        manual_purchase_order_id=payload.manual_purchase_order_id,
        project_id=project_id, reference=payload.reference,
        amount=_q4(payload.amount), applied_amount=Decimal("0"),
        currency=payload.currency, exchange_rate=rate,
        paid_date=payload.paid_date, status="open",
        advance_account_id=advance_account.id,
        cash_account_id=cash_account.id, notes=payload.notes,
        created_by=user.id)
    db.add(row)
    db.flush()
    journal = _draft_journal(
        db, company_id=company_id, user_id=user.id,
        on_date=payload.paid_date, currency=payload.currency,
        base_currency=base_currency, rate=rate,
        description=f"Supplier advance {payload.reference} · {supplier.name}",
        reference_type="supplier_advance", reference_id=row.id,
        lines=[(advance_account, _q4(payload.amount), Decimal("0"), project_id),
               (cash_account, Decimal("0"), _q4(payload.amount), project_id)],
        idempotency_key=f"supplier-advance:{row.id}",
        period_id=payload.period_id)
    row.journal_entry_id = journal.id
    _audit(db, company_id, membership, user, "finance",
           "supplier_advance.created", "supplier_advance", row.id,
           after=_advance_out(db, row))
    _commit(db, "Supplier advance could not be created; check the reference")
    db.refresh(row)
    result = _advance_out(db, row)
    result["message"] = (
        "Advance recorded with a draft journal (Dr supplier advances / "
        "Cr cash). Post it in General Ledger before applying it.")
    return result


@finance_router.get("/supplier-advances/{advance_id}")
def get_advance(company_id: str, advance_id: str,
                db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    _access(db, company_id, user, "finance", "read")
    row = _get_advance(db, company_id, advance_id)
    applications = db.scalars(select(SupplierAdvanceApplication).where(
        SupplierAdvanceApplication.company_id == company_id,
        SupplierAdvanceApplication.advance_id == row.id,
    ).order_by(SupplierAdvanceApplication.created_at)).all()
    return {**_advance_out(db, row),
            "applications": [_application_out(db, a) for a in applications]}


def _invoice_net_payable(db, invoice) -> Decimal:
    withholding = _d(db.scalar(select(func.coalesce(
        func.sum(AccountsInvoiceLine.withholding_amount), 0)).where(
        AccountsInvoiceLine.invoice_id == invoice.id)) or 0)
    return _q4(_d(invoice.total_amount) - withholding)


def _active_applications(db, company_id, *, invoice_id=None,
                         installment_id=None, advance_id=None):
    stmt = select(SupplierAdvanceApplication).where(
        SupplierAdvanceApplication.company_id == company_id,
        SupplierAdvanceApplication.status == "applied")
    if invoice_id:
        stmt = stmt.where(SupplierAdvanceApplication.invoice_id == invoice_id)
    if installment_id:
        stmt = stmt.where(
            SupplierAdvanceApplication.installment_id == installment_id)
    if advance_id:
        stmt = stmt.where(SupplierAdvanceApplication.advance_id == advance_id)
    return db.scalars(stmt).all()


@finance_router.post("/supplier-advances/{advance_id}/apply", status_code=201)
def apply_advance(company_id: str, advance_id: str, payload: AdvanceApply,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "finance", "approve")
    if payload.idempotency_key:
        existing = db.scalars(select(SupplierAdvanceApplication).where(
            SupplierAdvanceApplication.company_id == company_id,
            SupplierAdvanceApplication.idempotency_key
            == payload.idempotency_key,
            SupplierAdvanceApplication.advance_id == advance_id,
            SupplierAdvanceApplication.invoice_id == payload.invoice_id,
        )).all()
        if existing:
            if sum((_d(a.amount) for a in existing), Decimal("0")) != _q4(payload.amount):
                raise HTTPException(
                    409, "Idempotency key was already used for a "
                         "different application amount")
            advance = _get_advance(db, company_id, advance_id)
            return {
                "advance": _advance_out(db, advance),
                "applications": [_application_out(db, a) for a in existing],
                "applied_amount": _s(payload.amount),
                "idempotent_replay": True,
            }
    advance = _get_advance(db, company_id, advance_id, lock=True)
    if advance.status == "cancelled":
        raise HTTPException(409, "A cancelled advance cannot be applied")
    if _journal_status(db, company_id, advance.journal_entry_id) != "posted":
        raise HTTPException(
            409, "Post the supplier advance journal in General Ledger "
                 "before applying it")
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == payload.invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(404, "Supplier invoice not found in this company")
    if invoice.status != "approved":
        raise HTTPException(
            409, "Advances can only be applied to an approved supplier "
                 "invoice")
    if invoice.supplier_id != advance.supplier_id:
        raise HTTPException(
            422, "Advance supplier does not match the invoice supplier")
    if invoice.currency != advance.currency:
        raise HTTPException(
            422, "Advance currency does not match the invoice currency")
    if advance.purchase_order_id and (
            invoice.purchase_order_id != advance.purchase_order_id):
        raise HTTPException(
            409, "Advance is linked to a different purchase order")
    if advance.manual_purchase_order_id and (
            invoice.manual_purchase_order_id
            != advance.manual_purchase_order_id):
        raise HTTPException(
            409, "Advance is linked to a different purchase order")
    invoice_journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "supplier_invoice",
        JournalEntry.reference_id == invoice.id,
        JournalEntry.status == "posted"))
    if invoice_journal is None:
        raise HTTPException(
            409, "Post the supplier invoice journal before applying an "
                 "advance, so the payable exists to reduce")
    reversed_invoice = db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == invoice_journal.id,
        JournalEntry.status == "posted"))
    if reversed_invoice:
        raise HTTPException(409, "The supplier invoice journal was reversed")

    amount = _q4(payload.amount)
    advance_remaining = _q4(_d(advance.amount) - _d(advance.applied_amount))
    if amount > advance_remaining:
        raise HTTPException(
            409, f"Application exceeds the advance remaining balance "
                 f"({advance_remaining})")
    net_payable = _invoice_net_payable(db, invoice)
    active_payments = sum((_d(p.amount) for p in db.scalars(
        select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == invoice.id,
            AccountsInstallmentPayment.status != "reversed")).all()),
        Decimal("0"))
    active_applied = sum(
        (_d(a.amount) for a in _active_applications(
            db, company_id, invoice_id=invoice.id)), Decimal("0"))
    invoice_remaining = _q4(net_payable - active_payments - active_applied)
    if amount > invoice_remaining:
        raise HTTPException(
            409, f"Application exceeds the invoice remaining payable "
                 f"({invoice_remaining}); duplicate or excess "
                 "application refused")

    # FIFO across open installments; any part that cannot be allocated
    # to an installment (no schedule yet) is recorded unallocated and
    # nets against a later schedule / the unscheduled balance.
    installments = db.scalars(select(AccountsInstallment).where(
        AccountsInstallment.invoice_id == invoice.id,
    ).order_by(AccountsInstallment.due_date, AccountsInstallment.id)
    .with_for_update()).all()
    allocations = []
    remaining_to_allocate = amount
    for installment in installments:
        if remaining_to_allocate <= 0:
            break
        paid = sum((_d(p.amount) for p in db.scalars(
            select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.installment_id == installment.id,
                AccountsInstallmentPayment.status != "reversed")).all()),
            Decimal("0"))
        applied_here = sum(
            (_d(a.amount) for a in _active_applications(
                db, company_id, installment_id=installment.id)),
            Decimal("0"))
        open_amount = _q4(_d(installment.amount) - paid - applied_here)
        if open_amount <= 0:
            continue
        take = min(open_amount, remaining_to_allocate)
        allocations.append((installment.id, take))
        remaining_to_allocate -= take
    if remaining_to_allocate > 0:
        allocations.append((None, remaining_to_allocate))

    application_date = payload.application_date or date.today()
    base_currency = _company_currency(db, company_id)
    # The payable was recognised at the invoice journal rate; settle
    # the advance at that same rate so AP clears exactly in base
    # currency (any advance-rate difference stays in the advance
    # account for FX review, it is never expensed here).
    rate = _d(invoice_journal.exchange_rate)
    payable_account = _resolve_account(
        db, company_id, system_key="accounts_payable", code="2000",
        account_type="liability", label="accounts payable control")
    advance_account = _resolve_account(
        db, company_id, account_id=advance.advance_account_id,
        account_type="asset", label="supplier-advances")
    journal = _draft_journal(
        db, company_id=company_id, user_id=user.id,
        on_date=application_date, currency=advance.currency,
        base_currency=base_currency, rate=rate,
        description=(f"Apply supplier advance {advance.reference} to "
                     f"invoice {invoice.invoice_number}"),
        reference_type="supplier_advance_application",
        reference_id=advance.id,
        lines=[(payable_account, amount, Decimal("0"), invoice.project_id),
               (advance_account, Decimal("0"), amount, invoice.project_id)],
        idempotency_key=(
            f"advance-application:{payload.idempotency_key}"
            if payload.idempotency_key
            else f"advance-application:{advance.id}:{invoice.id}:"
                 f"{uuid4().hex[:12]}"),
        period_id=payload.period_id)
    rows = []
    for installment_id, take in allocations:
        row = SupplierAdvanceApplication(
            company_id=company_id, advance_id=advance.id,
            invoice_id=invoice.id, installment_id=installment_id,
            amount=take, currency=advance.currency,
            application_date=application_date, status="applied",
            idempotency_key=payload.idempotency_key,
            journal_entry_id=journal.id, applied_by=user.id)
        db.add(row)
        rows.append(row)
    advance.applied_amount = _q4(_d(advance.applied_amount) + amount)
    _refresh_advance_status(advance)
    db.flush()
    _audit(db, company_id, membership, user, "finance",
           "supplier_advance.applied", "supplier_advance", advance.id,
           after={"invoice_id": invoice.id, "amount": _s(amount),
                  "journal_entry_id": journal.id})
    _commit(db, "Advance application conflicted with a concurrent update")
    db.refresh(advance)
    return {
        "advance": _advance_out(db, advance),
        "applications": [_application_out(db, a) for a in rows],
        "applied_amount": _s(amount),
        "invoice_remaining_payable": _s(invoice_remaining - amount),
        "journal_entry_id": journal.id, "journal_status": journal.status,
        "message": ("Payable reduced by the advance (Dr AP / Cr supplier "
                    "advances, draft journal). No expense was recorded "
                    "again. Post the journal in General Ledger."),
    }


@finance_router.post(
    "/supplier-advances/{advance_id}/applications/{application_id}/reverse")
def reverse_application(company_id: str, advance_id: str,
                        application_id: str, payload: ReasonPayload,
                        db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "finance", "approve")
    advance = _get_advance(db, company_id, advance_id, lock=True)
    target = db.scalar(select(SupplierAdvanceApplication).where(
        SupplierAdvanceApplication.company_id == company_id,
        SupplierAdvanceApplication.advance_id == advance.id,
        SupplierAdvanceApplication.id == application_id).with_for_update())
    if target is None:
        raise HTTPException(404, "Advance application not found")
    if target.status != "applied":
        raise HTTPException(409, "This application was already reversed")
    # Reverse the whole journal group created by one apply request.
    group = db.scalars(select(SupplierAdvanceApplication).where(
        SupplierAdvanceApplication.company_id == company_id,
        SupplierAdvanceApplication.journal_entry_id
        == target.journal_entry_id,
        SupplierAdvanceApplication.status == "applied").with_for_update()
    ).all() if target.journal_entry_id else [target]
    total = sum((_d(a.amount) for a in group), Decimal("0"))
    reversal = None
    original = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.id == target.journal_entry_id)) \
        if target.journal_entry_id else None
    if original is not None and original.status == "posted":
        reversal = _reversal_journal(
            db, company_id=company_id, user_id=user.id, original=original,
            on_date=payload.reversal_date or date.today(),
            description=f"Reverse advance application · {payload.reason}",
            period_id=payload.period_id)
    # A still-draft application journal is left unpostable: the GL
    # posting guard refuses it once its applications are reversed.
    for row in group:
        row.status = "reversed"
        row.reversed_by = user.id
        row.reversed_at = datetime.now(timezone.utc)
        row.reversal_reason = payload.reason
        row.reversal_entry_id = reversal.id if reversal else None
    advance.applied_amount = _q4(_d(advance.applied_amount) - total)
    _refresh_advance_status(advance)
    db.flush()
    _audit(db, company_id, membership, user, "finance",
           "supplier_advance.application_reversed", "supplier_advance",
           advance.id, after={"amount": _s(total)}, reason=payload.reason)
    _commit(db, "Advance application reversal conflicted")
    db.refresh(advance)
    return {
        "advance": _advance_out(db, advance),
        "reversed_amount": _s(total),
        "reversal_entry_id": reversal.id if reversal else None,
        "message": ("Application reversed in the subledger"
                    + ("; post the reversal journal in General Ledger."
                       if reversal else
                       "; its draft journal can no longer be posted.")),
    }


@finance_router.post("/supplier-advances/{advance_id}/cancel")
def cancel_advance(company_id: str, advance_id: str,
                   payload: ReasonPayload,
                   db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "finance", "approve")
    advance = _get_advance(db, company_id, advance_id, lock=True)
    if advance.status == "cancelled":
        raise HTTPException(409, "This advance is already cancelled")
    if _d(advance.applied_amount) > 0:
        raise HTTPException(
            409, "Reverse every application before cancelling the advance")
    reversal = None
    original = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.id == advance.journal_entry_id)) \
        if advance.journal_entry_id else None
    if original is not None and original.status == "posted":
        reversal = _reversal_journal(
            db, company_id=company_id, user_id=user.id, original=original,
            on_date=payload.reversal_date or date.today(),
            description=f"Cancel supplier advance {advance.reference} · "
                        f"{payload.reason}",
            period_id=payload.period_id)
        advance.reversal_entry_id = reversal.id
    advance.status = "cancelled"
    advance.cancelled_by = user.id
    advance.cancelled_at = datetime.now(timezone.utc)
    advance.cancellation_reason = payload.reason
    db.flush()
    _audit(db, company_id, membership, user, "finance",
           "supplier_advance.cancelled", "supplier_advance", advance.id,
           reason=payload.reason)
    _commit(db, "Advance cancellation conflicted")
    db.refresh(advance)
    result = _advance_out(db, advance)
    result["message"] = (
        "Advance cancelled; post the reversal journal in General Ledger."
        if reversal else
        "Advance cancelled; its draft journal can no longer be posted.")
    return result


# ---------------------------------------------------------------------
# Unified payables / receivables
# ---------------------------------------------------------------------

def _bucket(due_date, as_of):
    if due_date is None:
        return "unscheduled", None, "unscheduled"
    days = (as_of - due_date).days
    if days < 0:
        return "current", 0, "not_due"
    if days == 0:
        return "due_today", 0, "due"
    bucket = ("1_30" if days <= 30 else "31_60" if days <= 60
              else "61_90" if days <= 90 else "over_90")
    return bucket, days, "overdue"


@finance_router.get("/payables-receivables")
def payables_receivables(
        company_id: str, as_of: date | None = None,
        direction: str = Query(default="all",
                               pattern="^(all|payable|receivable)$"),
        due_state: str = Query(
            default="all",
            pattern="^(all|due|not_due|overdue|unscheduled)$"),
        supplier_id: str | None = None, customer_id: str | None = None,
        project_id: str | None = None, currency: str | None = None,
        bucket: str | None = None,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user)):
    """Due / not-due / overdue supplier payables (approved AP
    installments + unscheduled remainder) and customer receivables
    (posted AR invoices), with aging buckets and project links."""
    _access(db, company_id, user, "finance", "read")
    cutoff = as_of or date.today()
    currency = currency.strip().upper() if currency else None
    rows = []

    if direction in ("all", "payable"):
        invoices = db.scalars(select(AccountsInvoice).where(
            AccountsInvoice.company_id == company_id,
            AccountsInvoice.status == "approved",
        ).order_by(AccountsInvoice.created_at, AccountsInvoice.id)).all()
        for invoice in invoices:
            if supplier_id and invoice.supplier_id != supplier_id:
                continue
            if currency and invoice.currency != currency:
                continue
            invoice_project = invoice.project_id
            if not invoice_project:
                po = None
                if invoice.purchase_order_id:
                    po = db.scalar(select(PurchaseOrder).where(
                        PurchaseOrder.company_id == company_id,
                        PurchaseOrder.id == invoice.purchase_order_id))
                elif invoice.manual_purchase_order_id:
                    po = db.scalar(select(ManualPurchaseOrder).where(
                        ManualPurchaseOrder.company_id == company_id,
                        ManualPurchaseOrder.id
                        == invoice.manual_purchase_order_id))
                invoice_project = po.project_id if po else None
            if project_id and invoice_project != project_id:
                continue
            supplier = db.scalar(select(ProcurementSupplier).where(
                ProcurementSupplier.company_id == company_id,
                ProcurementSupplier.id == invoice.supplier_id))
            installments = db.scalars(select(AccountsInstallment).where(
                AccountsInstallment.invoice_id == invoice.id,
            ).order_by(AccountsInstallment.due_date,
                       AccountsInstallment.id)).all()
            scheduled_total = Decimal("0")
            for installment in installments:
                scheduled_total += _d(installment.amount)
                paid = sum((_d(p.amount) for p in db.scalars(
                    select(AccountsInstallmentPayment).where(
                        AccountsInstallmentPayment.company_id == company_id,
                        AccountsInstallmentPayment.installment_id
                        == installment.id,
                        AccountsInstallmentPayment.status != "reversed",
                        AccountsInstallmentPayment.payment_date <= cutoff,
                    )).all()), Decimal("0"))
                applied = sum((_d(a.amount) for a in _active_applications(
                    db, company_id, installment_id=installment.id)
                    if a.application_date <= cutoff), Decimal("0"))
                outstanding = _q4(_d(installment.amount) - paid - applied)
                if outstanding <= 0:
                    continue
                b, days, state = _bucket(installment.due_date, cutoff)
                rows.append({
                    "direction": "payable", "party_type": "supplier",
                    "party_id": invoice.supplier_id,
                    "party_name": supplier.name if supplier else None,
                    "invoice_id": invoice.id,
                    "invoice_number": invoice.invoice_number,
                    "installment_id": installment.id,
                    "project_id": invoice_project,
                    "currency": invoice.currency,
                    "due_date": installment.due_date,
                    "days_overdue": days, "bucket": b, "due_state": state,
                    "is_due": state in ("due", "overdue"),
                    "outstanding": _s(outstanding),
                    "advance_applied": _s(applied),
                })
            unallocated_applied = sum(
                (_d(a.amount) for a in _active_applications(
                    db, company_id, invoice_id=invoice.id)
                 if a.installment_id is None
                 and a.application_date <= cutoff), Decimal("0"))
            unscheduled = _q4(_invoice_net_payable(db, invoice)
                              - scheduled_total - unallocated_applied)
            if unscheduled > 0:
                rows.append({
                    "direction": "payable", "party_type": "supplier",
                    "party_id": invoice.supplier_id,
                    "party_name": supplier.name if supplier else None,
                    "invoice_id": invoice.id,
                    "invoice_number": invoice.invoice_number,
                    "installment_id": None,
                    "project_id": invoice_project,
                    "currency": invoice.currency, "due_date": None,
                    "days_overdue": None, "bucket": "unscheduled",
                    "due_state": "unscheduled", "is_due": False,
                    "outstanding": _s(unscheduled),
                    "advance_applied": _s(unallocated_applied),
                })

    if direction in ("all", "receivable"):
        from app.procurement.enterprise_sales import (
            SalesInvoiceLink, SalesOrder)
        invoices = db.scalars(select(ARInvoice).where(
            ARInvoice.company_id == company_id,
            ARInvoice.status == "posted",
            ARInvoice.invoice_date <= cutoff,
        ).order_by(ARInvoice.due_date, ARInvoice.invoice_number)).all()
        for invoice in invoices:
            if customer_id and invoice.customer_id != customer_id:
                continue
            if currency and invoice.currency != currency:
                continue
            link = db.scalar(select(SalesInvoiceLink).where(
                SalesInvoiceLink.company_id == company_id,
                SalesInvoiceLink.ar_invoice_id == invoice.id))
            invoice_project = None
            if link is not None:
                order = db.scalar(select(SalesOrder).where(
                    SalesOrder.company_id == company_id,
                    SalesOrder.id == link.sales_order_id))
                invoice_project = order.project_id if order else None
            if project_id and invoice_project != project_id:
                continue
            journal = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.id == invoice.journal_entry_id)) \
                if invoice.journal_entry_id else None
            if journal is None or journal.status != "posted" \
                    or journal.entry_date > cutoff:
                continue
            reversal = db.scalar(select(JournalEntry.id).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == journal.id,
                JournalEntry.status == "posted",
                JournalEntry.entry_date <= cutoff))
            if reversal:
                continue
            from app.procurement.ar import _posted_receipt_allocations
            paid = _posted_receipt_allocations(
                db, company_id, invoice.id, as_of=cutoff)
            credited = _d(db.scalar(select(func.coalesce(
                func.sum(ARCreditNote.total_amount), 0)).where(
                ARCreditNote.company_id == company_id,
                ARCreditNote.invoice_id == invoice.id,
                ARCreditNote.status == "posted",
                ARCreditNote.credit_note_date <= cutoff)) or 0)
            outstanding = _q4(_d(invoice.total_amount) - paid - credited)
            if outstanding <= 0:
                continue
            customer = db.scalar(select(ARCustomer).where(
                ARCustomer.company_id == company_id,
                ARCustomer.id == invoice.customer_id))
            b, days, state = _bucket(invoice.due_date, cutoff)
            rows.append({
                "direction": "receivable", "party_type": "customer",
                "party_id": invoice.customer_id,
                "party_name": customer.name if customer else None,
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "installment_id": None, "project_id": invoice_project,
                "currency": invoice.currency, "due_date": invoice.due_date,
                "days_overdue": days, "bucket": b, "due_state": state,
                "is_due": state in ("due", "overdue"),
                "outstanding": _s(outstanding), "advance_applied": "0.0000",
            })

    if due_state != "all":
        rows = [r for r in rows if r["due_state"] == due_state]
    if bucket:
        rows = [r for r in rows if r["bucket"] == bucket]
    rows.sort(key=lambda r: (r["direction"], r["due_date"] is None,
                             r["due_date"] or cutoff, r["invoice_number"]))
    totals = {}
    for row in rows:
        key = (row["direction"], row["currency"], row["bucket"],
               row["due_state"])
        totals[key] = totals.get(key, Decimal("0")) + _d(row["outstanding"])
    return {
        "as_of": cutoff,
        "basis": ("approved AP installments + unscheduled remainder less "
                  "active payments/advance applications; posted AR "
                  "invoices less posted receipts/credit notes"),
        "totals": [
            {"direction": d, "currency": c, "bucket": b,
             "due_state": state, "amount": _s(amount)}
            for (d, c, b, state), amount in sorted(totals.items())],
        "items": rows,
    }


# ---------------------------------------------------------------------
# Fixed assets
# ---------------------------------------------------------------------

class AssetCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    asset_code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=2, max_length=250)
    category: str = Field(min_length=1, max_length=120)
    acquisition_date: date
    in_service_date: date | None = None
    acquisition_cost: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    currency: str = Field(min_length=3, max_length=3)
    exchange_rate: Decimal = Field(
        default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    supplier_id: str | None = Field(default=None, max_length=36)
    purchase_order_id: str | None = Field(default=None, max_length=36)
    manual_purchase_order_id: str | None = Field(default=None, max_length=36)
    project_id: str | None = Field(default=None, max_length=36)
    cost_center_id: str | None = Field(default=None, max_length=36)
    location: str | None = Field(default=None, max_length=250)
    responsible_membership_id: str | None = Field(default=None, max_length=36)
    depreciation_method: str = Field(
        default="straight_line",
        pattern="^(straight_line|declining_balance)$")
    useful_life_months: int = Field(gt=0, le=1200)
    residual_value: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    asset_account_id: str | None = Field(default=None, max_length=36)
    accumulated_depreciation_account_id: str | None = Field(
        default=None, max_length=36)
    depreciation_expense_account_id: str | None = Field(
        default=None, max_length=36)
    source_ref: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=2000)
    # Optional acquisition journal Dr fixed assets / Cr cash-or-payable
    # account, for assets bought outside AP. Capitalised-from-AP
    # assets never use this (the invoice journal already debited cost).
    post_acquisition_journal: bool = False
    acquisition_credit_account_id: str | None = Field(
        default=None, max_length=36)
    period_id: str | None = Field(default=None, max_length=36)

    @field_validator("currency")
    @classmethod
    def _currency(cls, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("currency must be a three-letter code")
        return value


class AssetCapitalize(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ap_invoice_id: str = Field(min_length=1, max_length=36)
    ap_invoice_line_id: str | None = Field(default=None, max_length=36)
    asset_code: str = Field(min_length=1, max_length=60)
    name: str | None = Field(default=None, max_length=250)
    category: str = Field(min_length=1, max_length=120)
    acquisition_date: date | None = None
    in_service_date: date | None = None
    depreciation_method: str = Field(
        default="straight_line",
        pattern="^(straight_line|declining_balance)$")
    useful_life_months: int = Field(gt=0, le=1200)
    residual_value: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    cost_center_id: str | None = Field(default=None, max_length=36)
    location: str | None = Field(default=None, max_length=250)
    responsible_membership_id: str | None = Field(default=None, max_length=36)
    asset_account_id: str | None = Field(default=None, max_length=36)
    accumulated_depreciation_account_id: str | None = Field(
        default=None, max_length=36)
    depreciation_expense_account_id: str | None = Field(
        default=None, max_length=36)
    notes: str | None = Field(default=None, max_length=2000)


class AssetUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=2, max_length=250)
    category: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=250)
    responsible_membership_id: str | None = Field(default=None, max_length=36)
    cost_center_id: str | None = Field(default=None, max_length=36)
    project_id: str | None = Field(default=None, max_length=36)
    notes: str | None = Field(default=None, max_length=2000)


class DepreciationRunCreate(BaseModel):
    period_year: int = Field(ge=2000, le=2100)
    period_month: int = Field(ge=1, le=12)
    asset_ids: list[str] | None = Field(default=None, max_length=500)
    period_id: str | None = Field(default=None, max_length=36)


class AssetTransfer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    transfer_date: date
    to_location: str | None = Field(default=None, max_length=250)
    to_cost_center_id: str | None = Field(default=None, max_length=36)
    to_project_id: str | None = Field(default=None, max_length=36)
    to_responsible_membership_id: str | None = Field(
        default=None, max_length=36)
    reason: str = Field(min_length=3, max_length=2000)


class AssetImpairment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    impairment_date: date
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    reason: str = Field(min_length=3, max_length=2000)
    impairment_account_id: str | None = Field(default=None, max_length=36)
    period_id: str | None = Field(default=None, max_length=36)


class AssetDisposal(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    disposal_date: date
    proceeds: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    disposition_type: str = Field(
        default="sale", pattern="^(sale|disposal|scrap)$")
    proceeds_account_id: str | None = Field(default=None, max_length=36)
    gain_account_id: str | None = Field(default=None, max_length=36)
    loss_account_id: str | None = Field(default=None, max_length=36)
    reason: str = Field(min_length=3, max_length=2000)
    period_id: str | None = Field(default=None, max_length=36)


class MaintenanceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    maintenance_date: date
    description: str = Field(min_length=3, max_length=2000)
    cost: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    supplier_id: str | None = Field(default=None, max_length=36)
    status: str = Field(
        default="completed", pattern="^(scheduled|completed|cancelled)$")
    next_due_date: date | None = None
    document_ref: str | None = Field(default=None, max_length=500)

    @field_validator("currency")
    @classmethod
    def validate_currency_code(cls, value):
        if value is None:
            return value
        normalized = value.upper()
        if not re.fullmatch(r"[A-Z]{3}", normalized):
            raise ValueError("currency must be a three-letter ISO code")
        return normalized

    @field_validator("next_due_date")
    @classmethod
    def validate_next_due_date(cls, value, info: ValidationInfo):
        maintenance_date = info.data.get("maintenance_date")
        if value is not None and maintenance_date is not None and value < maintenance_date:
            raise ValueError("next_due_date cannot be before maintenance_date")
        return value


class DocumentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    document_type: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=250)
    reference: str = Field(min_length=1, max_length=500)


def _asset_out(db, row: FixedAsset):
    return {
        "id": row.id, "company_id": row.company_id,
        "asset_code": row.asset_code, "name": row.name,
        "category": row.category,
        "acquisition_date": row.acquisition_date,
        "in_service_date": row.in_service_date,
        "acquisition_cost": _s(row.acquisition_cost),
        "currency": row.currency, "exchange_rate": str(row.exchange_rate),
        "supplier_id": row.supplier_id,
        "purchase_order_id": row.purchase_order_id,
        "manual_purchase_order_id": row.manual_purchase_order_id,
        "source_ap_invoice_id": row.source_ap_invoice_id,
        "source_ap_invoice_line_id": row.source_ap_invoice_line_id,
        "source_ref": row.source_ref, "project_id": row.project_id,
        "cost_center_id": row.cost_center_id, "location": row.location,
        "responsible_membership_id": row.responsible_membership_id,
        "depreciation_method": row.depreciation_method,
        "useful_life_months": row.useful_life_months,
        "residual_value": _s(row.residual_value), "status": row.status,
        "accumulated_depreciation": _s(row.accumulated_depreciation),
        "impairment_amount": _s(row.impairment_amount),
        "net_book_value": _s(row.net_book_value),
        "asset_account_id": row.asset_account_id,
        "accumulated_depreciation_account_id":
            row.accumulated_depreciation_account_id,
        "depreciation_expense_account_id":
            row.depreciation_expense_account_id,
        "disposal_date": row.disposal_date,
        "disposal_proceeds": (_s(row.disposal_proceeds)
                              if row.disposal_proceeds is not None else None),
        "disposal_gain_loss": (_s(row.disposal_gain_loss)
                               if row.disposal_gain_loss is not None else None),
        "disposal_journal_entry_id": row.disposal_journal_entry_id,
        "notes": row.notes, "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _get_asset(db, company_id, asset_id, lock=False):
    stmt = select(FixedAsset).where(
        FixedAsset.company_id == company_id, FixedAsset.id == asset_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Fixed asset not found")
    return row


def _asset_accounts(db, company_id, payload):
    asset_account = _resolve_account(
        db, company_id, account_id=payload.asset_account_id,
        system_key="fixed_assets", code="1500",
        name_contains="fixed asset", account_type="asset",
        label="fixed-assets")
    accumulated = _resolve_account(
        db, company_id,
        account_id=payload.accumulated_depreciation_account_id,
        system_key="accumulated_depreciation", code="1510",
        name_contains="accumulated depreciation", account_type="asset",
        label="accumulated-depreciation")
    expense = _resolve_account(
        db, company_id, account_id=payload.depreciation_expense_account_id,
        system_key="depreciation_expense", code="6100",
        name_contains="depreciation expense", account_type="expense",
        label="depreciation-expense")
    return asset_account, accumulated, expense


def _check_asset_code_free(db, company_id, asset_code, source_ref=None):
    if db.scalar(select(FixedAsset.id).where(
            FixedAsset.company_id == company_id,
            FixedAsset.asset_code == asset_code)):
        raise HTTPException(
            409, "An asset with this code already exists in this company")
    if source_ref and db.scalar(select(FixedAsset.id).where(
            FixedAsset.company_id == company_id,
            FixedAsset.source_ref == source_ref)):
        raise HTTPException(
            409, "This source reference was already capitalised")


@assets_router.get("")
def list_assets(company_id: str, status: str | None = None,
                category: str | None = None, project_id: str | None = None,
                cost_center_id: str | None = None,
                db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    _access(db, company_id, user, "fixed_assets", "read")
    stmt = select(FixedAsset).where(FixedAsset.company_id == company_id)
    if status:
        stmt = stmt.where(FixedAsset.status == status)
    if category:
        stmt = stmt.where(FixedAsset.category == category)
    if project_id:
        stmt = stmt.where(FixedAsset.project_id == project_id)
    if cost_center_id:
        stmt = stmt.where(FixedAsset.cost_center_id == cost_center_id)
    rows = db.scalars(stmt.order_by(FixedAsset.asset_code)).all()
    totals = {}
    for row in rows:
        key = (row.currency, row.status)
        entry = totals.setdefault(key, {
            "currency": row.currency, "status": row.status, "count": 0,
            "acquisition_cost": Decimal("0"),
            "accumulated_depreciation": Decimal("0"),
            "net_book_value": Decimal("0")})
        entry["count"] += 1
        entry["acquisition_cost"] += _d(row.acquisition_cost)
        entry["accumulated_depreciation"] += _d(row.accumulated_depreciation)
        entry["net_book_value"] += row.net_book_value
    return {
        "assets": [_asset_out(db, row) for row in rows],
        "totals": [
            {**entry,
             "acquisition_cost": _s(entry["acquisition_cost"]),
             "accumulated_depreciation": _s(
                 entry["accumulated_depreciation"]),
             "net_book_value": _s(entry["net_book_value"])}
            for entry in totals.values()],
    }


@assets_router.post("", status_code=201)
def create_asset(company_id: str, payload: AssetCreate,
                 db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "create")
    if _q4(payload.residual_value) >= _q4(payload.acquisition_cost):
        raise HTTPException(
            422, "Residual value must be below acquisition cost")
    _check_asset_code_free(db, company_id, payload.asset_code,
                           payload.source_ref)
    if payload.supplier_id:
        _supplier(db, company_id, payload.supplier_id)
    po = _validate_po(db, company_id, payload.purchase_order_id,
                      payload.manual_purchase_order_id, payload.supplier_id)
    if payload.project_id and po is not None and po.project_id \
            and payload.project_id != po.project_id:
        raise HTTPException(
            422, "Project must match the purchase order project")
    project_id = payload.project_id or (po.project_id if po else None)
    validate_project_id(db, company_id, project_id)
    _validate_cost_center(db, company_id, payload.cost_center_id)
    _validate_membership_ref(db, company_id, payload.responsible_membership_id)
    base_currency = _company_currency(db, company_id)
    rate = _check_rate(payload.currency, base_currency, payload.exchange_rate)
    asset_account, accumulated, expense = _asset_accounts(
        db, company_id, payload)
    row = FixedAsset(
        company_id=company_id, asset_code=payload.asset_code,
        name=payload.name, category=payload.category,
        acquisition_date=payload.acquisition_date,
        in_service_date=payload.in_service_date,
        acquisition_cost=_q4(payload.acquisition_cost),
        currency=payload.currency, exchange_rate=rate,
        supplier_id=payload.supplier_id,
        purchase_order_id=payload.purchase_order_id,
        manual_purchase_order_id=payload.manual_purchase_order_id,
        source_ref=payload.source_ref, project_id=project_id,
        cost_center_id=payload.cost_center_id, location=payload.location,
        responsible_membership_id=payload.responsible_membership_id,
        depreciation_method=payload.depreciation_method,
        useful_life_months=payload.useful_life_months,
        residual_value=_q4(payload.residual_value), status="active",
        asset_account_id=asset_account.id,
        accumulated_depreciation_account_id=accumulated.id,
        depreciation_expense_account_id=expense.id,
        notes=payload.notes, created_by=user.id)
    db.add(row)
    db.flush()
    journal = None
    if payload.post_acquisition_journal:
        credit_account = _resolve_account(
            db, company_id, account_id=payload.acquisition_credit_account_id,
            system_key="cash", code="1000", label="cash/bank/payable")
        journal = _draft_journal(
            db, company_id=company_id, user_id=user.id,
            on_date=payload.acquisition_date, currency=payload.currency,
            base_currency=base_currency, rate=rate,
            description=f"Capitalise fixed asset {payload.asset_code} · "
                        f"{payload.name}",
            reference_type="fixed_asset_acquisition", reference_id=row.id,
            lines=[(asset_account, _q4(payload.acquisition_cost),
                    Decimal("0"), project_id),
                   (credit_account, Decimal("0"),
                    _q4(payload.acquisition_cost), project_id)],
            idempotency_key=f"fixed-asset-acquisition:{row.id}",
            period_id=payload.period_id)
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.created", "fixed_asset", row.id,
           after=_asset_out(db, row))
    _commit(db, "Fixed asset could not be created; check code/source")
    db.refresh(row)
    result = _asset_out(db, row)
    result["acquisition_journal_entry_id"] = journal.id if journal else None
    return result


@assets_router.post("/capitalize", status_code=201)
def capitalize_asset(company_id: str, payload: AssetCapitalize,
                     db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Capitalise an approved AP invoice (line) into the register.

    No journal is created: the supplier-invoice journal already
    debited the cost allocation. If that allocation used an expense
    account, finance must reclassify it to the fixed-assets account
    with a manual journal -- the response says so.
    """
    membership = _access(db, company_id, user, "fixed_assets", "create")
    _check_asset_code_free(db, company_id, payload.asset_code)
    invoice = db.scalar(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
        AccountsInvoice.id == payload.ap_invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(404, "Supplier invoice not found in this company")
    if invoice.status != "approved":
        raise HTTPException(
            409, "Only an approved supplier invoice can be capitalised")
    line = None
    if payload.ap_invoice_line_id:
        line = db.scalar(select(AccountsInvoiceLine).where(
            AccountsInvoiceLine.company_id == company_id,
            AccountsInvoiceLine.invoice_id == invoice.id,
            AccountsInvoiceLine.id == payload.ap_invoice_line_id))
        if line is None:
            raise HTTPException(
                404, "Invoice line not found on this invoice")
        if db.scalar(select(FixedAsset.id).where(
                FixedAsset.source_ap_invoice_line_id == line.id)):
            raise HTTPException(
                409, "This invoice line was already capitalised")
        cost = _q4(_d(line.line_subtotal)
                   + _d(line.nonrecoverable_tax_amount))
        default_name = line.description
    else:
        source_ref = f"ap-invoice:{invoice.id}"
        if db.scalar(select(FixedAsset.id).where(
                FixedAsset.company_id == company_id,
                FixedAsset.source_ref == source_ref)):
            raise HTTPException(
                409, "This invoice was already capitalised")
        cost = _q4(invoice.subtotal)
        default_name = f"Asset from invoice {invoice.invoice_number}"
    if cost <= 0:
        raise HTTPException(422, "Capitalised cost must be positive")
    if _q4(payload.residual_value) >= cost:
        raise HTTPException(
            422, "Residual value must be below acquisition cost")
    _validate_cost_center(db, company_id, payload.cost_center_id)
    _validate_membership_ref(db, company_id, payload.responsible_membership_id)
    asset_account, accumulated, expense = _asset_accounts(
        db, company_id, payload)
    acquisition_date = payload.acquisition_date or (
        invoice.invoice_date.date()
        if isinstance(invoice.invoice_date, datetime)
        else invoice.invoice_date) or date.today()
    row = FixedAsset(
        company_id=company_id, asset_code=payload.asset_code,
        name=payload.name or default_name, category=payload.category,
        acquisition_date=acquisition_date,
        in_service_date=payload.in_service_date,
        acquisition_cost=cost, currency=invoice.currency,
        supplier_id=invoice.supplier_id,
        purchase_order_id=invoice.purchase_order_id,
        manual_purchase_order_id=invoice.manual_purchase_order_id,
        source_ap_invoice_id=invoice.id,
        source_ap_invoice_line_id=line.id if line else None,
        source_ref=None if line else f"ap-invoice:{invoice.id}",
        project_id=invoice.project_id,
        cost_center_id=payload.cost_center_id, location=payload.location,
        responsible_membership_id=payload.responsible_membership_id,
        depreciation_method=payload.depreciation_method,
        useful_life_months=payload.useful_life_months,
        residual_value=_q4(payload.residual_value), status="active",
        asset_account_id=asset_account.id,
        accumulated_depreciation_account_id=accumulated.id,
        depreciation_expense_account_id=expense.id,
        notes=payload.notes, created_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.capitalized", "fixed_asset", row.id,
           after={**_asset_out(db, row), "ap_invoice_id": invoice.id})
    _commit(db, "This invoice line was already capitalised")
    db.refresh(row)
    result = _asset_out(db, row)
    result["message"] = (
        "Asset registered from the AP invoice without a new journal; "
        "the invoice journal already recognised the cost. If its "
        "allocation used an expense account, reclassify to the "
        "fixed-assets account before depreciating.")
    return result


@assets_router.get("/{asset_id}")
def get_asset(company_id: str, asset_id: str,
              db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    _access(db, company_id, user, "fixed_assets", "read")
    row = _get_asset(db, company_id, asset_id)
    runs = db.scalars(select(FixedAssetDepreciationRun).where(
        FixedAssetDepreciationRun.company_id == company_id,
        FixedAssetDepreciationRun.asset_id == row.id,
    ).order_by(FixedAssetDepreciationRun.period_year,
               FixedAssetDepreciationRun.period_month)).all()
    events = db.scalars(select(FixedAssetEvent).where(
        FixedAssetEvent.company_id == company_id,
        FixedAssetEvent.asset_id == row.id,
    ).order_by(FixedAssetEvent.event_date, FixedAssetEvent.created_at)).all()
    maintenance = db.scalars(select(FixedAssetMaintenance).where(
        FixedAssetMaintenance.company_id == company_id,
        FixedAssetMaintenance.asset_id == row.id,
    ).order_by(FixedAssetMaintenance.maintenance_date.desc())).all()
    documents = db.scalars(select(FixedAssetDocument).where(
        FixedAssetDocument.company_id == company_id,
        FixedAssetDocument.asset_id == row.id,
    ).order_by(FixedAssetDocument.created_at)).all()
    return {
        **_asset_out(db, row),
        "depreciation_runs": [_run_out(db, r) for r in runs],
        "events": [_event_out(e) for e in events],
        "maintenance": [_maintenance_out(m) for m in maintenance],
        "documents": [_document_out(d) for d in documents],
    }


@assets_router.patch("/{asset_id}")
def update_asset(company_id: str, asset_id: str, payload: AssetUpdate,
                 db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    row = _get_asset(db, company_id, asset_id, lock=True)
    if row.status in ("disposed", "sold"):
        raise HTTPException(409, "A disposed/sold asset cannot be edited")
    before = _asset_out(db, row)
    data = payload.model_dump(exclude_unset=True)
    if "cost_center_id" in data:
        _validate_cost_center(db, company_id, data["cost_center_id"])
    if "project_id" in data:
        validate_project_id(db, company_id, data["project_id"])
    if "responsible_membership_id" in data:
        _validate_membership_ref(
            db, company_id, data["responsible_membership_id"])
    for key, value in data.items():
        setattr(row, key, value)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.updated", "fixed_asset", row.id,
           before=before, after=_asset_out(db, row))
    _commit(db, "Fixed asset update conflicted")
    db.refresh(row)
    return _asset_out(db, row)


def _run_out(db, row: FixedAssetDepreciationRun):
    return {
        "id": row.id, "asset_id": row.asset_id,
        "period_year": row.period_year, "period_month": row.period_month,
        "amount": _s(row.amount),
        "accumulated_after": _s(row.accumulated_after),
        "net_book_value_after": _s(row.net_book_value_after),
        "status": row.status, "journal_entry_id": row.journal_entry_id,
        "journal_status": _journal_status(db, row.company_id,
                                          row.journal_entry_id),
        "created_by": row.created_by, "created_at": row.created_at,
    }


def _event_out(row: FixedAssetEvent):
    return {
        "id": row.id, "asset_id": row.asset_id,
        "event_type": row.event_type, "event_date": row.event_date,
        "amount": _s(row.amount) if row.amount is not None else None,
        "gain_loss": (_s(row.gain_loss)
                      if row.gain_loss is not None else None),
        "from_location": row.from_location, "to_location": row.to_location,
        "from_cost_center_id": row.from_cost_center_id,
        "to_cost_center_id": row.to_cost_center_id,
        "from_project_id": row.from_project_id,
        "to_project_id": row.to_project_id, "reason": row.reason,
        "journal_entry_id": row.journal_entry_id,
        "created_by": row.created_by, "created_at": row.created_at,
    }


def _maintenance_out(row: FixedAssetMaintenance, expense_status=None):
    return {
        "id": row.id, "asset_id": row.asset_id,
        "maintenance_date": row.maintenance_date,
        "description": row.description, "cost": _s(row.cost),
        "currency": row.currency, "supplier_id": row.supplier_id,
        "project_expense_id": row.project_expense_id,
        "project_expense_status": expense_status,
        "status": row.status, "next_due_date": row.next_due_date,
        "document_ref": row.document_ref, "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _document_out(row: FixedAssetDocument):
    return {
        "id": row.id, "asset_id": row.asset_id,
        "document_type": row.document_type, "title": row.title,
        "reference": row.reference, "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _next_period(year, month, offset=1):
    total = year * 12 + (month - 1) + offset
    return total // 12, total % 12 + 1


def _first_depreciation_period(asset: FixedAsset):
    start = asset.in_service_date or asset.acquisition_date
    # Full-month convention: depreciation starts the month after the
    # asset enters service.
    return _next_period(start.year, start.month, 1)


def _depreciation_amount(asset: FixedAsset, months_elapsed: int) -> Decimal:
    cost = _d(asset.acquisition_cost)
    residual = _d(asset.residual_value)
    nbv = asset.net_book_value
    depreciable_remaining = _q4(nbv - residual)
    if depreciable_remaining <= 0:
        return Decimal("0")
    if asset.depreciation_method == "declining_balance":
        # Double-declining monthly rate on opening NBV, floored at
        # residual; the final month of useful life takes the rest.
        if months_elapsed + 1 >= asset.useful_life_months:
            return depreciable_remaining
        amount = _q4(nbv * Decimal("2") / Decimal(asset.useful_life_months))
    else:
        amount = _q4((cost - residual) / Decimal(asset.useful_life_months))
        if months_elapsed + 1 >= asset.useful_life_months:
            amount = depreciable_remaining
    return min(amount, depreciable_remaining)


def _run_depreciation(db, *, company_id, membership, user, asset,
                      period_year, period_month, period_id=None):
    existing = db.scalar(select(FixedAssetDepreciationRun).where(
        FixedAssetDepreciationRun.company_id == company_id,
        FixedAssetDepreciationRun.asset_id == asset.id,
        FixedAssetDepreciationRun.period_year == period_year,
        FixedAssetDepreciationRun.period_month == period_month))
    if existing is not None:
        return existing, True
    if asset.status in ("disposed", "sold"):
        raise HTTPException(409, "A disposed/sold asset cannot depreciate")
    prior_runs = db.scalars(select(FixedAssetDepreciationRun).where(
        FixedAssetDepreciationRun.company_id == company_id,
        FixedAssetDepreciationRun.asset_id == asset.id,
        FixedAssetDepreciationRun.status == "prepared")).all()
    expected = _next_period(*_first_depreciation_period(asset),
                            len(prior_runs))
    if (period_year, period_month) != expected:
        raise HTTPException(
            409, f"Depreciation must run chronologically; the next "
                 f"period for asset {asset.asset_code} is "
                 f"{expected[0]}-{expected[1]:02d}")
    amount = _depreciation_amount(asset, len(prior_runs))
    if amount <= 0:
        asset.status = "fully_depreciated"
        db.flush()
        raise HTTPException(
            409, f"Asset {asset.asset_code} is fully depreciated to "
                 "its residual value")
    expense = _resolve_account(
        db, company_id, account_id=asset.depreciation_expense_account_id,
        system_key="depreciation_expense", code="6100",
        account_type="expense", label="depreciation-expense")
    accumulated = _resolve_account(
        db, company_id,
        account_id=asset.accumulated_depreciation_account_id,
        system_key="accumulated_depreciation", code="1510",
        account_type="asset", label="accumulated-depreciation")
    base_currency = _company_currency(db, company_id)
    rate = _check_rate(asset.currency, base_currency, asset.exchange_rate)
    # Journal dated the last day of the depreciation month.
    next_year, next_month = _next_period(period_year, period_month, 1)
    entry_date = date(next_year, next_month, 1).fromordinal(
        date(next_year, next_month, 1).toordinal() - 1)
    journal = _draft_journal(
        db, company_id=company_id, user_id=user.id, on_date=entry_date,
        currency=asset.currency, base_currency=base_currency, rate=rate,
        description=(f"Depreciation {period_year}-{period_month:02d} · "
                     f"{asset.asset_code} {asset.name}"),
        reference_type="fixed_asset_depreciation", reference_id=asset.id,
        lines=[(expense, amount, Decimal("0"), asset.project_id),
               (accumulated, Decimal("0"), amount, asset.project_id)],
        idempotency_key=(f"fixed-asset-depreciation:{asset.id}:"
                         f"{period_year}-{period_month:02d}"),
        period_id=period_id)
    asset.accumulated_depreciation = _q4(
        _d(asset.accumulated_depreciation) + amount)
    if asset.net_book_value <= _d(asset.residual_value):
        asset.status = "fully_depreciated"
    run = FixedAssetDepreciationRun(
        company_id=company_id, asset_id=asset.id,
        period_year=period_year, period_month=period_month,
        amount=amount, accumulated_after=asset.accumulated_depreciation,
        net_book_value_after=_q4(asset.net_book_value), status="prepared",
        journal_entry_id=journal.id, created_by=user.id)
    db.add(run)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.depreciated", "fixed_asset", asset.id,
           after={"period": f"{period_year}-{period_month:02d}",
                  "amount": _s(amount), "journal_entry_id": journal.id})
    return run, False


@assets_router.post("/depreciation-runs", status_code=201)
def depreciation_runs(company_id: str, payload: DepreciationRunCreate,
                      db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    stmt = select(FixedAsset).where(
        FixedAsset.company_id == company_id,
        FixedAsset.status.in_(("active", "impaired"))).with_for_update()
    if payload.asset_ids:
        stmt = stmt.where(FixedAsset.id.in_(payload.asset_ids))
    assets = db.scalars(stmt.order_by(FixedAsset.asset_code)).all()
    if payload.asset_ids and len(assets) != len(set(payload.asset_ids)):
        raise HTTPException(
            404, "One or more assets were not found (or are not active) "
                 "in this company")
    results, skipped = [], []
    for asset in assets:
        try:
            with db.begin_nested():
                run, replay = _run_depreciation(
                    db, company_id=company_id, membership=membership,
                    user=user, asset=asset,
                    period_year=payload.period_year,
                    period_month=payload.period_month,
                    period_id=payload.period_id)
            results.append({**_run_out(db, run),
                            "asset_code": asset.asset_code,
                            "idempotent_replay": replay})
        except HTTPException as exc:
            if payload.asset_ids:
                raise
            skipped.append({"asset_id": asset.id,
                            "asset_code": asset.asset_code,
                            "reason": exc.detail})
    _commit(db, "Depreciation run conflicted with a concurrent run")
    return {
        "period": f"{payload.period_year}-{payload.period_month:02d}",
        "runs": results, "skipped": skipped,
        "total_amount": _s(sum((_d(r["amount"]) for r in results
                                if not r["idempotent_replay"]),
                               Decimal("0"))),
        "message": ("Draft depreciation journals prepared; post them in "
                    "General Ledger."),
    }


@assets_router.post("/{asset_id}/depreciate", status_code=201)
def depreciate_asset(company_id: str, asset_id: str,
                     payload: DepreciationRunCreate,
                     db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    asset = _get_asset(db, company_id, asset_id, lock=True)
    run, replay = _run_depreciation(
        db, company_id=company_id, membership=membership, user=user,
        asset=asset, period_year=payload.period_year,
        period_month=payload.period_month, period_id=payload.period_id)
    _commit(db, "Depreciation conflicted with a concurrent run")
    db.refresh(asset)
    return {**_run_out(db, run), "asset": _asset_out(db, asset),
            "idempotent_replay": replay}


@assets_router.post("/{asset_id}/transfer")
def transfer_asset(company_id: str, asset_id: str,
                   payload: AssetTransfer,
                   db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    asset = _get_asset(db, company_id, asset_id, lock=True)
    if asset.status in ("disposed", "sold"):
        raise HTTPException(409, "A disposed/sold asset cannot transfer")
    if payload.to_cost_center_id:
        _validate_cost_center(db, company_id, payload.to_cost_center_id)
    if payload.to_project_id:
        validate_project_id(db, company_id, payload.to_project_id)
    if payload.to_responsible_membership_id:
        _validate_membership_ref(
            db, company_id, payload.to_responsible_membership_id)
    event = FixedAssetEvent(
        company_id=company_id, asset_id=asset.id, event_type="transfer",
        event_date=payload.transfer_date,
        from_location=asset.location, to_location=payload.to_location,
        from_cost_center_id=asset.cost_center_id,
        to_cost_center_id=payload.to_cost_center_id,
        from_project_id=asset.project_id,
        to_project_id=payload.to_project_id, reason=payload.reason,
        created_by=user.id)
    if payload.to_location is not None:
        asset.location = payload.to_location
    if payload.to_cost_center_id is not None:
        asset.cost_center_id = payload.to_cost_center_id
    if payload.to_project_id is not None:
        asset.project_id = payload.to_project_id
    if payload.to_responsible_membership_id is not None:
        asset.responsible_membership_id = payload.to_responsible_membership_id
    db.add(event)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.transferred", "fixed_asset", asset.id,
           after=_event_out(event), reason=payload.reason)
    _commit(db, "Asset transfer conflicted")
    db.refresh(asset)
    return {"asset": _asset_out(db, asset), "event": _event_out(event)}


@assets_router.post("/{asset_id}/impair")
def impair_asset(company_id: str, asset_id: str,
                 payload: AssetImpairment,
                 db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "approve")
    asset = _get_asset(db, company_id, asset_id, lock=True)
    if asset.status in ("disposed", "sold"):
        raise HTTPException(409, "A disposed/sold asset cannot be impaired")
    amount = _q4(payload.amount)
    if amount > _q4(asset.net_book_value):
        raise HTTPException(
            422, "Impairment cannot exceed net book value "
                 f"({_s(asset.net_book_value)})")
    impairment_account = _resolve_account(
        db, company_id, account_id=payload.impairment_account_id,
        system_key="impairment_loss", code="6110",
        name_contains="impairment", account_type="expense",
        label="impairment-loss")
    accumulated = _resolve_account(
        db, company_id,
        account_id=asset.accumulated_depreciation_account_id,
        system_key="accumulated_depreciation", code="1510",
        account_type="asset", label="accumulated-depreciation")
    base_currency = _company_currency(db, company_id)
    rate = _check_rate(asset.currency, base_currency, asset.exchange_rate)
    journal = _draft_journal(
        db, company_id=company_id, user_id=user.id,
        on_date=payload.impairment_date, currency=asset.currency,
        base_currency=base_currency, rate=rate,
        description=f"Impairment · {asset.asset_code} {asset.name}",
        reference_type="fixed_asset_impairment", reference_id=asset.id,
        lines=[(impairment_account, amount, Decimal("0"), asset.project_id),
               (accumulated, Decimal("0"), amount, asset.project_id)],
        idempotency_key=f"fixed-asset-impairment:{asset.id}:{uuid4().hex[:12]}",
        period_id=payload.period_id)
    asset.impairment_amount = _q4(_d(asset.impairment_amount) + amount)
    asset.status = ("fully_depreciated"
                    if asset.net_book_value <= _d(asset.residual_value)
                    else "impaired")
    event = FixedAssetEvent(
        company_id=company_id, asset_id=asset.id, event_type="impairment",
        event_date=payload.impairment_date, amount=amount,
        reason=payload.reason, journal_entry_id=journal.id,
        created_by=user.id)
    db.add(event)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.impaired", "fixed_asset", asset.id,
           after={"amount": _s(amount), "journal_entry_id": journal.id},
           reason=payload.reason)
    _commit(db, "Asset impairment conflicted")
    db.refresh(asset)
    return {"asset": _asset_out(db, asset), "event": _event_out(event),
            "journal_entry_id": journal.id,
            "message": "Draft impairment journal prepared; post it in "
                       "General Ledger."}


@assets_router.post("/{asset_id}/dispose")
def dispose_asset(company_id: str, asset_id: str,
                  payload: AssetDisposal,
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "approve")
    asset = _get_asset(db, company_id, asset_id, lock=True)
    if asset.status in ("disposed", "sold"):
        raise HTTPException(409, "This asset was already disposed/sold")
    if payload.disposal_date < asset.acquisition_date:
        raise HTTPException(
            422, "Disposal date cannot precede acquisition date")
    unposted = [r for r in db.scalars(
        select(FixedAssetDepreciationRun).where(
            FixedAssetDepreciationRun.company_id == company_id,
            FixedAssetDepreciationRun.asset_id == asset.id,
            FixedAssetDepreciationRun.status == "prepared")).all()
        if _journal_status(db, company_id, r.journal_entry_id) != "posted"]
    if unposted:
        raise HTTPException(
            409, "Post every depreciation journal in General Ledger "
                 "before disposal, so gain/loss is final")
    proceeds = _q4(payload.proceeds)
    nbv = _q4(asset.net_book_value)
    gain_loss = _q4(proceeds - nbv)
    accumulated_total = _q4(_d(asset.accumulated_depreciation)
                            + _d(asset.impairment_amount))
    asset_account = _resolve_account(
        db, company_id, account_id=asset.asset_account_id,
        system_key="fixed_assets", code="1500", account_type="asset",
        label="fixed-assets")
    accumulated = _resolve_account(
        db, company_id,
        account_id=asset.accumulated_depreciation_account_id,
        system_key="accumulated_depreciation", code="1510",
        account_type="asset", label="accumulated-depreciation")
    lines = []
    if proceeds > 0:
        proceeds_account = _resolve_account(
            db, company_id, account_id=payload.proceeds_account_id,
            system_key="cash", code="1000", account_type="asset",
            label="proceeds cash/bank")
        lines.append((proceeds_account, proceeds, Decimal("0"),
                      asset.project_id))
    if accumulated_total > 0:
        lines.append((accumulated, accumulated_total, Decimal("0"),
                      asset.project_id))
    if gain_loss < 0:
        loss_account = _resolve_account(
            db, company_id, account_id=payload.loss_account_id,
            system_key="asset_disposal_loss", code="6120",
            name_contains="loss on asset disposal",
            account_type="expense", label="disposal-loss")
        lines.append((loss_account, -gain_loss, Decimal("0"),
                      asset.project_id))
    lines.append((asset_account, Decimal("0"),
                  _q4(asset.acquisition_cost), asset.project_id))
    if gain_loss > 0:
        gain_account = _resolve_account(
            db, company_id, account_id=payload.gain_account_id,
            system_key="asset_disposal_gain", code="4200",
            name_contains="gain on asset disposal",
            account_type="revenue", label="disposal-gain")
        lines.append((gain_account, Decimal("0"), gain_loss,
                      asset.project_id))
    base_currency = _company_currency(db, company_id)
    rate = _check_rate(asset.currency, base_currency, asset.exchange_rate)
    journal = _draft_journal(
        db, company_id=company_id, user_id=user.id,
        on_date=payload.disposal_date, currency=asset.currency,
        base_currency=base_currency, rate=rate,
        description=(f"{payload.disposition_type.title()} of fixed asset "
                     f"{asset.asset_code} {asset.name}"),
        reference_type="fixed_asset_disposal", reference_id=asset.id,
        lines=lines,
        idempotency_key=f"fixed-asset-disposal:{asset.id}",
        period_id=payload.period_id)
    asset.status = "sold" if proceeds > 0 else "disposed"
    asset.disposal_date = payload.disposal_date
    asset.disposal_proceeds = proceeds
    asset.disposal_gain_loss = gain_loss
    asset.disposal_journal_entry_id = journal.id
    event = FixedAssetEvent(
        company_id=company_id, asset_id=asset.id,
        event_type="sale" if proceeds > 0 else "disposal",
        event_date=payload.disposal_date, amount=proceeds,
        gain_loss=gain_loss, reason=payload.reason,
        journal_entry_id=journal.id, created_by=user.id)
    db.add(event)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.disposed", "fixed_asset", asset.id,
           after={"proceeds": _s(proceeds), "net_book_value": _s(nbv),
                  "gain_loss": _s(gain_loss),
                  "journal_entry_id": journal.id},
           reason=payload.reason)
    _commit(db, "Asset disposal conflicted")
    db.refresh(asset)
    return {
        "asset": _asset_out(db, asset), "event": _event_out(event),
        "net_book_value_at_disposal": _s(nbv),
        "gain_loss": _s(gain_loss), "journal_entry_id": journal.id,
        "message": ("Draft disposal journal prepared (proceeds + "
                    "accumulated depreciation + loss / asset cost + "
                    "gain); post it in General Ledger."),
    }


@assets_router.get("/operators")
def list_equipment_operators(company_id: str,
                             db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    """List active company personnel eligible for equipment responsibility."""
    _access(db, company_id, user, "fixed_assets", "read")
    eligible_roles = (
        "employee", "project_engineer", "production_operator",
        "operations_manager", "project_manager",
    )
    rows = db.execute(
        select(CompanyMembership, User)
        .join(User, User.id == CompanyMembership.user_id)
        .where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.is_active.is_(True),
            CompanyMembership.invite_status == "accepted",
            CompanyMembership.role.in_(eligible_roles),
            User.is_active.is_(True),
        )
        .order_by(User.full_name.asc())
        .limit(500)
    ).all()
    return [
        {
            "membership_id": membership.id,
            "user_id": member.id,
            "full_name": member.full_name,
            "role": membership.role,
        }
        for membership, member in rows
    ]


@assets_router.get("/maintenance/upcoming")
def list_upcoming_maintenance(company_id: str,
                              days: int = Query(default=30, ge=1, le=365),
                              db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    """List scheduled maintenance due within a bounded planning window."""
    _access(db, company_id, user, "fixed_assets", "read")
    today = date.today()
    horizon = today + timedelta(days=days)
    due_date = case(
        (FixedAssetMaintenance.status == "scheduled",
         FixedAssetMaintenance.maintenance_date),
        else_=FixedAssetMaintenance.next_due_date,
    )
    rows = db.execute(
        select(FixedAssetMaintenance, FixedAsset, due_date.label("due_date"))
        .join(FixedAsset, and_(
            FixedAsset.company_id == FixedAssetMaintenance.company_id,
            FixedAsset.id == FixedAssetMaintenance.asset_id,
        ))
        .where(
            FixedAssetMaintenance.company_id == company_id,
            or_(
                and_(
                    FixedAssetMaintenance.status == "scheduled",
                    FixedAssetMaintenance.maintenance_date <= horizon,
                ),
                and_(
                    FixedAssetMaintenance.status == "completed",
                    FixedAssetMaintenance.next_due_date.is_not(None),
                    FixedAssetMaintenance.next_due_date <= horizon,
                ),
            ),
        )
        .order_by(due_date.asc(), FixedAssetMaintenance.created_at.asc())
        .limit(500)
    ).all()
    return [
        {**_maintenance_out(maintenance),
         "due_date": due.isoformat() if due else None,
         "asset_code": asset.asset_code, "asset_name": asset.name,
         "due_state": ("overdue" if due < today else "upcoming")}
        for maintenance, asset, due in rows
    ]


@assets_router.get("/telematics/providers")
def list_telematics_providers(company_id: str,
                              db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    """Expose only registered adapter capabilities; never imply device connectivity."""
    _access(db, company_id, user, "fixed_assets", "read")
    providers = list(telematics_registry.providers())
    return {
        "providers": providers,
        "adapter_available": bool(providers),
        "live_tracking_enabled": False,
        "message": (
            "No telematics provider adapter is registered"
            if not providers else
            "Adapters are registered; device connection health must be checked separately"
        ),
    }


@assets_router.get("/{asset_id}/events")
def list_asset_events(company_id: str, asset_id: str,
                     db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Return the company-scoped lifecycle and transfer history for one asset."""
    _access(db, company_id, user, "fixed_assets", "read")
    _get_asset(db, company_id, asset_id)
    rows = db.scalars(select(FixedAssetEvent).where(
        FixedAssetEvent.company_id == company_id,
        FixedAssetEvent.asset_id == asset_id,
    ).order_by(FixedAssetEvent.event_date.desc(),
               FixedAssetEvent.created_at.desc()).limit(200)).all()
    return [_event_out(row) for row in rows]

@assets_router.get("/{asset_id}/maintenance")
def list_maintenance(company_id: str, asset_id: str,
                     db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    _access(db, company_id, user, "fixed_assets", "read")
    _get_asset(db, company_id, asset_id)
    rows = db.execute(
        select(FixedAssetMaintenance, ProjectExpense.status)
        .outerjoin(ProjectExpense, and_(
            ProjectExpense.company_id == FixedAssetMaintenance.company_id,
            ProjectExpense.id == FixedAssetMaintenance.project_expense_id,
        ))
        .where(
            FixedAssetMaintenance.company_id == company_id,
            FixedAssetMaintenance.asset_id == asset_id,
        )
        .order_by(FixedAssetMaintenance.maintenance_date.desc())
    ).all()
    return [_maintenance_out(row, expense_status)
            for row, expense_status in rows]


@assets_router.post("/{asset_id}/maintenance", status_code=201)
def create_maintenance(company_id: str, asset_id: str,
                       payload: MaintenanceCreate,
                       db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    asset = _get_asset(db, company_id, asset_id)
    if payload.supplier_id:
        _supplier(db, company_id, payload.supplier_id)
    maintenance_cost = _q4(payload.cost)
    currency = (payload.currency or asset.currency).upper()
    expense = None
    # Only completed, cost-bearing maintenance is an actual project cost.
    # Scheduled work remains a maintenance plan, not a financial actual.
    if (payload.status == "completed" and maintenance_cost > 0
            and asset.project_id):
        project = db.scalar(select(Project).where(
            Project.company_id == company_id,
            Project.id == asset.project_id))
        if project is None:
            raise HTTPException(409, "Assigned project is no longer available")
        if project.currency.upper() != currency:
            raise HTTPException(
                422, "Maintenance and project currencies must match before "
                     "allocating the cost; configure an explicit FX workflow")
        expense_id = str(uuid4())
        expense = ProjectExpense(
            id=expense_id, company_id=company_id, project_id=project.id,
            expense_number=f"EQM-{expense_id[:12].upper()}",
            category="equipment", subcategory="maintenance",
            expense_date=payload.maintenance_date,
            description=f"Maintenance for equipment {asset.asset_code}: "
                        f"{payload.description[:300]}",
            currency=currency, amount=maintenance_cost,
            tax_amount=Decimal("0"), total_amount=maintenance_cost,
            status="draft", created_by=user.id)
        db.add(expense)
        db.flush()
    row = FixedAssetMaintenance(
        company_id=company_id, asset_id=asset.id,
        maintenance_date=payload.maintenance_date,
        description=payload.description, cost=maintenance_cost,
        currency=currency, supplier_id=payload.supplier_id,
        project_expense_id=expense.id if expense else None,
        status=payload.status, next_due_date=payload.next_due_date,
        document_ref=payload.document_ref, created_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.maintenance_recorded", "fixed_asset", asset.id,
           after=_maintenance_out(row, expense.status if expense else None))
    _commit(db, "Maintenance record conflicted")
    db.refresh(row)
    return {
        **_maintenance_out(row, expense.status if expense else None),
        "cost_message": (
            "Maintenance cost created as a draft project equipment expense; "
            "it enters approved project actuals only after the normal "
            "project-expense approval workflow."
            if expense else None),
    }


def _usage_out(row: FixedAssetUsageRecord):
    hours = row.engine_hours_delta
    return {
        "id": row.id, "asset_id": row.asset_id,
        "project_id": row.project_id, "usage_date": row.usage_date.isoformat(),
        "engine_hours_start": _s(row.engine_hours_start) if row.engine_hours_start is not None else None,
        "engine_hours_end": _s(row.engine_hours_end) if row.engine_hours_end is not None else None,
        "engine_hours_delta": _s(hours) if hours is not None else None,
        "fuel_quantity": _s(row.fuel_quantity) if row.fuel_quantity is not None else None,
        "fuel_unit_price": _s(row.fuel_unit_price) if row.fuel_unit_price is not None else None,
        "fuel_total_cost": _s(row.fuel_total_cost) if row.fuel_total_cost is not None else None,
        "currency": row.currency, "source": row.source,
        "provider_code": row.provider_code, "device_id": row.device_id,
        "project_expense_id": row.project_expense_id,
        "notes": row.notes, "recorded_by": row.recorded_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@assets_router.get("/{asset_id}/usage")
def list_asset_usage(company_id: str, asset_id: str,
                     db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    _access(db, company_id, user, "fixed_assets", "read")
    _get_asset(db, company_id, asset_id)
    rows = db.execute(
        select(FixedAssetUsageRecord, ProjectExpense.status)
        .outerjoin(ProjectExpense, and_(
            ProjectExpense.company_id == FixedAssetUsageRecord.company_id,
            ProjectExpense.id == FixedAssetUsageRecord.project_expense_id,
        ))
        .where(
            FixedAssetUsageRecord.company_id == company_id,
            FixedAssetUsageRecord.asset_id == asset_id,
        )
        .order_by(FixedAssetUsageRecord.usage_date.desc(),
                  FixedAssetUsageRecord.created_at.desc())
        .limit(500)
    ).all()
    return [
        {**_usage_out(row), "project_expense_status": expense_status}
        for row, expense_status in rows
    ]


def _usage_write_membership(db, company_id, user, asset, usage_date):
    """Permit project-team usage entry without granting company-wide asset writes."""
    try:
        return _access(db, company_id, user, "fixed_assets", "update")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    membership = _access(db, company_id, user, "projects", "update")
    if membership.role not in ("project_engineer", "project_manager"):
        raise HTTPException(403, "Role may not record equipment usage")
    if not asset.project_id:
        raise HTTPException(403, "Equipment must be assigned to a project you are assigned to")
    assignment = db.scalar(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == asset.project_id,
        ProjectTeamAssignment.membership_id == membership.id,
        ProjectTeamAssignment.is_active.is_(True),
        or_(ProjectTeamAssignment.start_date.is_(None),
            ProjectTeamAssignment.start_date <= usage_date),
        or_(ProjectTeamAssignment.end_date.is_(None),
            ProjectTeamAssignment.end_date >= usage_date),
        ProjectTeamAssignment.role_on_project.in_(
            ("project_manager", "engineer", "site_engineer", "supervisor")),
    ))
    if assignment is None:
        raise HTTPException(403, "You must be actively assigned to this equipment project")
    return membership

@assets_router.post("/{asset_id}/usage", status_code=201)
def create_asset_usage(company_id: str, asset_id: str,
                       payload: FixedAssetUsageCreate,
                       db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    asset = db.scalar(select(FixedAsset).where(
        FixedAsset.company_id == company_id,
        FixedAsset.id == asset_id).with_for_update())
    if asset is None:
        raise HTTPException(404, "Fixed asset not found")
    membership = _usage_write_membership(
        db, company_id, user, asset, payload.usage_date)
    if asset.status in ("disposed", "sold"):
        raise HTTPException(409, "Usage cannot be recorded for disposed or sold equipment")
    if payload.project_id and payload.project_id != asset.project_id:
        raise HTTPException(
            422, "Assign the equipment to the project before allocating its usage cost")
    has_engine = (payload.engine_hours_start is not None
                  and payload.engine_hours_end is not None)
    if (payload.engine_hours_start is None) != (payload.engine_hours_end is None):
        raise HTTPException(422, "Provide both engine-hour meter readings")
    if has_engine and payload.engine_hours_end < payload.engine_hours_start:
        raise HTTPException(422, "Engine-hour meter cannot move backwards")
    if has_engine:
        previous = db.scalar(select(FixedAssetUsageRecord).where(
            FixedAssetUsageRecord.company_id == company_id,
            FixedAssetUsageRecord.asset_id == asset_id,
            FixedAssetUsageRecord.usage_date <= payload.usage_date,
            FixedAssetUsageRecord.engine_hours_end.is_not(None),
        ).order_by(FixedAssetUsageRecord.usage_date.desc(),
                   FixedAssetUsageRecord.created_at.desc()).limit(1))
        following = db.scalar(select(FixedAssetUsageRecord).where(
            FixedAssetUsageRecord.company_id == company_id,
            FixedAssetUsageRecord.asset_id == asset_id,
            FixedAssetUsageRecord.usage_date > payload.usage_date,
            FixedAssetUsageRecord.engine_hours_start.is_not(None),
        ).order_by(FixedAssetUsageRecord.usage_date.asc(),
                   FixedAssetUsageRecord.created_at.asc()).limit(1))
        if previous and payload.engine_hours_start < previous.engine_hours_end:
            raise HTTPException(
                422, "Engine-hour reading is lower than the previous recorded meter")
        if following and payload.engine_hours_end > following.engine_hours_start:
            raise HTTPException(
                422, "Engine-hour reading overlaps a later recorded meter")
    if payload.fuel_quantity is None and not has_engine:
        raise HTTPException(422, "Provide fuel quantity or both engine-hour readings")
    if payload.fuel_quantity is not None and payload.fuel_unit_price is None:
        raise HTTPException(422, "Fuel unit price is required with fuel quantity")

    project_id = payload.project_id or asset.project_id
    project = None
    if project_id:
        validate_project_id(db, company_id, project_id)
        project = db.scalar(select(Project).where(
            Project.company_id == company_id, Project.id == project_id))
        if project is None:
            raise HTTPException(422, "Project not found in this company")
        if (payload.fuel_quantity is not None
                and project.currency.upper() != asset.currency.upper()):
            raise HTTPException(
                422, "Equipment and project currencies must match before "
                     "allocating fuel cost; configure an explicit FX workflow")

    fuel_cost = None
    if payload.fuel_quantity is not None:
        fuel_cost = _q4(payload.fuel_quantity * payload.fuel_unit_price)
        if fuel_cost <= 0:
            raise HTTPException(422, "Fuel cost must be greater than zero")

    usage_id = str(uuid4())
    expense = None
    if project is not None and fuel_cost is not None:
        expense = ProjectExpense(
            company_id=company_id, project_id=project.id,
            expense_number=f"EQF-{usage_id[:12].upper()}",
            category="equipment", subcategory="fuel",
            expense_date=payload.usage_date,
            description=f"Fuel for equipment {asset.asset_code}",
            currency=asset.currency.upper(), amount=fuel_cost,
            tax_amount=Decimal("0"), total_amount=fuel_cost,
            status="draft", created_by=user.id)
        db.add(expense)
        db.flush()

    row = FixedAssetUsageRecord(
        id=usage_id, company_id=company_id, asset_id=asset.id,
        project_id=project_id, usage_date=payload.usage_date,
        engine_hours_start=payload.engine_hours_start,
        engine_hours_end=payload.engine_hours_end,
        fuel_quantity=payload.fuel_quantity,
        fuel_unit_price=payload.fuel_unit_price,
        fuel_total_cost=fuel_cost, currency=asset.currency.upper(),
        source="manual", project_expense_id=expense.id if expense else None,
        notes=payload.notes, recorded_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.usage_recorded", "fixed_asset", asset.id,
           after={**_usage_out(row),
                  "project_expense_status": expense.status if expense else None})
    _commit(db, "Usage record conflicted; refresh and retry")
    db.refresh(row)
    return {
        **_usage_out(row),
        "project_expense_status": expense.status if expense else None,
        "cost_message": (
            "Fuel cost created as a draft project equipment expense; "
            "it enters approved project actuals only after the normal "
            "project-expense approval workflow."
            if expense else None),
    }


@assets_router.get("/{asset_id}/documents")
def list_documents(company_id: str, asset_id: str,
                   db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    _access(db, company_id, user, "fixed_assets", "read")
    _get_asset(db, company_id, asset_id)
    rows = db.scalars(select(FixedAssetDocument).where(
        FixedAssetDocument.company_id == company_id,
        FixedAssetDocument.asset_id == asset_id,
    ).order_by(FixedAssetDocument.created_at)).all()
    return [_document_out(row) for row in rows]


@assets_router.post("/{asset_id}/documents", status_code=201)
def create_document(company_id: str, asset_id: str,
                    payload: DocumentCreate,
                    db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    membership = _access(db, company_id, user, "fixed_assets", "update")
    asset = _get_asset(db, company_id, asset_id)
    row = FixedAssetDocument(
        company_id=company_id, asset_id=asset.id,
        document_type=payload.document_type, title=payload.title,
        reference=payload.reference, created_by=user.id)
    db.add(row)
    db.flush()
    _audit(db, company_id, membership, user, "fixed_assets",
           "fixed_asset.document_added", "fixed_asset", asset.id,
           after=_document_out(row))
    _commit(db, "Document record conflicted")
    db.refresh(row)
    return _document_out(row)
