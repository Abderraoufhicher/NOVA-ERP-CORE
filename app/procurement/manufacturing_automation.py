"""Manufacturing batch M3: sales-to-manufacturing automation + MRP.

When a company enables automation, a qualifying sales order
(approved and/or confirmed, per policy) is evaluated line by line:
available finished goods (on-hand - reserved - quality-held - other
demands' stock claims), existing production expected output, BOM and
raw-material availability, capacity/lead time and expected
completion/delivery. Sufficient stock creates no production order;
a shortage creates (or consolidates into) a linked production order
with allocation traceability back to sales order + line + customer.

Idempotency is structural, not best-effort: one demand per sales
line (unique constraint), one automation event per idempotency key
(outbox/dedup table, retryable on failure), one MRP recommendation
per dedupe key. Concurrent sales orders lock the item, its stock
balances and candidate production orders before allocating, so the
same units/output cannot be allocated twice on PostgreSQL.

Fulfillment status is derived at read time from sales, production
and quality state; it is never stored, so it cannot conflict with
the sales order status. The sales-facing view carries quantities
and dates only -- no cost fields.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit, notify_roles
from app.models import User
from app.permissions import require_module_access
from app.procurement.enterprise_sales import SalesOrder, SalesOrderLine
from app.procurement.inventory_bins import get_default_bin
from app.procurement.inventory_models import (
    InventoryBalance, InventoryItem, InventoryMovement,
    InventoryReceiptLine, InventoryWarehouse, ManualInventoryReceiptLine,
)
from app.procurement.inventory_operations import get_reserved_quantity
from app.procurement.manufacturing import _d, _effective_version, _out, _q
from app.procurement.manufacturing_automation_models import (
    ManufacturingAutomationConfig, ManufacturingAutomationDecision,
    ManufacturingAutomationEvent, ManufacturingDemandAllocation,
    ManufacturingMrpRecommendation, ManufacturingMrpRun,
    ManufacturingProductionDemand,
)
from app.procurement.manufacturing_models import (
    ManufacturingBom, ManufacturingBomLine, ManufacturingFactory,
    ManufacturingProductConfig, ManufacturingProductionLine,
    ManufacturingRouting, ManufacturingRoutingOperation,
    ManufacturingWorkCenter,
)
from app.procurement.manufacturing_production import (
    _cancel_order_internal, _plan_order, _release_order_internal,
    _requirements, _transition,
)
from app.procurement.manufacturing_production_models import (
    ManufacturingFinishedGoodsReceipt, ManufacturingProductionOrder,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder, ManualPurchaseOrderItem,
)
from app.procurement.models import Company, PurchaseRequest, PurchaseRequestItem
from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
from app.procurement.quality_models import (
    QualityInspection, get_held_quantity,
)
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/manufacturing",
    tags=["Manufacturing Automation"])

CONFIG_ROLES = ("company_admin", "production_manager", "production_planner")
PROCESS_ROLES = CONFIG_ROLES + ("sales_manager", "operations_manager",
                               "general_manager")
OPEN_PRODUCTION_STATUSES = (
    "draft", "planned", "approved", "released", "in_progress",
    "partially_completed")
UNSTARTED_STATUSES = ("draft", "planned", "approved", "released")
STARTED_STATUSES = ("in_progress", "partially_completed", "completed",
                    "closed")

CONFIG_FIELDS = (
    "id", "company_id", "enabled", "trigger_status", "auto_create_demand",
    "auto_create_production_order", "auto_approve_production_order",
    "manual_release_approval", "consolidation_enabled", "default_priority",
    "minimum_quantity", "batch_size", "production_lead_time_days",
    "procurement_lead_time_days", "delivery_buffer_days",
    "default_source_warehouse_id", "default_destination_warehouse_id",
    "default_factory_id", "default_production_line_id", "notes",
    "created_by", "created_at", "updated_at")
DEMAND_FIELDS = (
    "id", "company_id", "sales_order_id", "sales_order_line_id",
    "customer_id", "item_id", "bom_id", "bom_version", "warehouse_id",
    "outcome", "status", "required_quantity", "stock_allocated_quantity",
    "production_allocated_quantity", "quantity_to_produce", "priority",
    "required_date", "expected_completion_date", "expected_delivery_date",
    "blocked_reason", "surplus_review_required",
    "change_approval_required", "evaluation", "last_evaluated_at",
    "created_by", "created_at", "updated_at")
ALLOCATION_FIELDS = (
    "id", "company_id", "demand_id", "production_order_id", "warehouse_id",
    "allocation_type", "quantity", "status", "notes", "created_by",
    "created_at", "updated_at")
EVENT_FIELDS = (
    "id", "company_id", "idempotency_key", "event_type", "sales_order_id",
    "sales_order_line_id", "status", "attempts", "payload", "result",
    "error", "processed_at", "created_by", "created_at", "updated_at")
MRP_RUN_FIELDS = (
    "id", "company_id", "idempotency_key", "warehouse_id", "horizon_days",
    "status", "parameters", "summary", "started_at", "completed_at",
    "created_by", "created_at", "updated_at")
RECOMMENDATION_FIELDS = (
    "id", "company_id", "mrp_run_id", "item_id", "warehouse_id",
    "transfer_from_warehouse_id", "recommendation_type", "status",
    "dedupe_key", "gross_requirement", "on_hand_quantity",
    "reserved_quantity", "quality_held_quantity", "safety_stock_quantity",
    "open_purchase_order_quantity", "production_supply_quantity",
    "net_requirement", "recommended_quantity", "lead_time_days",
    "required_date", "suggested_start_date", "purchase_request_id",
    "production_order_id", "details", "created_by", "created_at",
    "updated_at")


def _now():
    return datetime.now(timezone.utc)


def _access(db, company_id, user, action="read"):
    return require_module_access(
        db, company_id, user, "manufacturing", action)


def _gate(db, company_id, user, roles, action="update"):
    membership = _access(db, company_id, user, action)
    if membership.role not in roles:
        raise HTTPException(
            403, f"Role '{membership.role}' may not perform this "
                 "manufacturing automation action")
    return membership


def _commit(db, conflict="Automation record conflicts with existing data"):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _decision(db, company_id, membership, user, decision, *, demand=None,
              event=None, production_order_id=None, details=None):
    row = ManufacturingAutomationDecision(
        company_id=company_id,
        demand_id=demand.id if demand else None,
        event_id=event.id if event else None,
        production_order_id=production_order_id,
        decision=decision, details=details or {}, created_by=user.id)
    db.add(row)
    db.flush()
    log_audit(
        db, company_id=company_id, module="manufacturing",
        action=f"automation_{decision}",
        actor_user_id=user.id,
        actor_role=membership.role if membership else "system",
        record_type="manufacturing_production_demand",
        record_id=demand.id if demand else production_order_id,
        after_state=details or {})
    return row


def _notify(db, company_id, roles, *, type, title, body, entity_id,
            dedupe_prefix, exclude_user_id=None):
    notify_roles(
        db, company_id=company_id, roles=roles, type=type, title=title,
        body=body, entity_type="manufacturing_production_demand",
        entity_id=entity_id,
        dedupe_key=f"{dedupe_prefix}:{entity_id}",
        exclude_user_id=exclude_user_id)


def get_config(db, company_id, lock=False):
    stmt = select(ManufacturingAutomationConfig).where(
        ManufacturingAutomationConfig.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _product_config(db, company_id, item_id):
    return db.scalar(select(ManufacturingProductConfig).where(
        ManufacturingProductConfig.company_id == company_id,
        ManufacturingProductConfig.item_id == item_id))


def _stock_totals(db, company_id, item_id, warehouse_id=None):
    """On-hand / reserved / quality-held, one warehouse or company-wide."""
    stmt = select(func.coalesce(func.sum(InventoryBalance.quantity), 0)).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.item_id == item_id)
    if warehouse_id:
        stmt = stmt.where(InventoryBalance.warehouse_id == warehouse_id)
    on_hand = _d(db.scalar(stmt))
    if warehouse_id:
        reserved = get_reserved_quantity(db, company_id, warehouse_id, item_id)
        held = get_held_quantity(db, company_id, warehouse_id, item_id)
    else:
        warehouse_ids = db.scalars(select(InventoryWarehouse.id).where(
            InventoryWarehouse.company_id == company_id)).all()
        reserved = sum((get_reserved_quantity(db, company_id, wid, item_id)
                        for wid in warehouse_ids), Decimal(0))
        held = sum((get_held_quantity(db, company_id, wid, item_id)
                    for wid in warehouse_ids), Decimal(0))
    return on_hand, reserved, held


def _lock_item_stock(db, company_id, item_id, warehouse_id):
    """Serialize allocation for one item: item row + balance rows."""
    db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id == item_id).with_for_update())
    stmt = select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.item_id == item_id).order_by(
            InventoryBalance.warehouse_id, InventoryBalance.bin_id)
    if warehouse_id:
        stmt = stmt.where(InventoryBalance.warehouse_id == warehouse_id)
    list(db.scalars(stmt.with_for_update()).all())


def _demand_for_line(db, company_id, line_id, lock=False):
    stmt = select(ManufacturingProductionDemand).where(
        ManufacturingProductionDemand.company_id == company_id,
        ManufacturingProductionDemand.sales_order_line_id == line_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def _allocations(db, company_id, demand_id, lock=False):
    stmt = select(ManufacturingDemandAllocation).where(
        ManufacturingDemandAllocation.company_id == company_id,
        ManufacturingDemandAllocation.demand_id == demand_id,
    ).order_by(ManufacturingDemandAllocation.created_at,
               ManufacturingDemandAllocation.id)
    if lock:
        stmt = stmt.with_for_update()
    return list(db.scalars(stmt).all())


def _active_production_allocations(db, company_id, production_order_id):
    return list(db.scalars(select(ManufacturingDemandAllocation).where(
        ManufacturingDemandAllocation.company_id == company_id,
        ManufacturingDemandAllocation.production_order_id
        == production_order_id,
        ManufacturingDemandAllocation.allocation_type == "production",
        ManufacturingDemandAllocation.status == "active",
    ).order_by(ManufacturingDemandAllocation.created_at,
               ManufacturingDemandAllocation.id)).all())


def _lot_size(quantity, config, product_config):
    """Apply minimum quantity / batch-size (fixed lot) rounding."""
    result = _d(quantity)
    minimum = None
    if config is not None and config.minimum_quantity is not None:
        minimum = _d(config.minimum_quantity)
    if product_config is not None \
            and product_config.minimum_order_quantity is not None:
        minimum = max(minimum or Decimal(0),
                      _d(product_config.minimum_order_quantity))
    if minimum:
        result = max(result, minimum)
    batch = None
    if config is not None and config.batch_size is not None:
        batch = _d(config.batch_size)
    elif product_config is not None \
            and product_config.lot_sizing_rule == "fixed" \
            and product_config.fixed_lot_size:
        batch = _d(product_config.fixed_lot_size)
    if batch and batch > 0:
        result = Decimal(math.ceil(result / batch)) * batch
    return result.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _raw_material_check(db, company_id, bom, quantity, warehouse_id):
    """BOM explosion vs available component stock (source warehouse)."""
    if bom is None or quantity <= 0:
        return []
    started = quantity / (Decimal(1) - _d(bom.scrap_percent) / Decimal(100))
    checks = []
    lines = db.scalars(select(ManufacturingBomLine).where(
        ManufacturingBomLine.company_id == company_id,
        ManufacturingBomLine.bom_id == bom.id,
        ManufacturingBomLine.is_optional.is_(False))).all()
    for line in lines:
        required = (started / _d(bom.output_quantity) * _d(line.quantity)
                    * (Decimal(1)
                       + _d(line.scrap_allowance_percent) / Decimal(100)))
        on_hand, reserved, held = _stock_totals(
            db, company_id, line.component_item_id, warehouse_id)
        available = max(on_hand - reserved - held, Decimal(0))
        checks.append({
            "component_item_id": line.component_item_id,
            "required_quantity": _q(required),
            "available_quantity": _q(available),
            "shortage_quantity": _q(max(required - available, Decimal(0))),
        })
    return checks


def _capacity_days(db, company_id, routing, quantity):
    """Sequential routing minutes / work-center daily capacity."""
    if routing is None or quantity <= 0:
        return None, None
    operations = db.scalars(select(ManufacturingRoutingOperation).where(
        ManufacturingRoutingOperation.company_id == company_id,
        ManufacturingRoutingOperation.routing_id == routing.id,
    ).order_by(ManufacturingRoutingOperation.sequence)).all()
    if not operations:
        return None, None
    batches = math.ceil(quantity / _d(routing.batch_quantity))
    total_minutes = Decimal(0)
    days = Decimal(0)
    known = True
    for op in operations:
        minutes = (_d(op.setup_minutes) * batches
                   + _d(op.run_minutes_per_unit) * quantity
                   + _d(op.queue_minutes) + _d(op.move_minutes))
        total_minutes += minutes
        center = db.scalar(select(ManufacturingWorkCenter).where(
            ManufacturingWorkCenter.company_id == company_id,
            ManufacturingWorkCenter.id == op.work_center_id))
        if center is None or not center.capacity_hours_per_day:
            known = False
        else:
            days += minutes / (_d(center.capacity_hours_per_day)
                               * Decimal(60))
    return (math.ceil(days) if known and days > 0 else None), total_minutes


def _shrink_or_cancel_unstarted(db, company_id, membership, user, order,
                                reason):
    """After an allocation reduction: shrink a solely/shared unstarted
    order to its remaining allocated quantity, or cancel it when no
    demand remains. Started/completed orders are never touched."""
    if order.status in STARTED_STATUSES or order.status == "cancelled":
        return "protected"
    remaining = sum((_d(a.quantity) for a in
                     _active_production_allocations(
                         db, company_id, order.id)), Decimal(0))
    if remaining <= 0:
        if _cancel_order_internal(db, company_id, membership, user, order,
                                  reason=reason):
            return "cancelled"
        return "protected"
    if remaining < _d(order.planned_quantity):
        # Batch surplus is deliberately given up when demand shrinks;
        # an approved order returns to planned for re-approval.
        order.planned_quantity = remaining
        if order.status == "planned":
            _plan_order(db, company_id, order, user)
        elif order.status == "approved":
            order.status = "planned"
            _plan_order(db, company_id, order, user)
        db.flush()
        return "shrunk"
    return "unchanged"


def _create_production_order(db, company_id, membership, user, *, demand,
                             order, line, item, bom, routing, config,
                             product_config, shortage, warehouse_id,
                             source_warehouse_id, expected_completion):
    planned = _lot_size(shortage, config, product_config)
    company = db.scalar(select(Company).where(Company.id == company_id))
    factory_id = (config.default_factory_id if config else None) or (
        product_config.default_factory_id if product_config else None)
    line_id = (config.default_production_line_id if config else None) or (
        product_config.default_production_line_id
        if product_config else None)
    if not factory_id:
        line_id = None
    production = None
    for _attempt in range(5):
        number = (f"AUTO-{date.today():%Y%m%d}-"
                  f"{uuid4().hex[:8].upper()}")[:60]
        production = ManufacturingProductionOrder(
            company_id=company_id, order_number=number, item_id=item.id,
            bom_id=bom.id if bom else None,
            routing_id=routing.id if routing else None,
            factory_id=factory_id, production_line_id=line_id,
            source_warehouse_id=source_warehouse_id,
            destination_warehouse_id=warehouse_id,
            project_id=order.project_id,
            status="draft", planned_quantity=planned, unit=item.unit,
            planned_start_date=date.today(), due_date=expected_completion,
            priority=demand.priority,
            currency=company.currency if company else order.currency,
            notes=(f"Auto-created for sales order {order.order_number} "
                   f"line {line.id} customer {order.customer_id} "
                   f"(demand {demand.id})"),
            created_by=user.id)
        db.add(production)
        try:
            with db.begin_nested():
                db.flush()
            break
        except IntegrityError:
            production = None
    if production is None:
        raise HTTPException(409, "Could not allocate a production "
                                 "order number")
    allocation = ManufacturingDemandAllocation(
        company_id=company_id, demand_id=demand.id,
        production_order_id=production.id, warehouse_id=warehouse_id,
        allocation_type="production", quantity=shortage, status="active",
        notes="Auto-created production allocation", created_by=user.id)
    db.add(allocation)
    db.flush()
    _plan_order(db, company_id, production, user)
    _transition(db, company_id, membership, user, production, "planned",
                ("draft",), "planned")
    _decision(db, company_id, membership, user,
              "production_order_created", demand=demand,
              production_order_id=production.id,
              details={"order_number": production.order_number,
                       "planned_quantity": _q(planned),
                       "allocated_quantity": _q(shortage),
                       "sales_order_id": order.id,
                       "sales_order_line_id": line.id,
                       "customer_id": order.customer_id,
                       "bom_id": bom.id if bom else None,
                       "bom_version": bom.version if bom else None})
    if config is not None and config.auto_approve_production_order:
        _transition(db, company_id, membership, user, production,
                    "approved", ("planned",), "approved")
        _decision(db, company_id, membership, user,
                  "production_order_auto_approved", demand=demand,
                  production_order_id=production.id,
                  details={"order_number": production.order_number})
        if not config.manual_release_approval:
            shortages = _release_order_internal(
                db, company_id, membership, user, production)
            _decision(db, company_id, membership, user,
                      "production_order_auto_released", demand=demand,
                      production_order_id=production.id,
                      details={"order_number": production.order_number,
                               "material_shortages": shortages})
    else:
        _notify(db, company_id,
                ("production_manager", "production_planner"),
                type="manufacturing_production_approval_needed",
                title=(f"Production order {production.order_number} "
                       "awaiting approval"),
                body=(f"Auto-created for sales order "
                      f"{order.order_number}; planned "
                      f"{_q(planned)} {item.unit}."),
                entity_id=demand.id, dedupe_prefix="mfg-auto-approval",
                exclude_user_id=user.id)
    return production


def _evaluate_line(db, company_id, membership, user, *, config, order, line,
                   event=None, force=False):
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id == line.item_id))
    product_config = _product_config(db, company_id, line.item_id)
    warehouse_id = (
        order.warehouse_id
        or (config.default_destination_warehouse_id if config else None)
        or (product_config.default_warehouse_id if product_config else None)
        or (config.default_source_warehouse_id if config else None))
    source_warehouse_id = (
        (config.default_source_warehouse_id if config else None)
        or warehouse_id)
    _lock_item_stock(db, company_id, line.item_id, warehouse_id)
    demand = _demand_for_line(db, company_id, line.id, lock=True)
    if demand is None:
        demand = ManufacturingProductionDemand(
            company_id=company_id, sales_order_id=order.id,
            sales_order_line_id=line.id, customer_id=order.customer_id,
            item_id=line.item_id, warehouse_id=warehouse_id,
            priority=config.default_priority if config else 0,
            required_date=order.requested_delivery_date,
            evaluation={}, created_by=user.id)
        db.add(demand)
        db.flush()
    if order.requested_delivery_date:
        demand.required_date = order.requested_delivery_date
    demand.warehouse_id = warehouse_id
    demand.customer_id = order.customer_id
    demand.item_id = line.item_id

    required = max(_d(line.quantity) - _d(line.delivered_quantity),
                   Decimal(0))
    own_reserved = max(_d(line.reserved_quantity)
                       - _d(line.delivered_quantity), Decimal(0))
    on_hand, reserved_total, held = _stock_totals(
        db, company_id, line.item_id, warehouse_id)
    # Other demands' unreserved stock claims are not available here.
    other_claims = Decimal(0)
    for alloc, other_line in db.execute(
            select(ManufacturingDemandAllocation, SalesOrderLine).join(
                ManufacturingProductionDemand,
                ManufacturingDemandAllocation.demand_id
                == ManufacturingProductionDemand.id).join(
                SalesOrderLine,
                ManufacturingProductionDemand.sales_order_line_id
                == SalesOrderLine.id).where(
                ManufacturingDemandAllocation.company_id == company_id,
                ManufacturingDemandAllocation.allocation_type == "stock",
                ManufacturingDemandAllocation.status == "active",
                ManufacturingProductionDemand.item_id == line.item_id,
                ManufacturingProductionDemand.id != demand.id,
                ManufacturingProductionDemand.status.in_(
                    ("open", "blocked")))).all():
        if warehouse_id and alloc.warehouse_id \
                and alloc.warehouse_id != warehouse_id:
            continue
        other_reserved = max(_d(other_line.reserved_quantity)
                             - _d(other_line.delivered_quantity),
                             Decimal(0))
        other_claims += max(_d(alloc.quantity) - other_reserved,
                            Decimal(0))
    available_unclaimed = max(
        on_hand - held - reserved_total - other_claims, Decimal(0))
    if item is not None and item.tracking_mode != "none":
        # Tracked stock is only claimed once actually reserved with
        # lot/serial allocations; automation never guesses lots.
        stock_allocated = min(required, own_reserved)
    else:
        stock_allocated = min(required, own_reserved + available_unclaimed)
    remaining = required - stock_allocated

    allocations = _allocations(db, company_id, demand.id, lock=True)
    production_allocs = [a for a in allocations
                         if a.allocation_type == "production"
                         and a.status == "active"]
    # Drop allocations to cancelled orders; reduce excess (sales
    # quantity decreased / stock arrived), protecting started work.
    kept = []
    for alloc in production_allocs:
        production = db.scalar(select(ManufacturingProductionOrder).where(
            ManufacturingProductionOrder.company_id == company_id,
            ManufacturingProductionOrder.id == alloc.production_order_id
        ).with_for_update())
        if production is None or production.status == "cancelled":
            alloc.status = "cancelled"
            continue
        # Expected future output caps the claim: rejected/scrapped
        # or force-completed quantity can never arrive, so the
        # shortfall becomes shortage again instead of phantom supply.
        expected_future = Decimal(0) if production.status in (
            "completed", "closed") else max(
                _d(production.planned_quantity)
                - _d(production.produced_quantity), Decimal(0))
        if _d(alloc.quantity) > expected_future:
            alloc.quantity = expected_future
            if alloc.quantity <= 0:
                alloc.status = "released"
                continue
        kept.append((alloc, production))
    production_allocs = kept
    allocated_total = sum((_d(a.quantity) for a, _ in production_allocs),
                          Decimal(0))
    if allocated_total > remaining:
        excess = allocated_total - remaining
        # Unstarted first, newest first.
        for alloc, production in sorted(
                production_allocs,
                key=lambda pair: (pair[1].status in STARTED_STATUSES,
                                  pair[0].created_at),
                reverse=True):
            if excess <= 0:
                break
            cut = min(_d(alloc.quantity), excess)
            alloc.quantity = _d(alloc.quantity) - cut
            excess -= cut
            if alloc.quantity <= 0:
                alloc.status = "released"
            if production.status in STARTED_STATUSES:
                demand.surplus_review_required = True
                _decision(db, company_id, membership, user,
                          "surplus_review_required", demand=demand,
                          event=event, production_order_id=production.id,
                          details={"reason": "demand_reduced_started_order",
                                   "excess_quantity": _q(cut)})
            else:
                _shrink_or_cancel_unstarted(
                    db, company_id, membership, user, production,
                    "Sales demand reduced")
        db.flush()
        production_allocs = [(a, p) for a, p in production_allocs
                             if a.status == "active" and _d(a.quantity) > 0]
        allocated_total = sum((_d(a.quantity)
                               for a, _ in production_allocs), Decimal(0))
    shortage = max(remaining - allocated_total, Decimal(0))

    manufacturable = product_config is not None and \
        product_config.procurement_type in ("make", "make_or_buy")
    bom = _effective_version(db, company_id, ManufacturingBom,
                             line.item_id, date.today()) \
        if manufacturable else None
    routing = None
    if bom is not None and bom.routing_id:
        routing = db.scalar(select(ManufacturingRouting).where(
            ManufacturingRouting.company_id == company_id,
            ManufacturingRouting.id == bom.routing_id,
            ManufacturingRouting.status == "active"))
    if routing is None and manufacturable:
        routing = _effective_version(db, company_id, ManufacturingRouting,
                                     line.item_id, date.today())
    demand.bom_id = bom.id if bom else None
    demand.bom_version = bom.version if bom else None

    created_order = None
    blocked_reason = None
    if shortage > 0 and manufacturable and bom is not None \
            and warehouse_id and source_warehouse_id:
        # Allocate surplus expected output of existing open orders
        # (shared batch / consolidation) before creating anything.
        candidates = list(db.scalars(
            select(ManufacturingProductionOrder).where(
                ManufacturingProductionOrder.company_id == company_id,
                ManufacturingProductionOrder.item_id == line.item_id,
                ManufacturingProductionOrder.status.in_(
                    OPEN_PRODUCTION_STATUSES),
                ManufacturingProductionOrder.destination_warehouse_id
                == warehouse_id,
            ).order_by(ManufacturingProductionOrder.due_date,
                       ManufacturingProductionOrder.created_at,
                       ManufacturingProductionOrder.id)
            .with_for_update()).all())
        for production in candidates:
            if shortage <= 0:
                break
            expected = max(_d(production.planned_quantity)
                           - _d(production.produced_quantity), Decimal(0))
            already = sum((_d(a.quantity) for a in
                           _active_production_allocations(
                               db, company_id, production.id)), Decimal(0))
            surplus = expected - already
            if surplus <= 0:
                continue
            take = min(shortage, surplus)
            existing = next((a for a, p in production_allocs
                             if p.id == production.id), None)
            if existing is None:
                existing = db.scalar(
                    select(ManufacturingDemandAllocation).where(
                        ManufacturingDemandAllocation.company_id
                        == company_id,
                        ManufacturingDemandAllocation.demand_id
                        == demand.id,
                        ManufacturingDemandAllocation.production_order_id
                        == production.id))
                if existing is not None:
                    existing.quantity = Decimal(0)
                    production_allocs.append((existing, production))
            if existing is not None:
                existing.quantity = _d(existing.quantity) + take
                existing.status = "active"
            else:
                existing = ManufacturingDemandAllocation(
                    company_id=company_id, demand_id=demand.id,
                    production_order_id=production.id,
                    warehouse_id=warehouse_id,
                    allocation_type="production", quantity=take,
                    status="active",
                    notes="Allocated from existing production output",
                    created_by=user.id)
                db.add(existing)
                production_allocs.append((existing, production))
            shortage -= take
            allocated_total += take
            _decision(db, company_id, membership, user,
                      "existing_production_allocated", demand=demand,
                      event=event, production_order_id=production.id,
                      details={"quantity": _q(take),
                               "order_number": production.order_number})
        db.flush()
        # Consolidate into an unapproved auto order by growing it.
        if shortage > 0 and config is not None \
                and config.consolidation_enabled \
                and config.auto_create_production_order:
            for production in candidates:
                if production.status not in ("draft", "planned"):
                    continue
                if production.bom_id != bom.id:
                    continue
                if not _active_production_allocations(
                        db, company_id, production.id):
                    continue
                production.planned_quantity = (
                    _d(production.planned_quantity) + shortage)
                if production.status == "planned":
                    _plan_order(db, company_id, production, user)
                alloc = db.scalar(
                    select(ManufacturingDemandAllocation).where(
                        ManufacturingDemandAllocation.company_id
                        == company_id,
                        ManufacturingDemandAllocation.demand_id
                        == demand.id,
                        ManufacturingDemandAllocation.production_order_id
                        == production.id))
                if alloc is None:
                    alloc = ManufacturingDemandAllocation(
                        company_id=company_id, demand_id=demand.id,
                        production_order_id=production.id,
                        warehouse_id=warehouse_id,
                        allocation_type="production", quantity=shortage,
                        status="active",
                        notes="Consolidated into shared production order",
                        created_by=user.id)
                    db.add(alloc)
                    production_allocs.append((alloc, production))
                else:
                    alloc.quantity = _d(alloc.quantity) + shortage
                    alloc.status = "active"
                    if all(p.id != production.id
                           for _, p in production_allocs):
                        production_allocs.append((alloc, production))
                db.flush()
                allocated_total += shortage
                _decision(db, company_id, membership, user,
                          "production_consolidated", demand=demand,
                          event=event, production_order_id=production.id,
                          details={"quantity": _q(shortage),
                                   "order_number":
                                       production.order_number,
                                   "planned_quantity":
                                       _q(production.planned_quantity)})
                shortage = Decimal(0)
                break

    # Lead time / capacity / raw materials (for the quantity that
    # production must cover, whether already allocated or new).
    to_produce = max(required - stock_allocated, Decimal(0))
    raw_checks = _raw_material_check(
        db, company_id, bom, to_produce, source_warehouse_id)
    raw_shortage = any(_d(c["shortage_quantity"]) > 0 for c in raw_checks)
    capacity_days, capacity_minutes = _capacity_days(
        db, company_id, routing, to_produce)
    lead_days = max(
        config.production_lead_time_days if config else 0,
        product_config.lead_time_days if product_config else 0,
        capacity_days or 0)
    if raw_shortage:
        lead_days += config.procurement_lead_time_days if config else 0
    expected_completion = date.today() + timedelta(days=lead_days) \
        if to_produce > 0 else date.today()
    # An allocated order's due date is the honest completion estimate.
    due_dates = [p.due_date for _, p in production_allocs if p.due_date]
    if due_dates:
        expected_completion = max(due_dates)
    buffer_days = config.delivery_buffer_days if config else 0
    expected_delivery = expected_completion + timedelta(days=buffer_days)

    if shortage > 0:
        if not manufacturable:
            blocked_reason = (
                "Item has no make/make-or-buy product configuration; "
                "manual replenishment applies")
        elif bom is None:
            blocked_reason = (
                "No active BOM version is effective for this item")
        elif not warehouse_id or not source_warehouse_id:
            blocked_reason = (
                "No warehouse is configured for automated production")
        elif config is None or not config.auto_create_production_order:
            blocked_reason = None  # demand only, by policy
        else:
            created_order = _create_production_order(
                db, company_id, membership, user, demand=demand,
                order=order, line=line, item=item, bom=bom,
                routing=routing, config=config,
                product_config=product_config, shortage=shortage,
                warehouse_id=warehouse_id,
                source_warehouse_id=source_warehouse_id,
                expected_completion=expected_completion)
            allocated_total += shortage
            shortage = Decimal(0)
            if created_order.due_date:
                expected_completion = created_order.due_date
                expected_delivery = expected_completion + timedelta(
                    days=buffer_days)

    # Stock claim allocation row (traceability; not a reservation).
    stock_alloc = next((a for a in allocations
                        if a.allocation_type == "stock"), None)
    if stock_alloc is None:
        stock_alloc = ManufacturingDemandAllocation(
            company_id=company_id, demand_id=demand.id,
            warehouse_id=warehouse_id, allocation_type="stock",
            quantity=stock_allocated, status="active",
            notes="Finished-goods stock claim", created_by=user.id)
        db.add(stock_alloc)
    else:
        stock_alloc.quantity = stock_allocated
        stock_alloc.warehouse_id = warehouse_id
        stock_alloc.status = "active"
    db.flush()

    if required <= 0:
        outcome = "stock"
    elif shortage <= 0 and to_produce <= 0:
        outcome = "stock"
    elif shortage > 0 and not manufacturable:
        outcome = "manual"
    elif shortage > 0 and blocked_reason:
        outcome = "blocked_configuration"
    elif stock_allocated > 0:
        outcome = "partial"
    else:
        outcome = "production"
    demand.outcome = outcome
    demand.status = "blocked" if outcome == "blocked_configuration" \
        else "open"
    if required <= 0:
        demand.status = "fulfilled"
    demand.blocked_reason = blocked_reason if shortage > 0 else None
    demand.required_quantity = required
    demand.stock_allocated_quantity = stock_allocated
    demand.production_allocated_quantity = allocated_total
    demand.quantity_to_produce = to_produce
    demand.expected_completion_date = expected_completion
    demand.expected_delivery_date = expected_delivery
    demand.last_evaluated_at = _now()
    delayed = bool(demand.required_date
                   and expected_delivery > demand.required_date
                   and required > 0)
    demand.evaluation = {
        "on_hand_quantity": _q(on_hand),
        "reserved_quantity": _q(reserved_total),
        "quality_held_quantity": _q(held),
        "other_demand_stock_claims": _q(other_claims),
        "available_finished_goods": _q(available_unclaimed),
        "own_reserved_quantity": _q(own_reserved),
        "stock_allocated_quantity": _q(stock_allocated),
        "existing_production_allocated_quantity": _q(allocated_total),
        "remaining_to_produce": _q(to_produce),
        "unallocated_shortage": _q(shortage),
        "bom_id": bom.id if bom else None,
        "bom_version": bom.version if bom else None,
        "raw_materials": raw_checks,
        "raw_material_shortage": raw_shortage,
        "capacity_minutes": _q(capacity_minutes)
        if capacity_minutes is not None else None,
        "capacity_days": capacity_days,
        "lead_time_days": lead_days,
        "expected_completion_date": expected_completion.isoformat(),
        "expected_delivery_date": expected_delivery.isoformat(),
        "required_date": demand.required_date.isoformat()
        if demand.required_date else None,
        "is_delayed": delayed,
        "created_production_order_id":
            created_order.id if created_order else None,
    }
    db.flush()
    _decision(db, company_id, membership, user, "demand_evaluated",
              demand=demand, event=event,
              production_order_id=created_order.id if created_order
              else None,
              details={"outcome": outcome,
                       "required_quantity": _q(required),
                       "stock_allocated_quantity": _q(stock_allocated),
                       "production_allocated_quantity":
                           _q(allocated_total),
                       "unallocated_shortage": _q(shortage),
                       "blocked_reason": demand.blocked_reason,
                       "is_delayed": delayed})
    if outcome == "blocked_configuration" or raw_shortage:
        _notify(db, company_id,
                ("production_manager", "production_planner",
                 "sales_manager"),
                type="manufacturing_automation_shortage",
                title=(f"Production shortage for sales order "
                       f"{order.order_number}"),
                body=blocked_reason or
                "Raw material shortage for automated production; "
                "MRP/procurement action is required.",
                entity_id=demand.id,
                dedupe_prefix=f"mfg-shortage:{date.today().isoformat()}",
                exclude_user_id=user.id)
    if delayed:
        _notify(db, company_id,
                ("production_manager", "production_planner",
                 "sales_manager", "sales_user"),
                type="manufacturing_automation_delayed",
                title=(f"Sales order {order.order_number} production "
                       "is delayed"),
                body=(f"Expected delivery "
                      f"{expected_delivery.isoformat()} is after the "
                      f"required date "
                      f"{demand.required_date.isoformat()}."),
                entity_id=demand.id,
                dedupe_prefix=f"mfg-delay:{expected_delivery.isoformat()}",
                exclude_user_id=user.id)
    return demand


def _order_state_key(order, lines):
    raw = "|".join(
        [order.id, order.status,
         str(order.requested_delivery_date or "")]
        + [f"{x.id}:{x.quantity}:{x.reserved_quantity}:"
           f"{x.delivered_quantity}" for x in lines])
    return sha256(raw.encode()).hexdigest()[:32]


def process_sales_order(db, company_id, membership, user, order, *,
                        event_type="sales_order_qualifying",
                        idempotency_key=None, force=False):
    """Evaluate every line of a qualifying sales order. No commit:
    the caller owns the transaction (sales transition + automation
    commit or roll back together)."""
    config = get_config(db, company_id, lock=True)
    if not force and (config is None or not config.enabled
                      or not config.auto_create_demand):
        return {"skipped": True,
                "reason": "automation_disabled_or_manual",
                "demands": []}
    lines = list(db.scalars(select(SalesOrderLine).where(
        SalesOrderLine.company_id == company_id,
        SalesOrderLine.order_id == order.id,
    ).order_by(SalesOrderLine.item_id, SalesOrderLine.id)
        .with_for_update()).all())
    key = idempotency_key or (
        f"{event_type}:{order.id}:{_order_state_key(order, lines)}")
    event = db.scalar(select(ManufacturingAutomationEvent).where(
        ManufacturingAutomationEvent.company_id == company_id,
        ManufacturingAutomationEvent.idempotency_key == key
    ).with_for_update())
    if event is not None and event.status == "processed":
        return {**(event.result or {}), "deduplicated": True,
                "event_id": event.id}
    if event is None:
        event = ManufacturingAutomationEvent(
            company_id=company_id, idempotency_key=key,
            event_type=event_type, sales_order_id=order.id,
            status="pending", attempts=0,
            payload={"sales_order_status": order.status},
            result={}, created_by=user.id)
        db.add(event)
        db.flush()
    event.attempts += 1
    event.status = "pending"
    event.error = None
    demands = []
    for line in lines:
        demand = _evaluate_line(
            db, company_id, membership, user, config=config, order=order,
            line=line, event=event, force=force)
        demands.append(demand)
    result = {
        "skipped": False, "deduplicated": False, "event_id": event.id,
        "sales_order_id": order.id,
        "demands": [_demand_out(db, company_id, d) for d in demands],
    }
    event.status = "processed"
    event.processed_at = _now()
    event.result = {
        "skipped": False, "sales_order_id": order.id,
        "demand_ids": [d.id for d in demands],
        "outcomes": [d.outcome for d in demands],
    }
    db.flush()
    return result


def maybe_process_on_status(db, company_id, membership, user, order,
                            status):
    """Sales approve/confirm hook honoring the trigger policy."""
    config = get_config(db, company_id)
    if config is None or not config.enabled:
        return None
    if config.trigger_status not in (status, "both"):
        return None
    return process_sales_order(
        db, company_id, membership, user, order,
        event_type=f"sales_order_{status}")


def handle_sales_order_change(db, company_id, membership, user, order):
    """Recalculate after a sales change. Changes touching released/
    started production require planner approval instead of silently
    adjusting work in progress."""
    config = get_config(db, company_id)
    if config is None or not config.enabled:
        return None
    lines = list(db.scalars(select(SalesOrderLine).where(
        SalesOrderLine.company_id == company_id,
        SalesOrderLine.order_id == order.id)).all())
    needs_approval = False
    for line in lines:
        demand = _demand_for_line(db, company_id, line.id, lock=True)
        if demand is None:
            continue
        new_required = max(_d(line.quantity)
                           - _d(line.delivered_quantity), Decimal(0))
        if new_required == _d(demand.required_quantity):
            continue
        started = []
        for alloc in _allocations(db, company_id, demand.id):
            if alloc.allocation_type != "production" \
                    or alloc.status != "active":
                continue
            production = db.scalar(
                select(ManufacturingProductionOrder).where(
                    ManufacturingProductionOrder.company_id == company_id,
                    ManufacturingProductionOrder.id
                    == alloc.production_order_id))
            if production is not None and production.status in (
                    "released",) + STARTED_STATUSES:
                started.append(production)
        if started:
            demand.change_approval_required = True
            needs_approval = True
            _decision(db, company_id, membership, user,
                      "change_approval_required", demand=demand,
                      details={"sales_order_id": order.id,
                               "old_required_quantity":
                                   _q(demand.required_quantity),
                               "new_required_quantity": _q(new_required),
                               "production_order_ids":
                                   [p.id for p in started]})
            _notify(db, company_id,
                    ("production_manager", "production_planner"),
                    type="manufacturing_change_approval_needed",
                    title=(f"Sales order {order.order_number} change "
                           "needs production approval"),
                    body="Released/started production is affected; "
                         "the change was not applied automatically.",
                    entity_id=demand.id,
                    dedupe_prefix=f"mfg-change:{_q(new_required)}",
                    exclude_user_id=user.id)
    db.flush()
    if needs_approval:
        return {"change_approval_required": True, "demands": []}
    if order.status in ("approved", "confirmed", "partially_delivered"):
        return process_sales_order(
            db, company_id, membership, user, order,
            event_type="sales_order_changed")
    return None


def handle_sales_order_cancel(db, company_id, membership, user, order):
    """Cancel stops unstarted production only; consumed/completed
    work is protected and flagged for surplus review."""
    config = get_config(db, company_id)
    if config is None or not config.enabled:
        return None
    results = []
    demands = list(db.scalars(select(ManufacturingProductionDemand).where(
        ManufacturingProductionDemand.company_id == company_id,
        ManufacturingProductionDemand.sales_order_id == order.id,
    ).with_for_update()).all())
    for demand in demands:
        if demand.status == "cancelled":
            continue
        surplus = False
        for alloc in _allocations(db, company_id, demand.id, lock=True):
            if alloc.allocation_type == "production" \
                    and alloc.status == "fulfilled":
                production = db.scalar(
                    select(ManufacturingProductionOrder).where(
                        ManufacturingProductionOrder.company_id
                        == company_id,
                        ManufacturingProductionOrder.id
                        == alloc.production_order_id))
                if production is not None and production.status in \
                        STARTED_STATUSES:
                    # Finished goods already produced for a now
                    # cancelled order: protect + surplus review.
                    surplus = True
                continue
            if alloc.status != "active":
                continue
            if alloc.allocation_type == "stock":
                alloc.status = "released"
                alloc.quantity = Decimal(0)
                continue
            production = db.scalar(
                select(ManufacturingProductionOrder).where(
                    ManufacturingProductionOrder.company_id == company_id,
                    ManufacturingProductionOrder.id
                    == alloc.production_order_id).with_for_update())
            alloc.status = "released"
            alloc.quantity = Decimal(0)
            db.flush()
            if production is None or production.status == "cancelled":
                continue
            outcome = _shrink_or_cancel_unstarted(
                db, company_id, membership, user, production,
                f"Sales order {order.order_number} cancelled")
            if outcome == "protected":
                surplus = True
            _decision(db, company_id, membership, user,
                      "sales_cancel_production_handled", demand=demand,
                      production_order_id=production.id,
                      details={"outcome": outcome,
                               "production_status": production.status})
        demand.stock_allocated_quantity = Decimal(0)
        demand.production_allocated_quantity = Decimal(0)
        demand.quantity_to_produce = Decimal(0)
        if surplus:
            demand.surplus_review_required = True
            demand.status = "surplus_review"
            _notify(db, company_id,
                    ("production_manager", "production_planner",
                     "sales_manager"),
                    type="manufacturing_surplus_review",
                    title=(f"Surplus production review for cancelled "
                           f"sales order {order.order_number}"),
                    body="Started/completed production was protected "
                         "and needs a surplus disposition decision.",
                    entity_id=demand.id, dedupe_prefix="mfg-surplus",
                    exclude_user_id=user.id)
        else:
            demand.status = "cancelled"
        results.append({"demand_id": demand.id, "status": demand.status,
                        "surplus_review_required": surplus})
    db.flush()
    return {"demands": results}


def on_finished_goods_receipt(db, company_id, membership, user, production,
                              accepted, rejected, scrapped):
    """Convert accepted FG allocations into sales stock claims (and
    reservations when the sales order is confirmed and the item is
    untracked) so partial production can be partially delivered.
    Rejected/scrapped quantity blocks the demand and notifies
    sales/planners; it is never silently re-planned."""
    allocations = _active_production_allocations(
        db, company_id, production.id)
    if not allocations:
        return None
    remaining_accepted = _d(accepted)
    for alloc in allocations:
        demand = db.scalar(select(ManufacturingProductionDemand).where(
            ManufacturingProductionDemand.company_id == company_id,
            ManufacturingProductionDemand.id == alloc.demand_id
        ).with_for_update())
        if demand is None:
            continue
        order = db.scalar(select(SalesOrder).where(
            SalesOrder.company_id == company_id,
            SalesOrder.id == demand.sales_order_id).with_for_update())
        line = db.scalar(select(SalesOrderLine).where(
            SalesOrderLine.company_id == company_id,
            SalesOrderLine.id == demand.sales_order_line_id
        ).with_for_update())
        if order is None or line is None:
            continue
        convert = min(_d(alloc.quantity), remaining_accepted)
        if convert > 0:
            remaining_accepted -= convert
            alloc.quantity = _d(alloc.quantity) - convert
            if alloc.quantity <= 0:
                alloc.status = "fulfilled"
            stock_alloc = next(
                (a for a in _allocations(db, company_id, demand.id)
                 if a.allocation_type == "stock"), None)
            if stock_alloc is None:
                stock_alloc = ManufacturingDemandAllocation(
                    company_id=company_id, demand_id=demand.id,
                    warehouse_id=production.destination_warehouse_id,
                    allocation_type="stock", quantity=convert,
                    status="active", created_by=user.id)
                db.add(stock_alloc)
            else:
                stock_alloc.quantity = _d(stock_alloc.quantity) + convert
                stock_alloc.status = "active"
            demand.stock_allocated_quantity = (
                _d(demand.stock_allocated_quantity) + convert)
            demand.production_allocated_quantity = max(
                _d(demand.production_allocated_quantity) - convert,
                Decimal(0))
            # Reserve for delivery when possible (untracked only;
            # tracked FG needs explicit lot/serial selection).
            item = db.scalar(select(InventoryItem).where(
                InventoryItem.company_id == company_id,
                InventoryItem.id == line.item_id))
            reserve_qty = min(
                convert,
                max(_d(line.quantity) - _d(line.reserved_quantity),
                Decimal(0)))
            if reserve_qty > 0 and item is not None \
                    and item.tracking_mode == "none" \
                    and order.status in ("confirmed",
                                         "partially_delivered"):
                bin_record = get_default_bin(
                    db, company_id, production.destination_warehouse_id,
                    lock=True)
                on_hand, reserved_total, held = _stock_totals(
                    db, company_id, line.item_id,
                    production.destination_warehouse_id)
                if on_hand - reserved_total - held >= reserve_qty:
                    movement = InventoryMovement(
                        company_id=company_id,
                        warehouse_id=production.destination_warehouse_id,
                        item_id=line.item_id, bin_id=bin_record.id,
                        movement_type="stock_reservation",
                        quantity=reserve_qty,
                        reference_type="stock_reservation",
                        notes=(f"Sales order {order.order_number} "
                               f"finished goods from production "
                               f"{production.order_number}"),
                        created_by=user.id)
                    movement.reference_id = movement.id
                    # id is assigned by the model default on flush;
                    # set it explicitly so reference_id can point to it.
                    movement.id = str(uuid4())
                    movement.reference_id = movement.id
                    db.add(movement)
                    db.flush()
                    line.reserved_quantity = (
                        _d(line.reserved_quantity) + reserve_qty)
                    line.reservation_movement_ids = list(
                        line.reservation_movement_ids or []) + [movement.id]
                    if order.warehouse_id is None:
                        order.warehouse_id = \
                            production.destination_warehouse_id
            _decision(db, company_id, membership, user,
                      "finished_goods_allocated", demand=demand,
                      production_order_id=production.id,
                      details={"accepted_quantity": _q(convert),
                               "sales_order_id": order.id})
        if _d(rejected) > 0 or _d(scrapped) > 0:
            demand.blocked_reason = (
                "Finished goods were rejected/scrapped in quality "
                f"inspection (rejected {_q(rejected)}, scrapped "
                f"{_q(scrapped)}); delivery of that quantity is "
                "blocked pending planner recalculation")
            demand.status = "blocked"
            evaluation = dict(demand.evaluation or {})
            evaluation["quality_rejected_quantity"] = _q(rejected)
            evaluation["quality_scrapped_quantity"] = _q(scrapped)
            demand.evaluation = evaluation
            _decision(db, company_id, membership, user,
                      "quality_rejection_blocked", demand=demand,
                      production_order_id=production.id,
                      details={"rejected_quantity": _q(rejected),
                               "scrapped_quantity": _q(scrapped)})
            _notify(db, company_id,
                    ("production_manager", "production_planner",
                     "sales_manager", "sales_user"),
                    type="manufacturing_quality_blocked",
                    title=(f"Quality rejection blocks sales order "
                           f"{order.order_number}"),
                    body=demand.blocked_reason, entity_id=demand.id,
                    dedupe_prefix=(
                        f"mfg-quality:{production.id}:"
                        f"{_q(production.rejected_quantity)}"),
                    exclude_user_id=user.id)
    db.flush()
    return {"allocations": len(allocations)}


def notify_production_delay(db, company_id, membership, user, production):
    """Production due-date change -> update demand expectations and
    notify sales/planners when delivery becomes late."""
    allocations = _active_production_allocations(
        db, company_id, production.id)
    config = get_config(db, company_id)
    buffer_days = config.delivery_buffer_days if config else 0
    for alloc in allocations:
        demand = db.scalar(select(ManufacturingProductionDemand).where(
            ManufacturingProductionDemand.company_id == company_id,
            ManufacturingProductionDemand.id == alloc.demand_id
        ).with_for_update())
        if demand is None or production.due_date is None:
            continue
        demand.expected_completion_date = production.due_date
        demand.expected_delivery_date = production.due_date + timedelta(
            days=buffer_days)
        delayed = bool(demand.required_date and
                       demand.expected_delivery_date > demand.required_date)
        evaluation = dict(demand.evaluation or {})
        evaluation["is_delayed"] = delayed
        evaluation["expected_delivery_date"] = \
            demand.expected_delivery_date.isoformat()
        demand.evaluation = evaluation
        _decision(db, company_id, membership, user,
                  "production_delay_evaluated", demand=demand,
                  production_order_id=production.id,
                  details={"due_date": production.due_date.isoformat(),
                           "expected_delivery_date":
                               demand.expected_delivery_date.isoformat(),
                           "is_delayed": delayed})
        if delayed:
            order = db.scalar(select(SalesOrder).where(
                SalesOrder.company_id == company_id,
                SalesOrder.id == demand.sales_order_id))
            _notify(db, company_id,
                    ("production_manager", "production_planner",
                     "sales_manager", "sales_user"),
                    type="manufacturing_automation_delayed",
                    title=(f"Sales order "
                           f"{order.order_number if order else ''} "
                           "production is delayed"),
                    body=(f"Expected delivery "
                          f"{demand.expected_delivery_date.isoformat()} "
                          f"is after the required date "
                          f"{demand.required_date.isoformat()}."),
                    entity_id=demand.id,
                    dedupe_prefix=(
                        "mfg-delay:"
                        f"{demand.expected_delivery_date.isoformat()}"),
                    exclude_user_id=user.id)
    db.flush()


# ------------------------------------------------------- derived status
def _produced_for_allocation(db, company_id, alloc, production):
    """Accepted FG attributable to this allocation, FIFO by allocation
    creation across the shared production order."""
    if production is None:
        return Decimal(0)
    accepted_left = _d(production.accepted_quantity)
    for other in _active_production_allocations(
            db, company_id, production.id):
        take = min(_d(other.quantity), accepted_left)
        if other.id == alloc.id:
            return take
        accepted_left -= take
    # Fulfilled allocations were already converted to stock claims.
    return Decimal(0)


def derive_line_fulfillment(db, company_id, order, line):
    """Derived (never stored) fulfillment status for one sales line.
    Quantities/dates only -- safe for the sales view, no costs."""
    demand = _demand_for_line(db, company_id, line.id)
    required = max(_d(line.quantity) - _d(line.delivered_quantity),
                   Decimal(0))
    reserved = max(_d(line.reserved_quantity)
                   - _d(line.delivered_quantity), Decimal(0))
    base = {
        "order_line_id": line.id, "item_id": line.item_id,
        "ordered_quantity": _q(line.quantity),
        "delivered_quantity": _q(line.delivered_quantity),
        "reserved_quantity": _q(reserved),
        "demand_id": demand.id if demand else None,
        "outcome": demand.outcome if demand else None,
        "stock_allocated_quantity":
            _q(demand.stock_allocated_quantity) if demand else "0.0000",
        "production_allocated_quantity":
            _q(demand.production_allocated_quantity) if demand else "0.0000",
        "quantity_to_produce":
            _q(demand.quantity_to_produce) if demand else "0.0000",
        "required_date": demand.required_date.isoformat()
        if demand and demand.required_date else None,
        "expected_completion_date":
            demand.expected_completion_date.isoformat()
            if demand and demand.expected_completion_date else None,
        "expected_delivery_date":
            demand.expected_delivery_date.isoformat()
            if demand and demand.expected_delivery_date else None,
        "blocked_reason": demand.blocked_reason if demand else None,
        "surplus_review_required":
            bool(demand.surplus_review_required) if demand else False,
        "change_approval_required":
            bool(demand.change_approval_required) if demand else False,
        "is_delayed": False,
        "production_orders": [],
    }
    productions = []
    produced = Decimal(0)
    if demand is not None:
        for alloc in _allocations(db, company_id, demand.id):
            if alloc.allocation_type != "production" \
                    or alloc.status not in ("active", "fulfilled"):
                continue
            production = db.scalar(
                select(ManufacturingProductionOrder).where(
                    ManufacturingProductionOrder.company_id == company_id,
                    ManufacturingProductionOrder.id
                    == alloc.production_order_id))
            if production is None:
                continue
            productions.append((alloc, production))
            produced += _produced_for_allocation(
                db, company_id, alloc, production)
            base["production_orders"].append({
                "production_order_id": production.id,
                "order_number": production.order_number,
                "status": production.status,
                "allocated_quantity": _q(alloc.quantity),
                "planned_quantity": _q(production.planned_quantity),
                "accepted_quantity": _q(production.accepted_quantity),
                "rejected_quantity": _q(production.rejected_quantity),
                "due_date": production.due_date.isoformat()
                if production.due_date else None,
            })
    base["produced_quantity"] = _q(produced)
    delayed = bool(demand and demand.required_date
                   and demand.expected_delivery_date
                   and demand.expected_delivery_date > demand.required_date
                   and required > 0)
    base["is_delayed"] = delayed

    if order.status == "cancelled":
        status = "blocked"
    elif _d(line.delivered_quantity) >= _d(line.quantity):
        status = "delivered"
    elif _d(line.delivered_quantity) > 0:
        status = "partially_delivered"
    elif demand is None:
        status = "awaiting_check"
    elif demand.status == "blocked" \
            or demand.outcome == "blocked_configuration":
        status = "blocked"
    elif reserved >= required and required > 0:
        status = "ready"
    elif delayed:
        status = "delayed"
    elif demand.change_approval_required:
        status = "awaiting_approval"
    elif _qc_pending(db, company_id, productions):
        status = "qc_pending"
    elif productions and all(
            p.status in ("completed", "closed")
            for _, p in productions) and (
            _d(demand.stock_allocated_quantity) + produced >= required):
        status = "completed"
    elif produced > 0:
        status = "partially_produced"
    elif any(p.status in ("in_progress", "partially_completed")
             for _, p in productions):
        status = "in_progress"
    elif any(p.status in ("approved", "released")
             for _, p in productions):
        status = "approved"
    elif any(p.status == "planned" for _, p in productions):
        status = "awaiting_approval"
    elif any(p.status == "draft" for _, p in productions):
        status = "planned"
    elif demand is not None and _d(demand.quantity_to_produce) > 0 \
            and _d(demand.production_allocated_quantity) <= 0:
        status = "partial" if _d(demand.stock_allocated_quantity) > 0 \
            else "production_required"
    elif demand is not None \
            and _d(demand.stock_allocated_quantity) >= required \
            and required > 0:
        status = "available"
    elif demand is not None \
            and _d(demand.stock_allocated_quantity) > 0:
        status = "partial"
    elif demand is not None \
            and _d(demand.production_allocated_quantity) > 0:
        status = "planned"
    else:
        status = "production_required"
    base["fulfillment_status"] = status
    return base


def _qc_pending(db, company_id, productions):
    for _, production in productions:
        receipts = db.scalars(
            select(ManufacturingFinishedGoodsReceipt).where(
                ManufacturingFinishedGoodsReceipt.company_id == company_id,
                ManufacturingFinishedGoodsReceipt.production_order_id
                == production.id)).all()
        for receipt in receipts:
            if not receipt.inspection_id:
                continue
            inspection = db.scalar(select(QualityInspection).where(
                QualityInspection.company_id == company_id,
                QualityInspection.id == receipt.inspection_id))
            if inspection is not None and inspection.status == "draft":
                return True
    return False


_FULFILLMENT_PRIORITY = (
    "blocked", "delayed", "awaiting_check", "production_required",
    "partial", "planned", "awaiting_approval", "approved",
    "in_progress", "partially_produced", "qc_pending", "available",
    "ready", "partially_delivered", "delivered")


def sales_fulfillment(db, company_id, order):
    lines = list(db.scalars(select(SalesOrderLine).where(
        SalesOrderLine.company_id == company_id,
        SalesOrderLine.order_id == order.id,
    ).order_by(SalesOrderLine.id)).all())
    line_views = [derive_line_fulfillment(db, company_id, order, line)
                  for line in lines]
    statuses = [x["fulfillment_status"] for x in line_views]
    aggregate = next(
        (s for s in _FULFILLMENT_PRIORITY if s in statuses),
        "awaiting_check")
    if statuses and all(s == "delivered" for s in statuses):
        aggregate = "delivered"
    elif statuses and all(s in ("delivered", "partially_delivered")
                          for s in statuses) \
            and "partially_delivered" in statuses:
        aggregate = "partially_delivered"
    expected = [x["expected_delivery_date"] for x in line_views
                if x["expected_delivery_date"]]
    return {
        "fulfillment_status": aggregate,
        "is_delayed": any(x["is_delayed"] for x in line_views),
        "expected_delivery_date": max(expected) if expected else None,
        "lines": line_views,
    }


def _demand_out(db, company_id, demand):
    out = _out(demand, DEMAND_FIELDS)
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == demand.sales_order_id))
    line = db.scalar(select(SalesOrderLine).where(
        SalesOrderLine.company_id == company_id,
        SalesOrderLine.id == demand.sales_order_line_id))
    if order is not None and line is not None:
        fulfillment = derive_line_fulfillment(db, company_id, order, line)
        out["fulfillment_status"] = fulfillment["fulfillment_status"]
        out["is_delayed"] = fulfillment["is_delayed"]
        out["produced_quantity"] = fulfillment["produced_quantity"]
        out["production_orders"] = fulfillment["production_orders"]
    out["allocations"] = [
        _out(a, ALLOCATION_FIELDS)
        for a in _allocations(db, company_id, demand.id)]
    return out


# ------------------------------------------------------------------- MRP
def _open_purchase_order_quantity(db, company_id, item, warehouse_id):
    """Expected receipts from issued POs (both families), matched by
    item code = SKU (PO lines carry no inventory-item FK), net of
    cancelled and already-received quantities."""
    total = Decimal(0)
    details = []
    for order_model, item_model, receipt_model in (
            (PurchaseOrder, PurchaseOrderItem, InventoryReceiptLine),
            (ManualPurchaseOrder, ManualPurchaseOrderItem,
             ManualInventoryReceiptLine)):
        rows = db.execute(
            select(item_model, order_model).join(
                order_model,
                item_model.purchase_order_id == order_model.id).where(
                item_model.company_id == company_id,
                item_model.item_code == item.sku,
                order_model.status == "issued")).all()
        for po_item, po in rows:
            if warehouse_id and po.warehouse_id \
                    and po.warehouse_id != warehouse_id:
                continue
            received = _d(db.scalar(select(func.coalesce(
                func.sum(receipt_model.quantity), 0)).where(
                receipt_model.company_id == company_id,
                receipt_model.purchase_order_item_id == po_item.id)))
            expected = max(_d(po_item.quantity)
                           - _d(po_item.cancelled_quantity) - received,
                           Decimal(0))
            if expected > 0:
                total += expected
                details.append({"purchase_order_id": po.id,
                                "po_number": po.po_number,
                                "expected_quantity": _q(expected)})
    return total, details


def run_mrp(db, company_id, membership, user, *, warehouse_id=None,
            horizon_days=90, idempotency_key=None,
            auto_create_purchase_requests=False):
    """Net-requirement MRP. No commit: caller owns the transaction."""
    if idempotency_key:
        existing = db.scalar(select(ManufacturingMrpRun).where(
            ManufacturingMrpRun.company_id == company_id,
            ManufacturingMrpRun.idempotency_key == idempotency_key))
        if existing is not None:
            return existing, _mrp_recommendations(db, company_id,
                                                 existing.id)
    config = get_config(db, company_id)
    run = ManufacturingMrpRun(
        company_id=company_id, idempotency_key=idempotency_key,
        warehouse_id=warehouse_id, horizon_days=horizon_days,
        status="completed",
        parameters={"warehouse_id": warehouse_id,
                    "horizon_days": horizon_days,
                    "auto_create_purchase_requests":
                        auto_create_purchase_requests},
        summary={}, started_at=_now(), created_by=user.id)
    db.add(run)
    db.flush()

    items = {x.id: x for x in db.scalars(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.is_active.is_(True))).all()}
    product_configs = {x.item_id: x for x in db.scalars(
        select(ManufacturingProductConfig).where(
            ManufacturingProductConfig.company_id == company_id)).all()}

    # Base gross demand: open sales orders + component requirements
    # of open production orders.
    gross = {}
    required_dates = {}
    sources = {}

    def add_gross(item_id, quantity, source, required_date=None):
        if quantity <= 0 or item_id not in items:
            return
        gross[item_id] = gross.get(item_id, Decimal(0)) + quantity
        sources.setdefault(item_id, []).append(
            {"source": source, "quantity": _q(quantity)})
        if required_date and (item_id not in required_dates
                              or required_date < required_dates[item_id]):
            required_dates[item_id] = required_date

    horizon_end = date.today() + timedelta(days=horizon_days)
    sales_rows = db.execute(
        select(SalesOrderLine, SalesOrder).join(
            SalesOrder, SalesOrderLine.order_id == SalesOrder.id).where(
            SalesOrderLine.company_id == company_id,
            SalesOrder.status.in_(
                ("approved", "confirmed", "partially_delivered")))).all()
    for line, order in sales_rows:
        if warehouse_id and order.warehouse_id \
                and order.warehouse_id != warehouse_id:
            continue
        add_gross(line.item_id,
                  max(_d(line.quantity) - _d(line.delivered_quantity),
                      Decimal(0)),
                  f"sales_order:{order.order_number}",
                  order.requested_delivery_date)
    production_orders = list(db.scalars(
        select(ManufacturingProductionOrder).where(
            ManufacturingProductionOrder.company_id == company_id,
            ManufacturingProductionOrder.status.in_(
                OPEN_PRODUCTION_STATUSES))).all())
    production_supply = {}
    for production in production_orders:
        if not warehouse_id or production.destination_warehouse_id \
                == warehouse_id:
            expected = max(_d(production.planned_quantity)
                           - _d(production.produced_quantity), Decimal(0))
            production_supply[production.item_id] = \
                production_supply.get(production.item_id, Decimal(0)) \
                + expected
        for req in _requirements(db, company_id, production.id):
            if req.is_optional:
                continue
            if warehouse_id and req.warehouse_id != warehouse_id:
                continue
            remaining = (_d(req.required_quantity)
                         - (_d(req.issued_quantity)
                            - _d(req.returned_quantity)))
            add_gross(req.component_item_id, max(remaining, Decimal(0)),
                      f"production_order:{production.order_number}",
                      production.due_date)

    # Items in scope: anything demanded, configured, or below minimum.
    scope = set(gross) | set(product_configs)
    for item in items.values():
        if _d(item.minimum_stock) > 0:
            scope.add(item.id)

    def net_for(item_id, gross_qty):
        item = items[item_id]
        pc = product_configs.get(item_id)
        on_hand, reserved, held = _stock_totals(
            db, company_id, item_id, warehouse_id)
        safety = max(_d(item.minimum_stock),
                     _d(pc.safety_stock) if pc else Decimal(0))
        po_qty, po_details = _open_purchase_order_quantity(
            db, company_id, item, warehouse_id)
        prod_qty = production_supply.get(item_id, Decimal(0))
        net = max(gross_qty + safety - (on_hand - held) - po_qty
                  - prod_qty, Decimal(0))
        return {
            "item": item, "product_config": pc, "on_hand": on_hand,
            "reserved": reserved, "held": held, "safety": safety,
            "po_qty": po_qty, "po_details": po_details,
            "prod_qty": prod_qty, "net": net,
        }

    # Explode planned production into component demand (multi-level,
    # bounded); each level's net is recomputed with the added gross.
    planned_production = {}
    for _level in range(10):
        changed = False
        for item_id in sorted(scope):
            pc = product_configs.get(item_id)
            if pc is None or pc.procurement_type not in (
                    "make", "make_or_buy"):
                continue
            info = net_for(item_id, gross.get(item_id, Decimal(0)))
            if info["net"] <= 0:
                continue
            recommended = _lot_size(info["net"], config, pc)
            already = planned_production.get(item_id, Decimal(0))
            if recommended <= already:
                continue
            delta = recommended - already
            planned_production[item_id] = recommended
            bom = _effective_version(db, company_id, ManufacturingBom,
                                     item_id, date.today())
            if bom is None:
                continue
            started = delta / (Decimal(1)
                               - _d(bom.scrap_percent) / Decimal(100))
            for bom_line in db.scalars(select(ManufacturingBomLine).where(
                    ManufacturingBomLine.company_id == company_id,
                    ManufacturingBomLine.bom_id == bom.id,
                    ManufacturingBomLine.is_optional.is_(False))).all():
                required = (started / _d(bom.output_quantity)
                            * _d(bom_line.quantity)
                            * (Decimal(1)
                               + _d(bom_line.scrap_allowance_percent)
                               / Decimal(100)))
                scope.add(bom_line.component_item_id)
                add_gross(bom_line.component_item_id, required,
                          f"planned_production:{items[item_id].sku}",
                          required_dates.get(item_id))
                changed = True
        if not changed:
            break

    recommendations = []
    seen_keys = set()
    for item_id in sorted(scope):
        if item_id not in items:
            continue
        info = net_for(item_id, gross.get(item_id, Decimal(0)))
        if info["net"] <= 0:
            continue
        item, pc = info["item"], info["product_config"]
        manufacturable = pc is not None and pc.procurement_type in (
            "make", "make_or_buy")
        bom = _effective_version(db, company_id, ManufacturingBom,
                                 item_id, date.today()) \
            if manufacturable else None
        lead = max(pc.lead_time_days if pc else 0,
                   config.production_lead_time_days
                   if config and manufacturable else 0,
                   config.procurement_lead_time_days
                   if config and not manufacturable else 0)
        required_date = required_dates.get(item_id)
        remaining_net = info["net"]
        # Transfer first when another warehouse holds surplus.
        if warehouse_id:
            other_on, other_res, other_held = _stock_totals(
                db, company_id, item_id, None)
            scoped_on, scoped_res, scoped_held = _stock_totals(
                db, company_id, item_id, warehouse_id)
            other_available = max(
                (other_on - scoped_on) - (other_res - scoped_res)
                - (other_held - scoped_held), Decimal(0))
            if other_available > 0:
                transfer_qty = min(remaining_net, other_available)
                source_warehouse = _surplus_warehouse(
                    db, company_id, item_id, warehouse_id)
                rec = _upsert_recommendation(
                    db, company_id, user, run=run, item=item,
                    warehouse_id=warehouse_id,
                    transfer_from=source_warehouse,
                    rec_type="transfer", info=info,
                    gross_qty=gross.get(item_id, Decimal(0)),
                    net=info["net"], recommended=transfer_qty,
                    lead=0, required_date=required_date,
                    sources=sources.get(item_id, []))
                recommendations.append(rec)
                seen_keys.add(rec.dedupe_key)
                remaining_net -= transfer_qty
        if remaining_net <= 0:
            continue
        if manufacturable and bom is None:
            rec_type = "shortage"
            recommended = remaining_net
        elif manufacturable:
            rec_type = "production"
            recommended = _lot_size(remaining_net, config, pc)
        else:
            rec_type = "purchase_requisition"
            recommended = _lot_size(remaining_net, config, pc)
        if pc is not None and pc.lot_sizing_rule == "min_max" \
                and pc.maximum_order_quantity:
            # Min/max: projected stock below the minimum level orders
            # up to the maximum level.
            projected = (info["on_hand"] - info["held"] + info["po_qty"]
                         + info["prod_qty"]
                         - gross.get(item_id, Decimal(0)))
            minimum_level = _d(pc.minimum_order_quantity or 0)
            if projected < minimum_level:
                recommended = max(
                    recommended,
                    _d(pc.maximum_order_quantity) - projected)
        rec = _upsert_recommendation(
            db, company_id, user, run=run, item=item,
            warehouse_id=warehouse_id, transfer_from=None,
            rec_type=rec_type, info=info,
            gross_qty=gross.get(item_id, Decimal(0)), net=info["net"],
            recommended=recommended, lead=lead,
            required_date=required_date,
            sources=sources.get(item_id, []))
        recommendations.append(rec)
        seen_keys.add(rec.dedupe_key)
        if rec_type == "shortage" or (
                required_date and required_date
                < date.today() + timedelta(days=lead)):
            _notify(db, company_id,
                    ("production_manager", "production_planner",
                     "sales_manager"),
                    type="manufacturing_mrp_shortage",
                    title=f"MRP shortage: {item.sku}",
                    body=(f"Net requirement {_q(info['net'])} "
                          f"{item.unit}; recommendation "
                          f"{rec_type} {_q(recommended)}."),
                    entity_id=rec.id,
                    dedupe_prefix=f"mfg-mrp:{rec.dedupe_key}",
                    exclude_user_id=user.id)
        if auto_create_purchase_requests \
                and rec_type == "purchase_requisition":
            _create_purchase_request_for_rec(
                db, company_id, membership, user, rec)

    # Recommendations from earlier runs that no longer apply are
    # superseded, never duplicated.
    stale = list(db.scalars(select(ManufacturingMrpRecommendation).where(
        ManufacturingMrpRecommendation.company_id == company_id,
        ManufacturingMrpRecommendation.status == "open")).all())
    for rec in stale:
        if rec.dedupe_key not in seen_keys \
                and rec.mrp_run_id != run.id:
            rec.status = "superseded"
    run.summary = {
        "items_evaluated": len(scope),
        "recommendations": len(recommendations),
        "by_type": {
            t: sum(1 for r in recommendations
                   if r.recommendation_type == t)
            for t in ("production", "purchase_requisition", "transfer",
                      "shortage")},
        "horizon_end": horizon_end.isoformat(),
    }
    run.completed_at = _now()
    db.flush()
    log_audit(db, company_id=company_id, module="manufacturing",
              action="automation_mrp_run_completed",
              actor_user_id=user.id, actor_role=membership.role,
              record_type="manufacturing_mrp_run", record_id=run.id,
              after_state=run.summary)
    return run, recommendations


def _surplus_warehouse(db, company_id, item_id, exclude_warehouse_id):
    rows = db.execute(
        select(InventoryBalance.warehouse_id,
               func.sum(InventoryBalance.quantity)).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.item_id == item_id,
            InventoryBalance.warehouse_id != exclude_warehouse_id,
        ).group_by(InventoryBalance.warehouse_id)
        .order_by(func.sum(InventoryBalance.quantity).desc())).all()
    return rows[0][0] if rows else None


def _upsert_recommendation(db, company_id, user, *, run, item,
                           warehouse_id, transfer_from, rec_type, info,
                           gross_qty, net, recommended, lead,
                           required_date, sources):
    dedupe_key = (f"mrp:{item.id}:{warehouse_id or 'company'}:"
                  f"{rec_type}")
    rec = db.scalar(select(ManufacturingMrpRecommendation).where(
        ManufacturingMrpRecommendation.company_id == company_id,
        ManufacturingMrpRecommendation.dedupe_key == dedupe_key
    ).with_for_update())
    suggested_start = (required_date - timedelta(days=lead)
                       if required_date else date.today())
    values = dict(
        mrp_run_id=run.id, item_id=item.id, warehouse_id=warehouse_id,
        transfer_from_warehouse_id=transfer_from,
        recommendation_type=rec_type, gross_requirement=gross_qty,
        on_hand_quantity=info["on_hand"],
        reserved_quantity=info["reserved"],
        quality_held_quantity=info["held"],
        safety_stock_quantity=info["safety"],
        open_purchase_order_quantity=info["po_qty"],
        production_supply_quantity=info["prod_qty"],
        net_requirement=net, recommended_quantity=recommended,
        lead_time_days=lead, required_date=required_date,
        suggested_start_date=suggested_start,
        details={"sources": sources,
                 "open_purchase_orders": info["po_details"],
                 "available_quantity":
                     _q(max(info["on_hand"] - info["reserved"]
                            - info["held"], Decimal(0)))})
    if rec is None:
        rec = ManufacturingMrpRecommendation(
            company_id=company_id, dedupe_key=dedupe_key, status="open",
            created_by=user.id, **values)
        db.add(rec)
    else:
        for field, value in values.items():
            setattr(rec, field, value)
        if rec.status in ("superseded", "dismissed"):
            rec.status = "open"
            rec.purchase_request_id = None
            rec.production_order_id = None
    db.flush()
    return rec


def _mrp_recommendations(db, company_id, run_id):
    return list(db.scalars(select(ManufacturingMrpRecommendation).where(
        ManufacturingMrpRecommendation.company_id == company_id,
        ManufacturingMrpRecommendation.mrp_run_id == run_id,
    ).order_by(ManufacturingMrpRecommendation.created_at,
               ManufacturingMrpRecommendation.id)).all())


def _create_purchase_request_for_rec(db, company_id, membership, user, rec):
    """Shortage -> submitted purchase request (existing procurement
    approval; never an auto PO). Idempotent per recommendation."""
    if rec.purchase_request_id:
        existing = db.scalar(select(PurchaseRequest).where(
            PurchaseRequest.company_id == company_id,
            PurchaseRequest.id == rec.purchase_request_id))
        if existing is not None:
            return existing
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id == rec.item_id))
    company = db.scalar(select(Company).where(Company.id == company_id))
    pr = PurchaseRequest(
        company_id=company_id,
        request_number=f"PR-MRP-{uuid4().hex[:10].upper()}"[:60],
        requested_by=user.id, department="Manufacturing",
        description=(f"MRP shortage for {item.sku} - {item.name}. "
                     "Procurement approval is required; no purchase "
                     "order is created automatically."),
        priority="high", status="submitted",
        required_date=datetime.combine(
            rec.required_date, datetime.min.time(),
            tzinfo=timezone.utc) if rec.required_date else None)
    db.add(pr)
    db.flush()
    db.add(PurchaseRequestItem(
        company_id=company_id,
        purchase_request_id=pr.id,
        item_description=f"{item.sku} - {item.name}",
        specification=item.specification, category=item.category,
        quantity=rec.recommended_quantity, unit=item.unit,
        currency=company.currency if company else "AED",
        notes=f"MRP recommendation {rec.id}"))
    rec.purchase_request_id = pr.id
    rec.status = "actioned"
    db.flush()
    _decision(db, company_id, membership, user,
              "mrp_purchase_request_created",
              details={"recommendation_id": rec.id,
                       "purchase_request_id": pr.id,
                       "request_number": pr.request_number,
                       "quantity": _q(rec.recommended_quantity)})
    _notify(db, company_id, ("procurement_manager", "company_admin"),
            type="manufacturing_mrp_purchase_request",
            title=f"MRP purchase request {pr.request_number}",
            body=f"{item.sku}: {_q(rec.recommended_quantity)} {item.unit} "
                 "submitted for procurement approval.",
            entity_id=rec.id, dedupe_prefix="mfg-mrp-pr",
            exclude_user_id=user.id)
    return pr


# ------------------------------------------------------------------- API
class AutomationConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    trigger_status: str = Field(
        default="confirmed", pattern="^(confirmed|approved|both)$")
    auto_create_demand: bool = True
    auto_create_production_order: bool = True
    auto_approve_production_order: bool = False
    manual_release_approval: bool = True
    consolidation_enabled: bool = True
    default_priority: int = 0
    minimum_quantity: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    batch_size: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4)
    production_lead_time_days: int = Field(default=0, ge=0, le=3650)
    procurement_lead_time_days: int = Field(default=0, ge=0, le=3650)
    delivery_buffer_days: int = Field(default=0, ge=0, le=365)
    default_source_warehouse_id: str | None = None
    default_destination_warehouse_id: str | None = None
    default_factory_id: str | None = None
    default_production_line_id: str | None = None
    notes: str | None = None


def _validate_config_links(db, company_id, values):
    for field, model, label in (
            ("default_source_warehouse_id", InventoryWarehouse,
             "Source warehouse"),
            ("default_destination_warehouse_id", InventoryWarehouse,
             "Destination warehouse"),
            ("default_factory_id", ManufacturingFactory, "Factory"),
            ("default_production_line_id", ManufacturingProductionLine,
             "Production line")):
        value = values.get(field)
        if value is not None and db.scalar(select(model).where(
                model.company_id == company_id, model.id == value)) is None:
            raise HTTPException(422, f"{label} not found in this company")
    if values.get("default_production_line_id") \
            and not values.get("default_factory_id"):
        raise HTTPException(
            422, "A default production line requires its factory")
    if values.get("default_production_line_id"):
        line = db.scalar(select(ManufacturingProductionLine).where(
            ManufacturingProductionLine.company_id == company_id,
            ManufacturingProductionLine.id
            == values["default_production_line_id"]))
        if line.factory_id != values["default_factory_id"]:
            raise HTTPException(
                422, "Production line does not belong to the factory")


@router.get("/automation-config")
def get_automation_config(company_id: str,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    config = get_config(db, company_id)
    if config is None:
        return {"configured": False, "enabled": False,
                "trigger_status": "confirmed"}
    return {"configured": True, **_out(config, CONFIG_FIELDS)}


@router.put("/automation-config")
def put_automation_config(company_id: str,
                          payload: AutomationConfigInput,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, CONFIG_ROLES, "create")
    values = payload.model_dump()
    _validate_config_links(db, company_id, values)
    config = get_config(db, company_id, lock=True)
    if config is None:
        config = ManufacturingAutomationConfig(
            company_id=company_id, created_by=user.id, **values)
        db.add(config)
    else:
        for field, value in values.items():
            setattr(config, field, value)
    db.flush()
    _decision(db, company_id, membership, user, "config_updated",
              details=_out(config, CONFIG_FIELDS))
    _commit(db)
    db.refresh(config)
    return {"configured": True, **_out(config, CONFIG_FIELDS)}


class ProcessSalesOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str | None = Field(default=None, max_length=200)
    force: bool = False


@router.post("/sales-orders/{sales_order_id}/process-automation")
def process_automation(company_id: str, sales_order_id: str,
                       payload: ProcessSalesOrderInput | None = None,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES, "create")
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == sales_order_id).with_for_update())
    if order is None:
        raise HTTPException(404, "Sales order not found")
    if order.status not in ("approved", "confirmed",
                            "partially_delivered"):
        raise HTTPException(
            409, f"Sales order in status '{order.status}' does not "
                 "qualify for manufacturing automation")
    payload = payload or ProcessSalesOrderInput()
    try:
        result = process_sales_order(
            db, company_id, membership, user, order,
            event_type="manual_process",
            idempotency_key=payload.idempotency_key,
            force=payload.force)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Concurrent automation processing conflicted; retry "
                 "with the same idempotency key")
    _commit(db)
    return result


@router.get("/sales-orders/{sales_order_id}/fulfillment")
def get_fulfillment(company_id: str, sales_order_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    try:
        _access(db, company_id, user, "read")
    except HTTPException:
        require_module_access(db, company_id, user, "sales", "read")
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == sales_order_id))
    if order is None:
        raise HTTPException(404, "Sales order not found")
    return {"sales_order_id": order.id,
            "order_number": order.order_number,
            "sales_order_status": order.status,
            **sales_fulfillment(db, company_id, order)}


@router.get("/production-demands")
def list_demands(company_id: str, status: str | None = None,
                 outcome: str | None = None,
                 sales_order_id: str | None = None,
                 item_id: str | None = None,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(ManufacturingProductionDemand).where(
        ManufacturingProductionDemand.company_id == company_id)
    for column, value in (
            (ManufacturingProductionDemand.status, status),
            (ManufacturingProductionDemand.outcome, outcome),
            (ManufacturingProductionDemand.sales_order_id, sales_order_id),
            (ManufacturingProductionDemand.item_id, item_id)):
        if value is not None:
            stmt = stmt.where(column == value)
    rows = db.scalars(stmt.order_by(
        ManufacturingProductionDemand.created_at,
        ManufacturingProductionDemand.id).limit(500)).all()
    return [_demand_out(db, company_id, row) for row in rows]


def _get_demand(db, company_id, demand_id, lock=False):
    stmt = select(ManufacturingProductionDemand).where(
        ManufacturingProductionDemand.company_id == company_id,
        ManufacturingProductionDemand.id == demand_id)
    if lock:
        stmt = stmt.with_for_update()
    demand = db.scalar(stmt)
    if demand is None:
        raise HTTPException(404, "Production demand not found")
    return demand


@router.get("/production-demands/{demand_id}")
def get_demand(company_id: str, demand_id: str,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _demand_out(db, company_id,
                       _get_demand(db, company_id, demand_id))


@router.post("/production-demands/{demand_id}/recalculate")
def recalculate_demand(company_id: str, demand_id: str,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES)
    demand = _get_demand(db, company_id, demand_id, lock=True)
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == demand.sales_order_id).with_for_update())
    if order is None or order.status == "cancelled":
        raise HTTPException(409, "Sales order is cancelled")
    # A planner recalculation clears a quality block and re-evaluates
    # (creating replacement production when policy allows).
    demand.blocked_reason = None
    if demand.status == "blocked":
        demand.status = "open"
    result = process_sales_order(
        db, company_id, membership, user, order,
        event_type="demand_recalculate",
        idempotency_key=f"recalculate:{demand.id}:{uuid4().hex}",
        force=True)
    _commit(db)
    return result


@router.post("/production-demands/{demand_id}/approve-change")
def approve_change(company_id: str, demand_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _gate(
        db, company_id, user,
        ("company_admin", "production_manager"), "approve")
    demand = _get_demand(db, company_id, demand_id, lock=True)
    if not demand.change_approval_required:
        raise HTTPException(409, "No change approval is pending")
    demand.change_approval_required = False
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == demand.sales_order_id).with_for_update())
    _decision(db, company_id, membership, user, "change_approved",
              demand=demand, details={"sales_order_id": order.id})
    result = process_sales_order(
        db, company_id, membership, user, order,
        event_type="change_approved",
        idempotency_key=f"change-approved:{demand.id}:{uuid4().hex}",
        force=True)
    _commit(db)
    return result


@router.get("/automation-events")
def list_events(company_id: str, status: str | None = None,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(ManufacturingAutomationEvent).where(
        ManufacturingAutomationEvent.company_id == company_id)
    if status:
        stmt = stmt.where(ManufacturingAutomationEvent.status == status)
    rows = db.scalars(stmt.order_by(
        ManufacturingAutomationEvent.created_at.desc()).limit(500)).all()
    return [_out(row, EVENT_FIELDS) for row in rows]


@router.post("/automation-events/{event_id}/retry")
def retry_event(company_id: str, event_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES)
    event = db.scalar(select(ManufacturingAutomationEvent).where(
        ManufacturingAutomationEvent.company_id == company_id,
        ManufacturingAutomationEvent.id == event_id).with_for_update())
    if event is None:
        raise HTTPException(404, "Automation event not found")
    if event.status == "processed":
        return {**(event.result or {}), "deduplicated": True,
                "event_id": event.id}
    order = db.scalar(select(SalesOrder).where(
        SalesOrder.company_id == company_id,
        SalesOrder.id == event.sales_order_id).with_for_update())
    if order is None:
        raise HTTPException(409, "Event has no sales order to retry")
    event.status = "failed"  # process_sales_order reuses the same key
    result = process_sales_order(
        db, company_id, membership, user, order,
        event_type=event.event_type,
        idempotency_key=event.idempotency_key, force=True)
    _commit(db)
    return result


class MrpRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    warehouse_id: str | None = None
    horizon_days: int = Field(default=90, gt=0, le=3650)
    idempotency_key: str | None = Field(default=None, max_length=200)
    auto_create_purchase_requests: bool = False


@router.post("/mrp/runs", status_code=201)
def create_mrp_run(company_id: str, payload: MrpRunInput | None = None,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES, "create")
    payload = payload or MrpRunInput()
    if payload.warehouse_id and db.scalar(select(InventoryWarehouse).where(
            InventoryWarehouse.company_id == company_id,
            InventoryWarehouse.id == payload.warehouse_id)) is None:
        raise HTTPException(422, "Warehouse not found in this company")
    run, recommendations = run_mrp(
        db, company_id, membership, user,
        warehouse_id=payload.warehouse_id,
        horizon_days=payload.horizon_days,
        idempotency_key=payload.idempotency_key,
        auto_create_purchase_requests=
        payload.auto_create_purchase_requests)
    _commit(db)
    db.refresh(run)
    return {**_out(run, MRP_RUN_FIELDS),
            "recommendations": [_out(r, RECOMMENDATION_FIELDS)
                                for r in recommendations]}


@router.get("/mrp/runs")
def list_mrp_runs(company_id: str,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = db.scalars(select(ManufacturingMrpRun).where(
        ManufacturingMrpRun.company_id == company_id,
    ).order_by(ManufacturingMrpRun.created_at.desc()).limit(200)).all()
    return [_out(row, MRP_RUN_FIELDS) for row in rows]


@router.get("/mrp/runs/{run_id}")
def get_mrp_run(company_id: str, run_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    run = db.scalar(select(ManufacturingMrpRun).where(
        ManufacturingMrpRun.company_id == company_id,
        ManufacturingMrpRun.id == run_id))
    if run is None:
        raise HTTPException(404, "MRP run not found")
    return {**_out(run, MRP_RUN_FIELDS),
            "recommendations": [
                _out(r, RECOMMENDATION_FIELDS)
                for r in _mrp_recommendations(db, company_id, run.id)]}


@router.get("/mrp/recommendations")
def list_recommendations(company_id: str, status: str | None = None,
                         recommendation_type: str | None = None,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    stmt = select(ManufacturingMrpRecommendation).where(
        ManufacturingMrpRecommendation.company_id == company_id)
    if status:
        stmt = stmt.where(
            ManufacturingMrpRecommendation.status == status)
    if recommendation_type:
        stmt = stmt.where(ManufacturingMrpRecommendation
                          .recommendation_type == recommendation_type)
    rows = db.scalars(stmt.order_by(
        ManufacturingMrpRecommendation.created_at.desc()
    ).limit(500)).all()
    return [_out(row, RECOMMENDATION_FIELDS) for row in rows]


def _get_recommendation(db, company_id, recommendation_id):
    rec = db.scalar(select(ManufacturingMrpRecommendation).where(
        ManufacturingMrpRecommendation.company_id == company_id,
        ManufacturingMrpRecommendation.id == recommendation_id
    ).with_for_update())
    if rec is None:
        raise HTTPException(404, "MRP recommendation not found")
    return rec


@router.post("/mrp/recommendations/{recommendation_id}"
             "/create-purchase-request")
def recommendation_purchase_request(
        company_id: str, recommendation_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES, "create")
    rec = _get_recommendation(db, company_id, recommendation_id)
    if rec.recommendation_type not in ("purchase_requisition",
                                       "shortage"):
        raise HTTPException(
            409, "Only purchase/shortage recommendations create a "
                 "purchase request")
    pr = _create_purchase_request_for_rec(
        db, company_id, membership, user, rec)
    _commit(db)
    return {"recommendation": _out(rec, RECOMMENDATION_FIELDS),
            "purchase_request_id": pr.id,
            "request_number": pr.request_number,
            "purchase_request_status": pr.status}


@router.post("/mrp/recommendations/{recommendation_id}"
             "/create-production-order")
def recommendation_production_order(
        company_id: str, recommendation_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES, "create")
    rec = _get_recommendation(db, company_id, recommendation_id)
    if rec.recommendation_type != "production":
        raise HTTPException(
            409, "Only production recommendations create a "
                 "production order")
    if rec.production_order_id:
        existing = db.scalar(select(ManufacturingProductionOrder).where(
            ManufacturingProductionOrder.company_id == company_id,
            ManufacturingProductionOrder.id == rec.production_order_id))
        if existing is not None:
            return {"recommendation": _out(rec, RECOMMENDATION_FIELDS),
                    "production_order_id": existing.id,
                    "order_number": existing.order_number,
                    "deduplicated": True}
    config = get_config(db, company_id)
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.company_id == company_id,
        InventoryItem.id == rec.item_id))
    pc = _product_config(db, company_id, rec.item_id)
    warehouse_id = rec.warehouse_id or (
        config.default_destination_warehouse_id if config else None) or (
        pc.default_warehouse_id if pc else None)
    source_id = (config.default_source_warehouse_id if config else None) \
        or warehouse_id
    if not warehouse_id or not source_id:
        raise HTTPException(
            422, "No warehouse is configured for this production "
                 "recommendation")
    bom = _effective_version(db, company_id, ManufacturingBom,
                             rec.item_id, date.today())
    if bom is None:
        raise HTTPException(422, "No active BOM version is effective")
    company = db.scalar(select(Company).where(Company.id == company_id))
    production = ManufacturingProductionOrder(
        company_id=company_id,
        order_number=f"MRP-{date.today():%Y%m%d}-{uuid4().hex[:8].upper()}",
        item_id=rec.item_id, bom_id=bom.id, routing_id=bom.routing_id,
        factory_id=pc.default_factory_id if pc else None,
        production_line_id=pc.default_production_line_id if pc else None,
        source_warehouse_id=source_id,
        destination_warehouse_id=warehouse_id, status="draft",
        planned_quantity=rec.recommended_quantity, unit=item.unit,
        planned_start_date=rec.suggested_start_date or date.today(),
        due_date=rec.required_date,
        currency=company.currency if company else "AED",
        notes=f"Created from MRP recommendation {rec.id}",
        created_by=user.id)
    if not production.factory_id:
        production.production_line_id = None
    db.add(production)
    db.flush()
    _plan_order(db, company_id, production, user)
    _transition(db, company_id, membership, user, production, "planned",
                ("draft",), "planned")
    rec.production_order_id = production.id
    rec.status = "actioned"
    _decision(db, company_id, membership, user,
              "mrp_production_order_created",
              production_order_id=production.id,
              details={"recommendation_id": rec.id,
                       "order_number": production.order_number,
                       "planned_quantity":
                           _q(production.planned_quantity)})
    _commit(db)
    return {"recommendation": _out(rec, RECOMMENDATION_FIELDS),
            "production_order_id": production.id,
            "order_number": production.order_number,
            "deduplicated": False}


@router.post("/mrp/recommendations/{recommendation_id}/action")
def action_recommendation(company_id: str, recommendation_id: str,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Mark a transfer recommendation actioned. The physical stock
    transfer itself stays in the existing inventory transfer flow;
    this records the planner decision against the recommendation."""
    membership = _gate(db, company_id, user, PROCESS_ROLES)
    rec = _get_recommendation(db, company_id, recommendation_id)
    if rec.recommendation_type != "transfer":
        raise HTTPException(
            409, "Only transfer recommendations are actioned this way; "
                 "use create-purchase-request / "
                 "create-production-order for the others")
    rec.status = "actioned"
    _decision(db, company_id, membership, user,
              "mrp_transfer_actioned",
              details={"recommendation_id": rec.id,
                       "quantity": _q(rec.recommended_quantity),
                       "from_warehouse_id":
                           rec.transfer_from_warehouse_id,
                       "to_warehouse_id": rec.warehouse_id})
    _commit(db)
    return _out(rec, RECOMMENDATION_FIELDS)


@router.post("/mrp/recommendations/{recommendation_id}/dismiss")
def dismiss_recommendation(company_id: str, recommendation_id: str,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    membership = _gate(db, company_id, user, PROCESS_ROLES)
    rec = _get_recommendation(db, company_id, recommendation_id)
    if rec.status == "actioned":
        raise HTTPException(
            409, "An actioned recommendation cannot be dismissed")
    rec.status = "dismissed"
    _decision(db, company_id, membership, user, "mrp_recommendation_dismissed",
              details={"recommendation_id": rec.id})
    _commit(db)
    return _out(rec, RECOMMENDATION_FIELDS)
