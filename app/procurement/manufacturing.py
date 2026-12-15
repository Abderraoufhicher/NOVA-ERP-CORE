"""Manufacturing batch M1: master data, BOM/routing, estimated cost.

Factories, production lines, work centers, machines (optionally
referencing a fixed asset -- no duplicate register), manufactured
product configuration on existing inventory items, versioned
effective-dated routings and multi-level BOMs with scrap allowance
and alternative components, circular-BOM prevention, and a
recursive estimated-cost rollup (material from sub-BOMs or the
inventory WAC pool, plus routing operation cost).

Permissions go through the central matrix (module
``manufacturing``). Master-data writes are additionally role-gated
to company_admin / production_manager / production_planner and
activation to company_admin / production_manager, so
production_supervisor / production_operator (matrix write actions
reserved for M3 shop-floor execution) are read-only here. Every
write logs an audit event in the same transaction. Cross-company
link ids on create are 422 (indistinguishable from missing);
cross-company path ids are 404.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import log_audit
from app.models import User
from app.permissions import (
    can_view_manufacturing_costs, require_module_access)
from app.procurement.finance_models import FixedAsset
from app.procurement.inventory_models import (
    InventoryItem,
    InventoryValuationBalance,
    InventoryWarehouse,
)
from app.procurement.manufacturing_models import (
    ManufacturingBom,
    ManufacturingBomAlternative,
    ManufacturingBomLine,
    ManufacturingFactory,
    ManufacturingMachine,
    ManufacturingProductConfig,
    ManufacturingProductionLine,
    ManufacturingRouting,
    ManufacturingRoutingOperation,
    ManufacturingWorkCenter,
)
from app.procurement.models import Company
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/manufacturing",
    tags=["Manufacturing"])

MASTER_ROLES = ("company_admin", "production_manager", "production_planner")
ACTIVATE_ROLES = ("company_admin", "production_manager")
MAX_BOM_DEPTH = 50

_MONEY = Decimal("0.0001")


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _q(value: Decimal) -> str:
    return str(_d(value).quantize(_MONEY, rounding=ROUND_HALF_UP))


def _access(db, company_id, user, action):
    return require_module_access(db, company_id, user, "manufacturing", action)


def _write_access(db, company_id, user, action="create"):
    membership = _access(db, company_id, user, action)
    if membership.role not in MASTER_ROLES:
        raise HTTPException(
            403, f"Role '{membership.role}' may not modify manufacturing "
                 "master data")
    return membership


def _activate_access(db, company_id, user):
    membership = _access(db, company_id, user, "approve")
    if membership.role not in ACTIVATE_ROLES:
        raise HTTPException(
            403, f"Role '{membership.role}' may not activate or obsolete "
                 "manufacturing versions")
    return membership


def _audit(db, company_id, membership, user, action, record_type, record_id,
           after=None):
    log_audit(
        db, company_id=company_id, module="manufacturing", action=action,
        actor_user_id=user.id, actor_role=membership.role,
        record_type=record_type, record_id=record_id, after_state=after)


def _flush(db):
    """Flush, mapping integrity conflicts (duplicate code/version,
    composite-FK violations) to 409 instead of a 500."""
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Manufacturing record conflicts with existing data")


def _commit(db, conflict="Manufacturing record conflicts with existing data"):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, conflict)


def _out(row, fields):
    result = {}
    for field in fields:
        value = getattr(row, field)
        if isinstance(value, Decimal):
            value = _q(value)
        elif isinstance(value, (date, datetime)):
            value = value.isoformat()
        result[field] = value
    return result


def _resolve(db, company_id, model, record_id, label):
    """Link id inside the company, else 422 (no cross-tenant leak)."""
    if record_id is None:
        return None
    row = db.scalar(select(model).where(
        model.id == record_id, model.company_id == company_id))
    if row is None:
        raise HTTPException(422, f"{label} not found in this company")
    return row


def _get(db, company_id, model, record_id, label):
    row = db.scalar(select(model).where(
        model.id == record_id, model.company_id == company_id))
    if row is None:
        raise HTTPException(404, f"{label} not found")
    return row


def _list(db, company_id, model, filters):
    stmt = select(model).where(model.company_id == company_id)
    for column, value in filters:
        if value is not None:
            stmt = stmt.where(column == value)
    return db.scalars(stmt.order_by(model.created_at, model.id)).all()


# ------------------------------------------------------------ factories
FACTORY_FIELDS = ("id", "company_id", "code", "name", "location", "timezone",
                  "is_active", "notes", "created_by", "created_at",
                  "updated_at")


class FactoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=250)
    location: str | None = Field(default=None, max_length=250)
    timezone: str | None = Field(default=None, max_length=60)
    is_active: bool = True
    notes: str | None = None


class FactoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=250)
    location: str | None = Field(default=None, max_length=250)
    timezone: str | None = Field(default=None, max_length=60)
    is_active: bool | None = None
    notes: str | None = None


@router.get("/factories")
def list_factories(company_id: str, is_active: bool | None = None,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingFactory,
                 [(ManufacturingFactory.is_active, is_active)])
    return [_out(r, FACTORY_FIELDS) for r in rows]


@router.post("/factories", status_code=201)
def create_factory(company_id: str, payload: FactoryCreate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    row = ManufacturingFactory(company_id=company_id, created_by=user.id,
                               **payload.model_dump())
    db.add(row)
    _flush(db)
    _audit(db, company_id, membership, user, "create", "factory", row.id,
           {"code": row.code, "name": row.name})
    _commit(db, "Factory code already exists in this company")
    return _out(row, FACTORY_FIELDS)


@router.get("/factories/{factory_id}")
def get_factory(company_id: str, factory_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _out(_get(db, company_id, ManufacturingFactory, factory_id,
                     "Factory"), FACTORY_FIELDS)


@router.patch("/factories/{factory_id}")
def update_factory(company_id: str, factory_id: str, payload: FactoryUpdate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    row = _get(db, company_id, ManufacturingFactory, factory_id, "Factory")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(row, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "factory", row.id,
           {k: str(v) for k, v in changes.items()})
    _commit(db, "Factory code already exists in this company")
    return _out(row, FACTORY_FIELDS)


# ------------------------------------------------------- production lines
LINE_FIELDS = ("id", "company_id", "factory_id", "code", "name",
               "capacity_per_day", "is_active", "notes", "created_by",
               "created_at", "updated_at")


class LineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=250)
    capacity_per_day: Decimal | None = Field(default=None, ge=0)
    is_active: bool = True
    notes: str | None = None


class LineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str | None = None
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=250)
    capacity_per_day: Decimal | None = Field(default=None, ge=0)
    is_active: bool | None = None
    notes: str | None = None


@router.get("/production-lines")
def list_lines(company_id: str, factory_id: str | None = None,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingProductionLine,
                 [(ManufacturingProductionLine.factory_id, factory_id)])
    return [_out(r, LINE_FIELDS) for r in rows]


@router.post("/production-lines", status_code=201)
def create_line(company_id: str, payload: LineCreate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _resolve(db, company_id, ManufacturingFactory, payload.factory_id,
             "Factory")
    row = ManufacturingProductionLine(company_id=company_id,
                                      created_by=user.id,
                                      **payload.model_dump())
    db.add(row)
    _flush(db)
    _audit(db, company_id, membership, user, "create", "production_line",
           row.id, {"code": row.code, "factory_id": row.factory_id})
    _commit(db, "Production line code already exists in this factory")
    return _out(row, LINE_FIELDS)


@router.get("/production-lines/{line_id}")
def get_line(company_id: str, line_id: str,
             user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _out(_get(db, company_id, ManufacturingProductionLine, line_id,
                     "Production line"), LINE_FIELDS)


@router.patch("/production-lines/{line_id}")
def update_line(company_id: str, line_id: str, payload: LineUpdate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    row = _get(db, company_id, ManufacturingProductionLine, line_id,
               "Production line")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("factory_id"):
        _resolve(db, company_id, ManufacturingFactory,
                 changes["factory_id"], "Factory")
    for key, value in changes.items():
        setattr(row, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "production_line",
           row.id, {k: str(v) for k, v in changes.items()})
    _commit(db, "Production line code already exists in this factory")
    return _out(row, LINE_FIELDS)


# ------------------------------------------------------------ work centers
WORK_CENTER_FIELDS = ("id", "company_id", "factory_id", "production_line_id",
                      "code", "name", "labor_rate_per_hour",
                      "machine_rate_per_hour", "capacity_hours_per_day",
                      "efficiency_percent", "is_active", "notes",
                      "created_by", "created_at", "updated_at")


class WorkCenterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str
    production_line_id: str | None = None
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=250)
    labor_rate_per_hour: Decimal = Field(default=Decimal(0), ge=0)
    machine_rate_per_hour: Decimal = Field(default=Decimal(0), ge=0)
    capacity_hours_per_day: Decimal | None = Field(default=None, ge=0)
    efficiency_percent: Decimal = Field(default=Decimal(100), gt=0, le=200)
    is_active: bool = True
    notes: str | None = None


class WorkCenterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str | None = None
    production_line_id: str | None = None
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=250)
    labor_rate_per_hour: Decimal | None = Field(default=None, ge=0)
    machine_rate_per_hour: Decimal | None = Field(default=None, ge=0)
    capacity_hours_per_day: Decimal | None = Field(default=None, ge=0)
    efficiency_percent: Decimal | None = Field(default=None, gt=0, le=200)
    is_active: bool | None = None
    notes: str | None = None


def _validate_work_center_links(db, company_id, factory_id, line_id):
    _resolve(db, company_id, ManufacturingFactory, factory_id, "Factory")
    if line_id:
        line = _resolve(db, company_id, ManufacturingProductionLine,
                        line_id, "Production line")
        if line.factory_id != factory_id:
            raise HTTPException(
                422, "Production line does not belong to the factory")


@router.get("/work-centers")
def list_work_centers(company_id: str, factory_id: str | None = None,
                      production_line_id: str | None = None,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingWorkCenter, [
        (ManufacturingWorkCenter.factory_id, factory_id),
        (ManufacturingWorkCenter.production_line_id, production_line_id)])
    return [_out(r, WORK_CENTER_FIELDS) for r in rows]


@router.post("/work-centers", status_code=201)
def create_work_center(company_id: str, payload: WorkCenterCreate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _validate_work_center_links(db, company_id, payload.factory_id,
                                payload.production_line_id)
    row = ManufacturingWorkCenter(company_id=company_id, created_by=user.id,
                                  **payload.model_dump())
    db.add(row)
    _flush(db)
    _audit(db, company_id, membership, user, "create", "work_center", row.id,
           {"code": row.code, "factory_id": row.factory_id})
    _commit(db, "Work center code already exists in this company")
    return _out(row, WORK_CENTER_FIELDS)


@router.get("/work-centers/{work_center_id}")
def get_work_center(company_id: str, work_center_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _out(_get(db, company_id, ManufacturingWorkCenter,
                     work_center_id, "Work center"), WORK_CENTER_FIELDS)


@router.patch("/work-centers/{work_center_id}")
def update_work_center(company_id: str, work_center_id: str,
                       payload: WorkCenterUpdate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    row = _get(db, company_id, ManufacturingWorkCenter, work_center_id,
               "Work center")
    changes = payload.model_dump(exclude_unset=True)
    _validate_work_center_links(
        db, company_id,
        changes.get("factory_id", row.factory_id),
        changes.get("production_line_id", row.production_line_id))
    for key, value in changes.items():
        setattr(row, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "work_center", row.id,
           {k: str(v) for k, v in changes.items()})
    _commit(db, "Work center code already exists in this company")
    return _out(row, WORK_CENTER_FIELDS)


# ---------------------------------------------------------------- machines
MACHINE_FIELDS = ("id", "company_id", "work_center_id", "fixed_asset_id",
                  "code", "name", "manufacturer", "model", "serial_number",
                  "status", "hourly_cost_rate", "capacity_per_hour",
                  "notes", "created_by", "created_at", "updated_at")


class MachineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_center_id: str
    fixed_asset_id: str | None = None
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=250)
    manufacturer: str | None = Field(default=None, max_length=160)
    model: str | None = Field(default=None, max_length=160)
    serial_number: str | None = Field(default=None, max_length=160)
    status: str = Field(default="active",
                        pattern="^(active|maintenance|broken|retired)$")
    hourly_cost_rate: Decimal | None = Field(default=None, ge=0)
    capacity_per_hour: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class MachineUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_center_id: str | None = None
    fixed_asset_id: str | None = None
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=250)
    manufacturer: str | None = Field(default=None, max_length=160)
    model: str | None = Field(default=None, max_length=160)
    serial_number: str | None = Field(default=None, max_length=160)
    status: str | None = Field(
        default=None, pattern="^(active|maintenance|broken|retired)$")
    hourly_cost_rate: Decimal | None = Field(default=None, ge=0)
    capacity_per_hour: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


def _validate_machine_links(db, company_id, work_center_id, fixed_asset_id,
                            exclude_machine_id=None):
    _resolve(db, company_id, ManufacturingWorkCenter, work_center_id,
             "Work center")
    if fixed_asset_id:
        _resolve(db, company_id, FixedAsset, fixed_asset_id, "Fixed asset")
        stmt = select(ManufacturingMachine).where(
            ManufacturingMachine.company_id == company_id,
            ManufacturingMachine.fixed_asset_id == fixed_asset_id)
        if exclude_machine_id:
            stmt = stmt.where(
                ManufacturingMachine.id != exclude_machine_id)
        if db.scalar(stmt) is not None:
            raise HTTPException(
                409, "Fixed asset is already linked to another machine")


@router.get("/machines")
def list_machines(company_id: str, work_center_id: str | None = None,
                  status: str | None = None,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingMachine, [
        (ManufacturingMachine.work_center_id, work_center_id),
        (ManufacturingMachine.status, status)])
    return [_out(r, MACHINE_FIELDS) for r in rows]


@router.post("/machines", status_code=201)
def create_machine(company_id: str, payload: MachineCreate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _validate_machine_links(db, company_id, payload.work_center_id,
                            payload.fixed_asset_id)
    row = ManufacturingMachine(company_id=company_id, created_by=user.id,
                               **payload.model_dump())
    db.add(row)
    _flush(db)
    _audit(db, company_id, membership, user, "create", "machine", row.id,
           {"code": row.code, "work_center_id": row.work_center_id,
            "fixed_asset_id": row.fixed_asset_id})
    _commit(db, "Machine code or fixed-asset link already exists")
    return _out(row, MACHINE_FIELDS)


@router.get("/machines/{machine_id}")
def get_machine(company_id: str, machine_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _out(_get(db, company_id, ManufacturingMachine, machine_id,
                     "Machine"), MACHINE_FIELDS)


@router.patch("/machines/{machine_id}")
def update_machine(company_id: str, machine_id: str, payload: MachineUpdate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    row = _get(db, company_id, ManufacturingMachine, machine_id, "Machine")
    changes = payload.model_dump(exclude_unset=True)
    _validate_machine_links(
        db, company_id,
        changes.get("work_center_id", row.work_center_id),
        changes.get("fixed_asset_id", row.fixed_asset_id),
        exclude_machine_id=row.id)
    for key, value in changes.items():
        setattr(row, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "machine", row.id,
           {k: str(v) for k, v in changes.items()})
    _commit(db, "Machine code or fixed-asset link already exists")
    return _out(row, MACHINE_FIELDS)


# ---------------------------------------------------------- product configs
CONFIG_FIELDS = ("id", "company_id", "item_id", "procurement_type",
                 "default_factory_id", "default_production_line_id",
                 "default_warehouse_id", "lot_sizing_rule", "fixed_lot_size",
                 "minimum_order_quantity", "maximum_order_quantity",
                 "lead_time_days", "safety_stock", "default_scrap_percent",
                 "notes", "created_by", "created_at", "updated_at")


class ProductConfigCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    procurement_type: str = Field(
        default="make", pattern="^(make|buy|make_or_buy)$")
    default_factory_id: str | None = None
    default_production_line_id: str | None = None
    default_warehouse_id: str | None = None
    lot_sizing_rule: str = Field(
        default="lot_for_lot", pattern="^(lot_for_lot|fixed|min_max)$")
    fixed_lot_size: Decimal | None = Field(default=None, gt=0)
    minimum_order_quantity: Decimal | None = Field(default=None, ge=0)
    maximum_order_quantity: Decimal | None = Field(default=None, gt=0)
    lead_time_days: int = Field(default=0, ge=0)
    safety_stock: Decimal = Field(default=Decimal(0), ge=0)
    default_scrap_percent: Decimal = Field(
        default=Decimal(0), ge=0, lt=100)
    notes: str | None = None


class ProductConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    procurement_type: str | None = Field(
        default=None, pattern="^(make|buy|make_or_buy)$")
    default_factory_id: str | None = None
    default_production_line_id: str | None = None
    default_warehouse_id: str | None = None
    lot_sizing_rule: str | None = Field(
        default=None, pattern="^(lot_for_lot|fixed|min_max)$")
    fixed_lot_size: Decimal | None = Field(default=None, gt=0)
    minimum_order_quantity: Decimal | None = Field(default=None, ge=0)
    maximum_order_quantity: Decimal | None = Field(default=None, gt=0)
    lead_time_days: int | None = Field(default=None, ge=0)
    safety_stock: Decimal | None = Field(default=None, ge=0)
    default_scrap_percent: Decimal | None = Field(
        default=None, ge=0, lt=100)
    notes: str | None = None


def _validate_config(db, company_id, values):
    if values.get("default_factory_id"):
        _resolve(db, company_id, ManufacturingFactory,
                 values["default_factory_id"], "Factory")
    if values.get("default_production_line_id"):
        if not values.get("default_factory_id"):
            raise HTTPException(
                422, "Default production line requires a default factory")
        line = _resolve(db, company_id, ManufacturingProductionLine,
                        values["default_production_line_id"],
                        "Production line")
        if line.factory_id != values["default_factory_id"]:
            raise HTTPException(
                422, "Production line does not belong to the factory")
    if values.get("default_warehouse_id"):
        _resolve(db, company_id, InventoryWarehouse,
                 values["default_warehouse_id"], "Warehouse")
    minimum = values.get("minimum_order_quantity")
    maximum = values.get("maximum_order_quantity")
    if minimum is not None and maximum is not None and maximum < minimum:
        raise HTTPException(
            422, "Maximum order quantity is below the minimum")
    if (values.get("lot_sizing_rule") == "fixed"
            and not values.get("fixed_lot_size")):
        raise HTTPException(
            422, "Fixed lot sizing requires a fixed lot size")


@router.get("/product-configs")
def list_product_configs(company_id: str, item_id: str | None = None,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingProductConfig,
                 [(ManufacturingProductConfig.item_id, item_id)])
    return [_out(r, CONFIG_FIELDS) for r in rows]


@router.post("/product-configs", status_code=201)
def create_product_config(company_id: str, payload: ProductConfigCreate,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _resolve(db, company_id, InventoryItem, payload.item_id, "Item")
    values = payload.model_dump()
    _validate_config(db, company_id, values)
    row = ManufacturingProductConfig(company_id=company_id,
                                     created_by=user.id, **values)
    db.add(row)
    _flush(db)
    _audit(db, company_id, membership, user, "create", "product_config",
           row.id, {"item_id": row.item_id,
                    "procurement_type": row.procurement_type})
    _commit(db, "Product configuration already exists for this item")
    return _out(row, CONFIG_FIELDS)


@router.get("/product-configs/{config_id}")
def get_product_config(company_id: str, config_id: str,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _out(_get(db, company_id, ManufacturingProductConfig, config_id,
                     "Product configuration"), CONFIG_FIELDS)


@router.patch("/product-configs/{config_id}")
def update_product_config(company_id: str, config_id: str,
                          payload: ProductConfigUpdate,
                          user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    row = _get(db, company_id, ManufacturingProductConfig, config_id,
               "Product configuration")
    changes = payload.model_dump(exclude_unset=True)
    merged = {field: getattr(row, field) for field in CONFIG_FIELDS}
    merged.update(changes)
    _validate_config(db, company_id, merged)
    for key, value in changes.items():
        setattr(row, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "product_config",
           row.id, {k: str(v) for k, v in changes.items()})
    _commit(db)
    return _out(row, CONFIG_FIELDS)


# ---------------------------------------------------------------- routings
ROUTING_FIELDS = ("id", "company_id", "item_id", "factory_id", "version",
                  "name", "status", "effective_from", "effective_to",
                  "batch_quantity", "notes", "created_by", "created_at",
                  "updated_at")
OPERATION_FIELDS = ("id", "company_id", "routing_id", "sequence", "name",
                    "work_center_id", "machine_id", "setup_minutes",
                    "run_minutes_per_unit", "queue_minutes", "move_minutes",
                    "labor_rate_per_hour", "machine_rate_per_hour",
                    "is_quality_checkpoint", "notes", "created_by",
                    "created_at", "updated_at")


class OperationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sequence: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=250)
    work_center_id: str
    machine_id: str | None = None
    setup_minutes: Decimal = Field(default=Decimal(0), ge=0)
    run_minutes_per_unit: Decimal = Field(default=Decimal(0), ge=0)
    queue_minutes: Decimal = Field(default=Decimal(0), ge=0)
    move_minutes: Decimal = Field(default=Decimal(0), ge=0)
    labor_rate_per_hour: Decimal | None = Field(default=None, ge=0)
    machine_rate_per_hour: Decimal | None = Field(default=None, ge=0)
    is_quality_checkpoint: bool = False
    notes: str | None = None


class RoutingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    factory_id: str | None = None
    version: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=250)
    effective_from: date
    effective_to: date | None = None
    batch_quantity: Decimal = Field(default=Decimal(1), gt=0)
    notes: str | None = None
    operations: list[OperationInput] = Field(min_length=1)


class RoutingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=250)
    effective_from: date | None = None
    effective_to: date | None = None
    batch_quantity: Decimal | None = Field(default=None, gt=0)
    notes: str | None = None


def _routing_out(db, company_id, routing):
    operations = db.scalars(select(ManufacturingRoutingOperation).where(
        ManufacturingRoutingOperation.company_id == company_id,
        ManufacturingRoutingOperation.routing_id == routing.id,
    ).order_by(ManufacturingRoutingOperation.sequence)).all()
    result = _out(routing, ROUTING_FIELDS)
    result["operations"] = [_out(op, OPERATION_FIELDS) for op in operations]
    return result


@router.get("/routings")
def list_routings(company_id: str, item_id: str | None = None,
                  status: str | None = None,
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingRouting, [
        (ManufacturingRouting.item_id, item_id),
        (ManufacturingRouting.status, status)])
    return [_routing_out(db, company_id, r) for r in rows]


@router.post("/routings", status_code=201)
def create_routing(company_id: str, payload: RoutingCreate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _resolve(db, company_id, InventoryItem, payload.item_id, "Item")
    _resolve(db, company_id, ManufacturingFactory, payload.factory_id,
             "Factory")
    if payload.effective_to and payload.effective_to < payload.effective_from:
        raise HTTPException(422, "Effective-to is before effective-from")
    sequences = [op.sequence for op in payload.operations]
    if len(set(sequences)) != len(sequences):
        raise HTTPException(422, "Operation sequences must be unique")
    for op in payload.operations:
        _resolve(db, company_id, ManufacturingWorkCenter,
                 op.work_center_id, "Work center")
        if op.machine_id:
            machine = _resolve(db, company_id, ManufacturingMachine,
                               op.machine_id, "Machine")
            if machine.work_center_id != op.work_center_id:
                raise HTTPException(
                    422, "Machine does not belong to the work center")
    values = payload.model_dump(exclude={"operations"})
    routing = ManufacturingRouting(company_id=company_id,
                                   created_by=user.id, **values)
    db.add(routing)
    _flush(db)
    for op in payload.operations:
        db.add(ManufacturingRoutingOperation(
            company_id=company_id, routing_id=routing.id,
            created_by=user.id, **op.model_dump()))
    _flush(db)
    _audit(db, company_id, membership, user, "create", "routing",
           routing.id, {"item_id": routing.item_id,
                        "version": routing.version})
    _commit(db, "Routing version already exists for this item")
    return _routing_out(db, company_id, routing)


@router.get("/routings/{routing_id}")
def get_routing(company_id: str, routing_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    routing = _get(db, company_id, ManufacturingRouting, routing_id,
                   "Routing")
    return _routing_out(db, company_id, routing)


@router.patch("/routings/{routing_id}")
def update_routing(company_id: str, routing_id: str,
                   payload: RoutingUpdate,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    routing = _get(db, company_id, ManufacturingRouting, routing_id,
                   "Routing")
    if routing.status != "draft":
        raise HTTPException(
            409, "Only a draft routing can be edited; create a new version")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("factory_id"):
        _resolve(db, company_id, ManufacturingFactory,
                 changes["factory_id"], "Factory")
    effective_from = changes.get("effective_from", routing.effective_from)
    effective_to = changes.get("effective_to", routing.effective_to)
    if effective_to and effective_to < effective_from:
        raise HTTPException(422, "Effective-to is before effective-from")
    for key, value in changes.items():
        setattr(routing, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "routing",
           routing.id, {k: str(v) for k, v in changes.items()})
    _commit(db)
    return _routing_out(db, company_id, routing)


# -------------------------------------------------------------------- BOMs
BOM_FIELDS = ("id", "company_id", "item_id", "routing_id", "version",
              "name", "status", "effective_from", "effective_to",
              "output_quantity", "output_unit", "scrap_percent", "notes",
              "created_by", "created_at", "updated_at")
BOM_LINE_FIELDS = ("id", "company_id", "bom_id", "component_item_id",
                   "quantity", "unit", "scrap_allowance_percent",
                   "is_optional", "operation_sequence", "notes",
                   "created_by", "created_at", "updated_at")
ALTERNATIVE_FIELDS = ("id", "company_id", "bom_line_id",
                      "alternative_item_id", "priority", "quantity", "unit",
                      "scrap_allowance_percent", "notes", "created_by",
                      "created_at", "updated_at")


class AlternativeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alternative_item_id: str
    priority: int = Field(gt=0)
    quantity: Decimal | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=30)
    scrap_allowance_percent: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class BomLineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component_item_id: str
    quantity: Decimal = Field(gt=0)
    unit: str = Field(min_length=1, max_length=30)
    scrap_allowance_percent: Decimal = Field(default=Decimal(0), ge=0)
    is_optional: bool = False
    operation_sequence: int | None = Field(default=None, gt=0)
    notes: str | None = None
    alternatives: list[AlternativeInput] = Field(default_factory=list)


class BomCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    routing_id: str | None = None
    version: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=250)
    effective_from: date
    effective_to: date | None = None
    output_quantity: Decimal = Field(default=Decimal(1), gt=0)
    output_unit: str = Field(min_length=1, max_length=30)
    scrap_percent: Decimal = Field(default=Decimal(0), ge=0, lt=100)
    notes: str | None = None
    lines: list[BomLineInput] = Field(min_length=1)


class BomUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    routing_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=250)
    effective_from: date | None = None
    effective_to: date | None = None
    output_quantity: Decimal | None = Field(default=None, gt=0)
    output_unit: str | None = Field(default=None, max_length=30)
    scrap_percent: Decimal | None = Field(default=None, ge=0, lt=100)
    notes: str | None = None


def _bom_out(db, company_id, bom):
    lines = db.scalars(select(ManufacturingBomLine).where(
        ManufacturingBomLine.company_id == company_id,
        ManufacturingBomLine.bom_id == bom.id,
    ).order_by(ManufacturingBomLine.created_at,
               ManufacturingBomLine.id)).all()
    result = _out(bom, BOM_FIELDS)
    result_lines = []
    for line in lines:
        alternatives = db.scalars(select(ManufacturingBomAlternative).where(
            ManufacturingBomAlternative.company_id == company_id,
            ManufacturingBomAlternative.bom_line_id == line.id,
        ).order_by(ManufacturingBomAlternative.priority)).all()
        line_out = _out(line, BOM_LINE_FIELDS)
        line_out["alternatives"] = [
            _out(a, ALTERNATIVE_FIELDS) for a in alternatives]
        result_lines.append(line_out)
    result["lines"] = result_lines
    return result


def _component_graph(db, company_id):
    """item_id -> component/alternative item ids over non-obsolete BOMs."""
    graph: dict[str, set[str]] = {}
    rows = db.execute(
        select(ManufacturingBom.item_id,
               ManufacturingBomLine.component_item_id,
               ManufacturingBomAlternative.alternative_item_id)
        .join(ManufacturingBomLine,
              (ManufacturingBomLine.bom_id == ManufacturingBom.id)
              & (ManufacturingBomLine.company_id
                 == ManufacturingBom.company_id))
        .outerjoin(
            ManufacturingBomAlternative,
            (ManufacturingBomAlternative.bom_line_id
             == ManufacturingBomLine.id)
            & (ManufacturingBomAlternative.company_id
               == ManufacturingBom.company_id))
        .where(ManufacturingBom.company_id == company_id,
               ManufacturingBom.status != "obsolete")).all()
    for item_id, component_id, alternative_id in rows:
        graph.setdefault(item_id, set()).add(component_id)
        if alternative_id:
            graph[item_id].add(alternative_id)
    return graph


def _check_no_cycle(db, company_id, parent_item_id, candidate_item_ids):
    """Reject if any candidate reaches the parent through existing BOMs.

    Conservative across versions: draft BOMs count, so a cycle
    through a not-yet-active version is still a cycle.
    """
    graph = _component_graph(db, company_id)
    for candidate in candidate_item_ids:
        if candidate == parent_item_id:
            raise HTTPException(
                422, "Circular BOM: an item cannot be its own component")
        # DFS with path, visited guards pre-existing loops elsewhere.
        stack = [(candidate, [parent_item_id, candidate])]
        visited = set()
        while stack:
            item_id, path = stack.pop()
            if item_id in visited:
                continue
            visited.add(item_id)
            for child in graph.get(item_id, ()):
                if child == parent_item_id:
                    raise HTTPException(
                        422, "Circular BOM detected: "
                             + " -> ".join(path + [child]))
                if child not in visited:
                    stack.append((child, path + [child]))


@router.get("/boms")
def list_boms(company_id: str, item_id: str | None = None,
              status: str | None = None,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    rows = _list(db, company_id, ManufacturingBom, [
        (ManufacturingBom.item_id, item_id),
        (ManufacturingBom.status, status)])
    return [_bom_out(db, company_id, r) for r in rows]


@router.post("/boms", status_code=201)
def create_bom(company_id: str, payload: BomCreate,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user)
    _resolve(db, company_id, InventoryItem, payload.item_id, "Item")
    if payload.routing_id:
        routing = _resolve(db, company_id, ManufacturingRouting,
                           payload.routing_id, "Routing")
        if routing.item_id != payload.item_id:
            raise HTTPException(
                422, "Routing does not belong to the BOM item")
    if payload.effective_to and payload.effective_to < payload.effective_from:
        raise HTTPException(422, "Effective-to is before effective-from")
    seen_lines = set()
    candidates = []
    for line in payload.lines:
        _resolve(db, company_id, InventoryItem, line.component_item_id,
                 "Component item")
        key = (line.component_item_id, line.operation_sequence)
        if key in seen_lines:
            raise HTTPException(
                422, "Duplicate BOM line for component/operation sequence")
        seen_lines.add(key)
        candidates.append(line.component_item_id)
        priorities = [a.priority for a in line.alternatives]
        if len(set(priorities)) != len(priorities):
            raise HTTPException(
                422, "Alternative priorities must be unique per line")
        alt_items = [a.alternative_item_id for a in line.alternatives]
        if len(set(alt_items)) != len(alt_items):
            raise HTTPException(
                422, "Duplicate alternative item on one BOM line")
        for alt in line.alternatives:
            _resolve(db, company_id, InventoryItem,
                     alt.alternative_item_id, "Alternative item")
            if alt.alternative_item_id == line.component_item_id:
                raise HTTPException(
                    422, "Alternative item cannot equal the component item")
            candidates.append(alt.alternative_item_id)
    _check_no_cycle(db, company_id, payload.item_id, candidates)
    values = payload.model_dump(exclude={"lines"})
    bom = ManufacturingBom(company_id=company_id, created_by=user.id,
                           **values)
    db.add(bom)
    _flush(db)
    for line in payload.lines:
        line_row = ManufacturingBomLine(
            company_id=company_id, bom_id=bom.id, created_by=user.id,
            **line.model_dump(exclude={"alternatives"}))
        db.add(line_row)
        _flush(db)
        for alt in line.alternatives:
            db.add(ManufacturingBomAlternative(
                company_id=company_id, bom_line_id=line_row.id,
                created_by=user.id, **alt.model_dump()))
    _flush(db)
    _audit(db, company_id, membership, user, "create", "bom", bom.id,
           {"item_id": bom.item_id, "version": bom.version,
            "lines": len(payload.lines)})
    _commit(db, "BOM version already exists for this item")
    return _bom_out(db, company_id, bom)


@router.get("/boms/{bom_id}")
def get_bom(company_id: str, bom_id: str,
            user: User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    _access(db, company_id, user, "read")
    return _bom_out(db, company_id,
                    _get(db, company_id, ManufacturingBom, bom_id, "BOM"))


@router.patch("/boms/{bom_id}")
def update_bom(company_id: str, bom_id: str, payload: BomUpdate,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    membership = _write_access(db, company_id, user, "update")
    bom = _get(db, company_id, ManufacturingBom, bom_id, "BOM")
    if bom.status != "draft":
        raise HTTPException(
            409, "Only a draft BOM can be edited; create a new version")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("routing_id"):
        routing = _resolve(db, company_id, ManufacturingRouting,
                           changes["routing_id"], "Routing")
        if routing.item_id != bom.item_id:
            raise HTTPException(
                422, "Routing does not belong to the BOM item")
    effective_from = changes.get("effective_from", bom.effective_from)
    effective_to = changes.get("effective_to", bom.effective_to)
    if effective_to and effective_to < effective_from:
        raise HTTPException(422, "Effective-to is before effective-from")
    for key, value in changes.items():
        setattr(bom, key, value)
    _flush(db)
    _audit(db, company_id, membership, user, "update", "bom", bom.id,
           {k: str(v) for k, v in changes.items()})
    _commit(db)
    return _bom_out(db, company_id, bom)


# ---------------------------------------------- activation / obsolescence
def _activate(db, company_id, membership, user, model, record_id, label,
              record_type):
    row = _get(db, company_id, model, record_id, label)
    if row.status != "draft":
        raise HTTPException(
            409, f"Only a draft {label.lower()} can be activated")
    others = db.scalars(select(model).where(
        model.company_id == company_id,
        model.item_id == row.item_id,
        model.status == "active",
        model.id != row.id)).all()
    for other in others:
        overlaps = (
            (other.effective_to is None
             or row.effective_from <= other.effective_to)
            and (row.effective_to is None
                 or other.effective_from <= row.effective_to))
        if overlaps:
            raise HTTPException(
                409, f"Effective range overlaps active {label.lower()} "
                     f"version {other.version} for this item")
    if model is ManufacturingBom:
        candidates = db.scalars(select(
            ManufacturingBomLine.component_item_id).where(
            ManufacturingBomLine.company_id == company_id,
            ManufacturingBomLine.bom_id == row.id)).all()
        _check_no_cycle(db, company_id, row.item_id, list(candidates))
    row.status = "active"
    _flush(db)
    _audit(db, company_id, membership, user, "activate", record_type,
           row.id, {"item_id": row.item_id, "version": row.version,
                    "status": "active"})
    _commit(db)
    return row


def _obsolete(db, company_id, membership, user, model, record_id, label,
              record_type):
    row = _get(db, company_id, model, record_id, label)
    if row.status == "obsolete":
        raise HTTPException(409, f"{label} is already obsolete")
    row.status = "obsolete"
    _flush(db)
    _audit(db, company_id, membership, user, "obsolete", record_type,
           row.id, {"item_id": row.item_id, "version": row.version,
                    "status": "obsolete"})
    _commit(db)
    return row


@router.post("/routings/{routing_id}/activate")
def activate_routing(company_id: str, routing_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _activate_access(db, company_id, user)
    routing = _activate(db, company_id, membership, user,
                        ManufacturingRouting, routing_id, "Routing",
                        "routing")
    return _routing_out(db, company_id, routing)


@router.post("/routings/{routing_id}/obsolete")
def obsolete_routing(company_id: str, routing_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership = _activate_access(db, company_id, user)
    routing = _obsolete(db, company_id, membership, user,
                        ManufacturingRouting, routing_id, "Routing",
                        "routing")
    return _routing_out(db, company_id, routing)


@router.post("/boms/{bom_id}/activate")
def activate_bom(company_id: str, bom_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _activate_access(db, company_id, user)
    bom = _activate(db, company_id, membership, user, ManufacturingBom,
                    bom_id, "BOM", "bom")
    return _bom_out(db, company_id, bom)


@router.post("/boms/{bom_id}/obsolete")
def obsolete_bom(company_id: str, bom_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership = _activate_access(db, company_id, user)
    bom = _obsolete(db, company_id, membership, user, ManufacturingBom,
                    bom_id, "BOM", "bom")
    return _bom_out(db, company_id, bom)


# --------------------------------------------------------- estimated cost
def _effective_version(db, company_id, model, item_id, as_of):
    return db.scalar(select(model).where(
        model.company_id == company_id,
        model.item_id == item_id,
        model.status == "active",
        model.effective_from <= as_of,
        or_(model.effective_to.is_(None), model.effective_to >= as_of),
    ).order_by(model.effective_from.desc(), model.version.desc()))


def _wac_unit_cost(db, company_id, item_id, currency):
    quantity, total = db.execute(
        select(func.coalesce(func.sum(InventoryValuationBalance.quantity), 0),
               func.coalesce(func.sum(InventoryValuationBalance.total_cost), 0))
        .where(InventoryValuationBalance.company_id == company_id,
               InventoryValuationBalance.item_id == item_id,
               InventoryValuationBalance.currency == currency,
               InventoryValuationBalance.quantity > 0)).one()
    quantity, total = _d(quantity), _d(total)
    if quantity <= 0:
        return None
    return total / quantity


def _operation_cost(db, company_id, routing, started_quantity):
    operations = db.scalars(select(ManufacturingRoutingOperation).where(
        ManufacturingRoutingOperation.company_id == company_id,
        ManufacturingRoutingOperation.routing_id == routing.id,
    ).order_by(ManufacturingRoutingOperation.sequence)).all()
    batches = math.ceil(started_quantity / _d(routing.batch_quantity))
    breakdown = []
    total = Decimal(0)
    for op in operations:
        work_center = db.scalar(select(ManufacturingWorkCenter).where(
            ManufacturingWorkCenter.company_id == company_id,
            ManufacturingWorkCenter.id == op.work_center_id))
        machine = None
        if op.machine_id:
            machine = db.scalar(select(ManufacturingMachine).where(
                ManufacturingMachine.company_id == company_id,
                ManufacturingMachine.id == op.machine_id))
        labor_rate = (_d(op.labor_rate_per_hour)
                      if op.labor_rate_per_hour is not None
                      else _d(work_center.labor_rate_per_hour)
                      if work_center else Decimal(0))
        if op.machine_rate_per_hour is not None:
            machine_rate = _d(op.machine_rate_per_hour)
        elif machine is not None and machine.hourly_cost_rate is not None:
            machine_rate = _d(machine.hourly_cost_rate)
        elif work_center is not None:
            machine_rate = _d(work_center.machine_rate_per_hour)
        else:
            machine_rate = Decimal(0)
        minutes = (_d(op.setup_minutes) * batches
                   + _d(op.run_minutes_per_unit) * started_quantity)
        cost = minutes / Decimal(60) * (labor_rate + machine_rate)
        total += cost
        breakdown.append({
            "operation_id": op.id, "sequence": op.sequence,
            "name": op.name, "work_center_id": op.work_center_id,
            "machine_id": op.machine_id, "batches": batches,
            "minutes": _q(minutes),
            "labor_rate_per_hour": _q(labor_rate),
            "machine_rate_per_hour": _q(machine_rate),
            "cost": _q(cost),
        })
    return total, breakdown


def _estimate_bom(db, company_id, bom, quantity, as_of, currency,
                  missing, path):
    if bom.item_id in path or len(path) > MAX_BOM_DEPTH:
        raise HTTPException(
            422, "Circular or excessively deep BOM cannot be costed")
    path = path + [bom.item_id]
    started = quantity / (Decimal(1) - _d(bom.scrap_percent) / Decimal(100))
    lines = db.scalars(select(ManufacturingBomLine).where(
        ManufacturingBomLine.company_id == company_id,
        ManufacturingBomLine.bom_id == bom.id,
    ).order_by(ManufacturingBomLine.created_at,
               ManufacturingBomLine.id)).all()
    material_total = Decimal(0)
    line_breakdown = []
    for line in lines:
        required = (started / _d(bom.output_quantity) * _d(line.quantity)
                    * (Decimal(1)
                       + _d(line.scrap_allowance_percent) / Decimal(100)))
        entry = {
            "line_id": line.id,
            "component_item_id": line.component_item_id,
            "quantity_per_output": _q(line.quantity),
            "unit": line.unit,
            "scrap_allowance_percent": _q(line.scrap_allowance_percent),
            "is_optional": line.is_optional,
            "required_quantity": _q(required),
        }
        if line.is_optional:
            entry.update({"cost_source": "optional_excluded",
                          "unit_cost": "0.0000", "cost": "0.0000"})
            line_breakdown.append(entry)
            continue
        sub_bom = _effective_version(db, company_id, ManufacturingBom,
                                     line.component_item_id, as_of)
        if sub_bom is not None:
            sub = _estimate_bom(db, company_id, sub_bom, required, as_of,
                                currency, missing, path)
            cost = _d(sub["total_cost"])
            entry.update({
                "cost_source": "bom_rollup", "bom_id": sub_bom.id,
                "bom_version": sub_bom.version,
                "unit_cost": _q(cost / required) if required else "0.0000",
                "cost": _q(cost), "breakdown": sub})
        else:
            unit_cost = _wac_unit_cost(db, company_id,
                                       line.component_item_id, currency)
            if unit_cost is None:
                missing.add(line.component_item_id)
                unit_cost = Decimal(0)
                entry["cost_source"] = "missing"
            else:
                entry["cost_source"] = "inventory_wac"
            cost = required * unit_cost
            entry.update({"unit_cost": _q(unit_cost), "cost": _q(cost)})
        material_total += cost
        line_breakdown.append(entry)
    routing = None
    if bom.routing_id:
        routing = db.scalar(select(ManufacturingRouting).where(
            ManufacturingRouting.company_id == company_id,
            ManufacturingRouting.id == bom.routing_id))
    if routing is None:
        routing = _effective_version(db, company_id, ManufacturingRouting,
                                     bom.item_id, as_of)
    operation_total, operation_breakdown = Decimal(0), []
    if routing is not None:
        operation_total, operation_breakdown = _operation_cost(
            db, company_id, routing, started)
    total = material_total + operation_total
    return {
        "bom_id": bom.id, "item_id": bom.item_id, "version": bom.version,
        "status": bom.status, "quantity": _q(quantity),
        "started_quantity": _q(started),
        "output_quantity": _q(bom.output_quantity),
        "output_unit": bom.output_unit,
        "scrap_percent": _q(bom.scrap_percent),
        "routing_id": routing.id if routing else None,
        "material_cost": _q(material_total),
        "operation_cost": _q(operation_total),
        "total_cost": _q(total),
        "unit_cost": _q(total / quantity) if quantity else "0.0000",
        "lines": line_breakdown,
        "operations": operation_breakdown,
    }


@router.get("/boms/{bom_id}/estimated-cost")
def estimated_cost(company_id: str, bom_id: str,
                   quantity: Decimal = Query(default=Decimal(1), gt=0),
                   as_of: date | None = None,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    bom = _get(db, company_id, ManufacturingBom, bom_id, "BOM")
    if not can_view_manufacturing_costs(membership.role):
        raise HTTPException(
            403, f"Role '{membership.role}' may not view "
                 "manufacturing costs")
    company = db.scalar(select(Company).where(Company.id == company_id))
    currency = company.currency if company else "AED"
    missing: set[str] = set()
    result = _estimate_bom(db, company_id, bom, _d(quantity),
                           as_of or datetime.now(timezone.utc).date(),
                           currency, missing, [])
    result["currency"] = currency
    result["as_of"] = (as_of or datetime.now(timezone.utc).date()).isoformat()
    result["cost_complete"] = not missing
    result["missing_cost_items"] = sorted(missing)
    return result
