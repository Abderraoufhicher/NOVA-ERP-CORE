"""Manufacturing batch M2: production orders and execution.

Lifecycle: draft -> planned -> approved -> released -> in_progress
-> partially_completed -> completed -> closed, with controlled
cancel (releases reservations; blocked once material/FG activity
cannot be unwound) and reopen (manager-only, reason required,
blocked when a variance journal already exists).

Planning snapshots the BOM explosion (material requirements,
including header scrap gross-up and line scrap allowance; optional
lines are snapshotted but excluded from reservation/issue) and the
routing operations, and stores the M1 estimated-cost split
(material/labor/machine/overhead). Release auto-reserves available
component stock through the existing reservation movements.

Every stock change goes through the existing inventory authority:
``stock_reservation`` / ``stock_reservation_release`` / ``issue`` /
``stock_return`` / ``receipt`` movements, lot/serial tracking
helpers, quality-hold-aware availability
(on-hand - reserved - held), and ``inventory_costing``
receive/issue/return valuation. Balances are only ever changed as
part of those movements, exactly as the inventory/sales paths do.

Accounting: inventory costing already journals issue (Dr COGS /
Cr Inventory), return (reverse) and receipt (Dr Inventory /
Cr GRNI). Manufacturing adds one idempotent reclassification
journal per source event into WIP/clearing/variance accounts from
the company accounting config: material issue Dr WIP Cr COGS,
return reverse, finished goods Dr GRNI Cr WIP, labor/machine/
overhead absorption Dr WIP Cr clearing accounts, close variance
Dr/Cr variance vs WIP. Missing chart configuration or no open
fiscal period yields an honest blocked accounting entry (no
fabricated journal) that can be posted later; retries never
duplicate (unique source row + journal idempotency key).
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit, notify_roles, notify_user
from app.models import User
from app.permissions import (
    can_view_manufacturing_costs, require_module_access)
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.inventory import LotAllocationInput
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin
from app.procurement.inventory_costing import (
    issue_cost, receive_cost, return_cost,
)
from app.procurement.inventory_models import (
    InventoryBalance, InventoryItem, InventoryMovement,
    InventoryMovementTracking, InventoryWarehouse,
)
from app.procurement.inventory_operations import (
    get_active_reservations, get_reserved_quantity,
)
from app.procurement.inventory_tracking import (
    TrackingLotAllocationInput, apply_issue_tracking,
    apply_receipt_tracking, apply_reservation_release_tracking,
    apply_reservation_tracking, apply_return_tracking,
)
from app.procurement.manufacturing import (
    _d, _effective_version, _estimate_bom, _operation_cost, _out,
    _q, _resolve,
)
from app.procurement.manufacturing_models import (
    ManufacturingBom, ManufacturingBomLine, ManufacturingFactory,
    ManufacturingProductionLine,
    ManufacturingRouting, ManufacturingRoutingOperation,
    ManufacturingWorkCenter,
)
from app.procurement.manufacturing_production_models import (
    ManufacturingAccountingConfig, ManufacturingAccountingEntry,
    ManufacturingFinishedGoodsReceipt, ManufacturingMaterialRequirement,
    ManufacturingMaterialTransaction, ManufacturingOperationTimeEntry,
    ManufacturingProductionOperation, ManufacturingProductionOrder,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.project_models import CostCenter, Project
from app.procurement.quality_models import (
    InventoryQualityHold, QualityInspection, get_held_quantity,
)
from app.procurement.router import require_membership
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/manufacturing",
    tags=["Manufacturing Production"])

PLANNER_ROLES = ("company_admin", "production_manager",
                 "production_planner")
APPROVE_ROLES = ("company_admin", "production_manager",
                 "operations_manager", "general_manager")
RELEASE_ROLES = PLANNER_ROLES + ("production_supervisor",)
EXECUTE_ROLES = ("company_admin", "production_manager",
                 "production_supervisor", "production_operator")
MANAGER_ROLES = ("company_admin", "production_manager")
ACCOUNTING_ROLES = ("company_admin", "finance_manager",
                    "production_manager")
CONFIG_ROLES = ("company_admin", "finance_manager", "accounts_manager")
EXECUTABLE_STATUSES = ("released", "in_progress", "partially_completed")

ORDER_FIELDS = (
    "id", "company_id", "order_number", "item_id", "bom_id", "routing_id",
    "factory_id", "production_line_id", "work_center_id",
    "source_warehouse_id", "destination_warehouse_id", "project_id",
    "cost_center_id", "supervisor_user_id", "status", "planned_quantity",
    "unit", "produced_quantity", "accepted_quantity", "rejected_quantity",
    "scrapped_quantity", "planned_start_date", "due_date",
    "actual_start_at", "completed_at", "closed_at", "cancelled_at",
    "priority", "overhead_percent", "currency",
    "estimated_material_cost", "estimated_labor_cost",
    "estimated_machine_cost", "estimated_overhead_cost",
    "estimated_total_cost", "estimated_cost_complete", "batch_number",
    "notes", "created_by", "created_at", "updated_at",
)
REQUIREMENT_FIELDS = (
    "id", "company_id", "production_order_id", "bom_line_id",
    "component_item_id", "warehouse_id", "required_quantity", "unit",
    "scrap_allowance_percent", "is_optional", "operation_sequence",
    "reserved_quantity", "issued_quantity", "returned_quantity",
    "consumed_quantity", "scrapped_quantity", "estimated_unit_cost",
    "estimated_total_cost", "notes", "created_at", "updated_at",
)
OPERATION_FIELDS = (
    "id", "company_id", "production_order_id", "routing_operation_id",
    "sequence", "name", "work_center_id", "machine_id", "status",
    "is_quality_checkpoint", "planned_setup_minutes",
    "planned_run_minutes", "labor_rate_per_hour", "machine_rate_per_hour",
    "actual_labor_minutes", "actual_machine_minutes", "downtime_minutes",
    "quantity_completed", "quantity_scrapped", "started_at",
    "completed_at", "notes", "created_at", "updated_at",
)
MATERIAL_TXN_FIELDS = (
    "id", "company_id", "production_order_id", "requirement_id",
    "transaction_type", "quantity", "movement_id",
    "source_transaction_id", "unit_cost", "total_cost", "lot_number",
    "serial_numbers", "notes", "created_by", "created_at",
)
FG_RECEIPT_FIELDS = (
    "id", "company_id", "production_order_id", "warehouse_id", "bin_id",
    "accepted_quantity", "rejected_quantity", "scrapped_quantity",
    "movement_id", "inspection_id", "quality_hold_id", "lot_number",
    "serial_numbers", "unit_cost", "total_value", "notes", "created_by",
    "created_at",
)
TIME_ENTRY_FIELDS = (
    "id", "company_id", "production_order_id", "operation_id",
    "entry_type", "minutes", "rate_per_hour", "cost", "overhead_cost",
    "operator_user_id", "downtime_reason", "notes", "created_by",
    "created_at",
)
ACCOUNTING_ENTRY_FIELDS = (
    "id", "company_id", "production_order_id", "source_type", "source_id",
    "kind", "amount", "status", "journal_entry_id", "blocked_reason",
    "notes", "created_at", "updated_at",
)
CONFIG_FIELDS = (
    "id", "company_id", "wip_account_id", "labor_clearing_account_id",
    "machine_clearing_account_id", "overhead_clearing_account_id",
    "variance_account_id", "cogs_account_id", "grni_account_id", "notes",
    "created_by", "created_at", "updated_at",
)


#: Money fields stripped server-side for manufacturing readers who
#: are not cost-authorized (see app.permissions
#: MANUFACTURING_COST_ROLES). Serializers default to no role, i.e.
#: stripped, so a forgotten call site fails closed.
ORDER_COST_FIELDS = (
    "overhead_percent", "estimated_material_cost",
    "estimated_labor_cost", "estimated_machine_cost",
    "estimated_overhead_cost", "estimated_total_cost")
REQUIREMENT_COST_FIELDS = ("estimated_unit_cost", "estimated_total_cost")
OPERATION_COST_FIELDS = ("labor_rate_per_hour", "machine_rate_per_hour")
MATERIAL_TXN_COST_FIELDS = ("unit_cost", "total_cost")
FG_RECEIPT_COST_FIELDS = ("unit_cost", "total_value")
TIME_ENTRY_COST_FIELDS = ("rate_per_hour", "cost", "overhead_cost")
ACCOUNTING_COST_FIELDS = ("amount",)


def _visible(fields, cost_fields, role):
    if can_view_manufacturing_costs(role or ""):
        return fields
    return tuple(f for f in fields if f not in cost_fields)


def _row_out(row, fields, cost_fields, role):
    return _out(row, _visible(fields, cost_fields, role))


def _access(db, company_id, user, action="read"):
    return require_module_access(
        db, company_id, user, "manufacturing", action)


def _gate(db, company_id, user, roles, action="update"):
    membership = _access(db, company_id, user, action)
    if membership.role not in roles:
        raise HTTPException(
            403, f"Role '{membership.role}' may not perform this "
                 "production action")
    return membership


def _audit(db, company_id, membership, user, action, record_type,
           record_id, after=None, reason=None):
    log_audit(
        db, company_id=company_id, module="manufacturing", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id,
        after_state=after, reason=reason)


def _commit(db, conflict="Production record conflicts with existing data"):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _order(db, company_id, order_id, lock=False):
    stmt = select(ManufacturingProductionOrder).where(
        ManufacturingProductionOrder.id == order_id,
        ManufacturingProductionOrder.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if order is None:
        raise HTTPException(404, "Production order not found")
    return order


def _requirements(db, company_id, order_id, lock=False):
    stmt = select(ManufacturingMaterialRequirement).where(
        ManufacturingMaterialRequirement.company_id == company_id,
        ManufacturingMaterialRequirement.production_order_id == order_id,
    ).order_by(ManufacturingMaterialRequirement.created_at,
               ManufacturingMaterialRequirement.id)
    if lock:
        stmt = stmt.with_for_update()
    return list(db.scalars(stmt).all())


def _operations(db, company_id, order_id):
    return list(db.scalars(select(ManufacturingProductionOperation).where(
        ManufacturingProductionOperation.company_id == company_id,
        ManufacturingProductionOperation.production_order_id == order_id,
    ).order_by(ManufacturingProductionOperation.sequence)).all())


def _requirement_out(req, role=None):
    out = _row_out(req, REQUIREMENT_FIELDS, REQUIREMENT_COST_FIELDS, role)
    net_issued = _d(req.issued_quantity) - _d(req.returned_quantity)
    out["net_issued_quantity"] = _q(net_issued)
    out["wip_quantity"] = _q(
        _d(req.issued_quantity) - _d(req.returned_quantity)
        - _d(req.consumed_quantity) - _d(req.scrapped_quantity))
    out["remaining_to_issue"] = _q(_d(req.required_quantity) - net_issued)
    return out


def _order_out(db, company_id, order, detail=False, role=None):
    out = _row_out(order, ORDER_FIELDS, ORDER_COST_FIELDS, role)
    out["remaining_quantity"] = _q(
        _d(order.planned_quantity) - _d(order.produced_quantity))
    out["is_overdue"] = bool(
        order.due_date and order.due_date < date.today()
        and order.status not in ("completed", "closed", "cancelled"))
    if detail:
        out["requirements"] = [
            _requirement_out(r, role)
            for r in _requirements(db, company_id, order.id)]
        out["operations"] = [
            _row_out(op, OPERATION_FIELDS, OPERATION_COST_FIELDS, role)
            for op in _operations(db, company_id, order.id)]
        if can_view_manufacturing_costs(role or ""):
            out["costing"] = _costing_summary(db, company_id, order)
    return out


# ---------------------------------------------------------------- costing
def _actual_costs(db, company_id, order):
    material = Decimal(0)
    for txn in db.scalars(select(ManufacturingMaterialTransaction).where(
            ManufacturingMaterialTransaction.company_id == company_id,
            ManufacturingMaterialTransaction.production_order_id
            == order.id,
            ManufacturingMaterialTransaction.transaction_type.in_(
                ("issue", "return")))).all():
        if txn.transaction_type == "issue":
            material += _d(txn.total_cost)
        else:
            material -= _d(txn.total_cost)
    labor = machine = overhead = Decimal(0)
    for entry in db.scalars(select(ManufacturingOperationTimeEntry).where(
            ManufacturingOperationTimeEntry.company_id == company_id,
            ManufacturingOperationTimeEntry.production_order_id
            == order.id)).all():
        if entry.entry_type == "labor":
            labor += _d(entry.cost)
        elif entry.entry_type == "machine":
            machine += _d(entry.cost)
        overhead += _d(entry.overhead_cost)
    fg_value = sum(
        (_d(r.total_value) for r in db.scalars(
            select(ManufacturingFinishedGoodsReceipt).where(
                ManufacturingFinishedGoodsReceipt.company_id == company_id,
                ManufacturingFinishedGoodsReceipt.production_order_id
                == order.id)).all()), Decimal(0))
    total = material + labor + machine + overhead
    return {
        "material": material, "labor": labor, "machine": machine,
        "overhead": overhead, "total": total, "fg_value": fg_value,
        "wip_value": total - fg_value,
    }


def _costing_summary(db, company_id, order):
    actual = _actual_costs(db, company_id, order)
    entries = list(db.scalars(select(ManufacturingAccountingEntry).where(
        ManufacturingAccountingEntry.company_id == company_id,
        ManufacturingAccountingEntry.production_order_id == order.id,
    ).order_by(ManufacturingAccountingEntry.created_at)).all())
    blocked = [e for e in entries if e.status.startswith("blocked")]
    if blocked:
        accounting_status = blocked[0].status
    elif entries:
        accounting_status = "draft_created" if any(
            e.status == "draft_created" for e in entries) else entries[-1].status
    else:
        accounting_status = "not_started"
    produced = _d(order.produced_quantity)
    return {
        "currency": order.currency,
        "estimated": {
            "material": _q(order.estimated_material_cost),
            "labor": _q(order.estimated_labor_cost),
            "machine": _q(order.estimated_machine_cost),
            "overhead": _q(order.estimated_overhead_cost),
            "total": _q(order.estimated_total_cost),
            "unit_cost": _q(
                _d(order.estimated_total_cost)
                / _d(order.planned_quantity)),
            "cost_complete": order.estimated_cost_complete,
        },
        "actual": {
            "material": _q(actual["material"]),
            "labor": _q(actual["labor"]),
            "machine": _q(actual["machine"]),
            "overhead": _q(actual["overhead"]),
            "total": _q(actual["total"]),
            "unit_cost_per_produced": _q(
                actual["total"] / produced) if produced else "0.0000",
        },
        "variance_total": _q(
            actual["total"] - _d(order.estimated_total_cost)),
        "wip_value": _q(actual["wip_value"]),
        "finished_goods_value": _q(actual["fg_value"]),
        "accounting_status": accounting_status,
        "accounting_entries": [
            _out(e, ACCOUNTING_ENTRY_FIELDS) for e in entries],
    }


# ------------------------------------------------------------- accounting
def _config(db, company_id):
    return db.scalar(select(ManufacturingAccountingConfig).where(
        ManufacturingAccountingConfig.company_id == company_id))


def _account_by_id(db, company_id, account_id):
    if not account_id:
        return None
    account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.id == account_id))
    return account if account is not None and account.is_active else None


def _account_by_key(db, company_id, key):
    account = db.scalar(select(LedgerAccount).where(
        LedgerAccount.company_id == company_id,
        LedgerAccount.system_key == key))
    return account if account is not None and account.is_active else None


def _resolve_accounts(db, company_id, config):
    config = config or SimpleNamespace(
        wip_account_id=None, labor_clearing_account_id=None,
        machine_clearing_account_id=None, overhead_clearing_account_id=None,
        variance_account_id=None, cogs_account_id=None,
        grni_account_id=None)
    return {
        "wip": _account_by_id(db, company_id, config.wip_account_id),
        "labor": _account_by_id(
            db, company_id, config.labor_clearing_account_id),
        "machine": _account_by_id(
            db, company_id, config.machine_clearing_account_id),
        "overhead": _account_by_id(
            db, company_id, config.overhead_clearing_account_id),
        "variance": _account_by_id(
            db, company_id, config.variance_account_id),
        "cogs": _account_by_id(db, company_id, config.cogs_account_id)
        or _account_by_key(db, company_id, "cogs"),
        "grni": _account_by_id(db, company_id, config.grni_account_id)
        or _account_by_key(db, company_id, "accruals"),
    }


def _journal_lines_for(entry, accounts, breakdown):
    """Return (lines, missing) where lines are (account, debit, credit)."""
    amount = abs(_d(entry.amount))
    kind = entry.kind
    if kind == "material_issue":
        pairs = [("wip", amount, Decimal(0)), ("cogs", Decimal(0), amount)]
    elif kind == "material_return":
        pairs = [("cogs", amount, Decimal(0)), ("wip", Decimal(0), amount)]
    elif kind == "finished_goods":
        pairs = [("grni", amount, Decimal(0)), ("wip", Decimal(0), amount)]
    elif kind == "variance":
        if _d(entry.amount) >= 0:  # residual WIP cost -> variance expense
            pairs = [("variance", amount, Decimal(0)),
                     ("wip", Decimal(0), amount)]
        else:  # favourable: FG valued above actual cost
            pairs = [("wip", amount, Decimal(0)),
                     ("variance", Decimal(0), amount)]
    elif kind == "labor_machine_overhead":
        pairs = [("wip", amount, Decimal(0))]
        for key in ("labor", "machine", "overhead"):
            part = _d((breakdown or {}).get(key))
            if part > 0:
                pairs.append((key, Decimal(0), part))
    else:  # pragma: no cover - kind is DB-checked
        pairs = []
    missing = [key for key, _, _ in pairs if accounts.get(key) is None]
    lines = [(accounts[key], debit, credit)
             for key, debit, credit in pairs if accounts.get(key)]
    return lines, missing


def _post_accounting_entry(db, company_id, order, entry, user,
                           breakdown=None):
    """Create the idempotent draft journal, or record honest blocked."""
    if entry.journal_entry_id:
        journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == entry.journal_entry_id))
        if journal is not None:
            entry.status = "posted" if journal.status == "posted" \
                else "draft_created"
            entry.blocked_reason = None
            return entry
    if abs(_d(entry.amount)) <= Decimal("0.00005"):
        entry.status = "zero_value"
        entry.blocked_reason = None
        return entry
    existing = db.scalar(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.idempotency_key == f"mfg:{entry.id}"))
    if existing is not None:
        entry.journal_entry_id = existing.id
        entry.status = "posted" if existing.status == "posted" \
            else "draft_created"
        entry.blocked_reason = None
        return entry
    accounts = _resolve_accounts(db, company_id, _config(db, company_id))
    lines, missing = _journal_lines_for(entry, accounts, breakdown)
    if missing:
        entry.status = "blocked_missing_config"
        entry.blocked_reason = (
            "Manufacturing accounting configuration is missing "
            f"account(s): {', '.join(sorted(set(missing)))}. "
            "Configure them, then retry posting.")
        return entry
    debit_total = sum((d for _, d, _ in lines), Decimal(0))
    credit_total = sum((c for _, _, c in lines), Decimal(0))
    if debit_total != credit_total or debit_total <= 0:
        entry.status = "blocked_missing_config"
        entry.blocked_reason = (
            "Accounting breakdown does not balance; reconcile the "
            "source event before posting.")
        return entry
    today = date.today()
    period = db.scalar(select(FiscalPeriod).where(
        FiscalPeriod.company_id == company_id,
        FiscalPeriod.status == "open",
        FiscalPeriod.start_date <= today,
        FiscalPeriod.end_date >= today,
    ).order_by(FiscalPeriod.start_date.desc()).with_for_update())
    if period is None:
        entry.status = "blocked_no_open_period"
        entry.blocked_reason = (
            "No open fiscal period contains today; open a period, "
            "then retry posting.")
        return entry
    amount = abs(_d(entry.amount)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP)
    journal_id = str(uuid4())
    journal = JournalEntry(
        id=journal_id, company_id=company_id, period_id=period.id,
        entry_number=f"JE-{today:%Y%m%d}-{journal_id[:8].upper()}",
        entry_date=today,
        description=(
            f"Manufacturing {entry.kind} · order {order.order_number}"
            )[:500],
        currency=order.currency, base_currency=order.currency,
        exchange_rate=Decimal(1), status="draft",
        reference_type="manufacturing", reference_id=order.id,
        idempotency_key=f"mfg:{entry.id}",
        request_hash=sha256(
            f"mfg:{entry.id}:{entry.kind}:{amount}".encode()).hexdigest(),
        created_by=user.id)
    db.add(journal)
    db.flush()
    for account, debit, credit in lines:
        db.add(JournalLine(
            company_id=company_id, entry_id=journal.id,
            account_id=account.id, project_id=order.project_id,
            description=f"Manufacturing {entry.kind}"[:300],
            debit=debit, credit=credit,
            base_debit=debit, base_credit=credit))
    entry.journal_entry_id = journal.id
    entry.status = "draft_created"
    entry.blocked_reason = None
    db.flush()
    return entry


def _record_accounting(db, company_id, order, user, *, source_type,
                       source_id, kind, amount, breakdown=None):
    entry = db.scalar(select(ManufacturingAccountingEntry).where(
        ManufacturingAccountingEntry.company_id == company_id,
        ManufacturingAccountingEntry.source_type == source_type,
        ManufacturingAccountingEntry.source_id == source_id,
        ManufacturingAccountingEntry.kind == kind).with_for_update())
    if entry is None:
        entry = ManufacturingAccountingEntry(
            company_id=company_id, production_order_id=order.id,
            source_type=source_type, source_id=source_id, kind=kind,
            amount=_d(amount), created_by=user.id)
        db.add(entry)
        db.flush()
    elif not entry.journal_entry_id:
        # Re-close after reopen: refresh the unposted amount.
        entry.amount = _d(amount)
    return _post_accounting_entry(
        db, company_id, order, entry, user, breakdown=breakdown)


def _breakdown_for_entry(db, company_id, entry):
    if entry.kind != "labor_machine_overhead":
        return None
    time_entry = db.scalar(select(ManufacturingOperationTimeEntry).where(
        ManufacturingOperationTimeEntry.company_id == company_id,
        ManufacturingOperationTimeEntry.id == entry.source_id))
    if time_entry is None:
        return None
    breakdown = {"labor": Decimal(0), "machine": Decimal(0),
                 "overhead": _d(time_entry.overhead_cost)}
    if time_entry.entry_type in ("labor", "machine"):
        breakdown[time_entry.entry_type] = _d(time_entry.cost)
    return breakdown


# ------------------------------------------------------- accounting config
class AccountingConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wip_account_id: str | None = None
    labor_clearing_account_id: str | None = None
    machine_clearing_account_id: str | None = None
    overhead_clearing_account_id: str | None = None
    variance_account_id: str | None = None
    cogs_account_id: str | None = None
    grni_account_id: str | None = None
    notes: str | None = None


@router.get("/accounting-config")
def get_accounting_config(company_id: str,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    config = _config(db, company_id)
    if config is None:
        return {"company_id": company_id, "configured": False,
                **{field: None for field in CONFIG_FIELDS
                   if field not in ("company_id",)}}
    return {"configured": True, **_out(config, CONFIG_FIELDS)}


@router.put("/accounting-config")
def put_accounting_config(company_id: str,
                          payload: AccountingConfigInput,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    if membership.role not in CONFIG_ROLES:
        raise HTTPException(
            403, f"Role '{membership.role}' may not configure "
                 "manufacturing accounting")
    values = payload.model_dump()
    for field in CONFIG_FIELDS:
        if field.endswith("_account_id") and values.get(field):
            _resolve(db, company_id, LedgerAccount, values[field],
                     "Ledger account")
    config = _config(db, company_id)
    if config is None:
        config = ManufacturingAccountingConfig(
            company_id=company_id, created_by=user.id, **values)
        db.add(config)
    else:
        for field, value in values.items():
            setattr(config, field, value)
    db.flush()
    _audit(db, company_id, membership, user,
           "accounting_config_updated", "manufacturing_accounting_config",
           config.id, after=_out(config, CONFIG_FIELDS))
    _commit(db)
    db.refresh(config)
    return {"configured": True, **_out(config, CONFIG_FIELDS)}


# ------------------------------------------------------------ orders CRUD
class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_number: str = Field(min_length=1, max_length=60)
    item_id: str
    bom_id: str | None = None
    routing_id: str | None = None
    factory_id: str | None = None
    production_line_id: str | None = None
    work_center_id: str | None = None
    source_warehouse_id: str
    destination_warehouse_id: str | None = None
    project_id: str | None = None
    cost_center_id: str | None = None
    supervisor_user_id: int | None = None
    planned_quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    planned_start_date: date | None = None
    due_date: date | None = None
    priority: int = 0
    overhead_percent: Decimal = Field(
        default=Decimal(0), ge=0, le=1000, max_digits=10, decimal_places=4)
    batch_number: str | None = Field(default=None, max_length=80)
    notes: str | None = None


class OrderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bom_id: str | None = None
    routing_id: str | None = None
    factory_id: str | None = None
    production_line_id: str | None = None
    work_center_id: str | None = None
    source_warehouse_id: str | None = None
    destination_warehouse_id: str | None = None
    project_id: str | None = None
    cost_center_id: str | None = None
    supervisor_user_id: int | None = None
    planned_quantity: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4)
    planned_start_date: date | None = None
    due_date: date | None = None
    priority: int | None = None
    overhead_percent: Decimal | None = Field(
        default=None, ge=0, le=1000, max_digits=10, decimal_places=4)
    batch_number: str | None = Field(default=None, max_length=80)
    notes: str | None = None


def _validate_order_links(db, company_id, values, item_id):
    _resolve(db, company_id, InventoryItem, item_id, "Item")
    bom = _resolve(db, company_id, ManufacturingBom,
                   values.get("bom_id"), "BOM")
    if bom is not None and bom.item_id != item_id:
        raise HTTPException(422, "BOM is not a version for this item")
    routing = _resolve(db, company_id, ManufacturingRouting,
                       values.get("routing_id"), "Routing")
    if routing is not None and routing.item_id != item_id:
        raise HTTPException(422, "Routing is not a version for this item")
    factory = _resolve(db, company_id, ManufacturingFactory,
                       values.get("factory_id"), "Factory")
    line = _resolve(db, company_id, ManufacturingProductionLine,
                    values.get("production_line_id"), "Production line")
    if line is not None and (factory is None
                             or line.factory_id != factory.id):
        raise HTTPException(
            422, "Production line does not belong to the factory")
    _resolve(db, company_id, ManufacturingWorkCenter,
             values.get("work_center_id"), "Work center")
    _resolve(db, company_id, InventoryWarehouse,
             values.get("source_warehouse_id"), "Source warehouse")
    _resolve(db, company_id, InventoryWarehouse,
             values.get("destination_warehouse_id"),
             "Destination warehouse")
    _resolve(db, company_id, Project, values.get("project_id"), "Project")
    _resolve(db, company_id, CostCenter, values.get("cost_center_id"),
             "Cost center")
    supervisor_id = values.get("supervisor_user_id")
    if supervisor_id is not None:
        member = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == supervisor_id,
            CompanyMembership.is_active.is_(True)))
        if member is None:
            raise HTTPException(
                422, "Supervisor is not an active member of this company")
    if (values.get("planned_start_date") and values.get("due_date")
            and values["due_date"] < values["planned_start_date"]):
        raise HTTPException(422, "Due date precedes planned start date")


@router.post("/production-orders", status_code=201)
def create_order(company_id: str, payload: OrderCreate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PLANNER_ROLES, "create")
    values = payload.model_dump()
    values["destination_warehouse_id"] = (
        values["destination_warehouse_id"] or values["source_warehouse_id"])
    _validate_order_links(db, company_id, values, values["item_id"])
    item = _resolve(db, company_id, InventoryItem, values["item_id"], "Item")
    company = db.scalar(select(Company).where(Company.id == company_id))
    order = ManufacturingProductionOrder(
        company_id=company_id, unit=item.unit,
        currency=company.currency if company else "AED",
        created_by=user.id, **values)
    db.add(order)
    db.flush()
    _audit(db, company_id, membership, user, "production_order_created",
           "manufacturing_production_order", order.id,
           after={"order_number": order.order_number, "status": "draft"})
    _commit(db, "Order number already exists in this company")
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


@router.get("/production-orders")
def list_orders(company_id: str, status: str | None = None,
                item_id: str | None = None,
                work_center_id: str | None = None,
                project_id: str | None = None,
                overdue: bool | None = None,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    stmt = select(ManufacturingProductionOrder).where(
        ManufacturingProductionOrder.company_id == company_id)
    for column, value in (
            (ManufacturingProductionOrder.status, status),
            (ManufacturingProductionOrder.item_id, item_id),
            (ManufacturingProductionOrder.work_center_id, work_center_id),
            (ManufacturingProductionOrder.project_id, project_id)):
        if value is not None:
            stmt = stmt.where(column == value)
    if overdue:
        stmt = stmt.where(
            ManufacturingProductionOrder.due_date < date.today(),
            ManufacturingProductionOrder.status.notin_(
                ("completed", "closed", "cancelled")))
    rows = db.scalars(stmt.order_by(
        ManufacturingProductionOrder.created_at,
        ManufacturingProductionOrder.id)).all()
    return [_order_out(db, company_id, row, role=membership.role)
            for row in rows]


@router.get("/production-orders/{order_id}")
def get_order(company_id: str, order_id: str,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    return _order_out(db, company_id, _order(db, company_id, order_id),
                      detail=True, role=membership.role)


@router.patch("/production-orders/{order_id}")
def update_order(company_id: str, order_id: str, payload: OrderUpdate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PLANNER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in ("draft", "planned"):
        raise HTTPException(
            409, f"Order in status '{order.status}' cannot be edited; "
                 "return it to draft first if it has no activity")
    values = payload.model_dump(exclude_unset=True)
    merged = {field: getattr(order, field) for field in (
        "bom_id", "routing_id", "factory_id", "production_line_id",
        "work_center_id", "source_warehouse_id",
        "destination_warehouse_id", "project_id", "cost_center_id",
        "supervisor_user_id", "planned_start_date", "due_date")}
    merged.update(values)
    _validate_order_links(db, company_id, merged, order.item_id)
    due_date_changed = ("due_date" in values
                        and values["due_date"] != order.due_date)
    for field, value in values.items():
        setattr(order, field, value)
    if order.status == "planned" and set(values) & {
            "bom_id", "routing_id", "source_warehouse_id",
            "planned_quantity", "overhead_percent"}:
        # Snapshot no longer matches the header; re-planning required.
        order.status = "draft"
    db.flush()
    _audit(db, company_id, membership, user, "production_order_updated",
           "manufacturing_production_order", order.id,
           after={"status": order.status})
    if due_date_changed:
        # Manufacturing M3: delay propagation to sales demands.
        from app.procurement.manufacturing_automation import (
            notify_production_delay)
        notify_production_delay(db, company_id, membership, user, order)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


# ---------------------------------------------------------------- planning
def _plan_order(db, company_id, order, user):
    """Snapshot BOM explosion + routing operations + estimated cost."""
    as_of = order.planned_start_date or date.today()
    bom = None
    if order.bom_id:
        bom = _resolve(db, company_id, ManufacturingBom, order.bom_id, "BOM")
    if bom is None:
        bom = _effective_version(
            db, company_id, ManufacturingBom, order.item_id, as_of)
    if bom is None:
        raise HTTPException(
            422, "No active BOM version is effective for this item; "
                 "activate a BOM before planning")
    if bom.status != "active":
        raise HTTPException(
            422, f"BOM version {bom.version} is '{bom.status}', "
                 "not active")
    routing = None
    if order.routing_id:
        routing = _resolve(db, company_id, ManufacturingRouting,
                           order.routing_id, "Routing")
    elif bom.routing_id:
        routing = _resolve(db, company_id, ManufacturingRouting,
                           bom.routing_id, "Routing")
    if routing is None:
        routing = _effective_version(
            db, company_id, ManufacturingRouting, order.item_id, as_of)
    if routing is not None and routing.status != "active":
        raise HTTPException(
            422, f"Routing version {routing.version} is "
                 f"'{routing.status}', not active")
    order.bom_id = bom.id
    order.routing_id = routing.id if routing else None

    # Re-planning replaces snapshots only when nothing was transacted.
    existing_txns = db.scalar(select(func.count(
        ManufacturingMaterialTransaction.id)).where(
        ManufacturingMaterialTransaction.company_id == company_id,
        ManufacturingMaterialTransaction.production_order_id == order.id))
    if existing_txns:
        raise HTTPException(
            409, "Order already has material transactions and "
                 "cannot be re-planned")
    for row in _requirements(db, company_id, order.id):
        db.delete(row)
    for row in _operations(db, company_id, order.id):
        db.delete(row)
    db.flush()

    planned = _d(order.planned_quantity)
    started = planned / (Decimal(1) - _d(bom.scrap_percent) / Decimal(100))
    missing: set[str] = set()
    estimate = _estimate_bom(
        db, company_id, bom, planned, as_of, order.currency, missing, [])
    estimate_by_line = {line["line_id"]: line for line in estimate["lines"]}
    lines = list(db.scalars(select(ManufacturingBomLine).where(
        ManufacturingBomLine.company_id == company_id,
        ManufacturingBomLine.bom_id == bom.id,
    ).order_by(ManufacturingBomLine.created_at,
               ManufacturingBomLine.id)).all())
    if not lines:
        raise HTTPException(422, "BOM has no component lines")
    for line in lines:
        required = (started / _d(bom.output_quantity) * _d(line.quantity)
                    * (Decimal(1)
                       + _d(line.scrap_allowance_percent) / Decimal(100)))
        required = required.quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP)
        est = estimate_by_line.get(line.id, {})
        db.add(ManufacturingMaterialRequirement(
            company_id=company_id, production_order_id=order.id,
            bom_line_id=line.id, component_item_id=line.component_item_id,
            warehouse_id=order.source_warehouse_id,
            required_quantity=required, unit=line.unit,
            scrap_allowance_percent=line.scrap_allowance_percent,
            is_optional=line.is_optional,
            operation_sequence=line.operation_sequence,
            estimated_unit_cost=_d(est.get("unit_cost")),
            estimated_total_cost=_d(est.get("cost")),
            created_by=user.id))

    labor_est = machine_est = Decimal(0)
    if routing is not None:
        _, breakdown = _operation_cost(db, company_id, routing, started)
        by_operation = {row["operation_id"]: row for row in breakdown}
        routing_ops = list(db.scalars(
            select(ManufacturingRoutingOperation).where(
                ManufacturingRoutingOperation.company_id == company_id,
                ManufacturingRoutingOperation.routing_id == routing.id,
            ).order_by(ManufacturingRoutingOperation.sequence)).all())
        batches = math.ceil(started / _d(routing.batch_quantity))
        for op in routing_ops:
            est = by_operation.get(op.id, {})
            minutes = _d(est.get("minutes"))
            labor_rate = _d(est.get("labor_rate_per_hour"))
            machine_rate = _d(est.get("machine_rate_per_hour"))
            labor_est += minutes / Decimal(60) * labor_rate
            machine_est += minutes / Decimal(60) * machine_rate
            db.add(ManufacturingProductionOperation(
                company_id=company_id, production_order_id=order.id,
                routing_operation_id=op.id, sequence=op.sequence,
                name=op.name, work_center_id=op.work_center_id,
                machine_id=op.machine_id,
                is_quality_checkpoint=op.is_quality_checkpoint,
                planned_setup_minutes=_d(op.setup_minutes) * batches,
                planned_run_minutes=_d(op.run_minutes_per_unit) * started,
                labor_rate_per_hour=labor_rate,
                machine_rate_per_hour=machine_rate,
                created_by=user.id))
    material_est = _d(estimate["material_cost"])
    overhead_est = (labor_est + machine_est) \
        * _d(order.overhead_percent) / Decimal(100)
    order.estimated_material_cost = material_est
    order.estimated_labor_cost = labor_est
    order.estimated_machine_cost = machine_est
    order.estimated_overhead_cost = overhead_est
    order.estimated_total_cost = (
        material_est + labor_est + machine_est + overhead_est)
    order.estimated_cost_complete = not missing
    db.flush()
    return {"missing_cost_items": sorted(missing)}


class TransitionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = None
    force: bool = False


def _transition(db, company_id, membership, user, order, action,
                from_statuses, to_status, reason=None):
    if order.status not in from_statuses:
        raise HTTPException(
            409, f"Cannot {action} an order in status '{order.status}' "
                 f"(allowed from: {', '.join(from_statuses)})")
    before = order.status
    order.status = to_status
    db.flush()
    _audit(db, company_id, membership, user, f"production_order_{action}",
           "manufacturing_production_order", order.id,
           after={"from": before, "to": to_status,
                  "order_number": order.order_number}, reason=reason)


@router.post("/production-orders/{order_id}/plan")
def plan_order(company_id: str, order_id: str,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PLANNER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in ("draft", "planned"):
        raise HTTPException(
            409, f"Cannot plan an order in status '{order.status}'")
    result = _plan_order(db, company_id, order, user)
    _transition(db, company_id, membership, user, order, "planned",
                ("draft", "planned"), "planned")
    _commit(db)
    db.refresh(order)
    out = _order_out(db, company_id, order, detail=True,
                     role=membership.role)
    out["missing_cost_items"] = result["missing_cost_items"]
    return out


@router.post("/production-orders/{order_id}/approve")
def approve_order(company_id: str, order_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, APPROVE_ROLES, "approve")
    order = _order(db, company_id, order_id, lock=True)
    _transition(db, company_id, membership, user, order, "approved",
                ("planned",), "approved")
    notify_user(
        db, company_id=company_id, user_id=order.supervisor_user_id,
        type="manufacturing_order_approved",
        title=f"Production order {order.order_number} approved",
        body=f"Planned quantity {_q(order.planned_quantity)} {order.unit}",
        entity_type="manufacturing_production_order", entity_id=order.id,
        dedupe_key=f"mfg-approved:{order.id}",
        exclude_user_id=user.id)
    notify_roles(
        db, company_id=company_id, roles=("production_planner",),
        type="manufacturing_order_approved",
        title=f"Production order {order.order_number} approved",
        entity_type="manufacturing_production_order", entity_id=order.id,
        dedupe_key=f"mfg-approved:{order.id}", exclude_user_id=user.id)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


@router.post("/production-orders/{order_id}/return-to-draft")
def return_to_draft(company_id: str, order_id: str,
                    payload: TransitionInput | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PLANNER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if any(_d(r.reserved_quantity) > 0
           for r in _requirements(db, company_id, order.id)):
        raise HTTPException(
            409, "Release material reservations before returning "
                 "the order to draft")
    _transition(db, company_id, membership, user, order,
                "returned_to_draft", ("planned", "approved"), "draft",
                reason=payload.reason if payload else None)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


@router.post("/production-orders/{order_id}/start")
def start_order(company_id: str, order_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    _transition(db, company_id, membership, user, order, "started",
                ("released",), "in_progress")
    order.actual_start_at = order.actual_start_at or datetime.now(
        timezone.utc)
    _notify_if_overdue(db, company_id, order, user)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


def _notify_if_overdue(db, company_id, order, user):
    if not (order.due_date and order.due_date < date.today()
            and order.status not in ("completed", "closed", "cancelled")):
        return False
    dedupe = f"mfg-delay:{order.id}:{date.today().isoformat()}"
    notify_user(
        db, company_id=company_id, user_id=order.supervisor_user_id,
        type="manufacturing_order_delayed",
        title=f"Production order {order.order_number} is overdue",
        body=f"Due {order.due_date.isoformat()}, status {order.status}",
        entity_type="manufacturing_production_order", entity_id=order.id,
        dedupe_key=dedupe, exclude_user_id=user.id)
    notify_roles(
        db, company_id=company_id,
        roles=("production_manager", "production_planner"),
        type="manufacturing_order_delayed",
        title=f"Production order {order.order_number} is overdue",
        body=f"Due {order.due_date.isoformat()}, status {order.status}",
        entity_type="manufacturing_production_order", entity_id=order.id,
        dedupe_key=dedupe, exclude_user_id=user.id)
    return True


@router.post("/production-orders/{order_id}/notify-delay")
def notify_delay(company_id: str, order_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, RELEASE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    overdue = _notify_if_overdue(db, company_id, order, user)
    if overdue:
        _audit(db, company_id, membership, user,
               "production_order_delay_notified",
               "manufacturing_production_order", order.id,
               after={"due_date": order.due_date.isoformat()})
    _commit(db)
    return {"order_id": order.id, "is_overdue": overdue,
            "status": order.status}


# ------------------------------------------------------------ stock helpers
def _item(db, company_id, item_id):
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == item_id,
        InventoryItem.company_id == company_id))
    if item is None:
        raise HTTPException(422, "Item not found in this company")
    return item


def _bin(db, company_id, warehouse_id, bin_id):
    if bin_id:
        return get_inventory_bin(db, company_id, warehouse_id, bin_id,
                                 lock=True)
    return get_default_bin(db, company_id, warehouse_id, lock=True)


def _balance(db, company_id, warehouse_id, item_id, bin_id, lock=True):
    stmt = select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse_id,
        InventoryBalance.item_id == item_id,
        InventoryBalance.bin_id == bin_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _available(db, company_id, warehouse_id, item_id, bin_id):
    balance = _balance(db, company_id, warehouse_id, item_id, bin_id,
                       lock=False)
    on_hand = _d(balance.quantity) if balance else Decimal(0)
    reserved = get_reserved_quantity(
        db, company_id, warehouse_id, item_id, bin_id)
    held = get_held_quantity(db, company_id, warehouse_id, item_id, bin_id)
    return on_hand - reserved - held, on_hand, reserved, held


def _movement(db, company_id, order, user, *, warehouse_id, bin_id,
              item_id, movement_type, quantity, reference_type=None,
              reference_id=None, notes=None):
    movement = InventoryMovement(
        company_id=company_id, warehouse_id=warehouse_id, item_id=item_id,
        bin_id=bin_id, movement_type=movement_type, quantity=quantity,
        reference_type=reference_type or "manufacturing",
        reference_id=reference_id or order.id,
        notes=(f"Production order {order.order_number}"
               + (f" | {notes}" if notes else "")),
        created_by=user.id)
    db.add(movement)
    db.flush()
    return movement


def _material_txn(db, company_id, order, req, user, *, txn_type, quantity,
                  movement=None, source=None, unit_cost=Decimal(0),
                  total_cost=Decimal(0), lot_number=None,
                  serial_numbers=None, notes=None):
    txn = ManufacturingMaterialTransaction(
        company_id=company_id, production_order_id=order.id,
        requirement_id=req.id, transaction_type=txn_type,
        quantity=quantity, movement_id=movement.id if movement else None,
        source_transaction_id=source.id if source else None,
        unit_cost=unit_cost, total_cost=total_cost,
        lot_number=lot_number, serial_numbers=serial_numbers,
        notes=notes, created_by=user.id)
    db.add(txn)
    db.flush()
    return txn


def _child_quantity(db, company_id, source_txn_id, txn_types):
    return _d(db.scalar(select(func.coalesce(func.sum(
        ManufacturingMaterialTransaction.quantity), 0)).where(
        ManufacturingMaterialTransaction.company_id == company_id,
        ManufacturingMaterialTransaction.source_transaction_id
        == source_txn_id,
        ManufacturingMaterialTransaction.transaction_type.in_(txn_types))))


def _reserve_txns(db, company_id, req):
    rows = list(db.scalars(select(ManufacturingMaterialTransaction).where(
        ManufacturingMaterialTransaction.company_id == company_id,
        ManufacturingMaterialTransaction.requirement_id == req.id,
        ManufacturingMaterialTransaction.transaction_type == "reserve",
    ).order_by(ManufacturingMaterialTransaction.created_at,
               ManufacturingMaterialTransaction.id)).all())
    result = []
    for row in rows:
        remaining = _d(row.quantity) - _child_quantity(
            db, company_id, row.id, ("release", "issue"))
        if remaining > 0:
            result.append((row, remaining))
    return result


def _issue_txns(db, company_id, req):
    rows = list(db.scalars(select(ManufacturingMaterialTransaction).where(
        ManufacturingMaterialTransaction.company_id == company_id,
        ManufacturingMaterialTransaction.requirement_id == req.id,
        ManufacturingMaterialTransaction.transaction_type == "issue",
    ).order_by(ManufacturingMaterialTransaction.created_at,
               ManufacturingMaterialTransaction.id)).all())
    result = []
    for row in rows:
        remaining = _d(row.quantity) - _child_quantity(
            db, company_id, row.id, ("return",))
        if remaining > 0:
            result.append((row, remaining))
    return result


def _do_reserve(db, company_id, order, req, user, quantity, bin_id=None,
                lot_allocations=None, serial_ids=None, notes=None):
    if req.is_optional:
        raise HTTPException(
            422, "Optional BOM components are not reserved or issued")
    net_issued = _d(req.issued_quantity) - _d(req.returned_quantity)
    reservable = (_d(req.required_quantity) - net_issued
                  - _d(req.reserved_quantity))
    if quantity > reservable:
        raise HTTPException(
            409, f"Reservation quantity {quantity} exceeds the "
                 f"remaining requirement {reservable}")
    item = _item(db, company_id, req.component_item_id)
    bin_record = _bin(db, company_id, req.warehouse_id, bin_id)
    balance = _balance(db, company_id, req.warehouse_id, item.id,
                       bin_record.id)
    if balance is None:
        raise HTTPException(409, "No stock balance exists for this item")
    available, on_hand, reserved, held = _available(
        db, company_id, req.warehouse_id, item.id, bin_record.id)
    if quantity > available:
        raise HTTPException(
            409, f"Insufficient available stock. On hand: {on_hand}, "
                 f"reserved: {reserved}, quality-held: {held}, "
                 f"available: {available} {item.unit}")
    movement = _movement(
        db, company_id, order, user, warehouse_id=req.warehouse_id,
        bin_id=bin_record.id, item_id=item.id,
        movement_type="stock_reservation", quantity=quantity,
        reference_type="stock_reservation", reference_id=None,
        notes=notes)
    movement.reference_id = movement.id
    db.flush()
    apply_reservation_tracking(
        db=db, company_id=company_id, item=item,
        warehouse_id=req.warehouse_id, bin_id=bin_record.id,
        quantity=quantity, movement=movement,
        lot_allocations=lot_allocations or [], serial_ids=serial_ids or [])
    req.reserved_quantity = _d(req.reserved_quantity) + quantity
    return _material_txn(
        db, company_id, order, req, user, txn_type="reserve",
        quantity=quantity, movement=movement, notes=notes)


def _do_release_chunk(db, company_id, order, req, user, reserve_txn,
                      quantity, lot_allocations=None, serial_ids=None,
                      notes=None, record_txn=True):
    item = _item(db, company_id, req.component_item_id)
    reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.id == reserve_txn.movement_id))
    if reservation is None:
        raise HTTPException(409, "Reservation movement is missing")
    release = _movement(
        db, company_id, order, user, warehouse_id=reservation.warehouse_id,
        bin_id=reservation.bin_id, item_id=item.id,
        movement_type="stock_reservation_release", quantity=quantity,
        reference_type="stock_reservation", reference_id=reservation.id,
        notes=notes)
    apply_reservation_release_tracking(
        db=db, company_id=company_id, item=item, reservation=reservation,
        release_movement=release,
        lot_allocations=lot_allocations or None,
        serial_ids=serial_ids or None)
    req.reserved_quantity = _d(req.reserved_quantity) - quantity
    if not record_txn:
        return release
    return _material_txn(
        db, company_id, order, req, user, txn_type="release",
        quantity=quantity, movement=release, source=reserve_txn,
        notes=notes)


def _release_all_reservations(db, company_id, order, user):
    released = Decimal(0)
    for req in _requirements(db, company_id, order.id, lock=True):
        for reserve_txn, remaining in _reserve_txns(db, company_id, req):
            _do_release_chunk(db, company_id, order, req, user,
                              reserve_txn, remaining,
                              notes="Released by production order")
            released += remaining
    return released


def _tracking_remaining(db, company_id, movement_id):
    rows = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == movement_id)).all())
    lots = {row.lot_id: _d(row.quantity) for row in rows if row.lot_id}
    serials = {row.serial_id for row in rows if row.serial_id}
    releases = list(db.scalars(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == movement_id)).all())
    for release in releases:
        for row in db.scalars(select(InventoryMovementTracking).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.movement_id == release.id)).all():
            if row.lot_id:
                lots[row.lot_id] = lots.get(row.lot_id, Decimal(0)) \
                    - _d(row.quantity)
            if row.serial_id:
                serials.discard(row.serial_id)
    return {k: v for k, v in lots.items() if v > 0}, serials


def _do_issue(db, company_id, order, req, user, quantity, bin_id=None,
              lot_allocations=None, serial_ids=None, notes=None):
    if req.is_optional:
        raise HTTPException(
            422, "Optional BOM components are not reserved or issued")
    net_issued = _d(req.issued_quantity) - _d(req.returned_quantity)
    if quantity > _d(req.required_quantity) - net_issued:
        raise HTTPException(
            409, "Issue quantity exceeds the remaining requirement "
                 f"{_d(req.required_quantity) - net_issued}")
    item = _item(db, company_id, req.component_item_id)
    lot_allocations = list(lot_allocations or [])
    serial_ids = list(serial_ids or [])
    reserves = _reserve_txns(db, company_id, req)
    chunks = []  # (reserve_txn or None, quantity, bin_id)
    if item.tracking_mode != "none":
        if reserves:
            match = None
            for reserve_txn, remaining in reserves:
                if remaining < quantity:
                    continue
                lots, serials = _tracking_remaining(
                    db, company_id, reserve_txn.movement_id)
                if item.tracking_mode == "lot" and all(
                        lots.get(a.lot_id, Decimal(0)) >= _d(a.quantity)
                        for a in lot_allocations):
                    match = reserve_txn
                    break
                if item.tracking_mode == "serial" and set(
                        serial_ids).issubset(serials):
                    match = reserve_txn
                    break
            if match is None:
                raise HTTPException(
                    409, "Tracked issue allocations are not covered by "
                         "an active reservation for this requirement")
            reservation = db.get(InventoryMovement, match.movement_id)
            chunks = [(match, quantity, reservation.bin_id)]
        else:
            bin_record = _bin(db, company_id, req.warehouse_id, bin_id)
            chunks = [(None, quantity, bin_record.id)]
    else:
        if lot_allocations or serial_ids:
            raise HTTPException(
                422, "Untracked items cannot use lot/serial allocations")
        remaining = quantity
        for reserve_txn, reserve_remaining in reserves:
            if remaining <= 0:
                break
            take = min(remaining, reserve_remaining)
            reservation = db.get(InventoryMovement, reserve_txn.movement_id)
            chunks.append((reserve_txn, take, reservation.bin_id))
            remaining -= take
        if remaining > 0:
            bin_record = _bin(db, company_id, req.warehouse_id, bin_id)
            chunks.append((None, remaining, bin_record.id))

    txns = []
    for reserve_txn, chunk_qty, chunk_bin_id in chunks:
        balance = _balance(db, company_id, req.warehouse_id, item.id,
                           chunk_bin_id)
        if balance is None or _d(balance.quantity) < chunk_qty:
            raise HTTPException(
                409, "Insufficient on-hand stock for this issue")
        held = get_held_quantity(
            db, company_id, req.warehouse_id, item.id, chunk_bin_id)
        if reserve_txn is None:
            available, *_ = _available(
                db, company_id, req.warehouse_id, item.id, chunk_bin_id)
            if chunk_qty > available:
                raise HTTPException(
                    409, f"Insufficient available stock ({available}); "
                         "reserved and quality-held stock is unavailable")
        elif chunk_qty > _d(balance.quantity) - held:
            raise HTTPException(
                409, "Issue is blocked by an active quality hold")
        if reserve_txn is not None:
            _do_release_chunk(
                db, company_id, order, req, user, reserve_txn, chunk_qty,
                lot_allocations=lot_allocations or None,
                serial_ids=serial_ids or None,
                notes="Released for production issue", record_txn=False)
            # The release is recorded as part of the issue transaction
            # below (source link), not as a separate release event.
        movement = _movement(
            db, company_id, order, user, warehouse_id=req.warehouse_id,
            bin_id=chunk_bin_id, item_id=item.id, movement_type="issue",
            quantity=chunk_qty, notes=notes)
        balance.quantity = _d(balance.quantity) - chunk_qty
        db.flush()
        apply_issue_tracking(
            db=db, company_id=company_id, item=item,
            warehouse_id=req.warehouse_id, bin_id=chunk_bin_id,
            quantity=chunk_qty, movement=movement,
            lot_allocations=lot_allocations, serial_ids=serial_ids)
        cost_tx = issue_cost(
            db, company_id=company_id, warehouse_id=req.warehouse_id,
            item_id=item.id, movement=movement, quantity=chunk_qty,
            user_id=user.id)
        req.issued_quantity = _d(req.issued_quantity) + chunk_qty
        txn = _material_txn(
            db, company_id, order, req, user, txn_type="issue",
            quantity=chunk_qty, movement=movement, source=reserve_txn,
            unit_cost=_d(cost_tx.unit_cost),
            total_cost=_d(cost_tx.total_cost), notes=notes)
        _record_accounting(
            db, company_id, order, user,
            source_type="manufacturing_material_transaction",
            source_id=txn.id, kind="material_issue",
            amount=_d(cost_tx.total_cost))
        txns.append(txn)
    return txns


def _do_return(db, company_id, order, req, user, quantity, bin_id=None,
               lot_allocations=None, serial_ids=None,
               source_transaction_id=None, notes=None):
    wip_qty = (_d(req.issued_quantity) - _d(req.returned_quantity)
               - _d(req.consumed_quantity) - _d(req.scrapped_quantity))
    if quantity > wip_qty:
        raise HTTPException(
            409, f"Return quantity exceeds unconsumed issued quantity "
                 f"{wip_qty}")
    item = _item(db, company_id, req.component_item_id)
    issues = _issue_txns(db, company_id, req)
    if source_transaction_id:
        issues = [(t, r) for t, r in issues
                  if t.id == source_transaction_id]
        if not issues:
            raise HTTPException(
                422, "Source issue transaction not found for this "
                     "requirement or already fully returned")
    if item.tracking_mode != "none" and len(issues) > 1 \
            and not source_transaction_id:
        raise HTTPException(
            422, "Tracked returns must name the source issue transaction")
    chunks = []
    remaining = quantity
    for issue_txn, issue_remaining in issues:
        if remaining <= 0:
            break
        take = min(remaining, issue_remaining)
        chunks.append((issue_txn, take))
        remaining -= take
    if remaining > 0:
        raise HTTPException(409, "Return exceeds issued quantity")
    txns = []
    for issue_txn, chunk_qty in chunks:
        issue_movement = db.get(InventoryMovement, issue_txn.movement_id)
        chunk_bin_id = bin_id or issue_movement.bin_id
        bin_record = _bin(db, company_id, req.warehouse_id, chunk_bin_id)
        movement = _movement(
            db, company_id, order, user, warehouse_id=req.warehouse_id,
            bin_id=bin_record.id, item_id=item.id,
            movement_type="stock_return", quantity=chunk_qty,
            reference_type="stock_issue",
            reference_id=issue_movement.id, notes=notes)
        balance = _balance(db, company_id, req.warehouse_id, item.id,
                           bin_record.id)
        if balance is None:
            balance = InventoryBalance(
                company_id=company_id, warehouse_id=req.warehouse_id,
                item_id=item.id, bin_id=bin_record.id, quantity=Decimal(0))
            db.add(balance)
            db.flush()
        balance.quantity = _d(balance.quantity) + chunk_qty
        db.flush()
        apply_return_tracking(
            db=db, company_id=company_id, item=item,
            issue_movement_id=issue_movement.id,
            warehouse_id=req.warehouse_id, bin_id=bin_record.id,
            quantity=chunk_qty, movement=movement,
            lot_allocations=lot_allocations or [],
            serial_ids=serial_ids or [])
        cost_tx = return_cost(
            db, company_id=company_id, warehouse_id=req.warehouse_id,
            item_id=item.id, movement=movement,
            issue_movement_id=issue_movement.id, quantity=chunk_qty,
            user_id=user.id)
        req.returned_quantity = _d(req.returned_quantity) + chunk_qty
        txn = _material_txn(
            db, company_id, order, req, user, txn_type="return",
            quantity=chunk_qty, movement=movement, source=issue_txn,
            unit_cost=_d(cost_tx.unit_cost),
            total_cost=_d(cost_tx.total_cost), notes=notes)
        _record_accounting(
            db, company_id, order, user,
            source_type="manufacturing_material_transaction",
            source_id=txn.id, kind="material_return",
            amount=_d(cost_tx.total_cost))
        txns.append(txn)
    return txns


class MaterialTransactionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: str
    transaction_type: str = Field(
        pattern="^(reserve|release|issue|return|consume|scrap)$")
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    bin_id: str | None = None
    lot_allocations: list[TrackingLotAllocationInput] = Field(
        default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    source_transaction_id: str | None = None
    lot_number: str | None = Field(default=None, max_length=80)
    notes: str | None = None


@router.get("/production-orders/{order_id}/material-transactions")
def list_material_transactions(company_id: str, order_id: str,
                               user: User = Depends(get_current_user),
                               db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    _order(db, company_id, order_id)
    rows = db.scalars(select(ManufacturingMaterialTransaction).where(
        ManufacturingMaterialTransaction.company_id == company_id,
        ManufacturingMaterialTransaction.production_order_id == order_id,
    ).order_by(ManufacturingMaterialTransaction.created_at,
               ManufacturingMaterialTransaction.id)).all()
    return [_row_out(row, MATERIAL_TXN_FIELDS,
                     MATERIAL_TXN_COST_FIELDS, membership.role)
            for row in rows]


@router.post("/production-orders/{order_id}/material-transactions",
             status_code=201)
def create_material_transaction(company_id: str, order_id: str,
                                payload: MaterialTransactionInput,
                                user: User = Depends(get_current_user),
                                db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES, "create")
    order = _order(db, company_id, order_id, lock=True)
    req = db.scalar(select(ManufacturingMaterialRequirement).where(
        ManufacturingMaterialRequirement.id == payload.requirement_id,
        ManufacturingMaterialRequirement.company_id == company_id,
        ManufacturingMaterialRequirement.production_order_id == order.id,
    ).with_for_update())
    if req is None:
        raise HTTPException(404, "Material requirement not found")
    txn_type = payload.transaction_type
    quantity = _d(payload.quantity)
    if txn_type in ("reserve", "release"):
        if order.status not in ("approved",) + EXECUTABLE_STATUSES:
            raise HTTPException(
                409, f"Cannot {txn_type} material in status "
                     f"'{order.status}'")
    elif order.status not in EXECUTABLE_STATUSES + ("completed",):
        raise HTTPException(
            409, f"Cannot {txn_type} material in status '{order.status}'")
    if txn_type == "reserve":
        txns = [_do_reserve(
            db, company_id, order, req, user, quantity,
            bin_id=payload.bin_id,
            lot_allocations=payload.lot_allocations,
            serial_ids=payload.serial_ids, notes=payload.notes)]
    elif txn_type == "release":
        if quantity > _d(req.reserved_quantity):
            raise HTTPException(
                409, "Release quantity exceeds active reservations")
        item = _item(db, company_id, req.component_item_id)
        txns = []
        remaining = quantity
        for reserve_txn, reserve_remaining in _reserve_txns(
                db, company_id, req):
            if remaining <= 0:
                break
            if item.tracking_mode != "none" and (
                    payload.lot_allocations or payload.serial_ids):
                lots, serials = _tracking_remaining(
                    db, company_id, reserve_txn.movement_id)
                if item.tracking_mode == "lot" and not all(
                        lots.get(a.lot_id, Decimal(0)) >= _d(a.quantity)
                        for a in payload.lot_allocations):
                    continue
                if item.tracking_mode == "serial" and not set(
                        payload.serial_ids).issubset(serials):
                    continue
                take = quantity
            else:
                take = min(remaining, reserve_remaining)
            txns.append(_do_release_chunk(
                db, company_id, order, req, user, reserve_txn, take,
                lot_allocations=payload.lot_allocations or None,
                serial_ids=payload.serial_ids or None,
                notes=payload.notes))
            remaining -= take
        if remaining > 0:
            raise HTTPException(
                409, "Release allocations are not covered by active "
                     "reservations")
    elif txn_type == "issue":
        txns = _do_issue(
            db, company_id, order, req, user, quantity,
            bin_id=payload.bin_id,
            lot_allocations=payload.lot_allocations,
            serial_ids=payload.serial_ids, notes=payload.notes)
    elif txn_type == "return":
        txns = _do_return(
            db, company_id, order, req, user, quantity,
            bin_id=payload.bin_id,
            lot_allocations=payload.lot_allocations,
            serial_ids=payload.serial_ids,
            source_transaction_id=payload.source_transaction_id,
            notes=payload.notes)
    else:  # consume / scrap: WIP-internal, no stock movement
        wip_qty = (_d(req.issued_quantity) - _d(req.returned_quantity)
                   - _d(req.consumed_quantity)
                   - _d(req.scrapped_quantity))
        if quantity > wip_qty:
            raise HTTPException(
                409, f"{txn_type} quantity exceeds unconsumed issued "
                     f"quantity {wip_qty}")
        if txn_type == "consume":
            req.consumed_quantity = _d(req.consumed_quantity) + quantity
        else:
            req.scrapped_quantity = _d(req.scrapped_quantity) + quantity
        txns = [_material_txn(
            db, company_id, order, req, user, txn_type=txn_type,
            quantity=quantity, lot_number=payload.lot_number,
            notes=payload.notes)]
    if order.status == "released" and txn_type in (
            "issue", "consume", "scrap"):
        order.status = "in_progress"
        order.actual_start_at = order.actual_start_at or datetime.now(
            timezone.utc)
    db.flush()
    _audit(db, company_id, membership, user,
           f"production_material_{txn_type}",
           "manufacturing_production_order", order.id,
           after={"requirement_id": req.id, "quantity": _q(quantity),
                  "transaction_ids": [t.id for t in txns]})
    _commit(db)
    return {
        "transactions": [
            _row_out(t, MATERIAL_TXN_FIELDS, MATERIAL_TXN_COST_FIELDS,
                     membership.role) for t in txns],
        "requirement": _requirement_out(req, membership.role),
        "order_status": order.status,
    }


# ------------------------------------------- release / cancel / close etc.
def _release_order_internal(db, company_id, membership, user, order):
    """Release an approved order (auto-reserve material); no commit.

    Shared by the release endpoint and M3 automation so auto-release
    follows exactly the same reservation/shortage rules.
    """
    if order.status != "approved":
        raise HTTPException(
            409, f"Cannot release an order in status '{order.status}'")
    shortages = []
    for req in _requirements(db, company_id, order.id, lock=True):
        if req.is_optional:
            continue
        net_issued = _d(req.issued_quantity) - _d(req.returned_quantity)
        needed = (_d(req.required_quantity) - net_issued
                  - _d(req.reserved_quantity))
        if needed <= 0:
            continue
        item = _item(db, company_id, req.component_item_id)
        if item.tracking_mode != "none":
            shortages.append({
                "requirement_id": req.id,
                "component_item_id": req.component_item_id,
                "shortage_quantity": _q(needed),
                "reason": "lot/serial allocations required to reserve"})
            continue
        bin_record = _bin(db, company_id, req.warehouse_id, None)
        available, *_ = _available(
            db, company_id, req.warehouse_id, item.id, bin_record.id)
        reserve_qty = min(needed, max(available, Decimal(0)))
        if reserve_qty > 0:
            _do_reserve(db, company_id, order, req, user, reserve_qty,
                        bin_id=bin_record.id,
                        notes="Auto-reserved on release")
        if reserve_qty < needed:
            shortages.append({
                "requirement_id": req.id,
                "component_item_id": req.component_item_id,
                "shortage_quantity": _q(needed - reserve_qty),
                "reason": "insufficient available stock"})
    _transition(db, company_id, membership, user, order, "released",
                ("approved",), "released")
    notify_user(
        db, company_id=company_id, user_id=order.supervisor_user_id,
        type="manufacturing_order_released",
        title=f"Production order {order.order_number} released",
        body=(f"{len(shortages)} material shortage(s)"
              if shortages else "All material reserved"),
        entity_type="manufacturing_production_order", entity_id=order.id,
        dedupe_key=f"mfg-released:{order.id}", exclude_user_id=user.id)
    _notify_if_overdue(db, company_id, order, user)
    return shortages


@router.post("/production-orders/{order_id}/release")
def release_order(company_id: str, order_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, RELEASE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    shortages = _release_order_internal(
        db, company_id, membership, user, order)
    _commit(db)
    db.refresh(order)
    out = _order_out(db, company_id, order, detail=True,
                     role=membership.role)
    out["shortages"] = shortages
    return out


@router.post("/production-orders/{order_id}/complete")
def complete_order(company_id: str, order_id: str,
                   payload: TransitionInput | None = None,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, MANAGER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in EXECUTABLE_STATUSES:
        raise HTTPException(
            409, f"Cannot complete an order in status '{order.status}'")
    short = _d(order.planned_quantity) - _d(order.produced_quantity)
    if short > 0 and not (payload and payload.force and payload.reason):
        raise HTTPException(
            409, f"Order is short {short} {order.unit}; force-complete "
                 "requires force=true and a reason")
    _release_all_reservations(db, company_id, order, user)
    _transition(db, company_id, membership, user, order, "completed",
                EXECUTABLE_STATUSES, "completed",
                reason=payload.reason if payload else None)
    order.completed_at = datetime.now(timezone.utc)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


@router.post("/production-orders/{order_id}/close")
def close_order(company_id: str, order_id: str,
                payload: TransitionInput | None = None,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, MANAGER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status != "completed":
        raise HTTPException(
            409, f"Cannot close an order in status '{order.status}'")
    open_wip = []
    for req in _requirements(db, company_id, order.id, lock=True):
        wip_qty = (_d(req.issued_quantity) - _d(req.returned_quantity)
                   - _d(req.consumed_quantity)
                   - _d(req.scrapped_quantity))
        if wip_qty > 0:
            open_wip.append({"requirement_id": req.id,
                             "wip_quantity": _q(wip_qty)})
    if open_wip:
        raise HTTPException(
            409, "Unconsumed issued material remains in WIP; consume, "
                 f"scrap or return it before closing: {open_wip}")
    _release_all_reservations(db, company_id, order, user)
    actual = _actual_costs(db, company_id, order)
    variance_entry = _record_accounting(
        db, company_id, order, user,
        source_type="manufacturing_production_order",
        source_id=order.id, kind="variance",
        amount=actual["wip_value"])
    _transition(db, company_id, membership, user, order, "closed",
                ("completed",), "closed",
                reason=payload.reason if payload else None)
    order.closed_at = datetime.now(timezone.utc)
    _commit(db)
    db.refresh(order)
    out = _order_out(db, company_id, order, detail=True,
                     role=membership.role)
    out["variance_accounting"] = _row_out(
        variance_entry, ACCOUNTING_ENTRY_FIELDS,
        ACCOUNTING_COST_FIELDS, membership.role)
    return out


def _cancel_order_internal(db, company_id, membership, user, order,
                           reason=None):
    """Cancel an order protecting consumed/completed work; no commit.

    Shared by the cancel endpoint and M3 sales-cancellation handling.
    Returns False (without raising) when activity protects the order.
    """
    if order.status in ("completed", "closed", "cancelled"):
        return False
    if _d(order.produced_quantity) > 0:
        return False
    for req in _requirements(db, company_id, order.id, lock=True):
        if (_d(req.consumed_quantity) > 0
                or _d(req.scrapped_quantity) > 0
                or _d(req.issued_quantity) > _d(req.returned_quantity)):
            return False
    _release_all_reservations(db, company_id, order, user)
    _transition(
        db, company_id, membership, user, order, "cancelled",
        ("draft", "planned", "approved") + EXECUTABLE_STATUSES,
        "cancelled", reason=reason)
    order.cancelled_at = datetime.now(timezone.utc)
    db.flush()
    return True


@router.post("/production-orders/{order_id}/cancel")
def cancel_order(company_id: str, order_id: str,
                 payload: TransitionInput | None = None,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PLANNER_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status in ("completed", "closed", "cancelled"):
        raise HTTPException(
            409, f"Cannot cancel an order in status '{order.status}'")
    if order.status not in ("draft", "planned") \
            and membership.role not in MANAGER_ROLES:
        raise HTTPException(
            403, "Only a production manager may cancel an approved "
                 "or released order")
    if order.status != "draft" and not (payload and payload.reason):
        raise HTTPException(422, "Cancelling requires a reason")
    if not _cancel_order_internal(
            db, company_id, membership, user, order,
            reason=payload.reason if payload else None):
        raise HTTPException(
            409, "Order has finished-goods receipts or consumed/"
                 "scrapped or unreturned issued material and cannot "
                 "be cancelled; complete and close it instead")
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


@router.post("/production-orders/{order_id}/reopen")
def reopen_order(company_id: str, order_id: str,
                 payload: TransitionInput,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, MANAGER_ROLES)
    if not payload.reason:
        raise HTTPException(422, "Reopening requires a reason")
    order = _order(db, company_id, order_id, lock=True)
    if order.status == "closed":
        variance = db.scalar(select(ManufacturingAccountingEntry).where(
            ManufacturingAccountingEntry.company_id == company_id,
            ManufacturingAccountingEntry.production_order_id == order.id,
            ManufacturingAccountingEntry.kind == "variance"))
        if variance is not None and variance.journal_entry_id \
                and abs(_d(variance.amount)) > Decimal("0.00005"):
            raise HTTPException(
                409, "Order cannot be reopened: a variance journal "
                     "already exists; reverse it in the ledger first")
        to_status = "completed"
        order.closed_at = None
    elif order.status == "completed":
        to_status = "partially_completed" \
            if _d(order.produced_quantity) > 0 else "in_progress"
        order.completed_at = None
    elif order.status == "cancelled":
        txns = db.scalar(select(func.count(
            ManufacturingMaterialTransaction.id)).where(
            ManufacturingMaterialTransaction.company_id == company_id,
            ManufacturingMaterialTransaction.production_order_id
            == order.id,
            ManufacturingMaterialTransaction.transaction_type.in_(
                ("issue", "consume", "scrap"))))
        if txns:
            raise HTTPException(
                409, "Cancelled order with material activity cannot "
                     "be reopened")
        to_status = "draft"
        order.cancelled_at = None
    else:
        raise HTTPException(
            409, f"Cannot reopen an order in status '{order.status}'")
    _transition(db, company_id, membership, user, order, "reopened",
                ("closed", "completed", "cancelled"), to_status,
                reason=payload.reason)
    _commit(db)
    db.refresh(order)
    return _order_out(db, company_id, order, detail=True,
                       role=membership.role)


# --------------------------------------------------------------- operations
class OperationActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity_completed: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    quantity_scrapped: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    force: bool = False
    reason: str | None = None
    notes: str | None = None


def _operation(db, company_id, order, operation_id, lock=True):
    stmt = select(ManufacturingProductionOperation).where(
        ManufacturingProductionOperation.id == operation_id,
        ManufacturingProductionOperation.company_id == company_id,
        ManufacturingProductionOperation.production_order_id == order.id)
    if lock:
        stmt = stmt.with_for_update()
    operation = db.scalar(stmt)
    if operation is None:
        raise HTTPException(404, "Production operation not found")
    return operation


@router.post("/production-orders/{order_id}/operations/{operation_id}/start")
def start_operation(company_id: str, order_id: str, operation_id: str,
                    payload: OperationActionInput | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in EXECUTABLE_STATUSES:
        raise HTTPException(
            409, f"Cannot start operations in status '{order.status}'")
    operation = _operation(db, company_id, order, operation_id)
    if operation.status not in ("pending", "paused"):
        raise HTTPException(
            409, f"Operation is '{operation.status}' and cannot start")
    earlier = [op for op in _operations(db, company_id, order.id)
               if op.sequence < operation.sequence
               and op.status not in ("completed", "skipped")]
    if earlier and not (payload and payload.force
                        and membership.role in MANAGER_ROLES
                        + ("production_supervisor",)):
        raise HTTPException(
            409, "Earlier operations are not completed; a supervisor "
                 "may force-start with force=true")
    operation.status = "in_progress"
    operation.started_at = operation.started_at or datetime.now(
        timezone.utc)
    if order.status == "released":
        order.status = "in_progress"
        order.actual_start_at = order.actual_start_at or datetime.now(
            timezone.utc)
    db.flush()
    _audit(db, company_id, membership, user, "production_operation_started",
           "manufacturing_production_order", order.id,
           after={"operation_id": operation.id,
                  "sequence": operation.sequence})
    _commit(db)
    return _row_out(operation, OPERATION_FIELDS,
                    OPERATION_COST_FIELDS, membership.role)


@router.post("/production-orders/{order_id}/operations/{operation_id}/pause")
def pause_operation(company_id: str, order_id: str, operation_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    operation = _operation(db, company_id, order, operation_id)
    if operation.status != "in_progress":
        raise HTTPException(
            409, f"Operation is '{operation.status}' and cannot pause")
    operation.status = "paused"
    db.flush()
    _audit(db, company_id, membership, user, "production_operation_paused",
           "manufacturing_production_order", order.id,
           after={"operation_id": operation.id})
    _commit(db)
    return _row_out(operation, OPERATION_FIELDS,
                    OPERATION_COST_FIELDS, membership.role)


@router.post(
    "/production-orders/{order_id}/operations/{operation_id}/complete")
def complete_operation(company_id: str, order_id: str, operation_id: str,
                       payload: OperationActionInput | None = None,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES)
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in EXECUTABLE_STATUSES + ("completed",):
        raise HTTPException(
            409, f"Cannot complete operations in status '{order.status}'")
    operation = _operation(db, company_id, order, operation_id)
    if operation.status not in ("pending", "in_progress", "paused"):
        raise HTTPException(
            409, f"Operation is '{operation.status}'")
    payload = payload or OperationActionInput()
    completed = _d(payload.quantity_completed) \
        if payload.quantity_completed is not None else max(
            _d(order.planned_quantity)
            - _d(operation.quantity_completed)
            - _d(operation.quantity_scrapped), Decimal(0))
    scrapped = _d(payload.quantity_scrapped)
    if (_d(operation.quantity_completed) + completed
            + _d(operation.quantity_scrapped) + scrapped
            > _d(order.planned_quantity)):
        raise HTTPException(
            409, "Operation quantities exceed the planned quantity")
    operation.quantity_completed = \
        _d(operation.quantity_completed) + completed
    operation.quantity_scrapped = \
        _d(operation.quantity_scrapped) + scrapped
    operation.status = "completed"
    operation.completed_at = datetime.now(timezone.utc)
    inspection_id = None
    if operation.is_quality_checkpoint:
        inspection = QualityInspection(
            company_id=company_id,
            inspection_number=(
                f"QI-MFG-{order.order_number}-{operation.sequence}"
            )[:60],
            inspection_type="product", status="draft",
            item_id=order.item_id, project_id=order.project_id,
            warehouse_id=order.destination_warehouse_id,
            inspector_id=user.id,
            inspected_quantity=completed + scrapped,
            unit=order.unit,
            notes=(f"Quality checkpoint on production order "
                   f"{order.order_number}, operation "
                   f"{operation.sequence} ({operation.name})"),
            created_by=user.id)
        db.add(inspection)
        db.flush()
        inspection_id = inspection.id
    db.flush()
    _audit(db, company_id, membership, user,
           "production_operation_completed",
           "manufacturing_production_order", order.id,
           after={"operation_id": operation.id,
                  "quantity_completed": _q(completed),
                  "quantity_scrapped": _q(scrapped),
                  "inspection_id": inspection_id})
    _commit(db)
    out = _row_out(operation, OPERATION_FIELDS,
                   OPERATION_COST_FIELDS, membership.role)
    out["inspection_id"] = inspection_id
    return out


class TimeEntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_type: str = Field(pattern="^(labor|machine|downtime)$")
    minutes: Decimal = Field(gt=0, max_digits=14, decimal_places=4)
    operator_user_id: int | None = None
    rate_per_hour: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    downtime_reason: str | None = Field(default=None, max_length=250)
    notes: str | None = None


@router.get("/production-orders/{order_id}/time-entries")
def list_time_entries(company_id: str, order_id: str,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    _order(db, company_id, order_id)
    rows = db.scalars(select(ManufacturingOperationTimeEntry).where(
        ManufacturingOperationTimeEntry.company_id == company_id,
        ManufacturingOperationTimeEntry.production_order_id == order_id,
    ).order_by(ManufacturingOperationTimeEntry.created_at,
               ManufacturingOperationTimeEntry.id)).all()
    return [_row_out(row, TIME_ENTRY_FIELDS, TIME_ENTRY_COST_FIELDS,
                     membership.role) for row in rows]


@router.post("/production-orders/{order_id}/operations/{operation_id}"
             "/time-entries", status_code=201)
def create_time_entry(company_id: str, order_id: str, operation_id: str,
                      payload: TimeEntryInput,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES, "create")
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in EXECUTABLE_STATUSES + ("completed",):
        raise HTTPException(
            409, f"Cannot record time in status '{order.status}'")
    operation = _operation(db, company_id, order, operation_id)
    if operation.status in ("completed", "skipped") \
            and membership.role not in MANAGER_ROLES:
        raise HTTPException(
            409, "Operation is completed; only a manager may add "
                 "late time entries")
    operator_id = payload.operator_user_id or user.id
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == operator_id,
        CompanyMembership.is_active.is_(True)))
    if member is None:
        raise HTTPException(
            422, "Operator is not an active member of this company")
    if payload.entry_type == "downtime":
        rate = Decimal(0)
        if payload.rate_per_hour:
            raise HTTPException(
                422, "Downtime is recorded without a cost rate")
    else:
        rate = _d(operation.labor_rate_per_hour
                  if payload.entry_type == "labor"
                  else operation.machine_rate_per_hour)
        if payload.rate_per_hour is not None \
                and _d(payload.rate_per_hour) != rate:
            if membership.role not in MANAGER_ROLES:
                raise HTTPException(
                    403, "Only a production manager may override "
                         "operation rates")
            rate = _d(payload.rate_per_hour)
    minutes = _d(payload.minutes)
    cost = (minutes / Decimal(60) * rate).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP)
    overhead = (cost * _d(order.overhead_percent) / Decimal(100)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP)
    entry = ManufacturingOperationTimeEntry(
        company_id=company_id, production_order_id=order.id,
        operation_id=operation.id, entry_type=payload.entry_type,
        minutes=minutes, rate_per_hour=rate, cost=cost,
        overhead_cost=overhead, operator_user_id=operator_id,
        downtime_reason=payload.downtime_reason, notes=payload.notes,
        created_by=user.id)
    db.add(entry)
    db.flush()
    if payload.entry_type == "labor":
        operation.actual_labor_minutes = \
            _d(operation.actual_labor_minutes) + minutes
    elif payload.entry_type == "machine":
        operation.actual_machine_minutes = \
            _d(operation.actual_machine_minutes) + minutes
    else:
        operation.downtime_minutes = \
            _d(operation.downtime_minutes) + minutes
    if order.status == "released" and payload.entry_type != "downtime":
        order.status = "in_progress"
        order.actual_start_at = order.actual_start_at or datetime.now(
            timezone.utc)
    breakdown = {"labor": Decimal(0), "machine": Decimal(0),
                 "overhead": overhead}
    if payload.entry_type in ("labor", "machine"):
        breakdown[payload.entry_type] = cost
    accounting = _record_accounting(
        db, company_id, order, user,
        source_type="manufacturing_operation_time_entry",
        source_id=entry.id, kind="labor_machine_overhead",
        amount=cost + overhead, breakdown=breakdown)
    db.flush()
    _audit(db, company_id, membership, user, "production_time_recorded",
           "manufacturing_production_order", order.id,
           after={"operation_id": operation.id,
                  "entry_type": payload.entry_type,
                  "minutes": _q(minutes), "cost": _q(cost)})
    _commit(db)
    out = _row_out(entry, TIME_ENTRY_FIELDS, TIME_ENTRY_COST_FIELDS,
                   membership.role)
    out["accounting"] = _row_out(
        accounting, ACCOUNTING_ENTRY_FIELDS, ACCOUNTING_COST_FIELDS,
        membership.role)
    return out


# --------------------------------------------------------- finished goods
class FinishedGoodsReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    rejected_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    scrapped_quantity: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    bin_id: str | None = None
    lot_allocations: list[LotAllocationInput] = Field(default_factory=list)
    serial_numbers: list[str] = Field(default_factory=list)
    lot_number: str | None = Field(default=None, max_length=80)
    inspection_id: str | None = None
    notes: str | None = None


@router.get("/production-orders/{order_id}/finished-goods-receipts")
def list_fg_receipts(company_id: str, order_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    _order(db, company_id, order_id)
    rows = db.scalars(select(ManufacturingFinishedGoodsReceipt).where(
        ManufacturingFinishedGoodsReceipt.company_id == company_id,
        ManufacturingFinishedGoodsReceipt.production_order_id == order_id,
    ).order_by(ManufacturingFinishedGoodsReceipt.created_at,
               ManufacturingFinishedGoodsReceipt.id)).all()
    return [_row_out(row, FG_RECEIPT_FIELDS, FG_RECEIPT_COST_FIELDS,
                     membership.role) for row in rows]


@router.post("/production-orders/{order_id}/finished-goods-receipts",
             status_code=201)
def create_fg_receipt(company_id: str, order_id: str,
                      payload: FinishedGoodsReceiptInput,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, EXECUTE_ROLES, "create")
    order = _order(db, company_id, order_id, lock=True)
    if order.status not in EXECUTABLE_STATUSES:
        raise HTTPException(
            409, f"Cannot receive finished goods in status "
                 f"'{order.status}'")
    accepted = _d(payload.accepted_quantity)
    rejected = _d(payload.rejected_quantity)
    scrapped = _d(payload.scrapped_quantity)
    total = accepted + rejected + scrapped
    if total <= 0:
        raise HTTPException(422, "Receipt quantity must be positive")
    remaining = _d(order.planned_quantity) - _d(order.produced_quantity)
    if total > remaining:
        raise HTTPException(
            409, f"Receipt quantity {total} exceeds the remaining "
                 f"planned quantity {remaining}")
    received = accepted + rejected
    item = _item(db, company_id, order.item_id)
    bin_record = _bin(db, company_id, order.destination_warehouse_id,
                      payload.bin_id)
    inspection = None
    if payload.inspection_id:
        inspection = _resolve(db, company_id, QualityInspection,
                              payload.inspection_id, "Inspection")
        if inspection.item_id and inspection.item_id != order.item_id:
            raise HTTPException(
                422, "Inspection is for a different item")

    actual = _actual_costs(db, company_id, order)
    wip_value = max(actual["wip_value"], Decimal(0))
    if received > 0 and total == remaining and scrapped == 0:
        total_value = wip_value
        unit_cost = total_value / received
    elif received > 0:
        unit_cost = wip_value / remaining if remaining else Decimal(0)
        total_value = (unit_cost * received).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP)
        unit_cost = total_value / received
    else:
        unit_cost = Decimal(0)
        total_value = Decimal(0)

    movement = None
    if received > 0:
        movement = _movement(
            db, company_id, order, user,
            warehouse_id=order.destination_warehouse_id,
            bin_id=bin_record.id, item_id=item.id,
            movement_type="receipt", quantity=received,
            notes=payload.notes)
        balance = _balance(db, company_id,
                           order.destination_warehouse_id, item.id,
                           bin_record.id)
        if balance is None:
            balance = InventoryBalance(
                company_id=company_id,
                warehouse_id=order.destination_warehouse_id,
                item_id=item.id, bin_id=bin_record.id,
                quantity=Decimal(0))
            db.add(balance)
            db.flush()
        balance.quantity = _d(balance.quantity) + received
        db.flush()
        lot_allocations = list(payload.lot_allocations)
        if item.tracking_mode == "lot" and not lot_allocations \
                and payload.lot_number:
            lot_allocations = [SimpleNamespace(
                lot_number=payload.lot_number, quantity=received,
                manufacture_date=None, expiry_date=None)]
        apply_receipt_tracking(
            db=db, company_id=company_id, item=item,
            warehouse_id=order.destination_warehouse_id,
            bin_id=bin_record.id, quantity=received, movement=movement,
            lot_allocations=lot_allocations,
            serial_numbers=payload.serial_numbers, created_by=user.id)
        receive_cost(
            db, company_id=company_id,
            warehouse_id=order.destination_warehouse_id, item_id=item.id,
            movement=movement, quantity=received, unit_price=unit_cost,
            purchase_currency=order.currency, exchange_rate=Decimal(1),
            user_id=user.id)

    receipt = ManufacturingFinishedGoodsReceipt(
        company_id=company_id, production_order_id=order.id,
        warehouse_id=order.destination_warehouse_id, bin_id=bin_record.id,
        accepted_quantity=accepted, rejected_quantity=rejected,
        scrapped_quantity=scrapped,
        movement_id=movement.id if movement else None,
        inspection_id=inspection.id if inspection else None,
        lot_number=payload.lot_number or order.batch_number,
        serial_numbers=payload.serial_numbers or None,
        unit_cost=unit_cost, total_value=total_value,
        notes=payload.notes, created_by=user.id)
    db.add(receipt)
    db.flush()

    hold = None
    if rejected > 0:
        if inspection is None:
            count = db.scalar(select(func.count(
                ManufacturingFinishedGoodsReceipt.id)).where(
                ManufacturingFinishedGoodsReceipt.company_id == company_id,
                ManufacturingFinishedGoodsReceipt.production_order_id
                == order.id))
            inspection = QualityInspection(
                company_id=company_id,
                inspection_number=(
                    f"QI-MFG-{order.order_number}-FG{count}")[:60],
                inspection_type="product",
                status="conditional" if accepted > 0 else "failed",
                item_id=order.item_id, project_id=order.project_id,
                warehouse_id=order.destination_warehouse_id,
                bin_id=bin_record.id, inspector_id=user.id,
                inspected_at=datetime.now(timezone.utc),
                inspected_quantity=accepted + rejected,
                accepted_quantity=accepted, rejected_quantity=rejected,
                unit=order.unit, disposition="reject",
                disposition_notes=(
                    "Rejected finished goods quarantined from "
                    f"production order {order.order_number}"),
                disposition_by=user.id,
                disposition_at=datetime.now(timezone.utc),
                created_by=user.id)
            db.add(inspection)
            db.flush()
            receipt.inspection_id = inspection.id
        hold = InventoryQualityHold(
            company_id=company_id, inspection_id=inspection.id,
            item_id=order.item_id,
            warehouse_id=order.destination_warehouse_id,
            bin_id=bin_record.id, quantity=rejected, status="active",
            reason=(f"Rejected finished goods from production order "
                    f"{order.order_number}"),
            created_by=user.id)
        db.add(hold)
        db.flush()
        receipt.quality_hold_id = hold.id

    order.produced_quantity = _d(order.produced_quantity) + total
    order.accepted_quantity = _d(order.accepted_quantity) + accepted
    order.rejected_quantity = _d(order.rejected_quantity) + rejected
    order.scrapped_quantity = _d(order.scrapped_quantity) + scrapped
    order.actual_start_at = order.actual_start_at or datetime.now(
        timezone.utc)
    if _d(order.produced_quantity) >= _d(order.planned_quantity):
        order.status = "completed"
        order.completed_at = datetime.now(timezone.utc)
        _release_all_reservations(db, company_id, order, user)
        notify_roles(
            db, company_id=company_id,
            roles=("production_manager", "production_planner"),
            type="manufacturing_order_completed",
            title=f"Production order {order.order_number} completed",
            entity_type="manufacturing_production_order",
            entity_id=order.id, dedupe_key=f"mfg-completed:{order.id}",
            exclude_user_id=user.id)
    else:
        order.status = "partially_completed"
    accounting = _record_accounting(
        db, company_id, order, user,
        source_type="manufacturing_finished_goods_receipt",
        source_id=receipt.id, kind="finished_goods", amount=total_value)
    db.flush()
    # Manufacturing M3: allocate accepted FG to sales demands
    # (partial production -> partial delivery); rejected/scrapped
    # blocks the demand. No extra journal: accounting above is the
    # single idempotent FG entry.
    from app.procurement.manufacturing_automation import (
        on_finished_goods_receipt)
    on_finished_goods_receipt(db, company_id, membership, user, order,
                              accepted, rejected, scrapped)
    _audit(db, company_id, membership, user,
           "production_finished_goods_received",
           "manufacturing_production_order", order.id,
           after={"receipt_id": receipt.id,
                  "accepted": _q(accepted), "rejected": _q(rejected),
                  "scrapped": _q(scrapped),
                  "inspection_id": receipt.inspection_id,
                  "quality_hold_id": receipt.quality_hold_id,
                  "order_status": order.status})
    _commit(db)
    out = _row_out(receipt, FG_RECEIPT_FIELDS, FG_RECEIPT_COST_FIELDS,
                   membership.role)
    out["order_status"] = order.status
    out["accounting"] = _row_out(
        accounting, ACCOUNTING_ENTRY_FIELDS, ACCOUNTING_COST_FIELDS,
        membership.role)
    available, on_hand, reserved, held = _available(
        db, company_id, order.destination_warehouse_id, item.id,
        bin_record.id)
    out["stock"] = {"on_hand": _q(on_hand), "reserved": _q(reserved),
                    "quality_held": _q(held), "available": _q(available)}
    return out


# ------------------------------------------------- costing / accounting API
@router.get("/production-orders/{order_id}/costing")
def get_costing(company_id: str, order_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    order = _order(db, company_id, order_id)
    if not can_view_manufacturing_costs(membership.role):
        raise HTTPException(
            403, f"Role '{membership.role}' may not view "
                 "manufacturing costs")
    return _costing_summary(db, company_id, order)


@router.post("/production-orders/{order_id}/accounting/post")
def post_accounting(company_id: str, order_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership = require_membership(company_id, db, user)
    if membership.role not in ACCOUNTING_ROLES:
        raise HTTPException(
            403, f"Role '{membership.role}' may not post manufacturing "
                 "accounting")
    order = _order(db, company_id, order_id, lock=True)
    entries = list(db.scalars(select(ManufacturingAccountingEntry).where(
        ManufacturingAccountingEntry.company_id == company_id,
        ManufacturingAccountingEntry.production_order_id == order.id,
    ).order_by(ManufacturingAccountingEntry.created_at).with_for_update()
    ).all())
    for entry in entries:
        _post_accounting_entry(
            db, company_id, order, entry, user,
            breakdown=_breakdown_for_entry(db, company_id, entry))
    db.flush()
    _audit(db, company_id, membership, user,
           "production_accounting_post_attempted",
           "manufacturing_production_order", order.id,
           after={"entries": len(entries),
                  "blocked": sum(1 for e in entries
                                 if e.status.startswith("blocked"))})
    _commit(db)
    return _costing_summary(db, company_id, order)


# ---------------------------------------------------------------- capacity
@router.get("/capacity")
def capacity(company_id: str,
             work_center_id: str | None = None,
             from_date: date | None = None,
             to_date: date | None = None,
             user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    start = from_date or date.today()
    end = to_date or (start + timedelta(days=6))
    if end < start:
        raise HTTPException(422, "to_date precedes from_date")
    days = (end - start).days + 1
    centers = list(db.scalars(select(ManufacturingWorkCenter).where(
        ManufacturingWorkCenter.company_id == company_id,
        *([ManufacturingWorkCenter.id == work_center_id]
          if work_center_id else []),
    ).order_by(ManufacturingWorkCenter.code)).all())
    if work_center_id and not centers:
        raise HTTPException(404, "Work center not found")
    open_orders = list(db.scalars(select(ManufacturingProductionOrder).where(
        ManufacturingProductionOrder.company_id == company_id,
        ManufacturingProductionOrder.status.in_(
            ("approved", "released", "in_progress",
             "partially_completed")),
    )).all())
    open_ids = [o.id for o in open_orders
                if (o.due_date is None or o.due_date >= start)
                and (o.planned_start_date is None
                     or o.planned_start_date <= end)]
    result = []
    for center in centers:
        ops = list(db.scalars(select(ManufacturingProductionOperation)
                              .where(
            ManufacturingProductionOperation.company_id == company_id,
            ManufacturingProductionOperation.work_center_id == center.id,
            ManufacturingProductionOperation.production_order_id.in_(
                open_ids or [""]),
        )).all()) if open_ids else []
        # Planned load counts only unfinished operations; actual and
        # downtime include work already done in the window.
        planned = sum((_d(op.planned_setup_minutes)
                       + _d(op.planned_run_minutes) for op in ops
                       if op.status not in ("completed", "skipped")),
                      Decimal(0))
        actual = sum((_d(op.actual_labor_minutes)
                      + _d(op.actual_machine_minutes) for op in ops),
                     Decimal(0))
        downtime = sum((_d(op.downtime_minutes) for op in ops), Decimal(0))
        capacity_minutes = None
        utilization = None
        if center.capacity_hours_per_day is not None:
            capacity_minutes = (_d(center.capacity_hours_per_day)
                                * Decimal(60) * days)
            if capacity_minutes > 0:
                utilization = planned / capacity_minutes * Decimal(100)
        result.append({
            "work_center_id": center.id, "code": center.code,
            "name": center.name, "from_date": start.isoformat(),
            "to_date": end.isoformat(), "days": days,
            "open_operations": sum(1 for op in ops if op.status not in ("completed", "skipped")),
            "planned_minutes": _q(planned),
            "actual_minutes": _q(actual),
            "downtime_minutes": _q(downtime),
            "capacity_minutes": _q(capacity_minutes)
            if capacity_minutes is not None else None,
            "utilization_percent": _q(utilization)
            if utilization is not None else None,
        })
    return result
