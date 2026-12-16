"""Company-isolated double-entry general ledger API."""
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func, and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.models import User
from app.procurement.accounts_models import AccountsInvoice, AccountsInstallment, AccountsInstallmentPayment
from app.procurement.bank_models import BankAccount, BankStatement, BankStatementLine
from app.procurement.models import Company, CompanyMembership
from app.procurement.project_models import validate_project_id
from app.procurement.quotations import require_company_access
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.security import get_current_user

router = APIRouter(prefix="/procurement/companies/{company_id}/ledger", tags=["General Ledger"])
# Enterprise batch 5: finance_manager is a finance poster (matrix
# finance OPERATE_APPROVE); general_manager reads. Procurement roles
# still have no GL access, so they cannot post supplier invoices.
READ_ROLES = ("company_admin", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk")
WRITE_ROLES = ("company_admin", "finance_manager", "accounts_manager")
Q4 = Decimal("0.0001")
Q8 = Decimal("0.00000001")

DEFAULT_ACCOUNTS = (
    ("1000", "Cash and cash equivalents", "asset", "debit", "cash"),
    ("1010", "Bank accounts", "asset", "debit", "bank"),
    ("1100", "Trade receivables", "asset", "debit", "accounts_receivable"),
    ("1200", "Inventory", "asset", "debit", "inventory"),
    ("1300", "Prepayments", "asset", "debit", "prepayments"),
    ("1350", "Supplier advances", "asset", "debit", "supplier_advances"),
    ("1400", "Input VAT recoverable", "asset", "debit", "vat_input"),
    ("1500", "Fixed assets at cost", "asset", "debit", "fixed_assets"),
    # Contra-asset: credited by depreciation journals, so its balance
    # nets against fixed assets. Normal balance stays debit because
    # ck_ledger_account_normal_side ties it to the account type.
    ("1510", "Accumulated depreciation", "asset", "debit", "accumulated_depreciation"),
    ("2000", "Trade payables", "liability", "credit", "accounts_payable"),
    ("2100", "Tax payable", "liability", "credit", "tax_payable"),
    ("2200", "Accrued expenses", "liability", "credit", "accruals"),
    ("2300", "Payroll payable", "liability", "credit", "payroll_payable"),
    ("2310", "Employee reimbursements payable", "liability", "credit", "employee_reimbursements_payable"),
    ("2320", "Payroll deductions payable", "liability", "credit", "payroll_deductions_payable"),
    ("3000", "Owner equity", "equity", "credit", "equity"),
    ("3100", "Retained earnings", "equity", "credit", "retained_earnings"),
    ("3200", "Opening balance equity", "equity", "credit", "opening_balance_equity"),
    ("4000", "Sales revenue", "revenue", "credit", "sales"),
    ("4100", "Other income", "revenue", "credit", "other_income"),
    ("5000", "Cost of goods sold", "expense", "debit", "cogs"),
    ("5100", "Inventory purchase price variance", "expense", "debit", "purchase_price_variance"),
    ("4200", "Gain on asset disposal", "revenue", "credit", "asset_disposal_gain"),
    ("6000", "Operating expenses", "expense", "debit", "operating_expenses"),
    ("6100", "Depreciation expense", "expense", "debit", "depreciation_expense"),
    ("6110", "Impairment loss", "expense", "debit", "impairment_loss"),
    ("6120", "Loss on asset disposal", "expense", "debit", "asset_disposal_loss"),
    ("6200", "Salaries and wages", "expense", "debit", "payroll_expense"),
    ("7000", "Foreign exchange gain", "revenue", "credit", "fx_gain"),
    ("7100", "Foreign exchange loss", "expense", "debit", "fx_loss"),
)



# Reference types produced by controlled subledger/system workflows. Their
# journals are prepared by those workflows (often by the same user who then
# posts them), so maker-checker on posting applies only to human-initiated
# entries: manual journals (no/custom reference type) and reversals.
# year_end_close is deliberately exempt: it has its own prepare/finalize
# controlled workflow with period locking.
_SYSTEM_REFERENCE_TYPES = frozenset({
    "supplier_invoice", "supplier_payment", "supplier_advance",
    "supplier_advance_application", "fixed_asset_depreciation",
    "fixed_asset_disposal", "fixed_asset_impairment",
    "fixed_asset_acquisition", "ar_invoice", "ar_payment",
    "ar_credit_note", "payroll_run", "expense_claim", "opening_balance",
    "opening_balance_batch", "inventory_cost", "bank_transfer",
    "bank_statement_line", "bank_fx_revaluation", "year_end_close",
})

# Idempotency namespaces owned by controlled workflows; a manual journal
# must never squat them (e.g. "reversal:<id>" would block reversing that
# entry forever through the (company_id, idempotency_key) unique constraint).
_RESERVED_IDEMPOTENCY_PREFIXES = (
    "reversal:", "year-end-close:", "bank-transfer:", "bank-statement-line:",
    "inventory_cost:", "inventory-cost:", "bank-fx-entry:", "bank-fx:",
    "ap-invoice:", "ap-payment:", "supplier-advance:", "advance-application:",
    "fixed-asset-depreciation:", "fixed-asset-disposal:",
    "fixed-asset-impairment:", "fixed-asset-acquisition:",
    "ar-invoice:", "ar-payment:",
    "ar-credit-note:", "opening-balance:", "opening_balance_batch:",
    "nova-inventory-opening:", "nova-stock-", "nova-tax-return-reversal:",
)


def _other_eligible_member_exists(db: Session, company_id: str, actor_id: int, roles) -> bool:
    """True when another active member could perform the checked action.

    Maker-checker is enforced only then; a sole eligible operator is waived
    through so single-user companies keep working.
    """
    return db.scalar(select(CompanyMembership.id).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id != actor_id,
        CompanyMembership.is_active.is_(True),
        CompanyMembership.role.in_(tuple(roles)),
    ).limit(1)) is not None

def _member(db: Session, company_id: str, user: User, write: bool = False):
    member = require_company_access(db, company_id, user, write=False)
    allowed = WRITE_ROLES if write else READ_ROLES
    if member.role not in allowed:
        raise HTTPException(403, "You do not have permission to access the general ledger")
    return member


def _company(db: Session, company_id: str):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    currency = str(getattr(company, "currency", "") or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(409, "Set a valid three-letter company base currency before using the ledger")
    return company, currency


def _account_out(row: LedgerAccount):
    return {"id": row.id, "code": row.code, "name": row.name,
            "account_type": row.account_type, "normal_balance": row.normal_balance,
            "system_key": row.system_key, "is_active": row.is_active}


def _period_out(row: FiscalPeriod):
    return {"id": row.id, "name": row.name, "start_date": row.start_date,
            "end_date": row.end_date, "status": row.status, "closed_at": row.closed_at}


def _line_out(line: JournalLine, account: LedgerAccount | None = None):
    return {"id": line.id, "account_id": line.account_id,
            "account_code": account.code if account else None,
            "account_name": account.name if account else None,
            "project_id": line.project_id,
            "description": line.description, "debit": line.debit, "credit": line.credit,
            "base_debit": line.base_debit, "base_credit": line.base_credit,
            "is_base_only_valuation": bool(line.is_base_only_valuation)}


def _entry_out(db: Session, row: JournalEntry):
    lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == row.company_id, JournalLine.entry_id == row.id
    ).order_by(JournalLine.id)).all()
    accounts = {a.id: a for a in db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == row.company_id,
        LedgerAccount.id.in_([line.account_id for line in lines] or ["__none__"]),
    )).all()}
    return {
        "id": row.id, "entry_number": row.entry_number, "entry_date": row.entry_date,
        "period_id": row.period_id, "description": row.description, "currency": row.currency,
        "base_currency": row.base_currency, "exchange_rate": row.exchange_rate,
        "status": row.status, "reference_type": row.reference_type,
        "reference_id": row.reference_id, "created_at": row.created_at,
        "posted_at": row.posted_at,
        "lines": [_line_out(line, accounts.get(line.account_id)) for line in lines],
        "total_debit": sum((Decimal(str(x.debit)) for x in lines), Decimal("0")),
        "total_credit": sum((Decimal(str(x.credit)) for x in lines), Decimal("0")),
        "total_base_debit": sum((Decimal(str(x.base_debit)) for x in lines), Decimal("0")),
        "total_base_credit": sum((Decimal(str(x.base_credit)) for x in lines), Decimal("0")),
    }


class AccountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=2, max_length=160)
    account_type: str
    normal_balance: str
    system_key: str | None = Field(default=None, max_length=40)


class PeriodCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    start_date: date
    end_date: date


class PendingInventoryJournalsPrepare(BaseModel):
    period_id: str = Field(min_length=1, max_length=36)


class JournalLineInput(BaseModel):
    account_id: str
    project_id: str | None = Field(default=None, max_length=36)
    description: str = Field(min_length=1, max_length=300)
    debit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    credit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)


class JournalEntryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    period_id: str
    entry_date: date
    description: str = Field(min_length=3, max_length=500)
    currency: str = Field(min_length=3, max_length=3)
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0, max_digits=18, decimal_places=8)
    reference_type: str | None = Field(default=None, max_length=40)
    reference_id: str | None = Field(default=None, max_length=100)
    idempotency_key: str | None = Field(default=None, max_length=120)
    lines: list[JournalLineInput] = Field(min_length=2, max_length=200)

class ReverseEntryInput(BaseModel):
    period_id: str
    entry_date: date
    description: str | None = Field(default=None, max_length=500)


def ensure_default_ledger_accounts(db: Session, company_id: str) -> list:
    """Idempotently provision the default chart of accounts.

    Safe to call on every read that depends on a system control
    account (e.g. AP reconciliation on a fresh company): existing
    codes/system keys are never overwritten, and a concurrent
    provisioner losing the unique-constraint race simply re-reads.
    Returns the company's ledger accounts ordered by code.
    """
    rows = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id
    ).order_by(LedgerAccount.code)).all()
    existing_codes = {row.code for row in rows}
    existing_keys = {row.system_key for row in rows if row.system_key}
    missing = [
        (code, name, kind, normal, key)
        for code, name, kind, normal, key in DEFAULT_ACCOUNTS
        if code not in existing_codes and key not in existing_keys
    ]
    if missing:
        for code, name, kind, normal, key in missing:
            db.add(LedgerAccount(company_id=company_id, code=code, name=name,
                                 account_type=kind, normal_balance=normal, system_key=key))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        rows = db.scalars(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id
        ).order_by(LedgerAccount.code)).all()
    return rows


@router.get("/accounts")
def list_accounts(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    _company(db, company_id)
    return [_account_out(row) for row in ensure_default_ledger_accounts(db, company_id)]


@router.post("/accounts", status_code=201)
def create_account(company_id: str, payload: AccountCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    _company(db, company_id)
    kind = payload.account_type.lower().strip()
    normal = payload.normal_balance.lower().strip()
    if kind not in ("asset", "liability", "equity", "revenue", "expense"):
        raise HTTPException(422, "Invalid account type")
    if normal not in ("debit", "credit"):
        raise HTTPException(422, "Invalid normal balance")
    expected = "debit" if kind in ("asset", "expense") else "credit"
    if normal != expected:
        raise HTTPException(422, "Normal balance does not match the account type")
    system_key = payload.system_key.strip().lower() if payload.system_key else None
    allowed_system_keys = {
        "cash", "bank", "accounts_receivable", "inventory", "prepayments",
        "supplier_advances", "fixed_assets", "accumulated_depreciation",
        "vat_input", "accounts_payable", "tax_payable", "accruals", "equity",
        "retained_earnings", "opening_balance_equity", "sales", "other_income", "cogs",
        "operating_expenses", "purchase_price_variance", "fx_gain", "fx_loss",
        "depreciation_expense", "impairment_loss", "asset_disposal_gain",
        "asset_disposal_loss",
        "payroll_payable", "employee_reimbursements_payable", "payroll_deductions_payable", "payroll_expense",
    }
    if system_key and system_key not in allowed_system_keys:
        raise HTTPException(422, "Unsupported system account key")
    if system_key:
        existing_key = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.system_key == system_key,
        ))
        if existing_key:
            raise HTTPException(409, "This system account key is already assigned in this company")
    expected_system_type = {
        "cash": "asset", "bank": "asset", "accounts_receivable": "asset",
        "inventory": "asset", "prepayments": "asset", "vat_input": "asset",
        "supplier_advances": "asset", "fixed_assets": "asset",
        "accumulated_depreciation": "asset",
        "accounts_payable": "liability", "tax_payable": "liability", "accruals": "liability",
        "payroll_payable": "liability", "employee_reimbursements_payable": "liability", "payroll_deductions_payable": "liability",
        "equity": "equity", "retained_earnings": "equity", "opening_balance_equity": "equity",
        "sales": "revenue", "other_income": "revenue", "fx_gain": "revenue",
        "cogs": "expense", "operating_expenses": "expense",
        "depreciation_expense": "expense", "impairment_loss": "expense",
        "asset_disposal_loss": "expense", "asset_disposal_gain": "revenue",
        "purchase_price_variance": "expense", "fx_loss": "expense", "payroll_expense": "expense",
    }
    if system_key and kind != expected_system_type[system_key]:
        raise HTTPException(422, "This system account key requires a different account type")
    row = LedgerAccount(company_id=company_id, code=payload.code.strip(),
                        name=payload.name.strip(), account_type=kind, normal_balance=normal,
                        system_key=system_key)
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Account code or system mapping already exists in this company")
    return _account_out(row)


@router.get("/periods")
def list_periods(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id
    ).order_by(FiscalPeriod.start_date.desc())).all()
    return [_period_out(row) for row in rows]


@router.post("/periods", status_code=201)
def create_period(company_id: str, payload: PeriodCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    if payload.end_date < payload.start_date:
        raise HTTPException(422, "Fiscal period end date must not precede its start date")
    company = db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    if company is None:
        raise HTTPException(404, "Company not found")
    overlap = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.start_date <= payload.end_date,
        FiscalPeriod.end_date >= payload.start_date,
    ))
    if overlap:
        raise HTTPException(409, "Fiscal period overlaps an existing period")
    row = FiscalPeriod(company_id=company_id, name=payload.name.strip(),
                       start_date=payload.start_date, end_date=payload.end_date, status="open")
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Fiscal period name already exists")
    return _period_out(row)


def _ensure_opening_batches_finalized(db: Session, company_id: str, start_date: date, end_date: date):
    """Do not close a period/year while an opening balance batch is awaiting approval or posting."""
    from app.procurement.opening_balance_models import OpeningBalanceBatch
    pending = db.scalar(select(func.count(OpeningBalanceBatch.id)).where(
        OpeningBalanceBatch.company_id == company_id,
        OpeningBalanceBatch.opening_date >= start_date,
        OpeningBalanceBatch.opening_date <= end_date,
        OpeningBalanceBatch.status.in_(("draft", "approved", "pending_post")),
    )) or 0
    if pending:
        raise HTTPException(
            409,
            "Approve and post or void every opening balance batch dated in this period before closing it",
        )


def _count_supplier_installments_awaiting_ledger(db: Session, company_id: str, start_date: date, end_date: date) -> int:
    """Count legacy and partial AP payments that are unresolved at the period cutoff."""
    payment_entry = aliased(JournalEntry)
    reversal_entry = aliased(JournalEntry)
    reversed_by_cutoff = select(reversal_entry.id).where(
        reversal_entry.company_id == company_id,
        reversal_entry.reference_type == "reversal",
        reversal_entry.reference_id == payment_entry.id,
        reversal_entry.status == "posted",
        reversal_entry.entry_date <= end_date,
    ).exists()
    posted_payment_as_of_cutoff = select(payment_entry.id).where(
        payment_entry.company_id == company_id,
        payment_entry.reference_type == "supplier_payment",
        payment_entry.reference_id == AccountsInstallment.id,
        payment_entry.status == "posted",
        payment_entry.entry_date <= end_date,
        ~reversed_by_cutoff,
    ).exists()
    partial_payment_records = select(AccountsInstallmentPayment.id).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.installment_id == AccountsInstallment.id,
    ).exists()
    start_at = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
    end_exclusive = datetime.combine(end_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    legacy_evidence = or_(
        AccountsInstallment.status.in_(("payment_pending_ledger", "paid", "partially_paid")),
        AccountsInstallment.external_payment_reference.is_not(None),
        AccountsInstallment.paid_at.is_not(None),
    )
    legacy_date_in_scope = or_(
        and_(AccountsInstallment.paid_at >= start_at, AccountsInstallment.paid_at < end_exclusive),
        and_(AccountsInstallment.paid_at.is_(None), AccountsInstallment.external_payment_reference.is_not(None)),
    )
    legacy_pending = int(db.scalar(select(func.count(AccountsInstallment.id)).join(
        AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id,
    ).where(
        AccountsInvoice.company_id == company_id,
        legacy_evidence,
        legacy_date_in_scope,
        ~partial_payment_records,
        ~posted_payment_as_of_cutoff,
    )) or 0)

    partial_rows = db.scalars(select(AccountsInstallmentPayment).where(
        AccountsInstallmentPayment.company_id == company_id,
        AccountsInstallmentPayment.payment_date >= start_date,
        AccountsInstallmentPayment.payment_date <= end_date,
    )).all()
    journal_ids = [payment.journal_entry_id for payment in partial_rows if payment.journal_entry_id]
    journal_map = {
        journal.id: journal
        for journal in db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id.in_(journal_ids or ["__none__"]),
        )).all()
    }
    reversals = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id.in_(journal_ids or ["__none__"]),
    )).all()
    reversals_by_journal = {}
    for reversal in reversals:
        reversals_by_journal.setdefault(reversal.reference_id, []).append(reversal)

    partial_pending = 0
    for payment in partial_rows:
        journal = journal_map.get(payment.journal_entry_id)
        linked_reversals = reversals_by_journal.get(journal.id, []) if journal else []
        valid_source_journal = (
            journal is not None
            and journal.reference_type == "supplier_payment"
            and journal.reference_id == payment.id
            and journal.status == "posted"
            and journal.entry_date >= payment.payment_date
        )
        if payment.status in ("recorded_external", "draft_journal"):
            partial_pending += 1
        elif payment.status == "posted":
            reversal_posted_by_cutoff = any(
                item.status == "posted" and item.entry_date <= end_date
                for item in linked_reversals
            )
            reversal_draft_by_cutoff = any(
                item.status == "draft" and item.entry_date <= end_date
                for item in linked_reversals
            )
            if (not valid_source_journal or journal.entry_date > end_date
                    or reversal_posted_by_cutoff or reversal_draft_by_cutoff):
                partial_pending += 1
        elif payment.status == "reversed":
            reversal = db.scalar(select(JournalEntry).where(JournalEntry.id == payment.reversal_entry_id, JournalEntry.company_id == company_id)) if payment.reversal_entry_id else None
            valid_reversal = (
                valid_source_journal
                and reversal is not None
                and reversal.company_id == company_id
                and reversal.reference_type == "reversal"
                and reversal.reference_id == journal.id
                and reversal.status == "posted"
            )
            if not valid_reversal or journal.entry_date > end_date:
                partial_pending += 1
    return legacy_pending + partial_pending


def _count_open_bank_statements(db: Session, company_id: str, start_date: date, end_date: date) -> int:
    """Count unreconciled bank statements whose covered dates overlap the close window."""
    return int(db.scalar(select(func.count(BankStatement.id)).where(
        BankStatement.company_id == company_id,
        BankStatement.status == "open",
        BankStatement.period_start <= end_date,
        BankStatement.period_end >= start_date,
    )) or 0)


@router.post("/periods/{period_id}/close")
def close_period(company_id: str, period_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == period_id
    ).with_for_update())
    if period is None:
        raise HTTPException(404, "Fiscal period not found")
    if period.status == "closed":
        return _period_out(period)
    drafts = db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == company_id, JournalEntry.period_id == period_id,
        JournalEntry.status == "draft",
    )) or 0
    if drafts:
        raise HTTPException(409, "Post or remove all draft journal entries before closing this period")
    pending_supplier_payments = _count_supplier_installments_awaiting_ledger(
        db, company_id, period.start_date, period.end_date,
    )
    if pending_supplier_payments:
        raise HTTPException(
            409,
            f"Post or reconcile {pending_supplier_payments} externally paid supplier installment(s) before closing this period",
        )
    open_bank_statements = _count_open_bank_statements(
        db, company_id, period.start_date, period.end_date,
    )
    if open_bank_statements:
        raise HTTPException(
            409,
            f"Reconcile {open_bank_statements} bank statement(s) overlapping this period before closing it",
        )
    _ensure_opening_batches_finalized(db, company_id, period.start_date, period.end_date)
    from app.procurement.inventory_models import InventoryCostTransaction, InventoryMovement
    pending_inventory = db.scalar(select(func.count(InventoryCostTransaction.id)).join(
        InventoryMovement, and_(
            InventoryMovement.id == InventoryCostTransaction.movement_id,
            InventoryMovement.company_id == company_id,
        )
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.accounting_status == "pending_period",
        InventoryMovement.created_at >= datetime.combine(period.start_date, datetime.min.time(), tzinfo=timezone.utc),
        InventoryMovement.created_at < datetime.combine(period.end_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
    )) or 0
    if pending_inventory:
        raise HTTPException(
            409,
            "Prepare and post all inventory valuation journals dated in this period before closing it",
        )
    period.status = "closed"
    period.closed_at = datetime.now(timezone.utc)
    period.closed_by = user.id
    db.commit()
    return _period_out(period)


@router.get("/inventory/pending-journals")
def list_pending_inventory_journals(
    company_id: str,
    limit: int = Query(500, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user)
    from app.procurement.inventory_models import (
        InventoryCostTransaction, InventoryMovement, InventoryItem, InventoryWarehouse,
    )
    rows = db.execute(select(
        InventoryCostTransaction, InventoryMovement, InventoryItem, InventoryWarehouse
    ).join(
        InventoryMovement, InventoryMovement.id == InventoryCostTransaction.movement_id
    ).join(
        InventoryItem, InventoryItem.id == InventoryCostTransaction.item_id
    ).join(
        InventoryWarehouse, InventoryWarehouse.id == InventoryCostTransaction.warehouse_id
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryMovement.company_id == company_id,
        InventoryItem.company_id == company_id,
        InventoryWarehouse.company_id == company_id,
        InventoryCostTransaction.journal_entry_id.is_(None),
        InventoryCostTransaction.accounting_status == "pending_period",
        InventoryCostTransaction.total_cost > 0,
    ).order_by(InventoryCostTransaction.created_at, InventoryCostTransaction.id).offset(offset).limit(limit)).all()
    return [{
        "id": tx.id,
        "movement_id": movement.id,
        "movement_type": tx.movement_type,
        "movement_date": movement.created_at.date() if movement.created_at else None,
        "item_id": item.id,
        "item_name": item.name,
        "sku": item.sku,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "quantity": str(tx.quantity),
        "total_cost": str(tx.total_cost),
        "currency": tx.currency,
        "source_currency": tx.source_currency,
        "exchange_rate": str(tx.exchange_rate) if tx.exchange_rate is not None else None,
    } for tx, movement, item, warehouse in rows]


@router.post("/inventory/pending-journals/prepare")
def prepare_pending_inventory_journals(
    company_id: str,
    payload: PendingInventoryJournalsPrepare,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create draft GL journals for previously valued movements awaiting an open period."""
    _member(db, company_id, user, write=True)
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open":
        raise HTTPException(409, "Choose an open fiscal period")
    from app.procurement.inventory_models import InventoryCostTransaction, InventoryMovement
    from app.procurement.inventory_costing import _create_inventory_draft_journal

    pending = db.scalars(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.journal_entry_id.is_(None),
        InventoryCostTransaction.accounting_status == "pending_period",
        InventoryCostTransaction.total_cost > 0,
    ).order_by(InventoryCostTransaction.created_at, InventoryCostTransaction.id).with_for_update()).all()
    created = []
    outside_period = 0
    for tx in pending:
        movement = db.scalar(select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.id == tx.movement_id,
        ).with_for_update())
        if movement is None:
            raise HTTPException(409, "A pending inventory cost record has no source movement")
        movement_date = movement.created_at.date() if movement.created_at else date.today()
        if not (period.start_date <= movement_date <= period.end_date):
            outside_period += 1
            continue
        _create_inventory_draft_journal(
            db, tx, movement, user.id, period_override=period
        )
        if tx.journal_entry_id:
            created.append(tx.journal_entry_id)
    db.commit()
    return {
        "created_count": len(created),
        "journal_entry_ids": created,
        "pending_outside_selected_period": outside_period,
        "message": "Pending inventory movements were prepared as draft journals. Review and post each journal separately.",
    }


@router.get("/entries")
def list_entries(company_id: str, status: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    stmt = select(JournalEntry).where(JournalEntry.company_id == company_id)
    if status in ("draft", "posted"):
        stmt = stmt.where(JournalEntry.status == status)
    rows = db.scalars(stmt.order_by(JournalEntry.entry_date.desc(), JournalEntry.created_at.desc()).limit(250)).all()
    return [_entry_out(db, row) for row in rows]


@router.post("/entries", status_code=201)
def create_entry(company_id: str, payload: JournalEntryCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Public manual-journal endpoint; controlled bank-transfer references are not accepted here."""
    return _create_entry(company_id, payload, user, db, allow_bank_transfer=False)


def _create_entry(company_id: str, payload: JournalEntryCreate, user: User, db: Session, *, allow_bank_transfer: bool = False, internal: bool = False):
    _member(db, company_id, user, write=True)
    _, base_currency = _company(db, company_id)
    currency = payload.currency.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise HTTPException(422, "Currency must be a three-letter ISO code")
    reference_type = (payload.reference_type or "").strip().lower()
    if reference_type in (
        "supplier_invoice", "supplier_payment", "supplier_advance",
        "supplier_advance_application", "fixed_asset_depreciation",
        "fixed_asset_disposal", "fixed_asset_impairment",
        "fixed_asset_acquisition", "ar_invoice", "ar_payment",
        "ar_credit_note", "supplier_credit_note", "reversal", "payroll_run", "expense_claim",
        "opening_balance", "opening_balance_batch", "inventory_cost",
        "year_end_close", "bank_fx_revaluation",
    ):
        raise HTTPException(422, "This journal reference type is reserved for controlled source workflows")
    if reference_type == "bank_transfer" and not allow_bank_transfer:
        raise HTTPException(422, "Bank transfer journals must be created through the controlled bank-transfer workflow")
    # Internal controlled workflows (allow_bank_transfer) legitimately use
    # their reserved namespaces; manual journals may not squat them.
    if not (allow_bank_transfer or internal) and (payload.idempotency_key or "").strip().casefold().startswith(_RESERVED_IDEMPOTENCY_PREFIXES):
        raise HTTPException(422, "The inventory_cost idempotency namespace and other system namespaces are reserved for a controlled inventory or bank FX workflow; choose a different idempotency key for a manual journal")
    rate = Decimal(payload.exchange_rate).quantize(Q8, rounding=ROUND_HALF_UP)
    if currency == base_currency and rate != Decimal("1"):
        raise HTTPException(422, "Exchange rate must equal 1 for the company base currency")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == payload.period_id
    ).with_for_update())
    if period is None:
        raise HTTPException(404, "Fiscal period not found in this company")
    if period.status != "open" or not (period.start_date <= payload.entry_date <= period.end_date):
        raise HTTPException(409, "Journal date must fall inside an open fiscal period")
    account_ids = list(dict.fromkeys(line.account_id for line in payload.lines))
    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.id.in_(account_ids),
        LedgerAccount.is_active.is_(True),
    )).all()
    account_map = {a.id: a for a in accounts}
    if len(account_map) != len(account_ids):
        raise HTTPException(422, "One or more accounts are inactive or outside this company")
    for project_id in {line.project_id for line in payload.lines}:
        validate_project_id(db, company_id, project_id)
    protected_control_accounts = {
        account_id for account_id, account in account_map.items()
        if account.system_key in ("accounts_payable", "accounts_receivable")
    }
    if any(line.account_id in protected_control_accounts for line in payload.lines):
        raise HTTPException(
            422,
            "Manual journals cannot post directly to Accounts Payable or Accounts Receivable control accounts; use the controlled supplier/customer subledger workflow.",
        )
    total_debit = Decimal("0")
    total_credit = Decimal("0")
    normalized = []
    for line in payload.lines:
        debit = Decimal(line.debit).quantize(Q4, rounding=ROUND_HALF_UP)
        credit = Decimal(line.credit).quantize(Q4, rounding=ROUND_HALF_UP)
        if (debit > 0) == (credit > 0):
            raise HTTPException(422, "Each journal line must contain either a debit or a credit, never both")
        total_debit += debit
        total_credit += credit
        normalized.append((line, debit, credit))
    if total_debit <= 0 or total_debit != total_credit:
        raise HTTPException(422, "Journal entry must have equal, non-zero debit and credit totals")
    canonical = payload.model_dump(mode="json")
    request_hash = sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if payload.idempotency_key:
        existing = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.idempotency_key == payload.idempotency_key,
        ))
        if existing:
            if existing.request_hash != request_hash:
                raise HTTPException(409, "Idempotency key was already used for a different journal entry")
            return _entry_out(db, existing)
    entry_id = str(uuid4())
    row = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{payload.entry_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=payload.entry_date, description=payload.description,
        currency=currency, base_currency=base_currency, exchange_rate=rate,
        status="draft", reference_type=reference_type or None,
        reference_id=payload.reference_id, idempotency_key=payload.idempotency_key,
        request_hash=request_hash, created_by=user.id,
    )
    db.add(row)
    base_lines = []
    base_debit_total = Decimal("0")
    base_credit_total = Decimal("0")
    for line, debit, credit in normalized:
        base_debit = (debit * rate).quantize(Q4, rounding=ROUND_HALF_UP)
        base_credit = (credit * rate).quantize(Q4, rounding=ROUND_HALF_UP)
        if (debit > 0 and base_debit <= 0) or (credit > 0 and base_credit <= 0):
            raise HTTPException(422, "Journal line is too small to represent in company base currency")
        base_debit_total += base_debit
        base_credit_total += base_credit
        base_lines.append([line, debit, credit, base_debit, base_credit])
    rounding_delta = base_debit_total - base_credit_total
    if rounding_delta:
        if abs(rounding_delta) > Q4 * len(base_lines):
            raise HTTPException(422, "Base-currency rounding difference exceeds the permitted precision")
        if rounding_delta < 0:
            target = next((item for item in reversed(base_lines) if item[1] > 0), None)
            if target is None:
                raise HTTPException(422, "Unable to balance base-currency debit rounding")
            target[3] += abs(rounding_delta)
        else:
            target = next((item for item in reversed(base_lines) if item[2] > 0), None)
            if target is None:
                raise HTTPException(422, "Unable to balance base-currency credit rounding")
            target[4] += abs(rounding_delta)
    for line, debit, credit, base_debit, base_credit in base_lines:
        db.add(JournalLine(
            company_id=company_id, entry_id=entry_id, account_id=line.account_id,
            project_id=line.project_id,
            description=line.description, debit=debit, credit=credit,
            base_debit=base_debit, base_credit=base_credit,
        ))
    try:
        db.commit()
        db.refresh(row)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Journal entry could not be saved; check the idempotency key and retry")
    return _entry_out(db, row)


def _validate_inventory_cost_journal_source(
    db: Session, *, company_id: str, journal: JournalEntry,
):
    from app.procurement.inventory_models import InventoryCostTransaction, InventoryMovement

    tx = db.scalar(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.movement_id == journal.reference_id,
    ).with_for_update())
    movement = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.id == journal.reference_id,
    ).with_for_update())
    if tx is None or movement is None:
        raise HTTPException(409, "Inventory cost journal has no matching immutable stock movement and valuation record")

    movement_date = movement.created_at.date() if movement.created_at else journal.entry_date
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == journal.period_id,
        FiscalPeriod.start_date <= movement_date,
        FiscalPeriod.end_date >= movement_date,
    ))
    if (
        journal.reference_type != "inventory_cost"
        or journal.idempotency_key != f"inventory_cost:{movement.id}"
        or tx.journal_entry_id != journal.id
        or tx.movement_id != movement.id
        or tx.company_id != company_id
        or movement.company_id != company_id
        or tx.warehouse_id != movement.warehouse_id
        or tx.item_id != movement.item_id
        or tx.movement_type != movement.movement_type
        or Decimal(str(tx.quantity)) != Decimal(str(movement.quantity))
        or journal.entry_date != movement_date
        or journal.currency != tx.currency
        or journal.base_currency != tx.currency
        or Decimal(str(journal.exchange_rate)) != Decimal("1")
        or period is None
        or journal.status not in ("draft", "posted")
        or tx.accounting_status != ("posted" if journal.status == "posted" else "draft_created")
    ):
        raise HTTPException(409, "Inventory cost journal header or source linkage does not match its valuation record")

    account_pairs = {
        "receipt": ("inventory", "accruals"),
        "issue": ("cogs", "inventory"),
        "stock_return": ("inventory", "cogs"),
        "opening_balance": ("inventory", "equity"),
        "valuation_seed": ("inventory", "equity"),
        "adjustment_in": ("inventory", "other_income"),
        "adjustment_out": ("operating_expenses", "inventory"),
    }
    pair = account_pairs.get(tx.movement_type)
    amount = Decimal(str(tx.total_cost)).quantize(Q4, rounding=ROUND_HALF_UP)
    if pair is None or amount <= 0:
        raise HTTPException(409, "This inventory movement is not eligible for a general-ledger valuation journal")
    expected_hash = sha256(
        f"inventory-cost:{movement.id}:{amount}:{pair[0]}:{pair[1]}".encode()
    ).hexdigest()
    if journal.request_hash != expected_hash:
        raise HTTPException(409, "Inventory cost journal request hash does not match the source valuation")

    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key.in_(pair),
    )).all()
    by_key = {account.system_key: account for account in accounts}
    debit_account, credit_account = by_key.get(pair[0]), by_key.get(pair[1])
    lines = list(db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id,
        JournalLine.entry_id == journal.id,
    )).all())
    debit_lines = [
        line for line in lines
        if debit_account is not None
        and line.account_id == debit_account.id
        and Decimal(str(line.debit)) == amount
        and Decimal(str(line.credit)) == 0
        and Decimal(str(line.base_debit)) == amount
        and Decimal(str(line.base_credit)) == 0
    ]
    credit_lines = [
        line for line in lines
        if credit_account is not None
        and line.account_id == credit_account.id
        and Decimal(str(line.debit)) == 0
        and Decimal(str(line.credit)) == amount
        and Decimal(str(line.base_debit)) == 0
        and Decimal(str(line.base_credit)) == amount
    ]
    if len(lines) != 2 or len(debit_lines) != 1 or len(credit_lines) != 1:
        raise HTTPException(409, "Inventory cost journal lines do not match the immutable valuation amount and accounts")


def _validate_bank_transfer_journal_source(db: Session, company_id: str, journal: JournalEntry):
    """Fail closed if a bank-transfer draft no longer matches the controlled transfer shape."""
    if not journal.reference_id or not str(journal.reference_id).strip():
        raise HTTPException(409, "A bank transfer journal must retain its transfer reference")
    if not str(journal.idempotency_key or "").startswith("bank-transfer:"):
        raise HTTPException(409, "A bank transfer journal is missing its controlled idempotency identity")
    lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id,
        JournalLine.entry_id == journal.id,
    ).with_for_update()).all()
    if len(lines) not in (2, 4) or any(line.is_base_only_valuation for line in lines):
        raise HTTPException(409, "A bank transfer journal must contain exactly two bank lines and an optional fee pair")
    for line in lines:
        debit, credit = Decimal(str(line.debit or 0)), Decimal(str(line.credit or 0))
        if debit < 0 or credit < 0 or (debit > 0 and credit > 0) or (debit == 0 and credit == 0):
            raise HTTPException(409, "A bank transfer journal contains an invalid debit/credit line")

    account_ids = {line.account_id for line in lines}
    bank_accounts = db.scalars(select(BankAccount).where(
        BankAccount.company_id == company_id,
        BankAccount.ledger_account_id.in_(account_ids),
    ).with_for_update()).all()
    bank_by_ledger = {item.ledger_account_id: item for item in bank_accounts}
    if len(bank_by_ledger) != 2 or len(bank_accounts) != 2:
        raise HTTPException(409, "A bank transfer must reference exactly two distinct bank accounts owned by this company")
    if any(item.currency != journal.currency for item in bank_accounts):
        raise HTTPException(409, "A bank transfer journal currency must match both linked bank accounts")

    bank_debits = []
    bank_credits = []
    non_bank_lines = []
    for line in lines:
        if line.account_id in bank_by_ledger:
            if Decimal(str(line.debit or 0)) > 0:
                bank_debits.append(line)
            else:
                bank_credits.append(line)
        else:
            non_bank_lines.append(line)
    if len(bank_debits) != 1 or len(bank_credits) != (1 if len(lines) == 2 else 2):
        raise HTTPException(409, "A bank transfer must debit one destination bank and credit one source bank")
    destination_line = bank_debits[0]
    destination_amount = Decimal(str(destination_line.debit))
    if destination_amount <= 0 or any(line.account_id == destination_line.account_id for line in bank_credits):
        raise HTTPException(409, "A bank transfer must debit one destination bank and credit one source bank distinct from the destination")
    if len(lines) == 2:
        source_amount = Decimal(str(bank_credits[0].credit))
        if source_amount != destination_amount or non_bank_lines:
            raise HTTPException(409, "A fee-free bank transfer must contain equal source-bank credit and destination-bank debit only")
    else:
        if len(non_bank_lines) != 1 or bank_credits[0].account_id != bank_credits[1].account_id:
            raise HTTPException(409, "A fee-bearing bank transfer must credit one source bank and debit one distinct destination bank")
        fee_debit = non_bank_lines[0]
        fee = Decimal(str(fee_debit.debit))
        source_credit_amounts = sorted(Decimal(str(line.credit)) for line in bank_credits)
        if (fee <= 0 or Decimal(str(fee_debit.credit)) != 0
                or fee_debit.account_id in bank_by_ledger
                or source_credit_amounts != sorted((destination_amount, fee))):
            raise HTTPException(409, "A fee-bearing transfer must separately credit the source bank for the transfer amount and fee, with one matching expense debit")
        fee_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.id == fee_debit.account_id,
            LedgerAccount.account_type == "expense",
        ))
        if fee_account is None:
            raise HTTPException(409, "A bank transfer fee must use an expense account owned by this company")


@router.post("/entries/{entry_id}/post")
def post_entry(company_id: str, entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id, JournalEntry.id == entry_id
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Journal entry not found")
    if row.reference_type == "reversal" and row.reference_id:
        _assert_reversal_not_locked_by_reconciled_bank_statement(
            db, company_id, row.reference_id,
        )
    if row.reference_type == "inventory_cost":
        _validate_inventory_cost_journal_source(
            db, company_id=company_id, journal=row,
        )
    if row.reference_type == "bank_transfer":
        _validate_bank_transfer_journal_source(db, company_id=company_id, journal=row)
    if row.status == "posted":
        if row.reference_type == "supplier_payment":
            payment = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == row.reference_id,
            ))
            if payment is not None:
                if payment.status != "posted" or payment.journal_entry_id != row.id:
                    raise HTTPException(409, "Posted supplier payment journal and payment record have inconsistent lifecycle states")
            else:
                # Preserve the legacy installment-based payment workflow, but
                # never treat an unknown or foreign-company reference as valid.
                legacy_installment = db.scalar(select(AccountsInstallment.id).join(
                    AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id,
                ).where(
                    AccountsInvoice.company_id == company_id,
                    AccountsInstallment.id == row.reference_id,
                ))
                if legacy_installment is None:
                    raise HTTPException(409, "Posted supplier payment journal has no source payment or company-owned installment")
        elif row.reference_type == "reversal":
            original = db.scalar(select(JournalEntry).where(
                JournalEntry.id == row.reference_id,
                JournalEntry.company_id == company_id,
            ))
            if original is None or original.status != "posted":
                raise HTTPException(409, "Posted reversal journal has no posted original entry in this company")
            if original.reference_type == "supplier_payment":
                payment = db.scalar(select(AccountsInstallmentPayment).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.id == original.reference_id,
                ))
                if payment is not None:
                    if payment.status != "reversed" or payment.reversal_entry_id != row.id:
                        raise HTTPException(409, "Posted supplier payment reversal and payment record have inconsistent lifecycle states")
                else:
                    legacy_installment = db.scalar(select(AccountsInstallment.id).join(
                        AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id,
                    ).where(
                        AccountsInvoice.company_id == company_id,
                        AccountsInstallment.id == original.reference_id,
                    ))
                    if legacy_installment is None:
                        raise HTTPException(409, "Posted supplier payment reversal has no source payment or company-owned installment")
        return _entry_out(db, row)
    # AP/AR control balances must only move through their subledger workflows.
    # Reversals remain allowed so legacy/manual postings can be corrected.
    if row.reference_type not in ("supplier_invoice", "supplier_payment", "supplier_advance_application", "ar_invoice", "ar_payment", "ar_credit_note", "reversal"):
        control_account_line = db.scalar(
            select(JournalLine.id)
            .join(LedgerAccount, LedgerAccount.id == JournalLine.account_id)
            .where(
                JournalLine.company_id == company_id,
                JournalLine.entry_id == row.id,
                LedgerAccount.company_id == company_id,
                LedgerAccount.system_key.in_(("accounts_payable", "accounts_receivable")),
            )
            .limit(1)
        )
        if control_account_line is not None:
            raise HTTPException(
                409,
                "This journal cannot post directly to Accounts Payable or Accounts Receivable control accounts; use the controlled subledger workflow or reverse a legacy posting.",
            )
    # Currency is a permanent property of the linked GL ledger. Deactivating
    # a bank account must not disable this invariant for historical postings.
    bank_account_ids = db.scalars(select(BankAccount).where(
        BankAccount.company_id == company_id,
    ).with_for_update()).all()
    if bank_account_ids:
        bank_by_ledger = {item.ledger_account_id: item for item in bank_account_ids}
        linked_bank_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == row.id,
            JournalLine.account_id.in_(list(bank_by_ledger.keys())),
        )).all()
        for journal_line in linked_bank_lines:
            bank_account = bank_by_ledger[journal_line.account_id]
            if row.currency != bank_account.currency:
                raise HTTPException(
                    422,
                    f"Journal currency {row.currency} does not match linked bank account currency {bank_account.currency}; use a dedicated bank ledger account for each currency",
                )
    if row.reference_type != "year_end_close":
        active_close_reversal = aliased(JournalEntry)
        pending_closes = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "year_end_close",
            JournalEntry.status.in_(("draft", "posted")),
            ~select(active_close_reversal.id).where(
                active_close_reversal.company_id == company_id,
                active_close_reversal.reference_type == "reversal",
                active_close_reversal.reference_id == JournalEntry.id,
                active_close_reversal.status == "posted",
            ).exists(),
        )).all()
        for close in pending_closes:
            try:
                close_start, close_end = (date.fromisoformat(value) for value in close.reference_id.split(":", 1))
            except (AttributeError, TypeError, ValueError):
                continue
            if close_start <= row.entry_date <= close_end:
                raise HTTPException(409, "A year-end closing journal is already prepared or posted for this date range; remove the draft close or use a controlled prior-period reopening before posting more entries")
    if row.reference_type == "supplier_invoice":
        source_invoice = db.scalar(select(AccountsInvoice).where(
            AccountsInvoice.company_id == company_id,
            AccountsInvoice.id == row.reference_id,
        ).with_for_update())
        if source_invoice is None or source_invoice.status != "approved":
            raise HTTPException(409, "The source supplier invoice is no longer approved")
        from app.procurement.inventory_models import (
            InventoryInvoiceCostSettlement, InventoryCostTransaction,
        )
        settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
            InventoryInvoiceCostSettlement.company_id == company_id,
            InventoryInvoiceCostSettlement.journal_entry_id == row.id,
            InventoryInvoiceCostSettlement.is_reversed.is_(False),
        ).with_for_update()).all()
        for settlement in settlements:
            if not settlement.receipt_cost_allocations:
                raise HTTPException(409, "This invoice has a legacy GRNI settlement without receipt-level audit details; reconcile it before posting")
            for allocation in settlement.receipt_cost_allocations:
                cost_tx = db.scalar(select(InventoryCostTransaction).where(
                    InventoryCostTransaction.company_id == company_id,
                    InventoryCostTransaction.id == allocation["cost_transaction_id"],
                ).with_for_update())
                if (
                    cost_tx is None
                    or not cost_tx.journal_entry_id
                    or cost_tx.accounting_status != "posted"
                ):
                    raise HTTPException(409, "A received inventory cost journal is missing or not posted; do not post this supplier invoice")
                receipt_journal = db.scalar(select(JournalEntry).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.id == cost_tx.journal_entry_id,
                ).with_for_update())
                if receipt_journal is None or receipt_journal.status != "posted":
                    raise HTTPException(409, "Post the linked inventory receipt journals before posting this supplier invoice")
                receipt_reversal = db.scalar(select(JournalEntry.id).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.reference_type == "reversal",
                    JournalEntry.reference_id == receipt_journal.id,
                    JournalEntry.status == "posted",
                ).limit(1))
                if receipt_reversal:
                    raise HTTPException(409, "A linked inventory receipt journal has been reversed; reconcile GRNI before posting this supplier invoice")
    elif row.reference_type == "supplier_payment":
        payment_probe = db.scalar(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.id == row.reference_id,
        ))
        if payment_probe is not None:
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id,
                AccountsInvoice.id == payment_probe.invoice_id,
            ).with_for_update())
            source_installment = db.scalar(select(AccountsInstallment).where(
                AccountsInstallment.invoice_id == payment_probe.invoice_id,
                AccountsInstallment.id == payment_probe.installment_id,
            ).with_for_update())
            source_payment = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == payment_probe.id,
            ).with_for_update())
            if (source_invoice is None or source_invoice.status != "approved" or source_installment is None
                    or source_payment is None or source_payment.status != "draft_journal"
                    or source_payment.currency != source_invoice.currency
                    or source_payment.journal_entry_id != row.id):
                raise HTTPException(409, "The supplier payment record changed or is no longer linked to this draft journal")
            if (row.currency != source_payment.currency or row.entry_date != source_payment.payment_date
                    or Decimal(str(row.exchange_rate)).quantize(Decimal("0.00000001"))
                    != Decimal(str(source_payment.exchange_rate)).quantize(Decimal("0.00000001"))):
                raise HTTPException(409, "The supplier payment currency, date or exchange rate differs from its immutable payment record")
            payment_lines = db.scalars(select(JournalLine).where(
                JournalLine.company_id == company_id, JournalLine.entry_id == row.id,
                JournalLine.is_base_only_valuation.is_(False),
            )).all()
            payment_accounts = db.scalars(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id,
                LedgerAccount.id.in_([line.account_id for line in payment_lines]),
            )).all()
            payment_account_map = {account.id: account for account in payment_accounts}
            ap_lines = [line for line in payment_lines
                if payment_account_map.get(line.account_id) is not None
                and payment_account_map[line.account_id].system_key == "accounts_payable"]
            cash_lines = [line for line in payment_lines if line.account_id == source_payment.cash_account_id]
            ap_debit = sum((Decimal(str(line.debit)) for line in ap_lines), Decimal("0"))
            ap_base_debit = sum((Decimal(str(line.base_debit)) for line in ap_lines), Decimal("0"))
            cash_credit = sum((Decimal(str(line.credit)) for line in cash_lines), Decimal("0"))
            cash_base_credit = sum((Decimal(str(line.base_credit)) for line in cash_lines), Decimal("0"))
            expected_amount = Decimal(str(source_payment.amount)).quantize(Decimal("0.0001"))
            expected_cash_base = (expected_amount * Decimal(str(source_payment.exchange_rate))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            expected_carrying_base = Decimal(str(source_payment.carrying_base_amount or 0)).quantize(Decimal("0.0001"))
            invoice_rate_journal = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "supplier_invoice",
                JournalEntry.reference_id == source_invoice.id,
                JournalEntry.status == "posted",
            ))
            ap_account_model = payment_account_map.get(ap_lines[0].account_id) if len(ap_lines) == 1 else None
            cash_account_model = payment_account_map.get(source_payment.cash_account_id)
            bank_account_model = db.scalar(select(BankAccount).where(BankAccount.id == source_payment.bank_account_id, BankAccount.company_id == company_id)) if source_payment.bank_account_id else None
            bank_link_invalid = (
                ap_account_model is None
                or ap_account_model.account_type != "liability"
                or ap_account_model.normal_balance != "credit"
                or cash_account_model is None
                or cash_account_model.system_key not in ("cash", "bank")
                or cash_account_model.account_type != "asset"
                or cash_account_model.normal_balance != "debit"
                or (cash_account_model.system_key == "bank" and (
                    bank_account_model is None or source_payment.bank_account_id is None
                    or bank_account_model.company_id != company_id
                    or bank_account_model.ledger_account_id != source_payment.cash_account_id
                    or bank_account_model.currency != row.currency
                    or bank_account_model.status != "active"
                ))
                or (cash_account_model is not None and cash_account_model.system_key == "cash" and source_payment.bank_account_id is not None)
            )
            if (
                len(payment_lines) != 2 or len(ap_lines) != 1 or len(cash_lines) != 1
                or ap_debit != expected_amount or cash_credit != expected_amount
                or ap_base_debit != expected_carrying_base or cash_base_credit != expected_cash_base
                or source_payment.cash_account_id is None or expected_carrying_base <= 0
                or bank_link_invalid
                or invoice_rate_journal is None or row.base_currency != invoice_rate_journal.base_currency
            ):
                raise HTTPException(409, "The supplier payment journal no longer matches its recorded amount, carrying value, currency and cash account")
        else:
            source_installment = db.scalar(select(AccountsInstallment).join(
                AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id
            ).where(AccountsInvoice.company_id == company_id, AccountsInstallment.id == row.reference_id).with_for_update())
            if source_installment is None or source_installment.status not in ("payment_pending_ledger", "paid"):
                raise HTTPException(409, "The source installment has no external payment awaiting ledger posting")
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id, AccountsInvoice.id == source_installment.invoice_id,
            ).with_for_update())
            if source_invoice is None or source_invoice.status != "approved":
                raise HTTPException(409, "The source supplier invoice is no longer approved")
        # Do not take the invoice-journal lock after the payment-journal and
        # invoice locks: payment recording takes the invoice-journal lock first.
        # The active payment reservation itself prevents invoice reversal.
        posted_invoice_journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id, JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id == source_invoice.id, JournalEntry.status == "posted",
        ))
        if posted_invoice_journal is None:
            raise HTTPException(409, "The supplier invoice journal must remain posted before payment posting")
        reversed_invoice = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id, JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == posted_invoice_journal.id, JournalEntry.status == "posted",
        ))
        if reversed_invoice:
            raise HTTPException(409, "The supplier invoice journal has been reversed")
    elif row.reference_type in ("supplier_advance",
                                "supplier_advance_application",
                                "fixed_asset_depreciation",
                                "fixed_asset_disposal",
                                "fixed_asset_impairment",
                                "fixed_asset_acquisition"):
        # Enterprise batch 5 subledger guards: a cancelled advance, a
        # reversed application or a disposed asset must not let its
        # stale draft journal post afterwards.
        from app.procurement.finance_models import (
            FixedAsset, FixedAssetDepreciationRun, SupplierAdvance,
            SupplierAdvanceApplication)
        if row.reference_type == "supplier_advance":
            advance = db.scalar(select(SupplierAdvance).where(
                SupplierAdvance.company_id == company_id,
                SupplierAdvance.id == row.reference_id).with_for_update())
            if advance is None or advance.status == "cancelled" \
                    or advance.journal_entry_id != row.id:
                raise HTTPException(409, "The supplier advance is cancelled or no longer linked to this journal")
        elif row.reference_type == "supplier_advance_application":
            applications = db.scalars(
                select(SupplierAdvanceApplication).where(
                    SupplierAdvanceApplication.company_id == company_id,
                    SupplierAdvanceApplication.journal_entry_id == row.id,
                ).with_for_update()).all()
            if not applications or any(
                    a.status != "applied" for a in applications):
                raise HTTPException(409, "The advance application was reversed; its journal cannot post")
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id,
                AccountsInvoice.id == applications[0].invoice_id,
            ).with_for_update())
            if source_invoice is None or source_invoice.status != "approved":
                raise HTTPException(409, "The supplier invoice is no longer approved for advance application")
        elif row.reference_type == "fixed_asset_depreciation":
            run = db.scalar(select(FixedAssetDepreciationRun).where(
                FixedAssetDepreciationRun.company_id == company_id,
                FixedAssetDepreciationRun.journal_entry_id == row.id,
            ).with_for_update())
            if run is None or run.status != "prepared":
                raise HTTPException(409, "The depreciation run is missing or reversed")
        else:
            asset = db.scalar(select(FixedAsset).where(
                FixedAsset.company_id == company_id,
                FixedAsset.id == row.reference_id).with_for_update())
            if asset is None:
                raise HTTPException(409, "The fixed asset source is missing")
            if row.reference_type == "fixed_asset_disposal" and (
                    asset.disposal_journal_entry_id != row.id
                    or asset.status not in ("disposed", "sold")):
                raise HTTPException(409, "The asset disposal is no longer linked to this journal")
    elif row.reference_type == "ar_invoice":
        from app.procurement.ar_models import ARInvoice
        source_invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == row.reference_id
        ).with_for_update())
        if source_invoice is None or source_invoice.status != "pending_post" or source_invoice.journal_entry_id != row.id:
            raise HTTPException(409, "The source sales invoice is no longer awaiting this journal")
    elif row.reference_type == "ar_credit_note":
        from app.procurement.ar_models import ARCreditNote, ARInvoice
        source_credit_note = db.scalar(select(ARCreditNote).where(ARCreditNote.company_id == company_id, ARCreditNote.id == row.reference_id).with_for_update())
        if (source_credit_note is None or source_credit_note.status != "pending_post"
                or source_credit_note.journal_entry_id != row.id
                or source_credit_note.approved_by is None
                or source_credit_note.approved_by == source_credit_note.created_by):
            raise HTTPException(409, "The source sales credit note is not independently approved for this journal")
        source_invoice = db.scalar(select(ARInvoice).where(ARInvoice.company_id == company_id, ARInvoice.id == source_credit_note.invoice_id).with_for_update())
        invoice_journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == (source_invoice.journal_entry_id if source_invoice else "__missing__"),
            JournalEntry.reference_type == "ar_invoice",
            JournalEntry.status == "posted",
        ))
        invoice_reversal = db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == (invoice_journal.id if invoice_journal else "__missing__"),
            JournalEntry.status == "posted",
        )) if invoice_journal else None
        if (source_invoice is None or source_invoice.status != "posted"
                or source_invoice.customer_id != source_credit_note.customer_id
                or source_invoice.currency != source_credit_note.currency
                or source_invoice.exchange_rate != source_credit_note.exchange_rate
                or invoice_journal is None or invoice_reversal is not None
                or invoice_journal.currency != source_invoice.currency
                or invoice_journal.exchange_rate != source_invoice.exchange_rate
                or row.currency != source_credit_note.currency
                or row.base_currency != invoice_journal.base_currency
                or row.exchange_rate != source_credit_note.exchange_rate
                or row.entry_date != source_credit_note.credit_note_date):
            raise HTTPException(409, "The original posted sales invoice no longer matches this credit note or its base-currency carrying value")
        from app.procurement.ar_models import ARCreditNoteLine, ARInvoiceLine
        if source_credit_note.reason != "sales_return":
            raise HTTPException(409, "Only supported quantity-based sales-return credit notes can be posted")
        credit_lines = db.scalars(select(ARCreditNoteLine).where(
            ARCreditNoteLine.company_id == company_id,
            ARCreditNoteLine.credit_note_id == source_credit_note.id,
        )).all()
        if not credit_lines:
            raise HTTPException(409, "A sales credit note must contain at least one immutable source line")
        original_lines = db.scalars(select(ARInvoiceLine).where(
            ARInvoiceLine.company_id == company_id,
            ARInvoiceLine.invoice_id == source_invoice.id,
        ).with_for_update()).all()
        original_by_id = {line.id: line for line in original_lines}
        other_notes = db.scalars(select(ARCreditNote).where(
            ARCreditNote.company_id == company_id,
            ARCreditNote.invoice_id == source_invoice.id,
            ARCreditNote.id != source_credit_note.id,
            ARCreditNote.status.in_(("draft", "pending_post", "posted")),
        ).with_for_update()).all()
        other_note_ids = [note.id for note in other_notes]
        prior_lines = db.scalars(select(ARCreditNoteLine).where(
            ARCreditNoteLine.company_id == company_id,
            ARCreditNoteLine.credit_note_id.in_(other_note_ids or ["__none__"]),
        )).all()
        prior_credit_total = sum((Decimal(str(note.total_amount)) for note in other_notes), Decimal("0"))
        from app.procurement.ar_models import ARPayment, ARPaymentAllocation
        pending_receipts = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(ARPaymentAllocation.amount), 0)
        ).join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id).where(
            ARPaymentAllocation.company_id == company_id,
            ARPaymentAllocation.invoice_id == source_invoice.id,
            ARPayment.status == "pending_post",
        )) or 0))
        receipt_journal = aliased(JournalEntry)
        receipt_reversal = aliased(JournalEntry)
        receipt_reversal_exists = select(receipt_reversal.id).where(
            receipt_reversal.company_id == company_id,
            receipt_reversal.reference_type == "reversal",
            receipt_reversal.reference_id == receipt_journal.id,
            receipt_reversal.status == "posted",
        )
        posted_receipts = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(ARPaymentAllocation.amount), 0)
        ).join(ARPayment, ARPayment.id == ARPaymentAllocation.payment_id).join(
            receipt_journal, receipt_journal.id == ARPayment.journal_entry_id
        ).where(
            ARPaymentAllocation.company_id == company_id,
            ARPaymentAllocation.invoice_id == source_invoice.id,
            ARPayment.status == "posted",
            receipt_journal.company_id == company_id,
            receipt_journal.reference_type == "ar_payment",
            receipt_journal.status == "posted",
            ~receipt_reversal_exists.exists(),
        )) or 0))
        if (prior_credit_total + Decimal(str(source_credit_note.total_amount))
                + pending_receipts + posted_receipts > Decimal(str(source_invoice.total_amount))):
            raise HTTPException(409, "Credit note posting would over-credit the invoice after valid receipts and other credit notes")
        prior_by_source = {}
        for prior in prior_lines:
            totals = prior_by_source.setdefault(prior.invoice_line_id, {
                "quantity": Decimal("0"), "subtotal": Decimal("0"),
                "tax": Decimal("0"), "discount": Decimal("0"),
            })
            totals["quantity"] += Decimal(str(prior.quantity))
            totals["subtotal"] += Decimal(str(prior.taxable_base))
            totals["tax"] += Decimal(str(prior.tax_amount))
            totals["discount"] += Decimal(str(prior.discount_amount))
        for credit_line in credit_lines:
            original = original_by_id.get(credit_line.invoice_line_id)
            if original is None:
                raise HTTPException(409, "A credit-note line is not linked to a line of the original invoice")
            prior = prior_by_source.get(original.id, {
                "quantity": Decimal("0"), "subtotal": Decimal("0"),
                "tax": Decimal("0"), "discount": Decimal("0"),
            })
            original_subtotal = Decimal(str(
                original.taxable_base if original.taxable_base is not None
                else Decimal(str(original.line_total)) - Decimal(str(original.tax_amount))
            ))
            if (credit_line.description != original.description
                    or credit_line.unit != original.unit
                    or Decimal(str(credit_line.unit_price)) != Decimal(str(original.unit_price))
                    or credit_line.tax_code_id != original.tax_code_id
                    or credit_line.tax_rule_version_id != original.tax_rule_version_id
                    or credit_line.tax_account_id_snapshot != original.tax_account_id_snapshot
                    or credit_line.tax_treatment != original.tax_treatment
                    or (original.tax_rate is None) != (credit_line.tax_rate is None)
                    or (original.tax_rate is not None and Decimal(str(credit_line.tax_rate)) != Decimal(str(original.tax_rate)))):
                raise HTTPException(409, "A credit-note line no longer matches its immutable original invoice snapshot")
            if (Decimal(str(credit_line.quantity)) + prior["quantity"] > Decimal(str(original.quantity))
                    or Decimal(str(credit_line.taxable_base)) + prior["subtotal"] > original_subtotal
                    or Decimal(str(credit_line.tax_amount)) + prior["tax"] > Decimal(str(original.tax_amount))
                    or Decimal(str(credit_line.discount_amount)) + prior["discount"] > Decimal(str(original.discount_amount or 0))):
                raise HTTPException(409, "Credit-note quantity or value exceeds the original invoice line's remaining credit capacity")
            if (Decimal(str(credit_line.line_total)) != Decimal(str(credit_line.taxable_base)) + Decimal(str(credit_line.tax_amount))
                    or (credit_line.tax_treatment in ("reverse_charge", "withholding") and Decimal(str(credit_line.tax_amount)) > 0)):
                raise HTTPException(409, "Credit-note line totals or tax treatment are not supported")
            try:
                trace = json.loads(credit_line.tax_snapshot_json or "{}")
            except (TypeError, ValueError):
                raise HTTPException(409, "Credit-note tax calculation trace is invalid")
            if not isinstance(trace, dict):
                raise HTTPException(409, "Credit-note tax calculation trace must be a structured object")
            try:
                trace_base = Decimal(str(trace.get("credit_taxable_base", "-1")))
                trace_tax = Decimal(str(trace.get("credit_tax_amount", "-1")))
                trace_discount = Decimal(str(trace.get("credit_discount_amount", "-1")))
                trace_quantity = Decimal(str(trace.get("credited_quantity", "-1")))
            except (InvalidOperation, TypeError, ValueError):
                raise HTTPException(409, "Credit-note tax calculation trace contains invalid numeric values")
            if (trace.get("source_invoice_line_id") != original.id
                    or trace.get("original_tax_snapshot_json") != original.tax_snapshot_json
                    or trace_base != Decimal(str(credit_line.taxable_base))
                    or trace_tax != Decimal(str(credit_line.tax_amount))
                    or trace_discount != Decimal(str(credit_line.discount_amount))
                    or trace_quantity != Decimal(str(credit_line.quantity))
                    or trace.get("rounding") != "Q4 half-up; final remaining quantity receives exact residual"):
                raise HTTPException(409, "Credit-note tax calculation trace does not match the source line values")
        if (sum((Decimal(str(x.taxable_base)) for x in credit_lines), Decimal("0")) != Decimal(str(source_credit_note.subtotal))
                or sum((Decimal(str(x.tax_amount)) for x in credit_lines), Decimal("0")) != Decimal(str(source_credit_note.tax_amount))
                or Decimal(str(source_credit_note.subtotal)) + Decimal(str(source_credit_note.tax_amount)) != Decimal(str(source_credit_note.total_amount))):
            raise HTTPException(409, "Credit-note header totals do not reconcile to its immutable source lines")
        expected = {}
        sales_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "sales"
        ))
        ar_account = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id, LedgerAccount.system_key == "accounts_receivable"
        ))
        if (sales_account is None or sales_account.account_type != "revenue" or sales_account.normal_balance != "credit"
                or ar_account is None or ar_account.account_type != "asset" or ar_account.normal_balance != "debit"):
            raise HTTPException(409, "Valid Sales revenue and Accounts Receivable asset control accounts must be configured")
        expected[sales_account.id] = (Decimal(str(source_credit_note.subtotal)), Decimal("0"))
        expected[ar_account.id] = (Decimal("0"), Decimal(str(source_credit_note.total_amount)))
        tax_groups = {}
        for credit_line in credit_lines:
            amount = Decimal(str(credit_line.tax_amount))
            if amount <= 0:
                continue
            if credit_line.tax_code_id:
                tax_account_id = credit_line.tax_account_id_snapshot
                if not tax_account_id:
                    raise HTTPException(409, "A configured-tax credit line has no historical output-tax account snapshot")
            else:
                tax_account_id = db.scalar(select(LedgerAccount.id).where(
                    LedgerAccount.company_id == company_id, LedgerAccount.system_key == "tax_payable"
                ))
                if not tax_account_id:
                    raise HTTPException(409, "The manual output-tax control account is not configured")
            tax_account = db.scalar(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id,
                LedgerAccount.id == tax_account_id,
                LedgerAccount.account_type == "liability",
                LedgerAccount.normal_balance == "credit",
                LedgerAccount.is_active.is_(True),
            ))
            if tax_account is None:
                raise HTTPException(409, "A credit-note output-tax account is not an active credit-normal liability")
            tax_groups[tax_account_id] = tax_groups.get(tax_account_id, Decimal("0")) + amount
        for account_id, amount in tax_groups.items():
            prior = expected.get(account_id, (Decimal("0"), Decimal("0")))
            expected[account_id] = (prior[0] + amount, prior[1])
        posted_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id, JournalLine.entry_id == row.id
        )).all()
        actual = {}
        for journal_line in posted_lines:
            if journal_line.is_base_only_valuation:
                raise HTTPException(409, "A sales credit-note journal cannot contain base-only valuation lines")
            prior = actual.get(journal_line.account_id, (Decimal("0"), Decimal("0")))
            actual[journal_line.account_id] = (
                prior[0] + Decimal(str(journal_line.debit)),
                prior[1] + Decimal(str(journal_line.credit)),
            )
        expected = {key: value for key, value in expected.items() if value != (Decimal("0"), Decimal("0"))}
        actual = {key: value for key, value in actual.items() if value != (Decimal("0"), Decimal("0"))}
        if actual != expected:
            raise HTTPException(409, "The draft credit-note journal no longer matches its approved source amounts and control accounts")
    elif row.reference_type == "ar_payment":
        from app.procurement.ar_models import ARPayment, ARInvoice, ARPaymentAllocation
        source_payment = db.scalar(select(ARPayment).where(
            ARPayment.company_id == company_id, ARPayment.id == row.reference_id
        ).with_for_update())
        if source_payment is None or source_payment.status != "pending_post" or source_payment.journal_entry_id != row.id:
            raise HTTPException(409, "The source customer receipt is no longer awaiting this journal")
        allocations = db.scalars(select(ARPaymentAllocation).where(
            ARPaymentAllocation.company_id == company_id,
            ARPaymentAllocation.payment_id == source_payment.id,
        )).all()
        for allocation in allocations:
            source_invoice = db.scalar(select(ARInvoice).where(
                ARInvoice.company_id == company_id, ARInvoice.id == allocation.invoice_id
            ).with_for_update())
            if source_invoice is None or source_invoice.status != "posted":
                raise HTTPException(409, "A customer receipt can only be posted against posted sales invoices")
    elif row.reference_type == "opening_balance_batch":
        from app.procurement.opening_balance_models import OpeningBalanceBatch
        source = db.scalar(select(OpeningBalanceBatch).where(
            OpeningBalanceBatch.company_id == company_id, OpeningBalanceBatch.id == row.reference_id
        ).with_for_update())
        if source is None or source.status != "pending_post" or source.journal_entry_id != row.id:
            raise HTTPException(409, "The opening balance batch is not approved for this journal")
    elif row.reference_type == "payroll_run":
        from app.procurement.payroll_models import PayrollRun
        source = db.scalar(select(PayrollRun).where(
            PayrollRun.company_id == company_id, PayrollRun.id == row.reference_id
        ).with_for_update())
        if source is None or source.status != "pending_post" or source.journal_entry_id != row.id:
            raise HTTPException(409, "The payroll run is not approved for this journal")
    elif row.reference_type == "expense_claim":
        from app.procurement.payroll_models import ExpenseClaim
        source = db.scalar(select(ExpenseClaim).where(
            ExpenseClaim.company_id == company_id, ExpenseClaim.id == row.reference_id
        ).with_for_update())
        if source is None or source.status != "pending_post" or source.journal_entry_id != row.id:
            raise HTTPException(409, "The expense claim is not approved for this journal")
    elif row.reference_type == "reversal":
        original_for_ar = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == row.reference_id,
        ))
        if original_for_ar and original_for_ar.reference_type in ("ar_invoice", "ar_credit_note"):
            raise HTTPException(409, "Use the controlled Accounts Receivable correction workflow; direct GL reversal would desynchronize the customer subledger")
        original_entry = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == row.reference_id,
            JournalEntry.status == "posted",
        ).with_for_update())
        if original_entry is None:
            raise HTTPException(409, "The original journal must remain posted before its reversal can be posted")
        original_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == original_entry.id,
        ).with_for_update()).all()
        reversal_lines = db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id == row.id,
        ).with_for_update()).all()
        expected_reversal = sorted((
            line.account_id,
            Decimal(str(line.credit)), Decimal(str(line.debit)),
            Decimal(str(line.base_credit)), Decimal(str(line.base_debit)),
            bool(line.is_base_only_valuation),
        ) for line in original_lines)
        actual_reversal = sorted((
            line.account_id,
            Decimal(str(line.debit)), Decimal(str(line.credit)),
            Decimal(str(line.base_debit)), Decimal(str(line.base_credit)),
            bool(line.is_base_only_valuation),
        ) for line in reversal_lines)
        if not original_lines or actual_reversal != expected_reversal:
            raise HTTPException(409, "Reversal lines must exactly and completely invert the original posted journal")
        another_reversal = db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == original_entry.id,
            JournalEntry.status == "posted",
            JournalEntry.id != row.id,
        ))
        if another_reversal:
            raise HTTPException(409, "The original journal already has a posted reversal")
        if original_entry.reference_type == "supplier_invoice":
            from app.procurement.inventory_models import (
                InventoryCostAdjustment, InventoryWACReplayAdjustment,
            )
            capitalized_tax = db.scalar(select(InventoryCostAdjustment.id).where(
                InventoryCostAdjustment.company_id == company_id,
                InventoryCostAdjustment.journal_entry_id == original_entry.id,
            ).limit(1))
            replayed_tax = db.scalar(select(InventoryWACReplayAdjustment.id).where(
                InventoryWACReplayAdjustment.company_id == company_id,
                InventoryWACReplayAdjustment.journal_entry_id == original_entry.id,
            ).limit(1))
            if capitalized_tax or replayed_tax:
                raise HTTPException(
                    409,
                    "This supplier invoice capitalized nonrecoverable tax into inventory through a moving-average adjustment or historical WAC replay. Use the controlled inventory-cost correction workflow before reversing the invoice journal.",
                )
            payment_entries = db.scalars(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "supplier_payment",
                JournalEntry.reference_id.in_(
                    select(AccountsInstallment.id).where(
                        AccountsInstallment.invoice_id == original_entry.reference_id
                    )
                ),
                JournalEntry.status == "posted",
            )).all()
            for payment_entry in payment_entries:
                payment_reversal = db.scalar(select(JournalEntry.id).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.reference_type == "reversal",
                    JournalEntry.reference_id == payment_entry.id,
                    JournalEntry.status == "posted",
                ))
                if payment_reversal is None:
                    raise HTTPException(409, "Reverse all posted supplier payment journals before reversing the invoice")
            from app.procurement.inventory_models import InventoryInvoiceCostSettlement
            linked_settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
                InventoryInvoiceCostSettlement.company_id == company_id,
                InventoryInvoiceCostSettlement.journal_entry_id == original_entry.id,
                InventoryInvoiceCostSettlement.is_reversed.is_(False),
            ).with_for_update()).all()
            for settlement in linked_settlements:
                settlement.is_reversed = True
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == row.period_id
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= row.entry_date <= period.end_date):
        raise HTTPException(409, "The fiscal period is closed or invalid")
    lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id, JournalLine.entry_id == row.id
    ).with_for_update()).all()
    if len(lines) < 2:
        raise HTTPException(422, "A journal entry requires at least two lines")
    debit = sum((Decimal(str(x.debit)) for x in lines), Decimal("0"))
    credit = sum((Decimal(str(x.credit)) for x in lines), Decimal("0"))
    base_debit = sum((Decimal(str(x.base_debit)) for x in lines), Decimal("0"))
    base_credit = sum((Decimal(str(x.base_credit)) for x in lines), Decimal("0"))
    base_only_flags = {bool(x.is_base_only_valuation) for x in lines}
    if len(base_only_flags) > 1:
        # Realized FX is the sole permitted mixed journal: two ordinary
        # transaction-currency lines plus one base-only gain/loss line.
        if row.reference_type == "reversal":
            original = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id, JournalEntry.id == row.reference_id
            ).with_for_update())
            if original is None or original.status != "posted" or original.reference_type not in ("supplier_payment", "ar_payment"):
                raise HTTPException(422, "Mixed-mode reversals are reserved for posted realized-FX supplier or customer settlements")
            original_lines = db.scalars(select(JournalLine).where(
                JournalLine.company_id == company_id, JournalLine.entry_id == original.id
            )).all()
            expected = {
                (x.account_id, Decimal(str(x.credit)), Decimal(str(x.debit)),
                 Decimal(str(x.base_credit)), Decimal(str(x.base_debit)), bool(x.is_base_only_valuation))
                for x in original_lines
            }
            actual = {
                (x.account_id, Decimal(str(x.debit)), Decimal(str(x.credit)),
                 Decimal(str(x.base_debit)), Decimal(str(x.base_credit)), bool(x.is_base_only_valuation))
                for x in lines
            }
            if expected != actual:
                raise HTTPException(422, "Realized-FX reversal lines must exactly reverse the original supplier payment")
        elif row.reference_type in ("supplier_payment", "ar_payment"):
            base_lines = [x for x in lines if x.is_base_only_valuation]
            normal_lines = [x for x in lines if not x.is_base_only_valuation]
            if len(base_lines) != 1 or len(normal_lines) != 2 or debit <= 0 or debit != credit or base_debit != base_credit:
                raise HTTPException(422, "A realized-FX journal requires two balanced transaction lines and one base-only FX line")
            fx_line = base_lines[0]
            if Decimal(str(fx_line.debit)) != 0 or Decimal(str(fx_line.credit)) != 0:
                raise HTTPException(422, "Realized-FX gain/loss lines cannot change transaction-currency balances")
            if row.reference_type == "supplier_payment":
                payment = db.scalar(select(AccountsInstallmentPayment).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.id == row.reference_id,
                ).with_for_update())
                if payment is not None:
                    installment = db.scalar(select(AccountsInstallment).where(
                        AccountsInstallment.invoice_id == payment.invoice_id,
                        AccountsInstallment.id == payment.installment_id,
                    ).with_for_update())
                    invoice = db.scalar(select(AccountsInvoice).where(
                        AccountsInvoice.company_id == company_id, AccountsInvoice.id == payment.invoice_id,
                    ).with_for_update())
                    invoice_journal = db.scalar(select(JournalEntry).where(
                        JournalEntry.company_id == company_id, JournalEntry.reference_type == "supplier_invoice",
                        JournalEntry.reference_id == payment.invoice_id, JournalEntry.status == "posted",
                    ))
                    if installment is None or invoice is None or invoice_journal is None or payment.carrying_base_amount is None:
                        raise HTTPException(409, "The supplier payment or its immutable carrying-value allocation is unavailable")
                    amount = Decimal(str(payment.amount)).quantize(Q4)
                    invoice_value = Decimal(str(payment.carrying_base_amount)).quantize(Q4)
                    cash_value = (amount * Decimal(str(payment.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP)
                    expected_cash_account_id = payment.cash_account_id
                else:
                    installment = db.scalar(select(AccountsInstallment).join(
                        AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id
                    ).where(
                        AccountsInstallment.id == row.reference_id,
                        AccountsInvoice.company_id == company_id,
                    ).with_for_update())
                    invoice = db.scalar(select(AccountsInvoice).where(
                        AccountsInvoice.company_id == company_id,
                        AccountsInvoice.id == installment.invoice_id if installment else "__missing__",
                    ).with_for_update()) if installment else None
                    invoice_journal = db.scalar(select(JournalEntry).where(
                        JournalEntry.company_id == company_id, JournalEntry.reference_type == "supplier_invoice",
                        JournalEntry.reference_id == invoice.id if invoice else "__missing__", JournalEntry.status == "posted",
                    )) if invoice else None
                    if installment is None or invoice is None or invoice_journal is None:
                        raise HTTPException(409, "The supplier payment or its posted invoice rate is unavailable")
                    amount = Decimal(str(installment.amount)).quantize(Q4)
                    invoice_value = (amount * Decimal(str(invoice_journal.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP)
                    cash_value = (amount * Decimal(str(row.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP)
                    expected_cash_account_id = None
                payable_line = next((x for x in normal_lines if Decimal(str(x.debit)) == amount and Decimal(str(x.credit)) == 0), None)
                cash_line = next((x for x in normal_lines if Decimal(str(x.credit)) == amount and Decimal(str(x.debit)) == 0), None)
                payable_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == payable_line.account_id, LedgerAccount.company_id == company_id)) if payable_line else None
                cash_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == cash_line.account_id, LedgerAccount.company_id == company_id)) if cash_line else None
                delta = cash_value - invoice_value
                expected_key = "fx_loss" if delta > 0 else "fx_gain"
                fx_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == fx_line.account_id, LedgerAccount.company_id == company_id))
                if (payable_account is None or payable_account.system_key != "accounts_payable"
                        or payable_account.account_type != "liability" or payable_account.normal_balance != "credit"
                        or cash_account is None or cash_account.system_key not in ("cash", "bank")
                        or cash_account.account_type != "asset" or cash_account.normal_balance != "debit"
                        or (expected_cash_account_id is not None and cash_line.account_id != expected_cash_account_id)
                        or row.currency != invoice.currency or row.base_currency != invoice_journal.base_currency
                        or Decimal(str(payable_line.base_debit)) != invoice_value
                        or Decimal(str(cash_line.base_credit)) != cash_value or delta == 0
                        or fx_account is None or fx_account.system_key != expected_key
                        or (delta > 0 and (fx_account.account_type != "expense" or fx_account.normal_balance != "debit"))
                        or (delta < 0 and (fx_account.account_type != "revenue" or fx_account.normal_balance != "credit"))
                        or (delta > 0 and (Decimal(str(fx_line.base_debit)) != delta or Decimal(str(fx_line.base_credit)) != 0))
                        or (delta < 0 and (Decimal(str(fx_line.base_credit)) != abs(delta) or Decimal(str(fx_line.base_debit)) != 0))):
                    raise HTTPException(422, "Supplier realized-FX journal does not match the payment carrying value and settlement rate")
            else:
                from app.procurement.ar_models import ARPayment, ARPaymentAllocation, ARInvoice
                payment = db.scalar(select(ARPayment).where(
                    ARPayment.company_id == company_id, ARPayment.id == row.reference_id
                ).with_for_update())
                if payment is None:
                    raise HTTPException(409, "The source customer receipt is unavailable")
                allocations = db.scalars(select(ARPaymentAllocation).where(
                    ARPaymentAllocation.company_id == company_id,
                    ARPaymentAllocation.payment_id == payment.id if payment else "__missing__",
                )).all() if payment else []
                carrying = Decimal("0")
                for allocation in allocations:
                    invoice = db.scalar(select(ARInvoice).where(
                        ARInvoice.company_id == company_id, ARInvoice.id == allocation.invoice_id
                    ))
                    if (invoice is None or invoice.status != "posted"
                            or invoice.customer_id != payment.customer_id
                            or invoice.currency != payment.currency):
                        raise HTTPException(409, "A customer receipt allocation has no matching posted invoice for this customer and currency")
                    carrying += (Decimal(str(allocation.amount)) * Decimal(str(invoice.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP)
                allocated_total = sum((Decimal(str(x.amount)) for x in allocations), Decimal("0"))
                if allocated_total != Decimal(str(payment.amount)):
                    raise HTTPException(409, "Customer receipt allocations no longer equal the receipt amount")
                cash_value = (Decimal(str(payment.amount)) * Decimal(str(payment.exchange_rate))).quantize(Q4, rounding=ROUND_HALF_UP) if payment else Decimal("0")
                bank_line = next((x for x in normal_lines if Decimal(str(x.debit)) == Decimal(str(payment.amount)) and Decimal(str(x.credit)) == 0), None) if payment else None
                ar_line = next((x for x in normal_lines if Decimal(str(x.credit)) == Decimal(str(payment.amount)) and Decimal(str(x.debit)) == 0), None) if payment else None
                bank_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == bank_line.account_id, LedgerAccount.company_id == company_id)) if bank_line else None
                ar_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == ar_line.account_id, LedgerAccount.company_id == company_id)) if ar_line else None
                delta = cash_value - carrying
                expected_key = "fx_gain" if delta > 0 else "fx_loss"
                fx_account = db.scalar(select(LedgerAccount).where(LedgerAccount.id == fx_line.account_id, LedgerAccount.company_id == company_id))
                if (payment is None or not allocations or bank_account is None or bank_account.system_key not in ("bank", "cash")
                        or bank_account.account_type != "asset" or bank_account.normal_balance != "debit"
                        or ar_account is None or ar_account.system_key != "accounts_receivable"
                        or ar_account.account_type != "asset" or ar_account.normal_balance != "debit"
                        or row.currency != payment.currency or Decimal(str(row.exchange_rate)) != Decimal(str(payment.exchange_rate))
                        or Decimal(str(bank_line.base_debit)) != cash_value
                        or Decimal(str(ar_line.base_credit)) != carrying
                        or delta == 0 or fx_account is None or fx_account.system_key != expected_key
                        or (delta > 0 and (fx_account.account_type != "revenue" or fx_account.normal_balance != "credit"))
                        or (delta < 0 and (fx_account.account_type != "expense" or fx_account.normal_balance != "debit"))
                        or (delta > 0 and (Decimal(str(fx_line.base_credit)) != delta or Decimal(str(fx_line.base_debit)) != 0))
                        or (delta < 0 and (Decimal(str(fx_line.base_debit)) != abs(delta) or Decimal(str(fx_line.base_credit)) != 0))):
                    raise HTTPException(422, "Customer realized-FX journal does not match allocated invoice carrying values and receipt rate")
        else:
            raise HTTPException(422, "Mixed ordinary/base-only journals are reserved for controlled realized-FX settlements")
    base_only = base_only_flags == {True}
    if base_only:
        original_valuation = None
        if row.reference_type == "reversal":
            original_valuation = db.scalar(select(JournalEntry).where(
                JournalEntry.company_id == company_id,
                JournalEntry.id == row.reference_id,
            ))
        authorized_base_only = (
            row.reference_type == "bank_fx_revaluation"
            or (row.reference_type == "reversal" and original_valuation is not None
                and original_valuation.reference_type == "bank_fx_revaluation")
        )
        if not authorized_base_only or debit != 0 or credit != 0 or base_debit <= 0 or base_debit != base_credit:
            raise HTTPException(422, "Base-only lines are reserved for balanced bank FX revaluation journals")
        from app.procurement.bank_models import BankFXRevaluation
        if row.reference_type == "bank_fx_revaluation":
            valuation = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.journal_entry_id == row.id,
            ).with_for_update())
            if valuation is None or valuation.status != "prepared":
                raise HTTPException(409, "The bank FX valuation audit record is missing or no longer prepared")
            if (row.currency != valuation.bank_currency
                    or row.base_currency != valuation.base_currency
                    or row.entry_date != valuation.valuation_date
                    or Decimal(str(row.exchange_rate)) != Decimal(str(valuation.closing_rate))):
                raise HTTPException(409, "The valuation journal does not match its audited currency, date, or closing rate")
            if len(lines) != 2:
                raise HTTPException(422, "A bank FX valuation journal must contain exactly two base-only lines")
            bank = db.scalar(select(BankAccount).where(
                BankAccount.company_id == company_id,
                BankAccount.id == valuation.bank_account_id,
            ))
            gain_or_loss_key = "fx_gain" if Decimal(str(valuation.delta_base)) > 0 else "fx_loss"
            fx_account = db.scalar(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id,
                LedgerAccount.system_key == gain_or_loss_key,
                LedgerAccount.is_active.is_(True),
            ))
            if bank is None or fx_account is None:
                raise HTTPException(409, "The bank or FX gain/loss account is no longer available")
            bank_ledger = db.scalar(select(LedgerAccount).where(
                LedgerAccount.company_id == company_id,
                LedgerAccount.id == bank.ledger_account_id,
                LedgerAccount.is_active.is_(True),
            ))
            expected_fx_type = "revenue" if gain_or_loss_key == "fx_gain" else "expense"
            expected_fx_normal_balance = "credit" if gain_or_loss_key == "fx_gain" else "debit"
            if (
                bank_ledger is None
                or bank_ledger.account_type != "asset"
                or bank_ledger.normal_balance != "debit"
                or fx_account.account_type != expected_fx_type
                or fx_account.normal_balance != expected_fx_normal_balance
            ):
                raise HTTPException(409, "The linked bank or FX gain/loss ledger account has an invalid classification")
            by_account = {line.account_id: line for line in lines}
            bank_line = by_account.get(bank.ledger_account_id)
            fx_line = by_account.get(fx_account.id)
            delta = abs(Decimal(str(valuation.delta_base)))
            if bank_line is None or fx_line is None:
                raise HTTPException(422, "The valuation journal must affect the linked bank and configured FX account only")
            if gain_or_loss_key == "fx_gain":
                valid_amounts = (
                    Decimal(str(bank_line.base_debit)) == delta
                    and Decimal(str(bank_line.base_credit)) == 0
                    and Decimal(str(fx_line.base_credit)) == delta
                    and Decimal(str(fx_line.base_debit)) == 0
                )
            else:
                valid_amounts = (
                    Decimal(str(fx_line.base_debit)) == delta
                    and Decimal(str(fx_line.base_credit)) == 0
                    and Decimal(str(bank_line.base_credit)) == delta
                    and Decimal(str(bank_line.base_debit)) == 0
                )
            if not valid_amounts:
                raise HTTPException(422, "The valuation journal amounts do not match the approved audit calculation")
        else:
            original_valuation = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.id == original_valuation.reference_id,
            ).with_for_update())
            if (original_valuation is None or original_valuation.status != "posted"
                    or original_valuation.reversal_entry_id != row.id):
                raise HTTPException(409, "The base-only reversal is not linked to an active posted valuation")
    elif debit <= 0 or debit != credit or base_debit != base_credit:
        raise HTTPException(422, "Journal entry is not balanced and cannot be posted")
    active_count = db.scalar(select(func.count(LedgerAccount.id)).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id.in_([x.account_id for x in lines]),
        LedgerAccount.is_active.is_(True),
    )) or 0
    if active_count != len(set(x.account_id for x in lines)):
        raise HTTPException(409, "A journal account is no longer active")
    if (
        row.status == "draft"
        and (row.reference_type or "") not in _SYSTEM_REFERENCE_TYPES
        and row.created_by == user.id
        and _other_eligible_member_exists(db, company_id, user.id, WRITE_ROLES)
    ):
        raise HTTPException(
            403,
            "Segregation of duties: the maker cannot post their own journal "
            "while another eligible member can post it",
        )
    row.status = "posted"
    row.posted_by = user.id
    row.posted_at = datetime.now(timezone.utc)
    if row.reference_type == "supplier_payment":
        payment_probe = db.scalar(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.id == row.reference_id,
        ))
        if payment_probe is not None:
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id, AccountsInvoice.id == payment_probe.invoice_id,
            ).with_for_update())
            source_installment = db.scalar(select(AccountsInstallment).where(
                AccountsInstallment.invoice_id == payment_probe.invoice_id,
                AccountsInstallment.id == payment_probe.installment_id,
            ).with_for_update())
            source_payment = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == payment_probe.id,
            ).with_for_update())
            if (source_invoice is None or source_invoice.status != "approved" or source_installment is None
                    or source_payment is None or source_payment.status != "draft_journal"
                    or source_payment.journal_entry_id != row.id):
                raise HTTPException(409, "The supplier payment changed before its journal could be posted")
            source_payment.status = "posted"
            payment_rows = db.scalars(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.installment_id == source_installment.id,
            ).with_for_update()).all()
            posted_total = sum((Decimal(str(item.amount)) for item in payment_rows if item.status == "posted"), Decimal("0")).quantize(Decimal("0.0001"))
            pending_total = sum((Decimal(str(item.amount)) for item in payment_rows if item.status in ("recorded_external", "draft_journal")), Decimal("0")).quantize(Decimal("0.0001"))
            installment_total = Decimal(str(source_installment.amount)).quantize(Decimal("0.0001"))
            if posted_total > installment_total or posted_total + pending_total > installment_total:
                raise HTTPException(409, "Active supplier payments exceed the installment amount")
            if posted_total == installment_total:
                source_installment.status = "paid"
                source_installment.paid_at = datetime.now(timezone.utc)
            elif posted_total > 0:
                source_installment.status = "partially_paid"
                source_installment.paid_at = None
            elif pending_total > 0:
                source_installment.status = "payment_pending_ledger"
                source_installment.paid_at = None
            else:
                source_installment.status = "planned"
                source_installment.paid_at = None
        else:
            source_installment = db.scalar(select(AccountsInstallment).join(
                AccountsInvoice, AccountsInvoice.id == AccountsInstallment.invoice_id
            ).where(AccountsInvoice.company_id == company_id, AccountsInstallment.id == row.reference_id).with_for_update())
            if source_installment is None or source_installment.status not in ("payment_pending_ledger", "paid"):
                raise HTTPException(409, "The supplier installment changed before payment journal posting")
            source_installment.status = "paid"
    if row.reference_type == "bank_fx_revaluation":
        from app.procurement.bank_models import BankFXRevaluation
        valuation = db.scalar(select(BankFXRevaluation).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.journal_entry_id == row.id,
        ).with_for_update())
        if valuation is not None:
            valuation.status = "posted"
            valuation.posted_by = user.id
            valuation.posted_at = datetime.now(timezone.utc)
    if row.reference_type == "reversal":
        original_for_fx = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == row.reference_id,
        ).with_for_update())
        if original_for_fx is not None and original_for_fx.reference_type == "ar_payment":
            from app.procurement.ar_models import ARPayment
            source_payment = db.scalar(select(ARPayment).where(
                ARPayment.company_id == company_id,
                ARPayment.id == original_for_fx.reference_id,
            ).with_for_update())
            if source_payment is None or source_payment.status != "posted" or source_payment.journal_entry_id != original_for_fx.id:
                raise HTTPException(409, "The customer receipt is no longer posted or linked to its original journal")
            source_payment.status = "void"
        if original_for_fx is not None and original_for_fx.reference_type == "supplier_invoice":
            # Match payment-recording lock order (invoice journal -> invoice ->
            # payment rows) so a payment cannot slip in after this check.
            source_invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id,
                AccountsInvoice.id == original_for_fx.reference_id,
            ).with_for_update())
            if source_invoice is None or source_invoice.status != "approved":
                raise HTTPException(409, "The supplier invoice source is missing or no longer approved for reversal")
            active_partial_payment = db.scalar(select(AccountsInstallmentPayment.id).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.invoice_id == original_for_fx.reference_id,
                AccountsInstallmentPayment.status != "reversed",
            ).limit(1))
            legacy_paid_installment = db.scalar(select(AccountsInstallment.id).where(
                AccountsInstallment.invoice_id == original_for_fx.reference_id,
                or_(
                    AccountsInstallment.status.in_(("payment_pending_ledger", "paid", "partially_paid")),
                    AccountsInstallment.external_payment_reference.is_not(None),
                    AccountsInstallment.paid_at.is_not(None),
                ),
            ).limit(1))
            from app.procurement.finance_models import (
                SupplierAdvanceApplication)
            active_advance_application = db.scalar(
                select(SupplierAdvanceApplication.id).where(
                    SupplierAdvanceApplication.company_id == company_id,
                    SupplierAdvanceApplication.invoice_id
                    == original_for_fx.reference_id,
                    SupplierAdvanceApplication.status == "applied",
                ).limit(1))
            if active_advance_application:
                raise HTTPException(
                    409,
                    "Reverse applied supplier advances before posting the supplier invoice reversal",
                )
            if active_partial_payment or legacy_paid_installment:
                raise HTTPException(
                    409,
                    "Reverse or reconcile all supplier payments before posting the supplier invoice reversal",
                )
            # Retire GRNI reservations only when the reversal itself is posted.
            # Draft reversals must leave the original settlement active; the
            # original journal and settlement rows remain available for audit.
            from app.procurement.inventory_models import InventoryInvoiceCostSettlement
            invoice_settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
                InventoryInvoiceCostSettlement.company_id == company_id,
                InventoryInvoiceCostSettlement.invoice_id == source_invoice.id,
                InventoryInvoiceCostSettlement.is_reversed.is_(False),
            ).with_for_update()).all()
            for settlement in invoice_settlements:
                if settlement.journal_entry_id != original_for_fx.id:
                    raise HTTPException(
                        409,
                        "A supplier invoice GRNI settlement is linked to a different journal; reconcile the settlement before reversal.",
                    )
                settlement.is_reversed = True

            # Keep the source document state aligned with its posted reversal.
            # The original invoice journal and its reversal remain immutable audit records.
            source_invoice.status = "reversed"
        if original_for_fx is not None and original_for_fx.reference_type == "supplier_payment":
            payment_probe = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == original_for_fx.reference_id,
            ))
            if payment_probe is not None:
                invoice = db.scalar(select(AccountsInvoice).where(
                    AccountsInvoice.company_id == company_id, AccountsInvoice.id == payment_probe.invoice_id,
                ).with_for_update())
                installment = db.scalar(select(AccountsInstallment).where(
                    AccountsInstallment.invoice_id == payment_probe.invoice_id,
                    AccountsInstallment.id == payment_probe.installment_id,
                ).with_for_update())
                payment = db.scalar(select(AccountsInstallmentPayment).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.id == payment_probe.id,
                ).with_for_update())
                if (invoice is None or installment is None or payment is None or payment.status != "posted"
                        or payment.journal_entry_id != original_for_fx.id):
                    raise HTTPException(409, "The supplier payment is no longer posted or linked to its original journal")
                later_active_payment = db.scalar(select(AccountsInstallmentPayment.id).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.installment_id == installment.id,
                    AccountsInstallmentPayment.status != "reversed",
                    AccountsInstallmentPayment.carrying_base_amount.is_not(None),
                    or_(
                        AccountsInstallmentPayment.created_at > payment.created_at,
                        and_(
                            AccountsInstallmentPayment.created_at == payment.created_at,
                            AccountsInstallmentPayment.id > payment.id,
                        ),
                    ),
                ).limit(1))
                if later_active_payment:
                    raise HTTPException(
                        409,
                        "Reverse later supplier payments first so previously posted carrying-value allocations remain immutable",
                    )
                payment.status = "reversed"
                payment.reversal_entry_id = row.id
                payment_rows = db.scalars(select(AccountsInstallmentPayment).where(
                    AccountsInstallmentPayment.company_id == company_id,
                    AccountsInstallmentPayment.installment_id == installment.id,
                ).with_for_update()).all()
                posted_total = sum((Decimal(str(item.amount)) for item in payment_rows if item.status == "posted"), Decimal("0")).quantize(Decimal("0.0001"))
                pending_total = sum((Decimal(str(item.amount)) for item in payment_rows if item.status in ("recorded_external", "draft_journal")), Decimal("0")).quantize(Decimal("0.0001"))
                installment_total = Decimal(str(installment.amount)).quantize(Decimal("0.0001"))
                if posted_total > installment_total or posted_total + pending_total > installment_total:
                    raise HTTPException(409, "Active supplier payments exceed the installment amount after reversal")
                if posted_total == installment_total:
                    installment.status = "paid"
                    installment.paid_at = datetime.now(timezone.utc)
                elif posted_total > 0:
                    installment.status = "partially_paid"
                    installment.paid_at = None
                elif pending_total > 0:
                    installment.status = "payment_pending_ledger"
                    installment.paid_at = None
                else:
                    installment.status = "planned"
                    installment.paid_at = None
            else:
                installment = db.scalar(select(AccountsInstallment).where(
                    AccountsInstallment.id == original_for_fx.reference_id,
                ).with_for_update())
                if installment is None or installment.status != "paid":
                    raise HTTPException(409, "The supplier installment is no longer marked as paid")
                invoice = db.scalar(select(AccountsInvoice).where(
                    AccountsInvoice.id == installment.invoice_id, AccountsInvoice.company_id == company_id,
                ).with_for_update())
                if invoice is None:
                    raise HTTPException(409, "The supplier installment invoice is no longer available")
                installment.status = "planned"
                installment.paid_at = None
                installment.recorded_by = None
                installment.external_payment_reference = None
        if original_for_fx is not None and original_for_fx.reference_type == "bank_fx_revaluation":
            from app.procurement.bank_models import BankFXRevaluation
            valuation = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.id == original_for_fx.reference_id,
            ).with_for_update())
            if valuation is not None:
                valuation.status = "reversed"
                valuation.reversal_entry_id = row.id
                valuation.reversed_at = datetime.now(timezone.utc)
    if row.reference_type in ("opening_balance", "opening_balance_batch"):
        from app.procurement.opening_balance_models import OpeningBalanceBatch
        source = db.scalar(select(OpeningBalanceBatch).where(
            OpeningBalanceBatch.company_id == company_id, OpeningBalanceBatch.id == row.reference_id
        ).with_for_update())
        if source is not None:
            source.status = "posted"
    if row.reference_type == "payroll_run":
        from app.procurement.payroll_models import PayrollRun
        source = db.scalar(select(PayrollRun).where(
            PayrollRun.company_id == company_id, PayrollRun.id == row.reference_id
        ).with_for_update())
        if source is not None:
            source.status = "posted"
    elif row.reference_type == "expense_claim":
        from app.procurement.payroll_models import ExpenseClaim
        source = db.scalar(select(ExpenseClaim).where(
            ExpenseClaim.company_id == company_id, ExpenseClaim.id == row.reference_id
        ).with_for_update())
        if source is not None:
            source.status = "posted"
    if row.reference_type == "payroll_run":
        from app.procurement.payroll_models import PayrollRun
        source = db.scalar(select(PayrollRun).where(
            PayrollRun.company_id == company_id, PayrollRun.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post":
            source.status = "approved"
            source.journal_entry_id = None
    elif row.reference_type == "expense_claim":
        from app.procurement.payroll_models import ExpenseClaim
        source = db.scalar(select(ExpenseClaim).where(
            ExpenseClaim.company_id == company_id, ExpenseClaim.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post":
            source.status = "approved"
            source.journal_entry_id = None
    if row.reference_type == "ar_invoice":
        from app.procurement.ar_models import ARInvoice
        source_invoice = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == row.reference_id
        ).with_for_update())
        if source_invoice is not None:
            source_invoice.status = "posted"
    elif row.reference_type == "ar_payment":
        from app.procurement.ar_models import ARPayment
        source_payment = db.scalar(select(ARPayment).where(
            ARPayment.company_id == company_id, ARPayment.id == row.reference_id
        ).with_for_update())
        if source_payment is not None:
            source_payment.status = "posted"
    if row.reference_type == "ar_credit_note":
        from app.procurement.ar_models import ARCreditNote
        source_credit_note = db.scalar(select(ARCreditNote).where(
            ARCreditNote.company_id == company_id, ARCreditNote.id == row.reference_id
        ).with_for_update())
        if source_credit_note is None or source_credit_note.status != "pending_post" or source_credit_note.journal_entry_id != row.id:
            raise HTTPException(409, "The source credit note changed before journal posting")
        source_credit_note.status = "posted"
    if row.reference_type == "inventory_cost":
        from app.procurement.inventory_models import InventoryCostTransaction
        cost_transaction = db.scalar(select(InventoryCostTransaction).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.movement_id == row.reference_id,
        ).with_for_update())
        if cost_transaction is not None:
            cost_transaction.accounting_status = "posted"
    db.commit()
    db.refresh(row)
    return _entry_out(db, row)


@router.delete("/entries/{entry_id}", status_code=204)
def delete_draft_entry(company_id: str, entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    member = _member(db, company_id, user, write=True)
    row = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id, JournalEntry.id == entry_id
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Journal entry not found")
    if row.status != "draft":
        raise HTTPException(409, "Posted journal entries are immutable; create a reversal instead")
    if row.created_by != user.id and member.role != "company_admin":
        raise HTTPException(403, "Only the journal creator or a company admin can delete a draft journal")
    if row.reference_type == "inventory_cost":
        raise HTTPException(
            409,
            "Inventory valuation journals are linked to the immutable stock-cost ledger. Correct them through an inventory return or stock adjustment.",
        )
    if row.reference_type == "bank_fx_revaluation":
        raise HTTPException(
            409,
            "Bank FX valuation journals are linked to an auditable revaluation. Void them through the controlled bank FX revaluation workflow.",
        )
    if row.reference_type == "reversal":
        original = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == row.reference_id,
        ).with_for_update())
        if original is not None and original.reference_type == "bank_fx_revaluation":
            from app.procurement.bank_models import BankFXRevaluation
            valuation = db.scalar(select(BankFXRevaluation).where(
                BankFXRevaluation.company_id == company_id,
                BankFXRevaluation.journal_entry_id == original.id,
            ).with_for_update())
            if (
                valuation is None
                or valuation.status != "posted"
                or valuation.reversal_entry_id != row.id
            ):
                raise HTTPException(409, "The draft bank FX reversal is not linked to an active posted valuation")
            valuation.reversal_entry_id = None
            db.flush()
    if row.reference_type in ("opening_balance", "opening_balance_batch"):
        from app.procurement.opening_balance_models import OpeningBalanceBatch
        source = db.scalar(select(OpeningBalanceBatch).where(
            OpeningBalanceBatch.company_id == company_id, OpeningBalanceBatch.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post":
            source.status = "approved"
            source.journal_entry_id = None
    if row.reference_type == "ar_invoice":
        from app.procurement.ar_models import ARInvoice
        source = db.scalar(select(ARInvoice).where(
            ARInvoice.company_id == company_id, ARInvoice.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post":
            source.status = "draft"
            source.journal_entry_id = None
    elif row.reference_type == "ar_payment":
        from app.procurement.ar_models import ARPayment
        source = db.scalar(select(ARPayment).where(
            ARPayment.company_id == company_id, ARPayment.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post":
            source.status = "void"
    elif row.reference_type == "supplier_payment":
        payment_probe = db.scalar(select(AccountsInstallmentPayment).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.id == row.reference_id,
        ))
        if payment_probe is not None:
            invoice = db.scalar(select(AccountsInvoice).where(
                AccountsInvoice.company_id == company_id,
                AccountsInvoice.id == payment_probe.invoice_id,
            ).with_for_update())
            installment = db.scalar(select(AccountsInstallment).where(
                AccountsInstallment.invoice_id == payment_probe.invoice_id,
                AccountsInstallment.id == payment_probe.installment_id,
            ).with_for_update())
            payment = db.scalar(select(AccountsInstallmentPayment).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.id == payment_probe.id,
            ).with_for_update())
            if (
                invoice is None or installment is None or payment is None
                or payment.status != "draft_journal" or payment.journal_entry_id != row.id
            ):
                raise HTTPException(409, "The draft supplier payment is no longer linked to its source record")
            later_payment = db.scalar(select(AccountsInstallmentPayment.id).where(
                AccountsInstallmentPayment.company_id == company_id,
                AccountsInstallmentPayment.installment_id == installment.id,
                AccountsInstallmentPayment.status != "reversed",
                or_(
                    AccountsInstallmentPayment.created_at > payment.created_at,
                    and_(
                        AccountsInstallmentPayment.created_at == payment.created_at,
                        AccountsInstallmentPayment.id > payment.id,
                    ),
                ),
                AccountsInstallmentPayment.carrying_base_amount.is_not(None),
            ).limit(1))
            if later_payment:
                raise HTTPException(409, "Remove later payment journals first to preserve their immutable carrying-value allocations")
            payment.status = "recorded_external"
            payment.journal_entry_id = None
            payment.exchange_rate = None
            payment.cash_account_id = None
            payment.bank_account_id = None
            payment.carrying_base_amount = None
    elif row.reference_type == "ar_credit_note":
        from app.procurement.ar_models import ARCreditNote
        source = db.scalar(select(ARCreditNote).where(
            ARCreditNote.company_id == company_id, ARCreditNote.id == row.reference_id
        ).with_for_update())
        if source is not None and source.status == "pending_post" and source.journal_entry_id == row.id:
            source.status = "draft"
            source.journal_entry_id = None
            source.approved_by = None
            source.approved_at = None
    if row.reference_type == "supplier_invoice":
        from app.procurement.inventory_models import (
            InventoryInvoiceCostSettlement, InventoryCostAdjustment, InventoryWACReplayAdjustment,
            InventoryValuationBalance, InventoryCostTransaction,
        )
        draft_adjustments = db.scalars(select(InventoryCostAdjustment).where(
            InventoryCostAdjustment.company_id == company_id,
            InventoryCostAdjustment.journal_entry_id == row.id,
        ).with_for_update()).all()
        for adjustment in draft_adjustments:
            pool = db.scalar(select(InventoryValuationBalance).where(
                InventoryValuationBalance.company_id == company_id,
                InventoryValuationBalance.warehouse_id == adjustment.warehouse_id,
                InventoryValuationBalance.item_id == adjustment.item_id,
            ).with_for_update())
            if pool is None:
                raise HTTPException(409, "The inventory valuation pool is missing; reconcile it before removing this draft invoice journal")
            outbound = db.scalar(select(InventoryCostTransaction.id).where(
                InventoryCostTransaction.company_id == company_id,
                InventoryCostTransaction.warehouse_id == adjustment.warehouse_id,
                InventoryCostTransaction.item_id == adjustment.item_id,
                InventoryCostTransaction.created_at >= adjustment.created_at,
                InventoryCostTransaction.movement_type.in_(("issue", "transfer_out", "adjustment_out")),
            ).limit(1))
            if outbound:
                raise HTTPException(
                    409,
                    "Stock has moved out after this draft tax capitalization. Post the invoice or reconcile the inventory cost movement before deleting its draft journal.",
                )
            remaining_value = Decimal(str(pool.total_cost)) - Decimal(str(adjustment.amount_base))
            if remaining_value < 0 or Decimal(str(pool.quantity)) <= 0:
                raise HTTPException(409, "Inventory value cannot be safely rolled back for this draft invoice journal")
            pool.total_cost = remaining_value.quantize(Decimal("0.0001"))
            pool.average_unit_cost = (
                (pool.total_cost / Decimal(str(pool.quantity))).quantize(Decimal("0.00000001"))
                if pool.quantity else Decimal("0")
            )
            db.delete(adjustment)
        replay_adjustments = db.scalars(select(InventoryWACReplayAdjustment).where(
            InventoryWACReplayAdjustment.company_id == company_id,
            InventoryWACReplayAdjustment.journal_entry_id == row.id,
        ).with_for_update()).all()
        for adjustment in replay_adjustments:
            for delta in adjustment.warehouse_deltas:
                warehouse_id = delta["warehouse_id"]
                pool = db.scalar(select(InventoryValuationBalance).where(
                    InventoryValuationBalance.company_id == company_id,
                    InventoryValuationBalance.warehouse_id == warehouse_id,
                    InventoryValuationBalance.item_id == adjustment.item_id,
                ).with_for_update())
                if pool is None:
                    raise HTTPException(409, "The replayed WAC pool is missing; reconcile it before deleting this draft invoice journal")
                later_movement = db.scalar(select(InventoryCostTransaction.id).where(
                    InventoryCostTransaction.company_id == company_id,
                    InventoryCostTransaction.warehouse_id == warehouse_id,
                    InventoryCostTransaction.item_id == adjustment.item_id,
                    InventoryCostTransaction.created_at > adjustment.created_at,
                ).limit(1))
                later_value_adjustment = db.scalar(select(InventoryCostAdjustment.id).where(
                    InventoryCostAdjustment.company_id == company_id,
                    InventoryCostAdjustment.warehouse_id == warehouse_id,
                    InventoryCostAdjustment.item_id == adjustment.item_id,
                    InventoryCostAdjustment.created_at > adjustment.created_at,
                ).limit(1))
                later_replay_adjustment = db.scalar(select(InventoryWACReplayAdjustment.id).where(
                    InventoryWACReplayAdjustment.company_id == company_id,
                    InventoryWACReplayAdjustment.item_id == adjustment.item_id,
                    InventoryWACReplayAdjustment.created_at > adjustment.created_at,
                ).limit(1))
                if later_movement or later_value_adjustment or later_replay_adjustment:
                    raise HTTPException(
                        409,
                        "Inventory cost movements or value adjustments occurred after historical WAC replay. The draft invoice cannot be deleted safely.",
                    )
                replayed_value = Decimal(str(delta["replayed_value"]))
                replayed_quantity = Decimal(str(delta["replayed_quantity"]))
                if (Decimal(str(pool.total_cost)) != replayed_value
                        or Decimal(str(pool.quantity)) != replayed_quantity):
                    raise HTTPException(409, "The WAC pool changed after historical replay; reconcile before deleting this draft invoice journal")
                recorded_value = Decimal(str(delta["recorded_value"]))
                recorded_quantity = Decimal(str(delta["recorded_quantity"]))
                if recorded_value < 0 or recorded_quantity < 0:
                    raise HTTPException(409, "The original WAC pool snapshot is invalid")
                pool.total_cost = recorded_value
                pool.quantity = recorded_quantity
                pool.average_unit_cost = (
                    (recorded_value / recorded_quantity).quantize(Decimal("0.00000001"))
                    if recorded_quantity > 0 else Decimal("0")
                )
            db.delete(adjustment)

        draft_settlements = db.scalars(select(InventoryInvoiceCostSettlement).where(
            InventoryInvoiceCostSettlement.company_id == company_id,
            InventoryInvoiceCostSettlement.journal_entry_id == row.id,
        ).with_for_update()).all()
        # A draft has no posted accounting effect; release its receipt quantities
        # atomically so the same approved invoice can be prepared again.
        for settlement in draft_settlements:
            db.delete(settlement)
    db.query(JournalLine).filter(
        JournalLine.company_id == company_id, JournalLine.entry_id == entry_id
    ).delete(synchronize_session=False)
    db.delete(row)
    db.commit()
    return None


def _assert_reversal_not_locked_by_reconciled_bank_statement(
    db: Session, company_id: str, original_entry_id: str,
) -> None:
    """A reconciled bank statement is an immutable ledger snapshot."""
    reconciled_match = db.scalar(
        select(BankStatementLine.id)
        .join(
            BankStatement,
            and_(
                BankStatement.company_id == BankStatementLine.company_id,
                BankStatement.id == BankStatementLine.statement_id,
            ),
        )
        .where(
            BankStatementLine.company_id == company_id,
            BankStatementLine.matched_journal_line_id.in_(
                select(JournalLine.id).where(
                    JournalLine.company_id == company_id,
                    JournalLine.entry_id == original_entry_id,
                )
            ),
            BankStatement.status == "reconciled",
        )
        .limit(1)
    )
    if reconciled_match is not None:
        raise HTTPException(
            409,
            "This journal is matched to a reconciled bank statement; use an authorized statement correction workflow before reversing it",
        )

@router.post("/entries/{entry_id}/reverse", status_code=201)
def reverse_entry(company_id: str, entry_id: str, payload: ReverseEntryInput, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user, write=True)
    original = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id, JournalEntry.id == entry_id
    ).with_for_update())
    if original is None:
        raise HTTPException(404, "Journal entry not found")
    if original.status != "posted":
        raise HTTPException(409, "Only posted entries can be reversed")
    _assert_reversal_not_locked_by_reconciled_bank_statement(
        db, company_id, original.id,
    )
    if payload.entry_date < original.entry_date:
        raise HTTPException(422, "A journal reversal cannot be dated before its original posting")
    if original.reference_type in ("supplier_advance", "supplier_advance_application", "fixed_asset_depreciation", "fixed_asset_disposal", "fixed_asset_impairment", "fixed_asset_acquisition"):
        raise HTTPException(409, "Use the supplier-advance / fixed-asset correction workflow; direct GL reversal would desynchronize the subledger")
    if original.reference_type in ("ar_invoice", "payroll_run", "expense_claim", "opening_balance", "opening_balance_batch"):
        raise HTTPException(409, "Use the source HR/expense correction workflow; direct GL reversal would desynchronize the subledger")
    if original.reference_type == "year_end_close":
        raise HTTPException(409, "Year-end close journals cannot be reversed directly; use a controlled fiscal-year reopening and correction workflow")
    bank_valuation = None
    if original.reference_type == "bank_fx_revaluation":
        from app.procurement.bank_models import BankFXRevaluation
        bank_valuation = db.scalar(select(BankFXRevaluation).where(
            BankFXRevaluation.company_id == company_id,
            BankFXRevaluation.journal_entry_id == original.id,
        ).with_for_update())
        if bank_valuation is None:
            raise HTTPException(409, "The bank FX revaluation audit record is missing")
        if bank_valuation.status not in ("posted", "reversed"):
            raise HTTPException(409, "Only a posted bank FX revaluation can be reversed")
    if original.reference_type == "ar_invoice":
        raise HTTPException(409, "Sales invoices require a dedicated credit-note workflow; direct reversal is disabled")
    if original.reference_type == "inventory_cost":
        raise HTTPException(
            409,
            "Inventory valuation journals must be corrected through an inventory return or stock adjustment so the physical quantity and cost ledger remain synchronized.",
        )
    if original.reference_type == "supplier_invoice":
        from app.procurement.accounts_models import ChequeRequest
        issued_cheque = db.scalar(select(ChequeRequest.id).where(
            ChequeRequest.company_id == company_id,
            ChequeRequest.invoice_id == original.reference_id,
            ChequeRequest.status == "executed",
        ).limit(1))
        if issued_cheque:
            raise HTTPException(
                409,
                "A cheque has already been issued for this supplier invoice. Reconcile or reverse the cheque payment through the controlled payment workflow before reversing the invoice.",
            )
        from app.procurement.inventory_models import InventoryCostAdjustment, InventoryWACReplayAdjustment
        capitalized_tax = db.scalar(select(InventoryCostAdjustment.id).where(
            InventoryCostAdjustment.company_id == company_id,
            InventoryCostAdjustment.journal_entry_id == original.id,
        ).limit(1))
        replayed_tax = db.scalar(select(InventoryWACReplayAdjustment.id).where(
            InventoryWACReplayAdjustment.company_id == company_id,
            InventoryWACReplayAdjustment.journal_entry_id == original.id,
        ).limit(1))
        if capitalized_tax or replayed_tax:
            raise HTTPException(
                409,
                "This supplier invoice capitalized nonrecoverable tax into moving-average inventory. Use the controlled inventory-cost correction workflow before reversing the invoice journal.",
            )
        externally_paid_installment = db.scalar(select(AccountsInstallment.id).where(
            AccountsInstallment.invoice_id == original.reference_id,
            or_(
                AccountsInstallment.status.in_(("payment_pending_ledger", "paid", "partially_paid")),
                AccountsInstallment.external_payment_reference.is_not(None),
                AccountsInstallment.paid_at.is_not(None),
            ),
        ).limit(1))
        if externally_paid_installment:
            raise HTTPException(
                409,
                "A supplier installment is recorded as externally paid. Reconcile or correct that payment before reversing the supplier invoice.",
            )
        active_partial_payment = db.scalar(select(AccountsInstallmentPayment.id).where(
            AccountsInstallmentPayment.company_id == company_id,
            AccountsInstallmentPayment.invoice_id == original.reference_id,
            AccountsInstallmentPayment.status != "reversed",
        ).limit(1))
        if active_partial_payment:
            raise HTTPException(
                409,
                "Reverse or fully reconcile every partial supplier payment before reversing the supplier invoice.",
            )
        payment_entries = db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "supplier_payment",
            JournalEntry.reference_id.in_(
                select(AccountsInstallment.id).where(
                    AccountsInstallment.invoice_id == original.reference_id
                )
            ),
            JournalEntry.status == "posted",
        )).all()
        payment_exists = None
        for payment_entry in payment_entries:
            payment_reversal = db.scalar(select(JournalEntry.id).where(
                JournalEntry.company_id == company_id,
                JournalEntry.reference_type == "reversal",
                JournalEntry.reference_id == payment_entry.id,
                JournalEntry.status == "posted",
            ))
            if payment_reversal is None:
                payment_exists = payment_entry.id
                break
        if payment_exists:
            raise HTTPException(409, "Reverse the supplier payment journals before reversing the invoice journal")
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == original.id,
    ))
    if existing:
        if bank_valuation is not None:
            bank_valuation.reversal_entry_id = existing.id
            if existing.status == "posted":
                bank_valuation.status = "reversed"
                if bank_valuation.reversed_at is None:
                    bank_valuation.reversed_at = datetime.now(timezone.utc)
            db.commit()
        return _entry_out(db, existing)
    if bank_valuation is not None and bank_valuation.status != "posted":
        raise HTTPException(409, "The bank FX revaluation is already reversed")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == payload.period_id
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= payload.entry_date <= period.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the reversal date")
    original_lines = db.scalars(select(JournalLine).where(
        JournalLine.company_id == company_id, JournalLine.entry_id == original.id
    ).order_by(JournalLine.id)).all()
    reversal_id = str(uuid4())
    description = (payload.description or f"Reversal of {original.entry_number}")[:500]
    request_hash = sha256(f"reversal:{original.id}:{payload.period_id}:{payload.entry_date}".encode()).hexdigest()
    reversal = JournalEntry(
        id=reversal_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{payload.entry_date:%Y%m%d}-{reversal_id[:8].upper()}",
        entry_date=payload.entry_date, description=description,
        currency=original.currency, base_currency=original.base_currency,
        exchange_rate=original.exchange_rate, status="draft",
        reference_type="reversal", reference_id=original.id,
        idempotency_key=f"reversal:{original.id}", request_hash=request_hash,
        created_by=user.id,
    )
    db.add(reversal)
    if bank_valuation is not None:
        bank_valuation.reversal_entry_id = reversal_id
    for line in original_lines:
        db.add(JournalLine(
            company_id=company_id, entry_id=reversal_id, account_id=line.account_id,
            project_id=line.project_id,
            description=f"Reversal: {line.description}",
            debit=line.credit, credit=line.debit,
            base_debit=line.base_credit, base_credit=line.base_debit,
            is_base_only_valuation=line.is_base_only_valuation,
        ))
    try:
        db.commit()
        db.refresh(reversal)
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == original.id,
        ))
        if existing:
            return _entry_out(db, existing)
        raise HTTPException(409, "Reversal could not be created")
    return _entry_out(db, reversal)


@router.get("/profit-and-loss")
def profit_and_loss(company_id: str, from_date: date, to_date: date, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    if to_date < from_date:
        raise HTTPException(422, "End date must not precede start date")
    rows = db.execute(
        select(LedgerAccount, func.coalesce(func.sum(JournalLine.base_debit), 0),
               func.coalesce(func.sum(JournalLine.base_credit), 0))
        .join(JournalLine, and_(JournalLine.account_id == LedgerAccount.id,
                                JournalLine.company_id == company_id))
        .join(JournalEntry, and_(JournalEntry.id == JournalLine.entry_id,
                                 JournalEntry.company_id == company_id,
                                 JournalEntry.status == "posted"))
        .where(LedgerAccount.company_id == company_id,
               LedgerAccount.account_type.in_(("revenue", "expense")),
               JournalEntry.entry_date >= from_date, JournalEntry.entry_date <= to_date,
               or_(JournalEntry.reference_type.is_(None),
                   JournalEntry.reference_type != "year_end_close"))
        .group_by(LedgerAccount.id).order_by(LedgerAccount.code)
    ).all()
    details = []
    revenue = Decimal("0")
    expenses = Decimal("0")
    for account, debit, credit in rows:
        amount = Decimal(str(credit)) - Decimal(str(debit)) if account.account_type == "revenue" else Decimal(str(debit)) - Decimal(str(credit))
        if account.account_type == "revenue": revenue += amount
        else: expenses += amount
        details.append({"account_id": account.id, "code": account.code, "name": account.name,
                        "account_type": account.account_type, "amount": amount})
    return {"base_currency": _company(db, company_id)[1], "from_date": from_date,
            "to_date": to_date, "revenue": revenue, "expenses": expenses,
            "net_profit": revenue - expenses, "rows": details}


@router.get("/balance-sheet")
def balance_sheet(company_id: str, as_of: date, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.execute(
        select(LedgerAccount, func.coalesce(func.sum(JournalLine.base_debit), 0),
               func.coalesce(func.sum(JournalLine.base_credit), 0))
        .join(JournalLine, and_(JournalLine.account_id == LedgerAccount.id,
                                JournalLine.company_id == company_id))
        .join(JournalEntry, and_(JournalEntry.id == JournalLine.entry_id,
                                 JournalEntry.company_id == company_id,
                                 JournalEntry.status == "posted"))
        .where(LedgerAccount.company_id == company_id,
               LedgerAccount.account_type.in_(("asset", "liability", "equity")),
               JournalEntry.entry_date <= as_of)
        .group_by(LedgerAccount.id).order_by(LedgerAccount.code)
    ).all()
    details = []
    totals = {"asset": Decimal("0"), "liability": Decimal("0"), "equity": Decimal("0")}
    for account, debit, credit in rows:
        debit, credit = Decimal(str(debit)), Decimal(str(credit))
        amount = debit - credit if account.account_type == "asset" else credit - debit
        totals[account.account_type] += amount
        details.append({"account_id": account.id, "code": account.code, "name": account.name,
                        "account_type": account.account_type, "balance": amount})
    income_rows = db.execute(
        select(LedgerAccount.account_type,
               func.coalesce(func.sum(JournalLine.base_debit), 0),
               func.coalesce(func.sum(JournalLine.base_credit), 0))
        .join(JournalLine, and_(JournalLine.account_id == LedgerAccount.id,
                                JournalLine.company_id == company_id))
        .join(JournalEntry, and_(JournalEntry.id == JournalLine.entry_id,
                                 JournalEntry.company_id == company_id,
                                 JournalEntry.status == "posted"))
        .where(LedgerAccount.company_id == company_id,
               LedgerAccount.account_type.in_(("revenue", "expense")),
               JournalEntry.entry_date <= as_of)
        .group_by(LedgerAccount.account_type)
    ).all()
    revenue = Decimal("0")
    expenses = Decimal("0")
    for kind, debit, credit in income_rows:
        if kind == "revenue":
            revenue += Decimal(str(credit)) - Decimal(str(debit))
        else:
            expenses += Decimal(str(debit)) - Decimal(str(credit))
    current_earnings = revenue - expenses
    totals["equity"] += current_earnings
    details.append({"account_id": None, "code": None, "name": "Current period earnings",
                    "account_type": "equity", "balance": current_earnings})
    return {"base_currency": _company(db, company_id)[1], "as_of": as_of,
            "assets": totals["asset"], "liabilities": totals["liability"],
            "equity": totals["equity"],
            "liabilities_and_equity": totals["liability"] + totals["equity"],
            "balance_difference": totals["asset"] - totals["liability"] - totals["equity"],
            "rows": details}


@router.get("/trial-balance")
def trial_balance(company_id: str, from_date: date | None = None, to_date: date | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "End date must not precede start date")

    # Opening balances are all posted activity strictly before the selected start date.
    opening_totals = (
        select(
            JournalLine.account_id.label("account_id"),
            func.sum(JournalLine.base_debit).label("debit"),
            func.sum(JournalLine.base_credit).label("credit"),
        )
        .join(JournalEntry, and_(
            JournalEntry.id == JournalLine.entry_id,
            JournalEntry.company_id == company_id,
            JournalEntry.status == "posted",
        ))
        .where(JournalLine.company_id == company_id)
    )
    if from_date:
        opening_totals = opening_totals.where(JournalEntry.entry_date < from_date)
    else:
        opening_totals = opening_totals.where(False)
    opening_totals = opening_totals.group_by(JournalLine.account_id).subquery()

    # Period movement is independent from the opening balance and remains backward-compatible
    # through the debit/credit response fields.
    movement_totals = (
        select(
            JournalLine.account_id.label("account_id"),
            func.sum(JournalLine.base_debit).label("debit"),
            func.sum(JournalLine.base_credit).label("credit"),
        )
        .join(JournalEntry, and_(
            JournalEntry.id == JournalLine.entry_id,
            JournalEntry.company_id == company_id,
            JournalEntry.status == "posted",
        ))
        .where(JournalLine.company_id == company_id)
    )
    if from_date:
        movement_totals = movement_totals.where(JournalEntry.entry_date >= from_date)
    if to_date:
        movement_totals = movement_totals.where(JournalEntry.entry_date <= to_date)
    movement_totals = movement_totals.group_by(JournalLine.account_id).subquery()

    rows = db.execute(
        select(
            LedgerAccount,
            func.coalesce(opening_totals.c.debit, 0),
            func.coalesce(opening_totals.c.credit, 0),
            func.coalesce(movement_totals.c.debit, 0),
            func.coalesce(movement_totals.c.credit, 0),
        )
        .outerjoin(opening_totals, opening_totals.c.account_id == LedgerAccount.id)
        .outerjoin(movement_totals, movement_totals.c.account_id == LedgerAccount.id)
        .where(LedgerAccount.company_id == company_id)
        .order_by(LedgerAccount.code)
    ).all()

    result = []
    for account, opening_debit, opening_credit, debit, credit in rows:
        opening_debit = Decimal(str(opening_debit))
        opening_credit = Decimal(str(opening_credit))
        debit, credit = Decimal(str(debit)), Decimal(str(credit))
        closing_debit = opening_debit + debit
        closing_credit = opening_credit + credit
        opening_balance = opening_debit - opening_credit
        period_balance = debit - credit
        closing_balance = closing_debit - closing_credit
        result.append({
            "account_id": account.id, "code": account.code, "name": account.name,
            "account_type": account.account_type,
            "opening_debit": opening_debit, "opening_credit": opening_credit,
            "opening_balance": opening_balance,
            "debit": debit, "credit": credit, "period_debit": debit,
            "period_credit": credit, "period_balance": period_balance,
            "closing_debit": closing_debit, "closing_credit": closing_credit,
            "closing_balance": closing_balance, "balance": period_balance,
        })
    total_debit = sum((x["debit"] for x in result), Decimal("0"))
    total_credit = sum((x["credit"] for x in result), Decimal("0"))
    opening_total_debit = sum((x["opening_debit"] for x in result), Decimal("0"))
    opening_total_credit = sum((x["opening_credit"] for x in result), Decimal("0"))
    closing_total_debit = sum((x["closing_debit"] for x in result), Decimal("0"))
    closing_total_credit = sum((x["closing_credit"] for x in result), Decimal("0"))
    period_difference = total_debit - total_credit
    opening_difference = opening_total_debit - opening_total_credit
    closing_difference = closing_total_debit - closing_total_credit
    return {
        "base_currency": _company(db, company_id)[1],
        "from_date": from_date, "to_date": to_date,
        "rows": result,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "period_difference": period_difference,
        "period_balanced": period_difference == 0,
        "opening_total_debit": opening_total_debit,
        "opening_total_credit": opening_total_credit,
        "opening_difference": opening_difference,
        "opening_balanced": opening_difference == 0,
        "closing_total_debit": closing_total_debit,
        "closing_total_credit": closing_total_credit,
        "closing_difference": closing_difference,
        "closing_balanced": closing_difference == 0,
    }


@router.get("/accounts/{account_id}/ledger")
def account_ledger(company_id: str, account_id: str, from_date: date | None = None, to_date: date | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    if from_date and to_date and to_date < from_date:
        raise HTTPException(422, "End date must not precede start date")
    account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.id == account_id
    ))
    if account is None:
        raise HTTPException(404, "Ledger account not found")
    stmt = select(JournalLine, JournalEntry).join(
        JournalEntry, and_(JournalEntry.id == JournalLine.entry_id,
                           JournalEntry.company_id == company_id,
                           JournalEntry.status == "posted")
    ).where(JournalLine.company_id == company_id, JournalLine.account_id == account_id)
    opening_balance = Decimal("0")
    if from_date:
        opening_balance = Decimal(str(db.scalar(
            select(func.coalesce(func.sum(JournalLine.base_debit - JournalLine.base_credit), 0))
            .join(JournalEntry, and_(
                JournalEntry.id == JournalLine.entry_id,
                JournalEntry.company_id == company_id,
                JournalEntry.status == "posted",
            ))
            .where(
                JournalLine.company_id == company_id,
                JournalLine.account_id == account_id,
                JournalEntry.entry_date < from_date,
            )
        ) or 0))
        stmt = stmt.where(JournalEntry.entry_date >= from_date)
    if to_date:
        stmt = stmt.where(JournalEntry.entry_date <= to_date)
    rows = db.execute(stmt.order_by(JournalEntry.entry_date, JournalEntry.entry_number)).all()
    running = opening_balance
    transactions = []
    for line, entry in rows:
        running += Decimal(str(line.base_debit)) - Decimal(str(line.base_credit))
        transactions.append({"entry_id": entry.id, "entry_number": entry.entry_number,
                             "entry_date": entry.entry_date, "description": entry.description,
                             "line_description": line.description, "debit": line.base_debit,
                             "credit": line.base_credit, "running_balance": running})
    return {"account": _account_out(account), "base_currency": _company(db, company_id)[1],
            "opening_balance": opening_balance,
            "transactions": transactions, "closing_balance": running}


class OpeningBalancesInput(BaseModel):
    period_id: str
    entry_date: date
    description: str = Field(default="Opening trial balance", min_length=3, max_length=500)
    lines: list[JournalLineInput] = Field(min_length=2, max_length=500)


@router.get("/opening-balances")
def get_opening_balances(company_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _member(db, company_id, user)
    rows = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type.in_(("opening_balance", "opening_balance_batch")),
    ).order_by(JournalEntry.entry_date)).all()
    return [_entry_out(db, row) for row in rows]


@router.post("/opening-balances", status_code=201)
def create_opening_balances(company_id: str, payload: OpeningBalancesInput,
                            user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Legacy single-journal opening trial balance; use the controlled batch workflow for new setups."""
    _member(db, company_id, user, write=True)
    company_lock = db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    if company_lock is None:
        raise HTTPException(404, "Company not found")
    _, base_currency = _company(db, company_id)
    existing = db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type.in_(("opening_balance", "opening_balance_batch")),
    ).with_for_update())
    if existing:
        raise HTTPException(409, "Opening balances have already been initialized for this company")
    from app.procurement.opening_balance_models import OpeningBalanceBatch
    existing_batch = db.scalar(select(OpeningBalanceBatch.id).where(
        OpeningBalanceBatch.company_id == company_id
    ).limit(1).with_for_update())
    if existing_batch:
        raise HTTPException(409, "Opening balances have already been initialized for this company")
    later_activity = db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date >= payload.entry_date,
    )) or 0
    if later_activity:
        raise HTTPException(409, "Opening balances must be entered before posting transactions on or after the opening date")
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == payload.period_id
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= payload.entry_date <= period.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the opening date")
    account_ids = list(dict.fromkeys(line.account_id for line in payload.lines))
    accounts = db.scalars(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id, LedgerAccount.id.in_(account_ids),
        LedgerAccount.is_active.is_(True),
    ).with_for_update()).all()
    account_map = {a.id: a for a in accounts}
    if len(account_map) != len(account_ids):
        raise HTTPException(422, "Every opening balance account must be active and belong to this company")
    blocked = {"inventory", "accounts_receivable", "accounts_payable", "accruals",
               "payroll_payable", "employee_reimbursements_payable", "payroll_deductions_payable"}
    if any(account_map[line.account_id].system_key in blocked for line in payload.lines):
        raise HTTPException(422, "Subledger control balances must be initialized through their dedicated workflows")
    journal_payload = JournalEntryCreate(
        period_id=payload.period_id, entry_date=payload.entry_date,
        description=payload.description, currency=base_currency,
        exchange_rate=Decimal("1"), reference_type="opening_balance",
        reference_id=payload.entry_date.isoformat(),
        idempotency_key=f"opening-balance:{company_id}", lines=payload.lines,
    )
    return create_entry(company_id, journal_payload, user, db)


# Controlled financial year setup, year-end close, and tax summary foundations.

class YearEndCloseInput(BaseModel):
    start_date: date
    end_date: date
    period_id: str


@router.post("/year-end/prepare", status_code=201)
def prepare_year_end_close(company_id: str, payload: YearEndCloseInput,
                           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Prepare, but never auto-post, the P&L closing journal for a fiscal year."""
    _member(db, company_id, user, write=True)
    if payload.end_date < payload.start_date:
        raise HTTPException(422, "Year-end date range is invalid")
    _ensure_opening_batches_finalized(db, company_id, payload.start_date, payload.end_date)
    _, base_currency = _company(db, company_id)
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.id == payload.period_id,
    ).with_for_update())
    if period is None or period.status != "open" or not (period.start_date <= payload.end_date <= period.end_date):
        raise HTTPException(409, "Choose an open fiscal period containing the year-end date")
    reference_id = f"{payload.start_date.isoformat()}:{payload.end_date.isoformat()}"
    existing_close_reversal = aliased(JournalEntry)
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "year_end_close",
        JournalEntry.reference_id == reference_id,
        ~select(existing_close_reversal.id).where(
            existing_close_reversal.company_id == company_id,
            existing_close_reversal.reference_type == "reversal",
            existing_close_reversal.reference_id == JournalEntry.id,
            existing_close_reversal.status == "posted",
        ).exists(),
    ).order_by(JournalEntry.created_at.desc()).with_for_update())
    if existing:
        return _entry_out(db, existing)
    drafts = db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == company_id,
        JournalEntry.entry_date >= payload.start_date,
        JournalEntry.entry_date <= payload.end_date,
        JournalEntry.status == "draft",
    )) or 0
    if drafts:
        raise HTTPException(409, "Post or remove all draft journals dated in the fiscal year before preparing its close")
    pending_supplier_payments = _count_supplier_installments_awaiting_ledger(
        db, company_id, payload.start_date, payload.end_date,
    )
    if pending_supplier_payments:
        raise HTTPException(
            409,
            f"Post or reconcile {pending_supplier_payments} externally paid supplier installment(s) before preparing year-end close",
        )
    open_bank_statements = _count_open_bank_statements(
        db, company_id, payload.start_date, payload.end_date,
    )
    if open_bank_statements:
        raise HTTPException(
            409,
            f"Reconcile {open_bank_statements} bank statement(s) overlapping this fiscal year before preparing year-end close",
        )
    from app.procurement.inventory_models import InventoryCostTransaction, InventoryMovement
    pending_costs = db.scalar(select(func.count(InventoryCostTransaction.id)).join(
        InventoryMovement, and_(
            InventoryMovement.id == InventoryCostTransaction.movement_id,
            InventoryMovement.company_id == company_id,
        )
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.accounting_status == "pending_period",
        InventoryMovement.created_at >= datetime.combine(payload.start_date, datetime.min.time(), tzinfo=timezone.utc),
        InventoryMovement.created_at < datetime.combine(payload.end_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
    )) or 0
    if pending_costs:
        raise HTTPException(409, "Prepare and post all pending inventory valuation journals before year-end close")
    totals = db.execute(select(
        LedgerAccount,
        func.coalesce(func.sum(JournalLine.base_debit), 0),
        func.coalesce(func.sum(JournalLine.base_credit), 0),
    ).join(JournalLine, and_(
        JournalLine.company_id == company_id,
        JournalLine.account_id == LedgerAccount.id,
    )).join(JournalEntry, and_(
        JournalEntry.company_id == company_id,
        JournalEntry.id == JournalLine.entry_id,
    )).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.account_type.in_(("revenue", "expense")),
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date >= payload.start_date,
        JournalEntry.entry_date <= payload.end_date,
    ).group_by(LedgerAccount.id).order_by(LedgerAccount.code)).all()
    closing_lines = []
    net_income = Decimal("0")
    for account, debit_value, credit_value in totals:
        debit = Decimal(str(debit_value)).quantize(Q4, rounding=ROUND_HALF_UP)
        credit = Decimal(str(credit_value)).quantize(Q4, rounding=ROUND_HALF_UP)
        net_debit = debit - credit
        if net_debit > 0:
            closing_lines.append((account, Decimal("0"), net_debit))
        elif net_debit < 0:
            closing_lines.append((account, -net_debit, Decimal("0")))
        if account.account_type == "revenue":
            net_income += credit - debit
        else:
            net_income -= debit - credit
    if not closing_lines:
        raise HTTPException(409, "There are no posted revenue or expense balances to close for this date range")
    retained = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == "retained_earnings",
        LedgerAccount.is_active.is_(True),
    ).with_for_update())
    if retained is None:
        retained = db.scalar(select(LedgerAccount).where(
            LedgerAccount.company_id == company_id,
            LedgerAccount.code == "3100",
        ).with_for_update())
        if retained is not None and (retained.account_type != "equity" or retained.normal_balance != "credit" or not retained.is_active):
            raise HTTPException(409, "Account code 3100 conflicts with the retained earnings mapping")
        if retained is None:
            retained = LedgerAccount(company_id=company_id, code="3100", name="Retained earnings",
                account_type="equity", normal_balance="credit", system_key="retained_earnings", is_active=True)
            db.add(retained)
            db.flush()
        else:
            retained.system_key = "retained_earnings"
    net_income = net_income.quantize(Q4, rounding=ROUND_HALF_UP)
    if net_income > 0:
        closing_lines.append((retained, Decimal("0"), net_income))
    elif net_income < 0:
        closing_lines.append((retained, -net_income, Decimal("0")))
    total_debit = sum((d for _, d, _ in closing_lines), Decimal("0"))
    total_credit = sum((c for _, _, c in closing_lines), Decimal("0"))
    if total_debit <= 0 or total_debit != total_credit:
        raise HTTPException(422, "Year-end closing journal is not balanced; review source account balances")
    close_generation = int(db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "year_end_close",
        JournalEntry.reference_id == reference_id,
    )) or 0)
    entry_id = str(uuid4())
    canonical = {"company_id": company_id, "range": reference_id,
        "generation": close_generation,
        "lines": [{"account_id": a.id, "debit": str(d), "credit": str(c)} for a, d, c in closing_lines]}
    request_hash = sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    entry = JournalEntry(
        id=entry_id, company_id=company_id, period_id=period.id,
        entry_number=f"YE-{payload.end_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=payload.end_date, description=f"Year-end close {reference_id}",
        currency=base_currency, base_currency=base_currency, exchange_rate=Decimal("1"),
        status="draft", reference_type="year_end_close", reference_id=reference_id,
        idempotency_key=f"year-end-close:{company_id}:{reference_id}:{close_generation}",
        request_hash=request_hash, created_by=user.id,
    )
    db.add(entry)
    db.flush()
    for account, debit, credit in closing_lines:
        db.add(JournalLine(company_id=company_id, entry_id=entry.id, account_id=account.id,
            description=f"Year-end close — {account.code} {account.name}"[:300],
            debit=debit, credit=credit, base_debit=debit, base_credit=credit))
    try:
        db.commit()
        db.refresh(entry)
    except IntegrityError:
        db.rollback()
        fallback_reversal = aliased(JournalEntry)
        existing = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "year_end_close",
            JournalEntry.reference_id == reference_id,
            ~select(fallback_reversal.id).where(
                fallback_reversal.company_id == company_id,
                fallback_reversal.reference_type == "reversal",
                fallback_reversal.reference_id == JournalEntry.id,
                fallback_reversal.status == "posted",
            ).exists(),
        ).order_by(JournalEntry.created_at.desc()))
        if existing:
            return _entry_out(db, existing)
        raise HTTPException(409, "Year-end close journal could not be created")
    return {**_entry_out(db, entry), "net_income": str(net_income),
        "message": "Draft only. Review and post this journal before finalizing the year."}


@router.post("/year-end/finalize")
def finalize_year_end(company_id: str, payload: YearEndCloseInput,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Close every fiscal period in the supplied year only after its close journal is posted."""
    _member(db, company_id, user, write=True)
    if payload.end_date < payload.start_date:
        raise HTTPException(422, "Year-end date range is invalid")
    _ensure_opening_batches_finalized(db, company_id, payload.start_date, payload.end_date)
    reference_id = f"{payload.start_date.isoformat()}:{payload.end_date.isoformat()}"
    close_reversal = aliased(JournalEntry)
    close_entry = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.reference_type == "year_end_close",
        JournalEntry.reference_id == reference_id,
        ~select(close_reversal.id).where(
            close_reversal.company_id == company_id,
            close_reversal.reference_type == "reversal",
            close_reversal.reference_id == JournalEntry.id,
            close_reversal.status == "posted",
        ).exists(),
    ).order_by(JournalEntry.created_at.desc()).with_for_update())
    if close_entry is None or close_entry.status != "posted":
        raise HTTPException(409, "Post the year-end closing journal in the General Ledger before finalizing the year")
    selected_period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id, FiscalPeriod.id == payload.period_id
    ))
    if selected_period is None or selected_period.start_date < payload.start_date or selected_period.end_date > payload.end_date or selected_period.id != close_entry.period_id:
        raise HTTPException(409, "Select the same fiscal period that contains the posted year-end journal")
    from app.procurement.inventory_models import InventoryCostTransaction, InventoryMovement
    pending_costs = db.scalar(select(func.count(InventoryCostTransaction.id)).join(
        InventoryMovement, and_(InventoryMovement.id == InventoryCostTransaction.movement_id,
            InventoryMovement.company_id == company_id)
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.accounting_status == "pending_period",
        InventoryMovement.created_at >= datetime.combine(payload.start_date, datetime.min.time(), tzinfo=timezone.utc),
        InventoryMovement.created_at < datetime.combine(payload.end_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
    )) or 0
    if pending_costs:
        raise HTTPException(409, "Pending inventory valuation journals appeared after preparation; resolve them before finalizing the year")
    open_bank_statements = _count_open_bank_statements(
        db, company_id, payload.start_date, payload.end_date,
    )
    if open_bank_statements:
        raise HTTPException(
            409,
            f"Reconcile {open_bank_statements} bank statement(s) overlapping this fiscal year before finalizing it",
        )
    periods = db.scalars(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.start_date >= payload.start_date,
        FiscalPeriod.end_date <= payload.end_date,
    ).order_by(FiscalPeriod.start_date).with_for_update()).all()
    if not periods or periods[0].start_date != payload.start_date or periods[-1].end_date != payload.end_date:
        raise HTTPException(409, "Fiscal periods must fully cover the requested year without partial periods")
    cursor = payload.start_date
    for item in periods:
        if item.start_date != cursor:
            raise HTTPException(409, "Fiscal periods contain a gap or overlap; resolve the fiscal calendar before closing")
        cursor = item.end_date + timedelta(days=1)
    if cursor != payload.end_date + timedelta(days=1):
        raise HTTPException(409, "Fiscal periods do not continuously cover the requested year")
    drafts = db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == company_id,
        JournalEntry.entry_date >= payload.start_date,
        JournalEntry.entry_date <= payload.end_date,
        JournalEntry.status == "draft",
    )) or 0
    if drafts:
        raise HTTPException(409, "All draft journals must be posted or removed before finalizing the year")
    pending_supplier_payments = _count_supplier_installments_awaiting_ledger(
        db, company_id, payload.start_date, payload.end_date,
    )
    if pending_supplier_payments:
        raise HTTPException(
            409,
            f"Post or reconcile {pending_supplier_payments} externally paid supplier installment(s) before finalizing the year",
        )
    for item in periods:
        if item.status == "open":
            item.status = "closed"
            item.closed_at = datetime.now(timezone.utc)
            item.closed_by = user.id
    db.commit()
    return {"closed_periods": len(periods), "start_date": payload.start_date,
        "end_date": payload.end_date, "year_end_journal_id": close_entry.id,
        "message": "Fiscal periods closed. The year-end closing journal remains part of the posted audit trail."}


@router.get("/tax-summary")
def tax_summary(company_id: str, from_date: date, to_date: date,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Management summary of posted tax-control accounts; not a statutory tax return."""
    _member(db, company_id, user)
    if to_date < from_date:
        raise HTTPException(422, "End date must not precede start date")
    company, base_currency = _company(db, company_id)
    rows = db.execute(select(
        LedgerAccount.system_key,
        func.coalesce(func.sum(JournalLine.base_debit), 0),
        func.coalesce(func.sum(JournalLine.base_credit), 0),
    ).join(JournalLine, and_(
        JournalLine.company_id == company_id,
        JournalLine.account_id == LedgerAccount.id,
    )).join(JournalEntry, and_(
        JournalEntry.company_id == company_id,
        JournalEntry.id == JournalLine.entry_id,
    )).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key.in_(("tax_payable", "vat_input")),
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
        JournalEntry.entry_date >= from_date,
        JournalEntry.entry_date <= to_date,
    ).group_by(LedgerAccount.system_key)).all()
    totals = {key: (Decimal(str(debit)), Decimal(str(credit))) for key, debit, credit in rows}
    payable_debit, payable_credit = totals.get("tax_payable", (Decimal("0"), Decimal("0")))
    input_debit, input_credit = totals.get("vat_input", (Decimal("0"), Decimal("0")))
    output_tax = (payable_credit - payable_debit).quantize(Q4, rounding=ROUND_HALF_UP)
    recoverable_tax = (input_debit - input_credit).quantize(Q4, rounding=ROUND_HALF_UP)
    return {"country": company.country, "base_currency": base_currency,
        "from_date": from_date, "to_date": to_date,
        "output_tax_payable": str(output_tax), "input_tax_recoverable": str(recoverable_tax),
        "net_tax_position": str(output_tax - recoverable_tax),
        "scope": "Posted general-ledger tax-control accounts only",
        "disclaimer": "Management summary only. Tax codes, jurisdiction-specific rules, filing formats, e-invoicing, and legal compliance are not implemented."}
