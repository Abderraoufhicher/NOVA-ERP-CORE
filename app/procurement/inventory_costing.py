"""Moving weighted-average inventory costing services for NOVA."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
import json
from datetime import date, datetime, timezone
from hashlib import sha256
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.procurement.models import Company
from app.procurement.inventory_models import (
    InventoryValuationBalance, InventoryCostTransaction, InventoryCostAdjustment, InventoryWACReplayAdjustment, InventoryMovement, InventoryBalance,
)
from app.procurement.general_ledger_models import (
    FiscalPeriod, LedgerAccount, JournalEntry, JournalLine,
)

Q4 = Decimal("0.0001")
Q8 = Decimal("0.00000001")
MAX_INVENTORY_QUANTITY = Decimal("99999999999999.9999")
MAX_INVENTORY_UNIT_COST = Decimal("999999999999.99999999")
MAX_INVENTORY_EXCHANGE_RATE = Decimal("9999999999.99999999")
MAX_INVENTORY_TOTAL_COST = Decimal("9999999999999999.9999")


def _money(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise HTTPException(422, "Inventory monetary values must be finite")
    with localcontext() as context:
        context.prec = 60
        return number.quantize(Q4, rounding=ROUND_HALF_UP)


def _rate(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise HTTPException(422, "Inventory unit costs and exchange rates must be finite")
    with localcontext() as context:
        context.prec = 60
        return number.quantize(Q8, rounding=ROUND_HALF_UP)




def _json_safe(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value

def _company_currency(db: Session, company_id: str) -> str:
    company = db.scalar(select(Company).where(Company.id == company_id))
    if company is None:
        raise HTTPException(404, "Company not found")
    currency = str(company.currency or "").upper()
    if len(currency) != 3 or not all("A" <= char <= "Z" for char in currency):
        raise HTTPException(409, "Set a valid company base currency before valuing inventory")
    return currency


def _validate_pool_matches_physical_stock(
    db: Session, *, company_id: str, warehouse_id: str, item_id: str,
    pool: InventoryValuationBalance | None, movement_type: str, quantity: Decimal,
):
    physical_after = Decimal(str(db.scalar(select(
        func.coalesce(func.sum(InventoryBalance.quantity), 0)
    ).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse_id,
        InventoryBalance.item_id == item_id,
    )) or 0))
    qty = Decimal(str(quantity))
    if movement_type == "valuation_seed":
        if pool is not None or physical_after != qty:
            raise HTTPException(
                409,
                "Initial valuation must cover the exact existing physical quantity and cannot overwrite an existing valuation pool",
            )
        return
    incoming_types = {"receipt", "opening_balance", "adjustment_in", "stock_return", "transfer_in"}
    outgoing_types = {"issue", "transfer_out", "adjustment_out"}
    if movement_type in incoming_types:
        expected_before = physical_after - qty
    elif movement_type in outgoing_types:
        expected_before = physical_after + qty
    else:
        raise HTTPException(409, "Unsupported inventory movement for physical/valuation reconciliation")
    if expected_before < 0:
        raise HTTPException(409, "Physical stock movement does not reconcile to a non-negative pre-movement balance")
    valued_before = Decimal(str(pool.quantity)) if pool is not None else Decimal("0")
    if valued_before != expected_before:
        raise HTTPException(
            409,
            "Physical on-hand quantity does not match the moving weighted-average valuation pool; reconcile the discrepancy before this movement",
        )


def _pool(db: Session, company_id: str, warehouse_id: str, item_id: str, currency: str):
    row = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse_id,
        InventoryValuationBalance.item_id == item_id,
    ).with_for_update())
    if row is None:
        row = InventoryValuationBalance(
            company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
            currency=currency, quantity=Decimal("0"), total_cost=Decimal("0"),
            average_unit_cost=Decimal("0"),
        )
        db.add(row)
        db.flush()
    elif row.currency != currency:
        raise HTTPException(409, "Inventory valuation currency differs from the company base currency")
    return row


def _assert_inventory_cost_journal_link(tx, journal, *, reversed_posted: bool = False):
    if tx.journal_entry_id:
        expected_status = (
            "posted" if journal is not None and journal.status == "posted"
            else "draft_created"
        )
        if (
            journal is None
            or journal.reference_type != "inventory_cost"
            or journal.reference_id != tx.movement_id
            or journal.idempotency_key != f"inventory_cost:{tx.movement_id}"
            or journal.currency != tx.currency
            or journal.base_currency != tx.currency
            or journal.exchange_rate is None
            or Decimal(str(journal.exchange_rate)) != Decimal("1")
            or journal.status not in ("draft", "posted")
            or tx.accounting_status != expected_status
        ):
            raise HTTPException(409, "The existing inventory cost journal link is missing or inconsistent")
        if journal.status == "posted" and reversed_posted:
            raise HTTPException(409, "The existing inventory cost journal has been reversed; reconcile it before retrying")
    elif tx.accounting_status not in ("pending_period", "zero_value") and not (
        getattr(tx, "movement_type", None) in ("transfer_out", "transfer_in")
        and tx.accounting_status == "not_required"
    ):
        raise HTTPException(409, "The existing inventory cost transaction is missing its required journal")


def _assert_cost_transaction_journal_integrity(db, tx):
    journal = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == tx.company_id,
        JournalEntry.id == tx.journal_entry_id,
    ).with_for_update()) if tx.journal_entry_id else None
    reversed_posted = bool(journal is not None and db.scalar(select(JournalEntry.id).where(
        JournalEntry.company_id == tx.company_id,
        JournalEntry.reference_type == "reversal",
        JournalEntry.reference_id == journal.id,
        JournalEntry.status == "posted",
    ).limit(1)))
    _assert_inventory_cost_journal_link(tx, journal, reversed_posted=reversed_posted)


def _existing(db, company_id, movement_id):
    return db.scalar(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.movement_id == movement_id,
    ))


def _ensure_gl_account(db: Session, company_id: str, key: str):
    specs = {
        "inventory": ("1200", "Inventory", "asset", "debit"),
        "cogs": ("5000", "Cost of goods sold", "expense", "debit"),
        "accruals": ("2200", "Goods received not invoiced", "liability", "credit"),
        "equity": ("3000", "Opening inventory clearing", "equity", "credit"),
        "other_income": ("4100", "Inventory count gains", "revenue", "credit"),
        "operating_expenses": ("6000", "Inventory count losses", "expense", "debit"),
    }
    code, name, account_type, normal = specs[key]
    account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == key,
    ).with_for_update())
    if account is not None:
        if not account.is_active:
            raise HTTPException(409, f"The {key} general-ledger account is inactive")
        return account
    # Serialize first-time system-account creation across different warehouses.
    db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == key,
    ).with_for_update())
    if account is not None:
        if not account.is_active:
            raise HTTPException(409, f"The {key} general-ledger account is inactive")
        return account
    base_code = code
    suffix = 0
    while db.scalar(select(LedgerAccount.id).where(
        LedgerAccount.company_id == company_id, LedgerAccount.code == code,
    )) is not None:
        suffix += 1
        code = f"SYS-{base_code}-{key[:8].upper()}" if suffix == 1 else f"SYS-{base_code}-{key[:5].upper()}-{suffix}"
    account = LedgerAccount(
        company_id=company_id, code=code, name=name,
        account_type=account_type, normal_balance=normal, system_key=key,
    )
    db.add(account)
    db.flush()
    return account


def _create_inventory_draft_journal(db: Session, tx: InventoryCostTransaction,
                                    movement: InventoryMovement, user_id: int,
                                    period_override: FiscalPeriod | None = None):
    # Warehouse-to-warehouse transfers only move the valuation pool; they do not
    # change the company's total inventory asset or profit.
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
    if pair is None:
        tx.accounting_status = "not_required"
        return
    amount = Decimal(str(tx.total_cost)).quantize(Q4, rounding=ROUND_HALF_UP)
    if amount <= 0:
        tx.accounting_status = "zero_value"
        return
    entry_date = (movement.created_at.date() if movement.created_at else date.today())
    if period_override is not None:
        period = db.scalar(select(FiscalPeriod).where(
            FiscalPeriod.company_id == tx.company_id,
            FiscalPeriod.id == period_override.id,
            FiscalPeriod.status == "open",
            FiscalPeriod.start_date <= entry_date,
            FiscalPeriod.end_date >= entry_date,
        ).with_for_update())
        if period is None:
            raise HTTPException(409, "The selected open fiscal period does not contain this inventory movement date")
    else:
        period = db.scalar(select(FiscalPeriod).where(
            FiscalPeriod.company_id == tx.company_id,
            FiscalPeriod.status == "open",
            FiscalPeriod.start_date <= entry_date,
            FiscalPeriod.end_date >= entry_date,
        ).order_by(FiscalPeriod.start_date.desc()).with_for_update())
    if period is None:
        tx.accounting_status = "pending_period"
        return
    request_hash = sha256(
        f"inventory-cost:{movement.id}:{amount}:{pair[0]}:{pair[1]}".encode()
    ).hexdigest()
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == tx.company_id,
        JournalEntry.idempotency_key == f"inventory_cost:{movement.id}",
    ))
    if existing is not None:
        if (
            existing.reference_type != "inventory_cost"
            or existing.reference_id != movement.id
            or existing.period_id != period.id
            or existing.entry_date != entry_date
            or existing.currency != tx.currency
            or existing.base_currency != tx.currency
            or Decimal(str(existing.exchange_rate)) != Decimal("1")
            or existing.request_hash != request_hash
            or existing.status not in ("draft", "posted")
        ):
            raise HTTPException(409, "An existing journal conflicts with the immutable inventory cost source")
        debit_account = _ensure_gl_account(db, tx.company_id, pair[0])
        credit_account = _ensure_gl_account(db, tx.company_id, pair[1])
        existing_lines = list(db.scalars(select(JournalLine).where(
            JournalLine.company_id == tx.company_id,
            JournalLine.entry_id == existing.id,
        )).all())
        valid_debit = [
            line for line in existing_lines
            if line.account_id == debit_account.id
            and Decimal(str(line.debit)) == amount
            and Decimal(str(line.credit)) == 0
            and Decimal(str(line.base_debit)) == amount
            and Decimal(str(line.base_credit)) == 0
        ]
        valid_credit = [
            line for line in existing_lines
            if line.account_id == credit_account.id
            and Decimal(str(line.debit)) == 0
            and Decimal(str(line.credit)) == amount
            and Decimal(str(line.base_debit)) == 0
            and Decimal(str(line.base_credit)) == amount
        ]
        if len(existing_lines) != 2 or len(valid_debit) != 1 or len(valid_credit) != 1:
            raise HTTPException(409, "The existing inventory cost journal lines do not match the source valuation")
        tx.journal_entry_id = existing.id
        tx.accounting_status = "draft_created" if existing.status == "draft" else "posted"
        return
    debit_account = _ensure_gl_account(db, tx.company_id, pair[0])
    credit_account = _ensure_gl_account(db, tx.company_id, pair[1])
    entry_id = str(uuid4())
    entry = JournalEntry(
        id=entry_id, company_id=tx.company_id, period_id=period.id,
        entry_number=f"JE-{entry_date:%Y%m%d}-{entry_id[:8].upper()}",
        entry_date=entry_date,
        description=f"Inventory {tx.movement_type} costing · {movement.id}",
        currency=tx.currency, base_currency=tx.currency, exchange_rate=Decimal("1"),
        status="draft", reference_type="inventory_cost", reference_id=movement.id,
        idempotency_key=f"inventory_cost:{movement.id}", request_hash=request_hash,
        created_by=user_id,
    )
    db.add(entry)
    db.flush()
    db.add_all([
        JournalLine(
            company_id=tx.company_id, entry_id=entry.id, account_id=debit_account.id,
            # Batch 3: tag the expense side with the project so a
            # posted issue journal lands in project GL actuals once.
            project_id=(getattr(movement, "project_id", None)
                        if debit_account.account_type == "expense"
                        else None),
            description=f"Inventory {tx.movement_type}", debit=amount, credit=Decimal("0"),
            base_debit=amount, base_credit=Decimal("0"),
        ),
        JournalLine(
            company_id=tx.company_id, entry_id=entry.id, account_id=credit_account.id,
            project_id=(getattr(movement, "project_id", None)
                        if credit_account.account_type == "expense"
                        else None),
            description=f"Inventory {tx.movement_type}", debit=Decimal("0"), credit=amount,
            base_debit=Decimal("0"), base_credit=amount,
        ),
    ])
    tx.journal_entry_id = entry.id
    tx.accounting_status = "draft_created"


def _record(db, *, company_id, warehouse_id, item_id, movement, reference_movement_id,
            movement_type, currency, quantity, unit_cost, total_cost, pool, user_id,
            source_currency: str | None = None, exchange_rate: Decimal | None = None):
    quantity = Decimal(str(quantity))
    unit_cost = Decimal(str(unit_cost))
    total_cost = Decimal(str(total_cost))
    after_qty = Decimal(str(pool.quantity))
    after_value = Decimal(str(pool.total_cost))
    after_average = Decimal(str(pool.average_unit_cost))
    if movement_type in ("issue", "transfer_out", "adjustment_out"):
        before_qty, before_value = after_qty + quantity, after_value + total_cost
    else:
        before_qty, before_value = after_qty - quantity, after_value - total_cost
    stored_rate = _rate(Decimal(str(exchange_rate if exchange_rate is not None else 1)))
    if stored_rate <= 0 or stored_rate > MAX_INVENTORY_EXCHANGE_RATE:
        raise HTTPException(422, "Inventory exchange rate exceeds the supported database precision")
    numeric_values = (quantity, unit_cost, total_cost, before_qty, after_qty, before_value, after_value, after_average)
    if any(not value.is_finite() for value in numeric_values):
        raise HTTPException(422, "Inventory valuation values must be finite")
    if (
        quantity <= 0 or quantity > MAX_INVENTORY_QUANTITY
        or unit_cost < 0 or unit_cost > MAX_INVENTORY_UNIT_COST
        or total_cost < 0 or total_cost > MAX_INVENTORY_TOTAL_COST
        or before_qty < 0 or before_qty > MAX_INVENTORY_QUANTITY
        or after_qty < 0 or after_qty > MAX_INVENTORY_QUANTITY
        or before_value < 0 or before_value > MAX_INVENTORY_TOTAL_COST
        or after_value < 0 or after_value > MAX_INVENTORY_TOTAL_COST
        or after_average < 0 or after_average > MAX_INVENTORY_UNIT_COST
    ):
        raise HTTPException(422, "Inventory valuation exceeds the supported database precision")
    tx = InventoryCostTransaction(
        company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        movement_id=movement.id, reference_movement_id=reference_movement_id,
        movement_type=movement_type, currency=currency, quantity=quantity,
        source_currency=(source_currency or currency).upper(),
        exchange_rate=stored_rate,
        unit_cost=unit_cost, total_cost=total_cost,
        quantity_before=before_qty, quantity_after=after_qty,
        value_before=before_value, value_after=after_value,
        created_by=user_id,
    )
    db.add(tx)
    db.flush()
    _create_inventory_draft_journal(db, tx, movement, user_id)
    db.flush()
    return tx


def receive_cost(db: Session, *, company_id: str, warehouse_id: str, item_id: str,
                 movement: InventoryMovement, quantity: Decimal, unit_price: Decimal,
                 purchase_currency: str, exchange_rate: Decimal | None, user_id: int,
                 movement_type: str = "receipt", reference_movement_id: str | None = None):
    currency = _company_currency(db, company_id)
    qty = Decimal(str(quantity))
    if (
        movement.company_id != company_id
        or movement.warehouse_id != warehouse_id
        or movement.item_id != item_id
        or movement_type not in {"receipt", "valuation_seed", "opening_balance", "adjustment_in"}
        or movement.movement_type != movement_type
        or Decimal(str(movement.quantity)) != qty
    ):
        raise HTTPException(
            409,
            "Inventory cost inputs must match the source movement company, warehouse, item, type, and quantity.",
        )
    if not qty.is_finite() or qty <= 0:
        raise HTTPException(422, "Receipt quantity must be a finite positive value")
    raw_unit_price = Decimal(str(unit_price))
    if not raw_unit_price.is_finite() or raw_unit_price < 0:
        raise HTTPException(422, "Receipt unit price must be a finite non-negative value")
    purchase_currency = str(purchase_currency or "").upper()
    if len(purchase_currency) != 3 or not all("A" <= char <= "Z" for char in purchase_currency):
        raise HTTPException(409, "Purchase order currency is invalid")
    if exchange_rate is None:
        raw_rate = Decimal("1") if purchase_currency == currency else None
    else:
        raw_rate = Decimal(str(exchange_rate))
    if raw_rate is None:
        raise HTTPException(422, f"An exchange rate ({currency} per 1 {purchase_currency}) is required for this receipt")
    if (
        not raw_rate.is_finite()
        or raw_rate <= 0
        or raw_rate > MAX_INVENTORY_EXCHANGE_RATE
    ):
        raise HTTPException(422, "Exchange rate must be finite, positive, and within the supported database precision")
    if purchase_currency == currency and raw_rate != 1:
        raise HTTPException(422, "Exchange rate must be 1 when purchase currency equals company base currency")
    rate = _rate(raw_rate)
    if rate <= 0:
        raise HTTPException(422, "Exchange rate is too small to represent at the supported precision")
    base_unit_cost = _rate(raw_unit_price * rate)
    if (
        not base_unit_cost.is_finite()
        or base_unit_cost < 0
        or base_unit_cost > MAX_INVENTORY_UNIT_COST
    ):
        raise HTTPException(422, "Receipt unit cost exceeds the supported inventory precision")
    total = _money(qty * base_unit_cost)
    if total > MAX_INVENTORY_TOTAL_COST:
        raise HTTPException(422, "Receipt total cost exceeds the supported inventory precision")
    existing = _existing(db, company_id, movement.id)
    if existing:
        if (
            existing.warehouse_id != warehouse_id
            or existing.item_id != item_id
            or existing.movement_type != movement_type
            or Decimal(str(existing.quantity)) != qty
            or existing.currency != currency
            or Decimal(str(existing.unit_cost)) != base_unit_cost
            or Decimal(str(existing.total_cost)) != total
            or existing.source_currency != purchase_currency
            or existing.exchange_rate is None
            or Decimal(str(existing.exchange_rate)) != rate
            or existing.reference_movement_id != reference_movement_id
        ):
            raise HTTPException(
                409,
                "An inventory cost transaction already exists for this movement with different costing inputs; reconcile it instead of replaying the receipt.",
            )
        _assert_cost_transaction_journal_integrity(db, existing)
        return existing
    existing_pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse_id,
        InventoryValuationBalance.item_id == item_id,
    ).with_for_update())
    _validate_pool_matches_physical_stock(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        pool=existing_pool, movement_type=movement_type, quantity=qty,
    )
    pool = existing_pool or _pool(db, company_id, warehouse_id, item_id, currency)
    before_qty, before_value = Decimal(str(pool.quantity)), Decimal(str(pool.total_cost))
    pool.quantity = before_qty + qty
    pool.total_cost = _money(before_value + total)
    pool.average_unit_cost = _rate(pool.total_cost / pool.quantity) if pool.quantity else Decimal("0")
    return _record(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        movement=movement, reference_movement_id=reference_movement_id,
        movement_type=movement_type, currency=currency, quantity=qty,
        unit_cost=base_unit_cost, total_cost=total, pool=pool, user_id=user_id,
        source_currency=purchase_currency, exchange_rate=rate,
    )


def issue_cost(db: Session, *, company_id: str, warehouse_id: str, item_id: str,
               movement: InventoryMovement, quantity: Decimal, user_id: int):
    currency = _company_currency(db, company_id)
    qty = Decimal(str(quantity))
    if (
        movement.company_id != company_id
        or movement.warehouse_id != warehouse_id
        or movement.item_id != item_id
        or movement.movement_type not in {"issue", "transfer_out", "adjustment_out"}
        or Decimal(str(movement.quantity)) != qty
        or qty <= 0
    ):
        raise HTTPException(
            409,
            "Inventory issue costing inputs must match the source movement company, warehouse, item, type, and quantity.",
        )
    existing = _existing(db, company_id, movement.id)
    if existing:
        if (
            existing.warehouse_id != warehouse_id
            or existing.item_id != item_id
            or existing.movement_type != movement.movement_type
            or Decimal(str(existing.quantity)) != qty
            or existing.currency != currency
            or existing.reference_movement_id is not None
            or existing.source_currency != currency
            or existing.exchange_rate is None
            or Decimal(str(existing.exchange_rate)) != Decimal("1")
        ):
            raise HTTPException(409, "Existing inventory issue cost transaction does not match the source movement")
        _assert_cost_transaction_journal_integrity(db, existing)
        return existing
    pool = _pool(db, company_id, warehouse_id, item_id, currency)
    _validate_pool_matches_physical_stock(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        pool=pool, movement_type=movement.movement_type, quantity=qty,
    )
    before_qty, before_value = Decimal(str(pool.quantity)), Decimal(str(pool.total_cost))
    if qty <= 0 or before_qty < qty:
        raise HTTPException(409, "Insufficient valued inventory; receive or initialize stock with a valid cost first")
    avg = _rate(before_value / before_qty) if before_qty else Decimal("0")
    total = before_value if qty == before_qty else min(before_value, _money(qty * avg))
    unit = _rate(total / qty)
    pool.quantity = before_qty - qty
    pool.total_cost = _money(before_value - total)
    if pool.quantity == 0:
        pool.total_cost = Decimal("0")
        pool.average_unit_cost = Decimal("0")
    else:
        pool.average_unit_cost = _rate(pool.total_cost / pool.quantity)
    return _record(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        movement=movement, reference_movement_id=None, movement_type=movement.movement_type,
        currency=currency, quantity=qty, unit_cost=unit, total_cost=total,
        pool=pool, user_id=user_id,
    )


def transfer_cost(db: Session, *, company_id: str, source_warehouse_id: str,
                  destination_warehouse_id: str, item_id: str, outgoing: InventoryMovement,
                  incoming: InventoryMovement, quantity: Decimal, user_id: int):
    qty = Decimal(str(quantity))
    if (
        source_warehouse_id == destination_warehouse_id
        or outgoing.company_id != company_id
        or incoming.company_id != company_id
        or outgoing.warehouse_id != source_warehouse_id
        or incoming.warehouse_id != destination_warehouse_id
        or outgoing.item_id != item_id
        or incoming.item_id != item_id
        or outgoing.movement_type != "transfer_out"
        or incoming.movement_type != "transfer_in"
        or outgoing.reference_type != "stock_transfer"
        or incoming.reference_type != "stock_transfer"
        or not outgoing.reference_id
        or outgoing.reference_id != incoming.reference_id
        or Decimal(str(outgoing.quantity)) != qty
        or Decimal(str(incoming.quantity)) != qty
        or qty <= 0
    ):
        raise HTTPException(409, "Inventory transfer costing inputs must match both source and destination movements.")
    prior_source_tx = _existing(db, company_id, outgoing.id)
    prior_destination_tx = _existing(db, company_id, incoming.id)
    if prior_destination_tx is not None and prior_source_tx is None:
        raise HTTPException(
            409,
            "A destination transfer valuation exists without its source valuation; reconcile the transfer before retrying.",
        )
    source_tx = issue_cost(
        db, company_id=company_id, warehouse_id=source_warehouse_id, item_id=item_id,
        movement=outgoing, quantity=quantity, user_id=user_id,
    )
    currency = source_tx.currency
    existing_incoming_tx = prior_destination_tx
    if existing_incoming_tx:
        if (
            existing_incoming_tx.warehouse_id != destination_warehouse_id
            or existing_incoming_tx.item_id != item_id
            or existing_incoming_tx.movement_type != "transfer_in"
            or existing_incoming_tx.reference_movement_id != outgoing.id
            or Decimal(str(existing_incoming_tx.quantity)) != qty
            or existing_incoming_tx.currency != currency
            or existing_incoming_tx.source_currency != currency
            or existing_incoming_tx.exchange_rate is None
            or Decimal(str(existing_incoming_tx.exchange_rate)) != Decimal("1")
            or Decimal(str(existing_incoming_tx.total_cost)) != Decimal(str(source_tx.total_cost))
        ):
            raise HTTPException(409, "Existing destination transfer valuation does not match its source transfer")
        return source_tx, existing_incoming_tx
    if prior_source_tx is not None:
        raise HTTPException(409, "The source transfer is valued but its destination valuation is missing; reconcile the transfer before retrying.")
    existing_destination_pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == destination_warehouse_id,
        InventoryValuationBalance.item_id == item_id,
    ).with_for_update())
    if existing_destination_pool is None:
        destination_physical = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(InventoryBalance.quantity), 0)
        ).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == destination_warehouse_id,
            InventoryBalance.item_id == item_id,
        )) or 0))
        if destination_physical - Decimal(str(quantity)) > 0:
            raise HTTPException(
                409,
                "The destination warehouse contains legacy stock without a cost basis. Initialize its valuation before transferring more stock into it.",
            )
    dest_pool = _pool(db, company_id, destination_warehouse_id, item_id, currency)
    _validate_pool_matches_physical_stock(
        db, company_id=company_id, warehouse_id=destination_warehouse_id,
        item_id=item_id, pool=dest_pool, movement_type="transfer_in", quantity=qty,
    )
    dest_before_qty = Decimal(str(dest_pool.quantity))
    dest_before_value = Decimal(str(dest_pool.total_cost))
    amount = Decimal(str(source_tx.total_cost))
    qty = Decimal(str(quantity))
    dest_pool.quantity = dest_before_qty + qty
    dest_pool.total_cost = _money(dest_before_value + amount)
    dest_pool.average_unit_cost = _rate(dest_pool.total_cost / dest_pool.quantity)
    incoming_tx = _record(
        db, company_id=company_id, warehouse_id=destination_warehouse_id, item_id=item_id,
        movement=incoming, reference_movement_id=outgoing.id,
        movement_type="transfer_in", currency=currency, quantity=qty,
        unit_cost=Decimal(str(source_tx.unit_cost)), total_cost=amount,
        pool=dest_pool, user_id=user_id,
    )
    return source_tx, incoming_tx


def return_cost(db: Session, *, company_id: str, warehouse_id: str, item_id: str,
                movement: InventoryMovement, issue_movement_id: str,
                quantity: Decimal, user_id: int):
    qty = Decimal(str(quantity))
    if (
        movement.company_id != company_id
        or movement.warehouse_id != warehouse_id
        or movement.item_id != item_id
        or movement.movement_type != "stock_return"
        or movement.reference_type != "stock_issue"
        or movement.reference_id != issue_movement_id
        or Decimal(str(movement.quantity)) != qty
        or qty <= 0
    ):
        raise HTTPException(409, "Inventory return costing inputs must match the source return movement.")
    currency = _company_currency(db, company_id)
    existing = _existing(db, company_id, movement.id)
    if existing:
        if (
            existing.warehouse_id != warehouse_id
            or existing.item_id != item_id
            or existing.movement_type != "stock_return"
            or existing.reference_movement_id != issue_movement_id
            or Decimal(str(existing.quantity)) != qty
            or existing.currency != currency
            or existing.source_currency != currency
            or existing.exchange_rate is None
            or Decimal(str(existing.exchange_rate)) != Decimal("1")
        ):
            raise HTTPException(409, "Existing inventory return valuation does not match its source movement")
        _assert_cost_transaction_journal_integrity(db, existing)
        original_replay = db.scalar(select(InventoryCostTransaction).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.movement_id == issue_movement_id,
        ).with_for_update())
        if (
            original_replay is None
            or original_replay.movement_type != "issue"
            or original_replay.item_id != item_id
            or original_replay.currency != currency
            or original_replay.reference_movement_id is not None
            or original_replay.source_currency != currency
            or original_replay.exchange_rate is None
            or Decimal(str(original_replay.exchange_rate)) != Decimal("1")
        ):
            raise HTTPException(409, "The original issue valuation is missing or inconsistent; return replay is unsafe")
        _assert_cost_transaction_journal_integrity(db, original_replay)
        return existing
    original = db.scalar(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.movement_id == issue_movement_id,
    ).with_for_update())
    if (
        original is None
        or original.movement_type != "issue"
        or original.company_id != company_id
        or original.item_id != item_id
        or original.currency != currency
        or original.reference_movement_id is not None
        or original.source_currency != currency
        or original.exchange_rate is None
        or Decimal(str(original.exchange_rate)) != Decimal("1")
    ):
        raise HTTPException(409, "Original issue has no matching valuation record; return cannot be costed safely")
    _assert_cost_transaction_journal_integrity(db, original)
    prior_returns = db.execute(select(
        func.coalesce(func.sum(InventoryCostTransaction.quantity), 0),
        func.coalesce(func.sum(InventoryCostTransaction.total_cost), 0),
    ).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.reference_movement_id == issue_movement_id,
        InventoryCostTransaction.movement_type == "stock_return",
    )).one()
    already_returned = Decimal(str(prior_returns[0] or 0))
    already_returned_value = Decimal(str(prior_returns[1] or 0))
    if already_returned + qty > Decimal(str(original.quantity)):
        raise HTTPException(409, "Returned quantity exceeds the originally issued quantity")
    remaining_after = Decimal(str(original.quantity)) - already_returned - qty
    remaining_original_value = max(Decimal("0"), Decimal(str(original.total_cost)) - already_returned_value)
    amount = remaining_original_value if remaining_after == 0 else min(
        remaining_original_value,
        _money(qty * Decimal(str(original.unit_cost))),
    )
    unit = _rate(amount / qty)
    existing_pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse_id,
        InventoryValuationBalance.item_id == item_id,
    ).with_for_update())
    _validate_pool_matches_physical_stock(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        pool=existing_pool, movement_type="stock_return", quantity=qty,
    )
    if existing_pool is None:
        physical_on_hand = Decimal(str(db.scalar(select(
            func.coalesce(func.sum(InventoryBalance.quantity), 0)
        ).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse_id,
            InventoryBalance.item_id == item_id,
        )) or 0))
        if physical_on_hand - qty > 0:
            raise HTTPException(
                409,
                "This warehouse contains legacy stock without a cost basis. Initialize its valuation before recording a stock return.",
            )
    pool = _pool(db, company_id, warehouse_id, item_id, currency)
    before_qty, before_value = Decimal(str(pool.quantity)), Decimal(str(pool.total_cost))
    pool.quantity = before_qty + qty
    pool.total_cost = _money(before_value + amount)
    pool.average_unit_cost = _rate(pool.total_cost / pool.quantity)
    return _record(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        movement=movement, reference_movement_id=issue_movement_id,
        movement_type="stock_return", currency=currency, quantity=qty,
        unit_cost=unit, total_cost=amount, pool=pool, user_id=user_id,
    )


def capitalize_nonrecoverable_tax(db: Session, *, company_id: str, item_id: str,
                                    invoice_id: str, invoice_line_id: str,
                                    receipt_allocations: list[dict], amount_base: Decimal,
                                    journal_entry_id: str, user_id: int):
    """Capitalize nonrecoverable AP tax while preserving the historical WAC ledger.

    If allocated receipts have no subsequent outbound movements, use the
    existing value-only adjustment path. Otherwise, require a fully reconciled
    historical replay, update each affected WAC pool, and persist an immutable
    replay audit for the AP journal. The caller must split the AP journal across
    inventory and P&L using the returned replay summary.
    """
    amount = _money(amount_base)
    if amount <= 0:
        if amount < 0:
            raise HTTPException(422, "Nonrecoverable inventory tax cannot be negative")
        return []
    if not receipt_allocations:
        raise HTTPException(409, "Inventory tax capitalization requires receipt-level allocations")
    prior_replay_adjustment = db.scalar(select(InventoryWACReplayAdjustment.id).where(
        InventoryWACReplayAdjustment.company_id == company_id,
        InventoryWACReplayAdjustment.item_id == item_id,
    ).limit(1))
    if prior_replay_adjustment:
        raise HTTPException(
            409,
            "A prior historical WAC replay adjustment exists for this item; its valuation history must be replayed before another AP tax capitalization.",
        )

    # Aggregate first: validating duplicate rows independently would allow
    # repeated allocations against the same receipt to exceed its original
    # quantity while still passing each individual check.
    requested_by_receipt = {}
    for allocation in receipt_allocations:
        tx_id = allocation.get("cost_transaction_id")
        qty = Decimal(str(allocation.get("quantity", "0")))
        if not tx_id or qty <= 0:
            raise HTTPException(409, "Inventory tax receipt allocation is incomplete")
        requested_by_receipt[tx_id] = requested_by_receipt.get(tx_id, Decimal("0")) + qty

    grouped = {}
    for tx_id, qty in sorted(requested_by_receipt.items()):
        receipt_tx = db.scalar(select(InventoryCostTransaction).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.id == tx_id,
            InventoryCostTransaction.item_id == item_id,
            InventoryCostTransaction.movement_type == "receipt",
        ).with_for_update())
        if receipt_tx is None or Decimal(str(receipt_tx.quantity)) < qty:
            raise HTTPException(409, "Aggregated inventory tax allocation exceeds or does not match a valid receipt valuation")
        bucket = grouped.setdefault(receipt_tx.warehouse_id, {
            "quantity": Decimal("0"), "earliest_receipt": receipt_tx.created_at, "allocations": []
        })
        bucket["quantity"] += qty
        bucket["earliest_receipt"] = min(bucket["earliest_receipt"], receipt_tx.created_at)
        bucket["allocations"].append({"cost_transaction_id": tx_id, "quantity": str(qty)})

    total_basis = sum((v["quantity"] for v in grouped.values()), Decimal("0"))
    if total_basis <= 0:
        raise HTTPException(409, "Inventory tax capitalization quantity must be positive")

    replay_required = False
    for warehouse_id, bucket in grouped.items():
        outbound = db.scalar(select(InventoryCostTransaction.id).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.warehouse_id == warehouse_id,
            InventoryCostTransaction.item_id == item_id,
            InventoryCostTransaction.created_at > bucket["earliest_receipt"],
            InventoryCostTransaction.movement_type.in_(("issue", "transfer_out", "adjustment_out")),
        ).limit(1))
        if outbound:
            replay_required = True
            break

    if replay_required:
        preview = preview_nonrecoverable_inventory_tax_replay(
            db, company_id=company_id, item_id=item_id,
            invoice_line_id=invoice_line_id,
            receipt_allocations=receipt_allocations, amount_base=amount,
        )
        for delta in preview["warehouse_deltas"]:
            pool = db.scalar(select(InventoryValuationBalance).where(
                InventoryValuationBalance.company_id == company_id,
                InventoryValuationBalance.warehouse_id == delta["warehouse_id"],
                InventoryValuationBalance.item_id == item_id,
            ).with_for_update())
            if pool is None:
                raise HTTPException(409, "A WAC pool disappeared while applying the historical replay")
            if (Decimal(str(pool.quantity)) != Decimal(str(delta["recorded_quantity"]))
                    or Decimal(str(pool.total_cost)) != Decimal(str(delta["recorded_value"]))):
                raise HTTPException(409, "A WAC pool changed during historical replay; retry the invoice preview")
            replayed_quantity = Decimal(str(delta["replayed_quantity"]))
            replayed_value = Decimal(str(delta["replayed_value"]))
            if replayed_quantity < 0 or replayed_value < 0:
                raise HTTPException(409, "Historical WAC replay produced a negative closing inventory balance")
            pool.total_cost = _money(replayed_value)
            pool.average_unit_cost = (
                _rate(pool.total_cost / replayed_quantity)
                if replayed_quantity > 0 else Decimal("0")
            )

        audit = InventoryWACReplayAdjustment(
            company_id=company_id, item_id=item_id,
            invoice_id=invoice_id, invoice_line_id=invoice_line_id,
            currency=preview["currency"],
            tax_amount_base=amount,
            inventory_delta_base=preview["inventory_delta"],
            cogs_delta_base=preview["cogs_delta"],
            adjustment_expense_delta_base=preview["inventory_adjustment_expense_delta"],
            adjustment_income_delta_base=preview["inventory_adjustment_income_delta"],
            transfer_net_delta_base=preview["transfer_net_delta"],
            source_receipt_cost_allocations=_json_safe(receipt_allocations),
            warehouse_deltas=_json_safe(preview["warehouse_deltas"]),
            replay_snapshot=_json_safe({
                "receipt_cost_increases": preview["receipt_cost_increases"],
                "replayed_movements": preview["replayed_movements"],
                "summary": {
                    key: preview[key] for key in (
                        "inventory_delta", "cogs_delta",
                        "inventory_adjustment_expense_delta",
                        "inventory_adjustment_income_delta", "transfer_net_delta",
                    )
                },
            }),
            journal_entry_id=journal_entry_id, created_by=user_id,
        )
        db.add(audit)
        db.flush()
        return {"mode": "historical_replay", "audit": audit, "preview": preview}

    rows = []
    remaining_amount = amount
    ordered = sorted(grouped.items(), key=lambda item: item[0])
    for index, (warehouse_id, bucket) in enumerate(ordered):
        share = remaining_amount if index == len(ordered) - 1 else _money(amount * bucket["quantity"] / total_basis)
        remaining_amount -= share
        if share <= 0:
            continue
        pool = db.scalar(select(InventoryValuationBalance).where(
            InventoryValuationBalance.company_id == company_id,
            InventoryValuationBalance.warehouse_id == warehouse_id,
            InventoryValuationBalance.item_id == item_id,
        ).with_for_update())
        if pool is None or Decimal(str(pool.quantity)) <= 0:
            raise HTTPException(409, "The receipt has no remaining valued inventory pool for tax capitalization")
        outbound = db.scalar(select(InventoryCostTransaction.id).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.warehouse_id == warehouse_id,
            InventoryCostTransaction.item_id == item_id,
            InventoryCostTransaction.created_at > bucket["earliest_receipt"],
            InventoryCostTransaction.movement_type.in_(("issue", "transfer_out", "adjustment_out")),
        ).limit(1))
        if outbound:
            raise HTTPException(
                409,
                "This receipt has subsequent stock issues or transfers. Reconcile the historical weighted-average COGS impact before capitalizing its nonrecoverable tax.",
            )
        duplicate = db.scalar(select(InventoryCostAdjustment.id).where(
            InventoryCostAdjustment.company_id == company_id,
            InventoryCostAdjustment.invoice_line_id == invoice_line_id,
            InventoryCostAdjustment.warehouse_id == warehouse_id,
        ))
        if duplicate:
            raise HTTPException(409, "Nonrecoverable inventory tax was already capitalized for this invoice line and warehouse")
        if Decimal(str(pool.quantity)) < bucket["quantity"]:
            raise HTTPException(409, "Remaining valued inventory quantity is below the invoice receipt allocation")
        before_value = Decimal(str(pool.total_cost))
        pool.total_cost = _money(before_value + share)
        pool.average_unit_cost = _rate(pool.total_cost / Decimal(str(pool.quantity)))
        rows.append(InventoryCostAdjustment(
            company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
            invoice_id=invoice_id, invoice_line_id=invoice_line_id,
            currency=pool.currency, quantity_basis=bucket["quantity"],
            amount_base=share,
            unit_cost_increase=_rate(share / Decimal(str(pool.quantity))),
            source_receipt_cost_allocations=bucket["allocations"],
            journal_entry_id=journal_entry_id, created_by=user_id,
        ))
    db.add_all(rows)
    db.flush()
    return rows



def simulate_wac_replay(transactions: list[dict], receipt_cost_increases: dict[str, Decimal] | None = None):
    """Build a deterministic, read-only chronological WAC replay.

    This function deliberately does not mutate database rows or create journals.
    It recalculates downstream issue/transfer/return costs from immutable movement
    facts and returns per-movement deltas for a separately reviewed posting workflow.
    """
    receipt_cost_increases = receipt_cost_increases or {}
    rows = list(transactions)
    movement_ids = [str(row.get("movement_id") or "") for row in rows]
    if any(not value for value in movement_ids) or len(set(movement_ids)) != len(movement_ids):
        raise ValueError("WAC replay requires one unique movement_id per cost transaction")

    def order_key(row):
        movement_type = row.get("movement_type")
        # Normalize SQL/SQLite naive datetimes and aware datetimes to UTC so
        # mixed ORM identity-map states cannot break chronological replay.
        raw_created_at = row.get("created_at")
        if isinstance(raw_created_at, datetime):
            created_at = raw_created_at
        else:
            created_at = datetime.fromisoformat(str(raw_created_at).replace("Z", "+00:00"))
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            created_at = created_at.astimezone(timezone.utc)
        # A transfer-out must be valued before its paired transfer-in if both
        # movements share the same timestamp.
        priority = 0 if movement_type == "transfer_out" else 1
        return (created_at.timestamp(), priority, str(row.get("movement_id")))

    rows.sort(key=order_key)
    receipt_ids = {
        str(row.get("cost_transaction_id") or row.get("id") or "")
        for row in rows if row.get("movement_type") == "receipt"
    }
    unknown_receipts = set(map(str, receipt_cost_increases)) - receipt_ids
    if unknown_receipts:
        raise ValueError("Receipt cost increase references a missing or non-receipt cost transaction")
    pools = {}
    replayed_by_movement = {}
    issue_basis = {}
    returned = {}
    result = []

    for row in rows:
        movement_id = str(row["movement_id"])
        warehouse_id = str(row["warehouse_id"])
        item_id = str(row["item_id"])
        currency = str(row["currency"]).upper()
        movement_type = str(row["movement_type"])
        qty = Decimal(str(row["quantity"]))
        original_cost = _money(row["total_cost"])
        if qty <= 0 or original_cost < 0:
            raise ValueError(f"Invalid quantity or cost in movement {movement_id}")
        key = (warehouse_id, item_id, currency)
        pool = pools.setdefault(key, {"quantity": Decimal("0"), "value": Decimal("0")})
        before_qty, before_value = pool["quantity"], pool["value"]

        if movement_type == "receipt":
            receipt_id = str(row.get("cost_transaction_id") or row.get("id") or "")
            increase = _money(receipt_cost_increases.get(receipt_id, 0))
            if increase < 0:
                raise ValueError("Receipt cost increases cannot be negative")
            new_cost = _money(original_cost + increase)
            pool["quantity"] += qty
            pool["value"] = _money(pool["value"] + new_cost)
        elif movement_type in ("opening_balance", "valuation_seed", "adjustment_in"):
            new_cost = original_cost
            pool["quantity"] += qty
            pool["value"] = _money(pool["value"] + new_cost)
        elif movement_type in ("issue", "transfer_out", "adjustment_out"):
            if before_qty < qty:
                raise ValueError(f"Replay would create negative stock for movement {movement_id}")
            average = _rate(before_value / before_qty) if before_qty else Decimal("0")
            new_cost = before_value if qty == before_qty else min(before_value, _money(qty * average))
            pool["quantity"] -= qty
            pool["value"] = _money(before_value - new_cost)
            if pool["quantity"] == 0:
                pool["value"] = Decimal("0")
            if movement_type in ("issue", "transfer_out"):
                issue_basis[movement_id] = {
                    "quantity": qty, "value": new_cost,
                    "item_id": item_id, "currency": currency,
                }
        elif movement_type == "transfer_in":
            source_id = str(row.get("reference_movement_id") or "")
            source = replayed_by_movement.get(source_id)
            if source is None or source["movement_type"] != "transfer_out":
                raise ValueError(f"Transfer-in {movement_id} has no earlier valued transfer-out")
            if source["quantity"] != qty:
                raise ValueError(f"Transfer quantity mismatch for movement {movement_id}")
            if source["item_id"] != item_id or source["currency"] != currency:
                raise ValueError(f"Transfer item or currency mismatch for movement {movement_id}")
            new_cost = source["new_total_cost"]
            pool["quantity"] += qty
            pool["value"] = _money(pool["value"] + new_cost)
        elif movement_type == "stock_return":
            source_id = str(row.get("reference_movement_id") or "")
            source = issue_basis.get(source_id)
            if source is None:
                raise ValueError(f"Stock return {movement_id} has no replayed original issue")
            if source["item_id"] != item_id or source["currency"] != currency:
                raise ValueError(f"Return item or currency mismatch for movement {movement_id}")
            prior_qty, prior_value = returned.get(source_id, (Decimal("0"), Decimal("0")))
            if prior_qty + qty > source["quantity"]:
                raise ValueError(f"Stock returns exceed original issue quantity for movement {movement_id}")
            remaining_qty = source["quantity"] - prior_qty - qty
            remaining_value = source["value"] - prior_value
            new_cost = remaining_value if remaining_qty == 0 else min(
                remaining_value, _money(qty * source["value"] / source["quantity"])
            )
            returned[source_id] = (prior_qty + qty, prior_value + new_cost)
            pool["quantity"] += qty
            pool["value"] = _money(pool["value"] + new_cost)
        else:
            raise ValueError(f"Unsupported inventory movement type in WAC replay: {movement_type}")

        after_qty, after_value = pool["quantity"], pool["value"]
        new_unit_cost = _rate(new_cost / qty)
        entry = {
            "movement_id": movement_id,
            "cost_transaction_id": str(row.get("cost_transaction_id") or row.get("id") or ""),
            "warehouse_id": warehouse_id,
            "item_id": item_id,
            "currency": currency,
            "movement_type": movement_type,
            "quantity": qty,
            "old_total_cost": original_cost,
            "new_total_cost": _money(new_cost),
            "cost_delta": _money(new_cost - original_cost),
            "new_unit_cost": new_unit_cost,
            "quantity_before": before_qty,
            "quantity_after": after_qty,
            "value_before": before_value,
            "value_after": after_value,
        }
        result.append(entry)
        replayed_by_movement[movement_id] = {
            **entry,
            "movement_type": movement_type,
            "quantity": qty,
            "new_total_cost": _money(new_cost),
        }

    return result

def valuation_snapshot(db: Session, company_id: str):
    rows = db.scalars(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
    ).order_by(InventoryValuationBalance.warehouse_id, InventoryValuationBalance.item_id)).all()
    return [{
        "warehouse_id": row.warehouse_id, "item_id": row.item_id,
        "currency": row.currency, "quantity": str(row.quantity),
        "total_cost": str(row.total_cost), "average_unit_cost": str(row.average_unit_cost),
    } for row in rows]


def adjustment_in_cost(db: Session, *, company_id: str, warehouse_id: str, item_id: str,
                       movement: InventoryMovement, quantity: Decimal,
                       user_id: int, supplied_unit_cost: Decimal | None = None):
    currency = _company_currency(db, company_id)
    pool = db.scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == company_id,
        InventoryValuationBalance.warehouse_id == warehouse_id,
        InventoryValuationBalance.item_id == item_id,
    ).with_for_update())
    unit = Decimal(str(supplied_unit_cost)) if supplied_unit_cost is not None else (
        Decimal(str(pool.average_unit_cost)) if pool is not None else Decimal("0")
    )
    if unit < 0:
        raise HTTPException(422, "Adjustment unit cost cannot be negative")
    if pool is None and supplied_unit_cost is None:
        raise HTTPException(422, "A unit cost is required when adding stock without an existing valuation")
    return receive_cost(
        db, company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        movement=movement, quantity=quantity, unit_price=unit,
        purchase_currency=currency, exchange_rate=None, user_id=user_id,
        movement_type=movement.movement_type,
    )


def summarize_wac_replay(transactions: list[dict], replay: list[dict]):
    """Summarize replay deltas into closing inventory and P&L buckets.

    The summary is read-only. It deliberately refuses partial transfer pairs and
    requires the immutable pre-replay value_after snapshot for every movement.
    """
    source_by_movement = {str(row.get("movement_id")): row for row in transactions}
    replay_by_movement = {str(row.get("movement_id")): row for row in replay}
    if (not source_by_movement or len(source_by_movement) != len(transactions)
            or len(replay_by_movement) != len(replay)
            or set(source_by_movement) != set(replay_by_movement)):
        raise ValueError("WAC replay summary requires a one-to-one match with source movements")

    transfer_out_ids = {
        movement_id for movement_id, row in source_by_movement.items()
        if row.get("movement_type") == "transfer_out"
    }
    incoming_sources = [
        str(row.get("reference_movement_id") or "")
        for row in transactions if row.get("movement_type") == "transfer_in"
    ]
    if (len(incoming_sources) != len(set(incoming_sources))
            or set(incoming_sources) != transfer_out_ids):
        raise ValueError("WAC replay summary requires exactly one transfer-in for every transfer-out")

    closing_by_pool = {}
    transfer_out_delta = Decimal("0")
    transfer_in_delta = Decimal("0")
    cogs_delta = Decimal("0")
    adjustment_expense_delta = Decimal("0")
    adjustment_income_delta = Decimal("0")
    for movement_id, result in replay_by_movement.items():
        source = source_by_movement[movement_id]
        if source.get("value_after") is None:
            raise ValueError(f"Missing immutable value_after snapshot for movement {movement_id}")
        key = (str(result["warehouse_id"]), str(result["item_id"]), str(result["currency"]).upper())
        closing_by_pool[key] = {
            "movement_id": movement_id,
            "value_delta": _money(Decimal(str(result["value_after"])) - Decimal(str(source["value_after"]))),
            "replayed_quantity": Decimal(str(result.get("quantity_after", source.get("quantity_after", "0")))),
            "recorded_quantity": Decimal(str(source.get("quantity_after", result.get("quantity_after", "0")))),
            "replayed_value": Decimal(str(result["value_after"])),
            "recorded_value": Decimal(str(source["value_after"])),
        }
        delta = _money(result["cost_delta"])
        kind = result["movement_type"]
        if kind == "issue":
            cogs_delta += delta
        elif kind == "stock_return":
            cogs_delta -= delta
        elif kind == "transfer_out":
            transfer_out_delta += delta
        elif kind == "transfer_in":
            transfer_in_delta += delta
        elif kind == "adjustment_out":
            adjustment_expense_delta += delta
        elif kind == "adjustment_in":
            adjustment_income_delta += delta

    transfer_net_delta = _money(transfer_in_delta - transfer_out_delta)
    if transfer_net_delta != 0:
        raise ValueError("Replayed transfer valuation is not neutral across the company")
    warehouse_deltas = [
        {"warehouse_id": key[0], "item_id": key[1], "currency": key[2],
         "last_movement_id": value["movement_id"], "inventory_delta": value["value_delta"],
         "replayed_quantity": value["replayed_quantity"],
         "recorded_quantity": value["recorded_quantity"],
         "replayed_value": value["replayed_value"],
         "recorded_value": value["recorded_value"]}
        for key, value in sorted(closing_by_pool.items())
    ]
    inventory_delta = _money(sum((row["inventory_delta"] for row in warehouse_deltas), Decimal("0")))
    return {
        "inventory_delta": inventory_delta,
        "cogs_delta": _money(cogs_delta),
        "inventory_adjustment_expense_delta": _money(adjustment_expense_delta),
        "inventory_adjustment_income_delta": _money(adjustment_income_delta),
        "transfer_net_delta": transfer_net_delta,
        "warehouse_deltas": warehouse_deltas,
        "posting_ready": False,
        "posting_blockers": [
            "This summary is read-only and never posts by itself; use the controlled AP invoice posting workflow for valuation, journal, and immutable audit updates."
        ],
    }


def preview_nonrecoverable_inventory_tax_replay(
    db: Session, *, company_id: str, item_id: str, invoice_line_id: str,
    receipt_allocations: list[dict], amount_base: Decimal,
):
    """Read-only preview of retrospective WAC tax capitalization against the live ledger.

    No ORM objects are changed and no journals or audit rows are created. The
    preview refuses incomplete cost history or disagreement with physical and
    valuation balances, and always marks the result as non-postable.
    """
    amount = _money(amount_base)
    if amount <= 0:
        raise HTTPException(422, "Nonrecoverable inventory tax must be positive")
    if not receipt_allocations:
        raise HTTPException(409, "Inventory tax preview requires receipt-level allocations")

    duplicate = db.scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.company_id == company_id,
        InventoryCostAdjustment.invoice_line_id == invoice_line_id,
    ).limit(1))
    replay_duplicate = db.scalar(select(InventoryWACReplayAdjustment.id).where(
        InventoryWACReplayAdjustment.company_id == company_id,
        InventoryWACReplayAdjustment.invoice_line_id == invoice_line_id,
    ).limit(1))
    if duplicate or replay_duplicate:
        raise HTTPException(409, "Inventory tax was already capitalized for this invoice line")

    requested = {}
    for allocation in receipt_allocations:
        tx_id = str(allocation.get("cost_transaction_id") or "")
        qty = Decimal(str(allocation.get("quantity", "0")))
        if not tx_id or qty <= 0:
            raise HTTPException(409, "Inventory tax receipt allocation is incomplete")
        requested[tx_id] = requested.get(tx_id, Decimal("0")) + qty

    receipt_rows = {}
    for tx_id, qty in sorted(requested.items()):
        receipt_tx = db.scalar(select(InventoryCostTransaction).where(
            InventoryCostTransaction.company_id == company_id,
            InventoryCostTransaction.item_id == item_id,
            InventoryCostTransaction.id == tx_id,
            InventoryCostTransaction.movement_type == "receipt",
        ))
        if receipt_tx is None or qty > Decimal(str(receipt_tx.quantity)):
            raise HTTPException(409, "Inventory tax allocation does not match a valid company receipt")
        receipt_rows[tx_id] = (receipt_tx, qty)

    total_allocated_quantity = sum((qty for _, qty in receipt_rows.values()), Decimal("0"))
    if total_allocated_quantity <= 0:
        raise HTTPException(409, "Inventory tax allocation quantity must be positive")

    receipt_cost_increases = {}
    remaining_amount = amount
    ordered_receipts = sorted(receipt_rows.items(), key=lambda pair: pair[0])
    for index, (tx_id, (_, qty)) in enumerate(ordered_receipts):
        share = remaining_amount if index == len(ordered_receipts) - 1 else _money(amount * qty / total_allocated_quantity)
        remaining_amount -= share
        receipt_cost_increases[tx_id] = share

    prior_value_adjustment = db.scalar(select(InventoryCostAdjustment.id).where(
        InventoryCostAdjustment.company_id == company_id,
        InventoryCostAdjustment.item_id == item_id,
    ).limit(1))
    prior_replay_adjustment = db.scalar(select(InventoryWACReplayAdjustment.id).where(
        InventoryWACReplayAdjustment.company_id == company_id,
        InventoryWACReplayAdjustment.item_id == item_id,
    ).limit(1))
    if prior_value_adjustment or prior_replay_adjustment:
        raise HTTPException(
            409,
            "Prior value-only or historical WAC replay adjustments must be included in the replay ledger before another retrospective tax capitalization.",
        )

    transactions = db.scalars(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.item_id == item_id,
    ).order_by(InventoryCostTransaction.created_at, InventoryCostTransaction.id)).all()
    if not transactions:
        raise HTTPException(409, "No inventory cost history exists for this item")

    def utc_timestamp(value):
        normalized = value
        if normalized.tzinfo is None:
            normalized = normalized.replace(tzinfo=timezone.utc)
        else:
            normalized = normalized.astimezone(timezone.utc)
        return normalized.timestamp()

    earliest_allocated_receipt = min(
        utc_timestamp(receipt_tx.created_at)
        for receipt_tx, _quantity in receipt_rows.values()
    )
    if any(
        row.movement_type == "adjustment_in"
        and utc_timestamp(row.created_at) > earliest_allocated_receipt
        for row in transactions
    ):
        raise HTTPException(
            409,
            "Historical replay cannot safely reprice later stock-count increases because their original cost basis may have been manually supplied or derived from WAC.",
        )

    currencies = {str(row.currency).upper() for row in transactions}
    base_currency = _company_currency(db, company_id)
    if currencies != {base_currency}:
        raise HTTPException(409, "Inventory cost history does not use the company base currency consistently")
    costed_movement_types = (
        "receipt", "issue", "stock_return", "opening_balance", "valuation_seed",
        "adjustment_in", "adjustment_out", "transfer_out", "transfer_in",
    )
    movement_ids = set(db.scalars(select(InventoryMovement.id).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.item_id == item_id,
        InventoryMovement.movement_type.in_(costed_movement_types),
    )).all())
    cost_movement_ids = {row.movement_id for row in transactions}
    if movement_ids != cost_movement_ids:
        raise HTTPException(
            409,
            "Inventory movement history and immutable WAC cost transactions are incomplete or inconsistent.",
        )

    transaction_data = [{
        "id": row.id,
        "cost_transaction_id": row.id,
        "movement_id": row.movement_id,
        "reference_movement_id": row.reference_movement_id,
        "warehouse_id": row.warehouse_id,
        "item_id": row.item_id,
        "currency": row.currency,
        "movement_type": row.movement_type,
        "quantity": row.quantity,
        "total_cost": row.total_cost,
        "quantity_after": row.quantity_after,
        "value_after": row.value_after,
        "created_at": row.created_at,
    } for row in transactions]

    try:
        replay = simulate_wac_replay(transaction_data, receipt_cost_increases)
        summary = summarize_wac_replay(transaction_data, replay)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(409, f"Historical WAC replay cannot be trusted: {exc}") from exc

    replay_allocated_delta = _money(
        summary["inventory_delta"]
        + summary["cogs_delta"]
        + summary["inventory_adjustment_expense_delta"]
        - summary["inventory_adjustment_income_delta"]
    )
    if replay_allocated_delta != amount:
        raise HTTPException(
            409,
            "Historical WAC replay does not reconcile the full nonrecoverable tax amount across inventory and profit-and-loss accounts.",
        )

    live_pools = {
        row.warehouse_id: row
        for row in db.scalars(select(InventoryValuationBalance).where(
            InventoryValuationBalance.company_id == company_id,
            InventoryValuationBalance.item_id == item_id,
        )).all()
    }
    physical_rows = db.execute(select(
        InventoryBalance.warehouse_id,
        func.coalesce(func.sum(InventoryBalance.quantity), 0),
    ).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.item_id == item_id,
    ).group_by(InventoryBalance.warehouse_id)).all()
    physical_by_warehouse = {warehouse_id: Decimal(str(quantity or 0)) for warehouse_id, quantity in physical_rows}

    expected_warehouses = {row["warehouse_id"] for row in summary["warehouse_deltas"]}
    if set(live_pools) != expected_warehouses:
        raise HTTPException(409, "Live WAC pools do not match the complete historical cost ledger")
    for row in summary["warehouse_deltas"]:
        warehouse_id = row["warehouse_id"]
        pool = live_pools[warehouse_id]
        recorded_qty = Decimal(str(row["recorded_quantity"]))
        recorded_value = Decimal(str(row["recorded_value"]))
        if (Decimal(str(pool.quantity)) != recorded_qty
                or Decimal(str(pool.total_cost)) != recorded_value):
            raise HTTPException(409, f"Live valuation pool differs from the last immutable cost snapshot for warehouse {warehouse_id}")
        if physical_by_warehouse.get(warehouse_id, Decimal("0")) != recorded_qty:
            raise HTTPException(409, f"Physical stock quantity differs from the WAC ledger for warehouse {warehouse_id}")

    return {
        "company_id": company_id,
        "item_id": item_id,
        "invoice_line_id": invoice_line_id,
        "currency": next(iter(currencies)),
        "tax_amount_base": amount,
        "receipt_cost_increases": [
            {"cost_transaction_id": tx_id, "amount_base": share}
            for tx_id, share in sorted(receipt_cost_increases.items())
        ],
        "replayed_movements": _json_safe(replay),
        **summary,
        "preview_only": True,
        "posting_ready": False,
        "posting_blockers": [
            "This endpoint is a read-only preview and never posts by itself.",
            "Posting is available only through the authenticated AP invoice workflow, which applies the WAC valuation, balanced journal split, and immutable audit record in one database transaction; posted reversals remain blocked pending a dedicated cost-reversal workflow.",
        ],
    }
