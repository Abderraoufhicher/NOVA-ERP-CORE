
"""Stock issue and inter-warehouse transfer APIs for NOVA ERP."""

from datetime import date
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import get_current_user
from app.procurement.general_ledger_models import JournalEntry

from app.procurement.inventory import (
    router,
    check_membership,
    get_warehouse,
    make_id,
    WRITE_ROLES,
    LotAllocationInput,
)
from app.procurement.inventory_models import (
    InventoryItem,
    InventoryBalance,
    InventoryMovement,
    InventoryWarehouse,
    InventoryLot,
    InventoryLotBalance,
    InventorySerial,
    InventoryMovementTracking,
    InventoryCostTransaction,
)
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin
from app.procurement.inventory_tracking import (
    TrackingLotAllocationInput, apply_issue_tracking, apply_transfer_tracking,
    apply_return_tracking, apply_receipt_tracking, apply_reservation_tracking,
    apply_reservation_release_tracking,
)
from app.procurement.quality_models import get_held_quantity
from app.procurement.inventory_costing import (
    receive_cost, issue_cost, transfer_cost, return_cost, _company_currency,
)


def _require_existing_cost_transaction(
    db: Session, *, company_id: str, movement: InventoryMovement,
    movement_type: str, reference_movement_id: str | None = None,
):
    tx = db.scalar(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.movement_id == movement.id,
    ))
    if (
        tx is None
        or tx.warehouse_id != movement.warehouse_id
        or tx.item_id != movement.item_id
        or tx.movement_type != movement_type
        or Decimal(str(tx.quantity)) != Decimal(str(movement.quantity))
        or tx.reference_movement_id != reference_movement_id
        or tx.source_currency != tx.currency
        or tx.exchange_rate is None
        or Decimal(str(tx.exchange_rate)) != Decimal("1")
    ):
        raise HTTPException(
            409,
            "The existing stock movement has no matching valuation record in the base-currency cost ledger; reconcile it before treating this request as an idempotent replay.",
        )

    if tx.journal_entry_id:
        journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == company_id,
            JournalEntry.id == tx.journal_entry_id,
        ).with_for_update())
        expected_status = "posted" if journal is not None and journal.status == "posted" else "draft_created"
        if (
            journal is None
            or journal.reference_type != "inventory_cost"
            or journal.reference_id != movement.id
            or journal.idempotency_key != f"inventory_cost:{movement.id}"
            or journal.status not in ("draft", "posted")
            or journal.currency != tx.currency
            or journal.base_currency != tx.currency
            or Decimal(str(journal.exchange_rate)) != Decimal("1")
            or tx.accounting_status != expected_status
        ):
            raise HTTPException(409, "The existing stock valuation has an inconsistent general-ledger journal link")
        if journal.status == "posted" and db.scalar(select(JournalEntry.id).where(
            JournalEntry.company_id == company_id,
            JournalEntry.reference_type == "reversal",
            JournalEntry.reference_id == journal.id,
            JournalEntry.status == "posted",
        )):
            raise HTTPException(409, "The existing stock valuation journal was reversed; reconcile the movement before retrying")
    else:
        allowed_statuses = {"pending_period", "zero_value"}
        if movement_type in ("transfer_out", "transfer_in"):
            allowed_statuses.add("not_required")
        if tx.accounting_status not in allowed_statuses:
            raise HTTPException(409, "The existing stock valuation is missing its required general-ledger journal")

    return tx


def _assert_existing_tracking_history(
    db: Session, *, company_id: str, item: InventoryItem,
    movement: InventoryMovement,
):
    rows = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == movement.id,
    )).all()
    quantity = Decimal(str(movement.quantity))
    if item.tracking_mode == "none":
        valid = not rows
    elif item.tracking_mode == "lot":
        valid = (
            bool(rows)
            and all(row.lot_id is not None and row.serial_id is None for row in rows)
            and sum((Decimal(str(row.quantity)) for row in rows), Decimal("0")) == quantity
            and len({row.lot_id for row in rows}) == len(rows)
        )
    elif item.tracking_mode == "serial":
        valid = (
            quantity == quantity.to_integral_value()
            and len(rows) == int(quantity)
            and all(
                row.serial_id is not None
                and row.lot_id is None
                and Decimal(str(row.quantity)) == Decimal("1")
                for row in rows
            )
            and len({row.serial_id for row in rows}) == len(rows)
        )
    else:
        valid = False
    if not valid:
        raise HTTPException(
            409,
            "The existing stock movement has incomplete or inconsistent lot/serial tracking history; reconcile it before replaying the request.",
        )


def _assert_replay_tracking_matches_request(
    db: Session, *, company_id: str, item: InventoryItem,
    movement: InventoryMovement, lot_allocations, serial_ids,
):
    """Reject idempotent retries that reuse a reference with different tracked units."""
    rows = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == movement.id,
    )).all()
    lots = list(lot_allocations or [])
    serials = list(serial_ids or [])
    if item.tracking_mode == "lot":
        expected = {row.lot_id: Decimal(str(row.quantity)) for row in lots}
        actual = {row.lot_id: Decimal(str(row.quantity)) for row in rows if row.lot_id}
        matches = (
            bool(expected)
            and len(expected) == len(lots)
            and expected == actual
            and not serials
            and all(row.serial_id is None for row in rows)
        )
    elif item.tracking_mode == "serial":
        expected = set(serials)
        actual = {row.serial_id for row in rows if row.serial_id}
        matches = (
            bool(expected)
            and len(expected) == len(serials)
            and expected == actual
            and not lots
            and all(row.lot_id is None for row in rows)
        )
    else:
        matches = not lots and not serials and not rows
    if not matches:
        raise HTTPException(
            409,
            "This idempotency reference was already used with different lot allocations or serial selections",
        )


def _assert_opening_replay_tracking(
    db: Session, *, company_id: str, item: InventoryItem,
    movement: InventoryMovement, lot_allocations, serial_numbers,
):
    rows = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == movement.id,
    )).all()
    lots = list(lot_allocations or [])
    serials = [str(value).strip().upper() for value in (serial_numbers or [])]
    if item.tracking_mode == "none":
        valid = not lots and not serials and not rows
    elif item.tracking_mode == "lot":
        expected_numbers = [str(row.lot_number).strip().upper() for row in lots]
        if len(set(expected_numbers)) != len(expected_numbers):
            valid = False
        else:
            lot_rows = list(db.scalars(select(InventoryLot).where(
                InventoryLot.company_id == company_id,
                InventoryLot.item_id == item.id,
                func.lower(InventoryLot.lot_number).in_([value.casefold() for value in expected_numbers]),
            )).all()) if expected_numbers else []
            lot_ids = {row.lot_number.upper(): row.id for row in lot_rows}
            expected = {
                lot_ids[number]: Decimal(str(allocation.quantity))
                for number, allocation in zip(expected_numbers, lots)
                if number in lot_ids
            }
            actual = {row.lot_id: Decimal(str(row.quantity)) for row in rows if row.lot_id}
            valid = (
                bool(expected)
                and len(expected) == len(lots)
                and expected == actual
                and all(row.serial_id is None for row in rows)
            )
    elif item.tracking_mode == "serial":
        if len(set(serials)) != len(serials):
            valid = False
        else:
            serial_rows = list(db.scalars(select(InventorySerial).where(
                InventorySerial.company_id == company_id,
                InventorySerial.item_id == item.id,
                func.lower(InventorySerial.serial_number).in_([value.casefold() for value in serials]),
            )).all()) if serials else []
            serial_ids = {row.serial_number.upper(): row.id for row in serial_rows}
            expected = {serial_ids[number] for number in serials if number in serial_ids}
            actual = {row.serial_id for row in rows if row.serial_id}
            valid = (
                bool(expected)
                and len(expected) == len(serials)
                and expected == actual
                and all(row.lot_id is None for row in rows)
            )
    else:
        valid = False
    if not valid:
        raise HTTPException(
            409,
            "This opening-balance reference was already used with different or incomplete lot/serial selections",
        )


def _assert_reservation_release_replay(
    db: Session, *, company_id: str, item: InventoryItem,
    reservation: InventoryMovement, release: InventoryMovement,
    data: "StockReservationRelease",
):
    if (
        release.reference_type != "stock_reservation"
        or release.reference_id != reservation.id
        or release.warehouse_id != reservation.warehouse_id
        or release.item_id != reservation.item_id
        or release.bin_id != reservation.bin_id
    ):
        raise HTTPException(409, "The existing reservation release is linked to a different reservation")

    prior_release_ids = select(InventoryMovement.id).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation.id,
        InventoryMovement.id != release.id,
    )
    prior_quantity = Decimal(str(db.scalar(select(
        func.coalesce(func.sum(InventoryMovement.quantity), 0)
    ).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation.id,
        InventoryMovement.id != release.id,
    )) or 0))
    expected_quantity = (
        Decimal(str(data.quantity))
        if data.quantity is not None
        else Decimal(str(reservation.quantity)) - prior_quantity
    )
    if expected_quantity != Decimal(str(release.quantity)):
        raise HTTPException(409, "This reservation release request was already used with a different quantity")

    original_rows = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == reservation.id,
    )).all())
    prior_rows = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id.in_(prior_release_ids),
    )).all())
    actual_rows = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == release.id,
    )).all())

    if item.tracking_mode == "none":
        valid = not original_rows and not prior_rows and not actual_rows and not data.lot_allocations and not data.serial_ids
    elif item.tracking_mode == "lot":
        original = {}
        released_before = {}
        for row in original_rows:
            if not row.lot_id or row.serial_id:
                raise HTTPException(409, "Reservation has invalid lot tracking history")
            original[row.lot_id] = original.get(row.lot_id, Decimal("0")) + Decimal(str(row.quantity))
        for row in prior_rows:
            if not row.lot_id or row.serial_id:
                raise HTTPException(409, "Prior reservation releases have invalid lot tracking history")
            released_before[row.lot_id] = released_before.get(row.lot_id, Decimal("0")) + Decimal(str(row.quantity))
        remaining = {key: amount - released_before.get(key, Decimal("0")) for key, amount in original.items()}
        remaining = {key: amount for key, amount in remaining.items() if amount > 0}
        expected = (
            {row.lot_id: Decimal(str(row.quantity)) for row in data.lot_allocations}
            if data.lot_allocations else remaining
        )
        actual = {row.lot_id: Decimal(str(row.quantity)) for row in actual_rows if row.lot_id}
        valid = (
            len(expected) == (len(data.lot_allocations) if data.lot_allocations else len(remaining))
            and expected == actual
            and all(row.serial_id is None for row in actual_rows)
            and sum(actual.values(), Decimal("0")) == expected_quantity
            and not data.serial_ids
        )
    elif item.tracking_mode == "serial":
        original = {row.serial_id for row in original_rows if row.serial_id}
        if len(original) != len(original_rows):
            raise HTTPException(409, "Reservation has invalid serial tracking history")
        released_before = {row.serial_id for row in prior_rows if row.serial_id}
        if len(released_before) != len(prior_rows):
            raise HTTPException(409, "Prior reservation releases have invalid serial tracking history")
        remaining = original - released_before
        expected = set(data.serial_ids) if data.serial_ids else remaining
        actual = {row.serial_id for row in actual_rows if row.serial_id}
        valid = (
            len(expected) == (len(data.serial_ids) if data.serial_ids else len(remaining))
            and expected == actual
            and all(row.lot_id is None and Decimal(str(row.quantity)) == Decimal("1") for row in actual_rows)
            and len(actual_rows) == int(expected_quantity)
            and not data.lot_allocations
        )
    else:
        valid = False
    if not valid:
        raise HTTPException(409, "This reservation release was already recorded with different or incomplete tracking allocations")


def resolve_inventory_bin(db: Session, company_id: str, warehouse_id: str, bin_id: str | None = None):
    if bin_id:
        return get_inventory_bin(db, company_id, warehouse_id, bin_id, lock=True)
    return get_default_bin(db, company_id, warehouse_id, lock=True)


def get_active_reservations(db: Session, company_id: str, warehouse_id: str, item_id: str, bin_id: str | None = None):
    """Return active reservation movements and their unreleased quantities."""
    movements = list(db.scalars(
        select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse_id,
            InventoryMovement.item_id == item_id,
            *([InventoryMovement.bin_id == bin_id] if bin_id else []),
            InventoryMovement.movement_type.in_(
                ("stock_reservation", "stock_reservation_release")
            ),
        ).order_by(InventoryMovement.created_at, InventoryMovement.id)
    ).all())
    reservations = {
        movement.id: {
            "movement": movement,
            "quantity": Decimal(str(movement.quantity)),
            "released": Decimal("0"),
        }
        for movement in movements
        if movement.movement_type == "stock_reservation"
    }
    for movement in movements:
        if movement.movement_type == "stock_reservation_release":
            reservation = reservations.get(movement.reference_id or "")
            if reservation:
                reservation["released"] += Decimal(str(movement.quantity))
    return [
        {**entry, "remaining": entry["quantity"] - entry["released"]}
        for entry in reservations.values()
        if entry["quantity"] > entry["released"]
    ]


def get_reserved_quantity(db: Session, company_id: str, warehouse_id: str, item_id: str, bin_id: str | None = None) -> Decimal:
    return sum(
        (entry["remaining"] for entry in get_active_reservations(
            db, company_id, warehouse_id, item_id, bin_id
        )),
        Decimal("0"),
    )


class OpeningBalanceCreate(BaseModel):
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit_cost: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    lot_allocations: list[LotAllocationInput] = Field(default_factory=list)
    serial_numbers: list[str] = Field(default_factory=list)
    reference: str = Field(min_length=1, max_length=120)
    notes: str | None = None


class StockIssueCreate(BaseModel):
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None


class StockReservationCreate(BaseModel):
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    reference: str = Field(min_length=1, max_length=120)
    notes: str | None = None


class StockReservationRelease(BaseModel):
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    request_id: str | None = Field(default=None, min_length=1, max_length=100)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    notes: str | None = None


class StockReservationFulfill(BaseModel):
    reference: str = Field(min_length=1, max_length=120)
    notes: str | None = None


class StockReturnCreate(BaseModel):
    issue_movement_id: str
    warehouse_id: str
    bin_id: str | None = None
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    reference: str = Field(min_length=1, max_length=120)
    notes: str | None = None


class StockTransferCreate(BaseModel):
    source_warehouse_id: str
    source_bin_id: str | None = None
    destination_warehouse_id: str
    destination_bin_id: str | None = None
    item_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    lot_allocations: list[TrackingLotAllocationInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None


@router.get(
    "/companies/{company_id}/inventory/reservations",
)
def list_inventory_reservations(
    company_id: str,
    warehouse_id: str | None = None,
    item_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    filters = [
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type.in_(
            ("stock_reservation", "stock_reservation_release")
        ),
    ]
    if warehouse_id:
        filters.append(InventoryMovement.warehouse_id == warehouse_id)
    if item_id:
        filters.append(InventoryMovement.item_id == item_id)

    movements = list(db.scalars(
        select(InventoryMovement).where(*filters)
        .order_by(InventoryMovement.created_at, InventoryMovement.id)
    ).all())
    reservations = {
        movement.id: {
            "movement": movement,
            "quantity": Decimal(str(movement.quantity)),
            "released": Decimal("0"),
        }
        for movement in movements
        if movement.movement_type == "stock_reservation"
    }
    for movement in movements:
        if movement.movement_type == "stock_reservation_release":
            entry = reservations.get(movement.reference_id or "")
            if entry:
                entry["released"] += Decimal(str(movement.quantity))

    active_reservations = [
        entry["movement"] for entry in reservations.values()
        if entry["quantity"] - entry["released"] > 0
    ]
    item_ids = {row.item_id for row in active_reservations}
    warehouse_ids = {row.warehouse_id for row in active_reservations}
    items_by_id = {
        row.id: row for row in db.scalars(select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.id.in_(item_ids),
        )).all()
    } if item_ids else {}
    warehouses_by_id = {
        row.id: row for row in db.scalars(select(InventoryWarehouse).where(
            InventoryWarehouse.company_id == company_id,
            InventoryWarehouse.id.in_(warehouse_ids),
        )).all()
    } if warehouse_ids else {}

    result = []
    for reservation in active_reservations:
        entry = reservations[reservation.id]
        remaining = entry["quantity"] - entry["released"]
        item = items_by_id.get(reservation.item_id)
        warehouse = warehouses_by_id.get(reservation.warehouse_id)
        raw_reference = reservation.notes or ""
        reference = raw_reference.split(" | ", 1)[0]
        notes = raw_reference.split(" | ", 1)[1] if " | " in raw_reference else ""
        result.append({
            "id": reservation.id,
            "warehouse_id": reservation.warehouse_id,
            "bin_id": reservation.bin_id,
            "item_id": reservation.item_id,
            "item_name": item.name if item else reservation.item_id,
            "sku": item.sku if item else "",
            "unit": item.unit if item else "",
            "warehouse_name": warehouse.name if warehouse else reservation.warehouse_id,
            "quantity": str(entry["quantity"]),
            "released_quantity": str(entry["released"]),
            "remaining_quantity": str(remaining),
            "reference": reference,
            "notes": notes,
            "created_at": reservation.created_at,
            "active": True,
        })
    result.sort(key=lambda row: row["created_at"], reverse=True)
    return result


@router.post(
    "/companies/{company_id}/inventory/reservations",
    status_code=201,
)
def reserve_inventory_stock(
    company_id: str,
    data: StockReservationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)
    warehouse = get_warehouse(db, company_id, data.warehouse_id, lock=True)
    bin_record = resolve_inventory_bin(db, company_id, warehouse.id, data.bin_id)
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == data.item_id,
        InventoryItem.company_id == company_id,
        InventoryItem.is_active.is_(True),
    ))
    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")
    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == bin_record.id,
    ).with_for_update())
    if balance is None:
        raise HTTPException(409, "No stock balance exists for this item")
    on_hand = Decimal(str(balance.quantity))
    reserved = get_reserved_quantity(db, company_id, warehouse.id, item.id, bin_record.id)
    # Quality quarantine holds are unavailable (batch 6).
    held = get_held_quantity(db, company_id, warehouse.id, item.id, bin_record.id)
    available = on_hand - reserved - held
    quantity = Decimal(str(data.quantity))
    reference = data.reference.strip()
    if not reference:
        raise HTTPException(422, "Reservation reference is required")
    reservation_id = str(uuid5(
        NAMESPACE_URL,
        f"nova-stock-reservation:{company_id}:{warehouse.id}:{item.id}:{reference.casefold()}",
    ))
    existing_reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == reservation_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation",
    ))
    if existing_reservation is not None:
        if (
            Decimal(str(existing_reservation.quantity)) != quantity
            or existing_reservation.warehouse_id != warehouse.id
            or existing_reservation.item_id != item.id
            or existing_reservation.reference_type != "stock_reservation"
            or existing_reservation.reference_id != reservation_id
            or (data.bin_id is not None and existing_reservation.bin_id != data.bin_id)
        ):
            raise HTTPException(409, "This reservation reference was already used with different movement details")
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_reservation,
        )
        _assert_replay_tracking_matches_request(
            db, company_id=company_id, item=item, movement=existing_reservation,
            lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
        )
        replay_balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == existing_reservation.bin_id,
        ))
        replay_reserved = get_reserved_quantity(db, company_id, warehouse.id, item.id, existing_reservation.bin_id)
        replay_on_hand = Decimal(str(replay_balance.quantity)) if replay_balance else Decimal("0")
        return {
            "message": "Stock reservation was already recorded",
            "reservation_id": reservation_id,
            "warehouse_id": warehouse.id,
            "item_id": item.id,
            "quantity": str(quantity),
            "reserved_after": str(replay_reserved),
            "available_after": str(replay_on_hand - replay_reserved),
            "unit": item.unit,
            "idempotent_replay": True,
        }
    if quantity > available:
        raise HTTPException(
            409,
            f"Insufficient available stock. On hand: {on_hand}, reserved: {reserved}, available: {available} {item.unit}",
        )
    movement = InventoryMovement(
        id=reservation_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_record.id,
        movement_type="stock_reservation",
        quantity=quantity,
        reference_type="stock_reservation",
        reference_id=reservation_id,
        notes=reference + ((" | " + data.notes.strip()) if data.notes and data.notes.strip() else ""),
        created_by=user.id,
    )
    db.add(movement)
    db.flush()
    apply_reservation_tracking(
        db=db, company_id=company_id, item=item, warehouse_id=warehouse.id,
        bin_id=bin_record.id, quantity=quantity, movement=movement,
        lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
    )
    try:
        db.commit()
        db.refresh(movement)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Stock reservation could not be saved")
    return {
        "message": "Stock reserved successfully",
        "reservation_id": reservation_id,
        "warehouse_id": warehouse.id,
        "item_id": item.id,
        "quantity": str(quantity),
        "reserved_after": str(reserved + quantity),
        "available_after": str(available - quantity),
        "unit": item.unit,
    }


@router.post(
    "/companies/{company_id}/inventory/reservations/{reservation_id}/release",
)
def release_inventory_reservation(
    company_id: str,
    reservation_id: str,
    data: StockReservationRelease,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)
    reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == reservation_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation",
    ).with_for_update())
    if reservation is None:
        raise HTTPException(404, "Stock reservation not found")
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == reservation.item_id,
        InventoryItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(409, "Reservation item is not valid for this company")
    # Releasing a reservation must remain possible even if the warehouse
    # was subsequently deactivated; it does not create a stock movement.
    warehouse = db.scalar(select(InventoryWarehouse).where(
        InventoryWarehouse.id == reservation.warehouse_id,
        InventoryWarehouse.company_id == company_id,
    ).with_for_update())
    if warehouse is None:
        raise HTTPException(404, "Reservation warehouse not found")
    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == reservation.item_id,
        InventoryBalance.bin_id == reservation.bin_id,
    ).with_for_update())
    if data.quantity is not None and data.quantity < Decimal(str(reservation.quantity)) and not data.request_id:
        raise HTTPException(422, "A request_id is required for an idempotent partial reservation release")
    release_key = (
        f"nova-stock-reservation-release:{reservation.id}:{data.request_id}"
        if data.request_id else f"nova-stock-reservation-release:{reservation.id}"
    )
    release_id = str(uuid5(NAMESPACE_URL, release_key))
    existing_release = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == release_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
    ))
    if existing_release is not None:
        _assert_reservation_release_replay(
            db, company_id=company_id, item=item, reservation=reservation,
            release=existing_release, data=data,
        )
        on_hand = Decimal(str(balance.quantity)) if balance else Decimal("0")
        reserved_after = get_reserved_quantity(
            db, company_id, warehouse.id, reservation.item_id
        )
        return {
            "message": "Stock reservation release was already recorded",
            "reservation_id": reservation.id,
            "released_quantity": str(existing_release.quantity),
            "reserved_after": str(reserved_after),
            "available_after": str(on_hand - reserved_after),
            "movement_id": existing_release.id,
            "idempotent_replay": True,
        }

    active_rows = get_active_reservations(
        db, company_id, warehouse.id, reservation.item_id, reservation.bin_id
    )
    active = next(
        (row for row in active_rows if row["movement"].id == reservation.id),
        None,
    )
    remaining = active["remaining"] if active else Decimal("0")
    if remaining <= 0:
        raise HTTPException(409, "This reservation has already been fully released")
    release_quantity = data.quantity if data.quantity is not None else remaining
    if release_quantity > remaining:
        raise HTTPException(409, "Release quantity exceeds the reservation's remaining quantity")
    if item.tracking_mode == "lot":
        if data.serial_ids or (release_quantity < remaining and not data.lot_allocations):
            raise HTTPException(422, "A partial lot-tracked release requires explicit lot allocations")
        if data.lot_allocations and any(Decimal(str(x.quantity)) <= 0 for x in data.lot_allocations):
            raise HTTPException(422, "Every lot release allocation must be greater than zero")
        if len({x.lot_id for x in data.lot_allocations}) != len(data.lot_allocations):
            raise HTTPException(422, "A lot can appear only once in a release allocation")
        if data.lot_allocations and sum((Decimal(str(x.quantity)) for x in data.lot_allocations), Decimal("0")) != release_quantity:
            raise HTTPException(422, "Lot release allocations must equal the requested release quantity")
    elif item.tracking_mode == "serial":
        if data.lot_allocations or (release_quantity < remaining and not data.serial_ids):
            raise HTTPException(422, "A partial serial-tracked release requires explicit serial numbers")
        if data.serial_ids and Decimal(len(set(data.serial_ids))) != release_quantity:
            raise HTTPException(422, "Selected serial count must equal the requested release quantity")
        if len(set(data.serial_ids)) != len(data.serial_ids):
            raise HTTPException(422, "A serial number can appear only once in a release")
    elif data.lot_allocations or data.serial_ids:
        raise HTTPException(422, "Untracked reservations cannot include lot or serial allocations")
    release = InventoryMovement(
        id=release_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=reservation.item_id,
        bin_id=reservation.bin_id,
        movement_type="stock_reservation_release",
        quantity=release_quantity,
        reference_type="stock_reservation",
        reference_id=reservation.id,
        notes=data.notes,
        created_by=user.id,
    )
    db.add(release)
    db.flush()
    apply_reservation_release_tracking(
        db=db, company_id=company_id, item=item,
        reservation=reservation, release_movement=release,
        lot_allocations=data.lot_allocations or None,
        serial_ids=data.serial_ids or None,
    )
    try:
        db.commit()
        db.refresh(release)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Reservation release could not be saved")
    on_hand = Decimal(str(balance.quantity)) if balance else Decimal("0")
    reserved_after = get_reserved_quantity(
        db, company_id, warehouse.id, reservation.item_id
    )
    return {
        "message": "Stock reservation released successfully",
        "reservation_id": reservation.id,
        "released_quantity": str(release_quantity),
        "reserved_after": str(reserved_after),
        "available_after": str(on_hand - reserved_after),
        "movement_id": release.id,
        "idempotent_replay": False,
    }


@router.post(
    "/companies/{company_id}/inventory/reservations/{reservation_id}/fulfill",
    status_code=201,
)
def fulfill_inventory_reservation(
    company_id: str,
    reservation_id: str,
    data: StockReservationFulfill,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Convert one active reservation into an issue without releasing stock availability in between."""
    check_membership(db, company_id, user, WRITE_ROLES)
    reservation = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == reservation_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation",
    ).with_for_update())
    if reservation is None:
        raise HTTPException(404, "Stock reservation not found")
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == reservation.item_id,
        InventoryItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(409, "Reservation item is not valid for this company")
    warehouse = get_warehouse(db, company_id, reservation.warehouse_id, lock=True)
    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == reservation.bin_id,
    ).with_for_update())
    reference = data.reference.strip()
    if not reference:
        raise HTTPException(422, "An issue reference is required")
    issue_id = str(uuid5(
        NAMESPACE_URL,
        f"nova-stock-reservation-fulfillment:{reservation.id}",
    ))
    existing_issue = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == issue_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "issue",
    ))
    if existing_issue is not None:
        expected_prefix = f"Reference: {reference} | Fulfilled reservation:"
        if (
            not (existing_issue.notes or "").casefold().startswith(expected_prefix.casefold())
            or existing_issue.reference_type != "stock_issue"
            or existing_issue.reference_id != existing_issue.id
            or existing_issue.warehouse_id != reservation.warehouse_id
            or existing_issue.item_id != reservation.item_id
            or existing_issue.bin_id != reservation.bin_id
        ):
            raise HTTPException(409, "This reservation was already fulfilled with different issue details")
        _require_existing_cost_transaction(
            db, company_id=company_id, movement=existing_issue, movement_type="issue",
        )
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_issue,
        )
        replay_release_id = str(uuid5(
            NAMESPACE_URL, f"nova-stock-reservation-release:{reservation.id}",
        ))
        replay_release = db.scalar(select(InventoryMovement).where(
            InventoryMovement.id == replay_release_id,
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type == "stock_reservation_release",
        ))
        if (
            replay_release is None
            or replay_release.reference_type != "stock_reservation"
            or replay_release.reference_id != reservation.id
            or replay_release.warehouse_id != reservation.warehouse_id
            or replay_release.item_id != reservation.item_id
            or replay_release.bin_id != reservation.bin_id
            or Decimal(str(replay_release.quantity)) != Decimal(str(existing_issue.quantity))
        ):
            raise HTTPException(409, "The fulfilled reservation is missing its matching release movement")
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=replay_release,
        )
        _assert_reservation_release_replay(
            db, company_id=company_id, item=item, reservation=reservation,
            release=replay_release,
            data=StockReservationRelease(quantity=Decimal(str(existing_issue.quantity))),
        )
        issue_rows = list(db.scalars(select(InventoryMovementTracking).where(
            InventoryMovementTracking.company_id == company_id,
            InventoryMovementTracking.movement_id == existing_issue.id,
        )).all())
        release_rows = list(db.scalars(select(InventoryMovementTracking).where(
            InventoryMovementTracking.company_id == company_id,
            InventoryMovementTracking.movement_id == replay_release.id,
        )).all())
        issue_signature = (
            {row.lot_id: Decimal(str(row.quantity)) for row in issue_rows if row.lot_id},
            {row.serial_id for row in issue_rows if row.serial_id},
        )
        release_signature = (
            {row.lot_id: Decimal(str(row.quantity)) for row in release_rows if row.lot_id},
            {row.serial_id for row in release_rows if row.serial_id},
        )
        if issue_signature != release_signature:
            raise HTTPException(409, "Fulfillment issue and reservation release have different tracking allocations")
        return {
            "message": "Reservation was already fulfilled",
            "reservation_id": reservation.id,
            "movement_id": existing_issue.id,
            "quantity": str(existing_issue.quantity),
            "warehouse_id": warehouse.id,
            "item_id": item.id,
            "idempotent_replay": True,
        }
    release_id = str(uuid5(
        NAMESPACE_URL,
        f"nova-stock-reservation-release:{reservation.id}",
    ))
    existing_release = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == release_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
    ))
    if existing_release is not None:
        raise HTTPException(409, "This reservation has already been released and cannot be fulfilled")
    active_rows = get_active_reservations(
        db, company_id, warehouse.id, item.id, reservation.bin_id
    )
    active = next((row for row in active_rows if row["movement"].id == reservation.id), None)
    quantity = active["remaining"] if active else Decimal("0")
    if quantity <= 0:
        raise HTTPException(409, "This reservation has no remaining quantity to fulfill")
    on_hand = Decimal(str(balance.quantity)) if balance else Decimal("0")
    if on_hand < quantity:
        raise HTTPException(409, "On-hand stock is lower than the reserved quantity; reconcile stock before fulfillment")
    held = get_held_quantity(db, company_id, warehouse.id, item.id, reservation.bin_id)
    if quantity > on_hand - held:
        raise HTTPException(409, "Fulfillment is blocked by an active quality quarantine hold on this stock")
    original_allocations = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == reservation.id,
    ).with_for_update()).all())
    prior_release_ids = select(InventoryMovement.id).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_reservation_release",
        InventoryMovement.reference_id == reservation.id,
    )
    released_allocations = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id.in_(prior_release_ids),
    )).all())
    allocations = []
    if item.tracking_mode == "none":
        if original_allocations or released_allocations:
            raise HTTPException(409, "Untracked reservation unexpectedly contains tracking allocations")
    elif item.tracking_mode == "lot":
        original_by_lot = {}
        released_by_lot = {}
        for row in original_allocations:
            if not row.lot_id or row.serial_id:
                raise HTTPException(409, "Reservation contains invalid lot tracking allocations")
            original_by_lot[row.lot_id] = original_by_lot.get(row.lot_id, Decimal("0")) + Decimal(str(row.quantity))
        for row in released_allocations:
            if not row.lot_id or row.serial_id:
                raise HTTPException(409, "Prior releases contain invalid lot tracking allocations")
            released_by_lot[row.lot_id] = released_by_lot.get(row.lot_id, Decimal("0")) + Decimal(str(row.quantity))
        remaining_by_lot = {
            lot_id: amount - released_by_lot.get(lot_id, Decimal("0"))
            for lot_id, amount in original_by_lot.items()
        }
        if any(amount < 0 for amount in remaining_by_lot.values()):
            raise HTTPException(409, "Prior lot releases exceed the original reservation allocation")
        allocations = [
            SimpleNamespace(lot_id=lot_id, serial_id=None, quantity=amount)
            for lot_id, amount in remaining_by_lot.items() if amount > 0
        ]
        if not allocations or sum((Decimal(str(row.quantity)) for row in allocations), Decimal("0")) != quantity:
            raise HTTPException(409, "Reservation lot allocations do not reconcile to its remaining quantity")
        for allocation in allocations:
            lot = db.scalar(select(InventoryLot).where(
                InventoryLot.id == allocation.lot_id,
                InventoryLot.company_id == company_id,
                InventoryLot.item_id == item.id,
            ).with_for_update())
            if lot is None:
                raise HTTPException(409, "A reserved lot is no longer valid for this item")
            if lot.expiry_date and lot.expiry_date.date() < date.today():
                raise HTTPException(409, f"Expired lot '{lot.lot_number}' cannot be issued")
            lot_balance = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id,
                InventoryLotBalance.warehouse_id == warehouse.id,
                InventoryLotBalance.item_id == item.id,
                InventoryLotBalance.bin_id == reservation.bin_id,
                InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            amount = Decimal(str(allocation.quantity))
            if lot_balance is None or Decimal(str(lot_balance.quantity)) < amount:
                raise HTTPException(409, f"Lot '{lot.lot_number}' has insufficient physical balance")
            lot_balance.quantity = Decimal(str(lot_balance.quantity)) - amount
    elif item.tracking_mode == "serial":
        original_serials = {row.serial_id for row in original_allocations if row.serial_id}
        if len(original_serials) != len(original_allocations):
            raise HTTPException(409, "Reservation contains invalid serial tracking allocations")
        released_serials = {row.serial_id for row in released_allocations if row.serial_id}
        if len(released_serials) != len(released_allocations):
            raise HTTPException(409, "Prior releases contain invalid serial tracking allocations")
        remaining_serials = original_serials - released_serials
        allocations = [
            SimpleNamespace(lot_id=None, serial_id=serial_id, quantity=Decimal("1"))
            for serial_id in remaining_serials
        ]
        if quantity != quantity.to_integral_value() or len(allocations) != int(quantity):
            raise HTTPException(409, "Reservation serial allocations do not reconcile to its remaining quantity")
        serial_ids = [row.serial_id for row in allocations]
        serial_rows = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id,
            InventorySerial.item_id == item.id,
            InventorySerial.id.in_(serial_ids),
        ).with_for_update()).all())
        if len(serial_rows) != len(serial_ids):
            raise HTTPException(409, "A reserved serial number no longer exists")
        for serial in serial_rows:
            if (
                serial.status != "reserved"
                or serial.current_warehouse_id != warehouse.id
                or serial.current_bin_id != reservation.bin_id
            ):
                raise HTTPException(409, f"Serial '{serial.serial_number}' is no longer reserved at the original bin")
    elif item.tracking_mode not in ("none", "lot", "serial"):
        raise HTTPException(409, "Unsupported inventory tracking mode")

    issue = InventoryMovement(
        id=issue_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=reservation.bin_id,
        movement_type="issue",
        quantity=quantity,
        reference_type="stock_issue",
        reference_id=issue_id,
        notes=f"Reference: {reference} | Fulfilled reservation: {reservation.id}" + (
            f" | {data.notes.strip()}" if data.notes and data.notes.strip() else ""
        ),
        created_by=user.id,
    )
    release = InventoryMovement(
        id=release_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=reservation.bin_id,
        movement_type="stock_reservation_release",
        quantity=quantity,
        reference_type="stock_reservation",
        reference_id=reservation.id,
        notes=f"Fulfilled by issue {issue_id}",
        created_by=user.id,
    )
    db.add_all([issue, release])
    db.flush()
    if balance is not None:
        balance.quantity = on_hand - quantity
    for allocation in allocations:
        db.add(InventoryMovementTracking(
            company_id=company_id,
            movement_id=release.id,
            lot_id=allocation.lot_id,
            serial_id=allocation.serial_id,
            quantity=allocation.quantity,
        ))
        db.add(InventoryMovementTracking(
            company_id=company_id,
            movement_id=issue.id,
            lot_id=allocation.lot_id,
            serial_id=allocation.serial_id,
            quantity=allocation.quantity,
        ))
    if item.tracking_mode == "serial":
        for serial in serial_rows:
            serial.status = "issued"
            serial.current_warehouse_id = None
            serial.current_bin_id = None
            serial.last_movement_id = issue.id
    issue_cost(
        db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement=issue, quantity=quantity, user_id=user.id,
    )
    try:
        db.commit()
        db.refresh(issue)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Reservation fulfillment could not be posted")
    reserved_after = get_reserved_quantity(
        db, company_id, warehouse.id, item.id, reservation.bin_id
    )
    return {
        "message": "Reserved stock issued successfully",
        "reservation_id": reservation.id,
        "movement_id": issue.id,
        "release_movement_id": release.id,
        "warehouse_id": warehouse.id,
        "item_id": item.id,
        "quantity": str(quantity),
        "unit": item.unit,
        "balance_after": str(balance.quantity if balance else 0),
        "reserved_after": str(reserved_after),
        "idempotent_replay": False,
    }


@router.get(
    "/companies/{company_id}/inventory/returnable-issues",
)
def list_returnable_stock_issues(
    company_id: str,
    item_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    filters = [
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "issue",
    ]
    if item_id:
        filters.append(InventoryMovement.item_id == item_id)
    issues = list(db.scalars(
        select(InventoryMovement).where(*filters)
        .order_by(InventoryMovement.created_at.desc())
    ).all())
    returned_rows = db.execute(
        select(
            InventoryMovement.reference_id,
            func.coalesce(func.sum(InventoryMovement.quantity), 0),
        )
        .where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type == "stock_return",
            InventoryMovement.reference_type == "stock_issue",
        )
        .group_by(InventoryMovement.reference_id)
    ).all()
    returned_by_issue = {
        issue_id: Decimal(str(quantity or 0))
        for issue_id, quantity in returned_rows
        if issue_id
    }
    returnable_issues = [
        issue for issue in issues
        if Decimal(str(issue.quantity)) - returned_by_issue.get(issue.id, Decimal("0")) > 0
    ]
    item_ids = {row.item_id for row in returnable_issues}
    warehouse_ids = {row.warehouse_id for row in returnable_issues}
    items_by_id = {
        row.id: row for row in db.scalars(select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.id.in_(item_ids),
        )).all()
    } if item_ids else {}
    warehouses_by_id = {
        row.id: row for row in db.scalars(select(InventoryWarehouse).where(
            InventoryWarehouse.company_id == company_id,
            InventoryWarehouse.id.in_(warehouse_ids),
        )).all()
    } if warehouse_ids else {}

    result = []
    for issue in returnable_issues:
        returned = returned_by_issue.get(issue.id, Decimal("0"))
        issued = Decimal(str(issue.quantity))
        remaining = issued - returned
        item = items_by_id.get(issue.item_id)
        warehouse = warehouses_by_id.get(issue.warehouse_id)
        result.append({
            "issue_movement_id": issue.id,
            "item_id": issue.item_id,
            "item_name": item.name if item else issue.item_id,
            "sku": item.sku if item else "",
            "unit": item.unit if item else "",
            "original_warehouse_id": issue.warehouse_id,
            "original_warehouse_name": warehouse.name if warehouse else issue.warehouse_id,
            "original_bin_id": issue.bin_id,
            "issued_quantity": str(issued),
            "returned_quantity": str(returned),
            "remaining_quantity": str(remaining),
            "issued_at": issue.created_at,
            "issue_reference": (
                (issue.notes or "").split("Reference: ", 1)[1].split(" | ", 1)[0]
                if "Reference: " in (issue.notes or "")
                else issue.reference_id
            ),
            "notes": issue.notes,
        })
    return result


@router.post(
    "/companies/{company_id}/inventory/returns",
    status_code=201,
)
def return_issued_inventory_stock(
    company_id: str,
    data: StockReturnCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)
    issue = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == data.issue_movement_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "issue",
    ).with_for_update())
    if issue is None:
        raise HTTPException(404, "Original stock issue was not found in this company")
    item = db.scalar(select(InventoryItem).where(
        InventoryItem.id == issue.item_id,
        InventoryItem.company_id == company_id,
    ))
    if item is None:
        raise HTTPException(409, "Original issue item is not valid for this company")
    reference = data.reference.strip()
    if not reference:
        raise HTTPException(422, "Return reference is required")
    quantity = Decimal(str(data.quantity))
    return_id = str(uuid5(
        NAMESPACE_URL,
        f"nova-stock-return:{company_id}:{issue.id}:{reference.casefold()}",
    ))
    existing_return = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == return_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_return",
    ))
    if existing_return is not None:
        if (
            Decimal(str(existing_return.quantity)) != quantity
            or existing_return.warehouse_id != data.warehouse_id
            or existing_return.item_id != issue.item_id
            or existing_return.reference_type != "stock_issue"
            or existing_return.reference_id != issue.id
            or (data.bin_id is not None and existing_return.bin_id != data.bin_id)
        ):
            raise HTTPException(
                409,
                "This return reference was already used with different quantity, item, or destination details",
            )
        _require_existing_cost_transaction(
            db, company_id=company_id, movement=existing_return,
            movement_type="stock_return", reference_movement_id=issue.id,
        )
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_return,
        )
        _assert_replay_tracking_matches_request(
            db, company_id=company_id, item=item, movement=existing_return,
            lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
        )
        previous_warehouse = db.scalar(select(InventoryWarehouse).where(
            InventoryWarehouse.id == existing_return.warehouse_id,
            InventoryWarehouse.company_id == company_id,
        ))
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == existing_return.warehouse_id,
            InventoryBalance.item_id == issue.item_id,
            InventoryBalance.bin_id == existing_return.bin_id,
        ))
        return {
            "message": "Stock return was already recorded",
            "return_id": return_id,
            "issue_movement_id": issue.id,
            "warehouse_id": existing_return.warehouse_id,
            "warehouse_name": previous_warehouse.name if previous_warehouse else existing_return.warehouse_id,
            "item_id": item.id,
            "quantity": str(quantity),
            "balance_after": str(balance.quantity if balance else 0),
            "idempotent_replay": True,
        }

    warehouse = get_warehouse(db, company_id, data.warehouse_id, lock=True)
    bin_record = resolve_inventory_bin(db, company_id, warehouse.id, data.bin_id)
    if existing_return is not None and existing_return.bin_id != bin_record.id:
        raise HTTPException(409, "This return reference was already used with a different destination bin")

    returned_before = db.scalar(select(
        func.coalesce(func.sum(InventoryMovement.quantity), 0)
    ).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "stock_return",
        InventoryMovement.reference_type == "stock_issue",
        InventoryMovement.reference_id == issue.id,
    ))
    returned_before = Decimal(str(returned_before or 0))
    issued_quantity = Decimal(str(issue.quantity))
    remaining = issued_quantity - returned_before
    if quantity > remaining:
        raise HTTPException(
            409,
            f"Return quantity exceeds the unreturned issued quantity: {remaining} {item.unit}",
        )

    balance = db.scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == company_id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == bin_record.id,
    ).with_for_update())
    if balance is None:
        balance = InventoryBalance(
            company_id=company_id,
            warehouse_id=warehouse.id,
            item_id=item.id,
            bin_id=bin_record.id,
            quantity=Decimal("0"),
        )
        db.add(balance)
        db.flush()
    balance.quantity = Decimal(str(balance.quantity)) + quantity

    movement = InventoryMovement(
        id=return_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_record.id,
        movement_type="stock_return",
        quantity=quantity,
        reference_type="stock_issue",
        reference_id=issue.id,
        notes=reference + ((" | " + data.notes.strip()) if data.notes and data.notes.strip() else ""),
        created_by=user.id,
    )
    db.add(movement)
    db.flush()
    apply_return_tracking(
        db=db, company_id=company_id, item=item, issue_movement_id=issue.id,
        warehouse_id=warehouse.id, bin_id=bin_record.id, quantity=quantity,
        movement=movement, lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
    )
    return_cost(
        db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement=movement, issue_movement_id=issue.id, quantity=quantity, user_id=user.id,
    )
    try:
        db.commit()
        db.refresh(movement)
        db.refresh(balance)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Stock return could not be posted")
    return {
        "message": "Stock return posted successfully",
        "return_id": return_id,
        "movement_id": movement.id,
        "issue_movement_id": issue.id,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "item_id": item.id,
        "item_name": item.name,
        "quantity": str(quantity),
        "unit": item.unit,
        "remaining_returnable_quantity": str(remaining - quantity),
        "balance_after": str(balance.quantity),
        "idempotent_replay": False,
    }


@router.post(
    "/companies/{company_id}/inventory/opening-balances",
    status_code=201,
)
def create_inventory_opening_balance(
    company_id: str,
    data: OpeningBalanceCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Opening stock changes the accounting basis of inventory and is restricted
    # to company administrators and procurement managers.
    check_membership(db, company_id, user, ("company_admin", "procurement_manager"))

    warehouse = get_warehouse(db, company_id, data.warehouse_id, lock=True)
    bin_record = resolve_inventory_bin(db, company_id, warehouse.id, data.bin_id)
    item = db.scalar(
        select(InventoryItem).where(
            InventoryItem.id == data.item_id,
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        )
    )
    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")

    reference = data.reference.strip()
    if not reference:
        raise HTTPException(422, "Opening-balance reference is required")
    idempotency_id = str(uuid5(
        NAMESPACE_URL,
        f"nova-inventory-opening:{company_id}:{warehouse.id}:{item.id}:{reference.casefold()}",
    ))

    previous_request = db.scalar(
        select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse.id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.movement_type == "opening_balance",
            InventoryMovement.reference_id == idempotency_id,
        )
    )
    if previous_request is not None:
        if (
            Decimal(str(previous_request.quantity)) != Decimal(str(data.quantity))
            or (data.bin_id is not None and previous_request.bin_id != data.bin_id)
            or previous_request.reference_type != "opening_balance"
            or previous_request.reference_id != idempotency_id
        ):
            raise HTTPException(409, "This opening-balance reference was already used with different movement details")
        previous_cost = _require_existing_cost_transaction(
            db, company_id=company_id, movement=previous_request,
            movement_type="opening_balance",
        )
        if Decimal(str(previous_cost.unit_cost)) != Decimal(str(data.unit_cost)):
            raise HTTPException(409, "This opening-balance reference was already used with a different unit cost")
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=previous_request,
        )
        _assert_opening_replay_tracking(
            db, company_id=company_id, item=item, movement=previous_request,
            lot_allocations=data.lot_allocations, serial_numbers=data.serial_numbers,
        )
        current_balance = db.scalar(
            select(InventoryBalance).where(
                InventoryBalance.company_id == company_id,
                InventoryBalance.warehouse_id == warehouse.id,
                InventoryBalance.item_id == item.id,
                InventoryBalance.bin_id == previous_request.bin_id,
            )
        )
        return {
            "message": "Opening balance was already recorded",
            "movement_id": previous_request.id,
            "reference_id": idempotency_id,
            "warehouse_id": warehouse.id,
            "item_id": item.id,
            "quantity": str(previous_request.quantity),
            "unit": item.unit,
            "balance_after": str(current_balance.quantity if current_balance else 0),
            "idempotent_replay": True,
        }

    existing_opening = db.scalar(
        select(InventoryMovement.id).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse.id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.movement_type == "opening_balance",
        ).limit(1)
    )
    if existing_opening:
        raise HTTPException(409, "An opening balance has already been recorded for this item and warehouse")

    any_movement = db.scalar(
        select(InventoryMovement.id).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse.id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.bin_id == bin_record.id,
        ).limit(1)
    )
    if any_movement:
        raise HTTPException(409, "Opening balance is only allowed before the first stock movement")

    balance = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == bin_record.id,
        )
        .with_for_update()
    )
    if balance is not None and Decimal(str(balance.quantity)) != 0:
        raise HTTPException(409, "A non-zero stock balance already exists")

    if balance is None:
        balance = InventoryBalance(
            company_id=company_id,
            warehouse_id=warehouse.id,
            item_id=item.id,
            bin_id=bin_record.id,
            quantity=Decimal("0"),
        )
        db.add(balance)
        db.flush()

    quantity = Decimal(str(data.quantity))
    balance.quantity = quantity
    movement = InventoryMovement(
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_record.id,
        movement_type="opening_balance",
        quantity=quantity,
        reference_type="opening_balance",
        reference_id=idempotency_id,
        notes="Opening balance reference: " + reference + (
            " | " + data.notes.strip() if data.notes and data.notes.strip() else ""
        ),
        created_by=user.id,
    )
    db.add(movement)
    db.flush()
    apply_receipt_tracking(
        db=db, company_id=company_id, item=item, warehouse_id=warehouse.id,
        bin_id=bin_record.id, quantity=quantity, movement=movement,
        lot_allocations=data.lot_allocations, serial_numbers=data.serial_numbers,
        created_by=user.id,
    )
    receive_cost(
        db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement=movement, quantity=quantity, unit_price=data.unit_cost,
        purchase_currency=_company_currency(db, company_id),
        exchange_rate=None, user_id=user.id, movement_type="opening_balance",
    )

    try:
        db.commit()
        db.refresh(movement)
        db.refresh(balance)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Opening balance could not be posted due to a concurrent stock change")

    return {
        "message": "Inventory opening balance posted successfully",
        "movement_id": movement.id,
        "reference_id": idempotency_id,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "item_id": item.id,
        "item_name": item.name,
        "quantity": str(quantity),
        "unit": item.unit,
        "balance_after": str(balance.quantity),
        "idempotent_replay": False,
    }


@router.post(
    "/companies/{company_id}/inventory/issues",
    status_code=201,
)
def issue_inventory_stock(
    company_id: str,
    data: StockIssueCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)

    warehouse = get_warehouse(
        db, company_id, data.warehouse_id, lock=True
    )
    bin_record = resolve_inventory_bin(db, company_id, warehouse.id, data.bin_id)

    item = db.scalar(
        select(InventoryItem).where(
            InventoryItem.id == data.item_id,
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        )
    )

    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")

    balance = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == bin_record.id,
        )
        .with_for_update()
    )

    on_hand = (
        Decimal(str(balance.quantity))
        if balance is not None
        else Decimal("0")
    )
    reserved = get_reserved_quantity(db, company_id, warehouse.id, item.id, bin_record.id)
    # Quality quarantine holds are unavailable (batch 6).
    held = get_held_quantity(db, company_id, warehouse.id, item.id, bin_record.id)
    available = on_hand - reserved - held

    quantity = Decimal(str(data.quantity))
    reference = data.reference.strip() if data.reference and data.reference.strip() else None
    issue_id = (
        str(uuid5(NAMESPACE_URL, f"nova-stock-issue:{company_id}:{warehouse.id}:{item.id}:{reference.casefold()}"))
        if reference else make_id()
    )
    existing_issue = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == issue_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "issue",
    )) if reference else None
    if existing_issue is not None:
        if (
            Decimal(str(existing_issue.quantity)) != quantity
            or existing_issue.warehouse_id != warehouse.id
            or existing_issue.item_id != item.id
            or existing_issue.reference_type != "stock_issue"
            or existing_issue.reference_id != existing_issue.id
            or (data.bin_id is not None and existing_issue.bin_id != data.bin_id)
        ):
            raise HTTPException(409, "This issue reference was already used with different stock movement details")
        _require_existing_cost_transaction(
            db, company_id=company_id, movement=existing_issue, movement_type="issue",
        )
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_issue,
        )
        _assert_replay_tracking_matches_request(
            db, company_id=company_id, item=item, movement=existing_issue,
            lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
        )
        replay_balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == existing_issue.bin_id,
        ))
        return {
            "message": "Stock issue was already posted",
            "movement_id": existing_issue.id,
            "reference_id": existing_issue.reference_id,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "item_id": item.id,
            "item_name": item.name,
            "quantity": str(quantity),
            "unit": item.unit,
            "balance_after": str(replay_balance.quantity if replay_balance else 0),
            "idempotent_replay": True,
        }

    if quantity > available:
        raise HTTPException(
            409,
            f"Insufficient available stock. On hand: {on_hand}, reserved: {reserved}, available: {available} {item.unit}",
        )

    if balance is None:
        raise HTTPException(409, "No stock balance exists for this item")

    # Issue only the requested quantity; keep outstanding reservations
    # intact so available stock remains on_hand minus reserved.
    balance.quantity = on_hand - quantity

    reference_id = issue_id

    movement = InventoryMovement(
        id=issue_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_record.id,
        movement_type="issue",
        quantity=quantity,
        reference_type="stock_issue",
        reference_id=reference_id,
        notes=(
            (f"Reference: {reference}" if reference else "")
            + ((" | " + data.notes.strip()) if data.notes and data.notes.strip() else "")
        ) or None,
        created_by=user.id,
    )

    db.add(movement)
    db.flush()
    apply_issue_tracking(
        db=db, company_id=company_id, item=item, warehouse_id=warehouse.id,
        bin_id=bin_record.id, quantity=quantity, movement=movement,
        lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
    )
    issue_cost(
        db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
        movement=movement, quantity=quantity, user_id=user.id,
    )

    try:
        db.commit()
        db.refresh(movement)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Stock issue could not be posted")

    return {
        "message": "Stock issue posted successfully",
        "movement_id": movement.id,
        "reference_id": reference_id,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "item_id": item.id,
        "item_name": item.name,
        "quantity": str(quantity),
        "unit": item.unit,
        "balance_after": str(balance.quantity),
        "idempotent_replay": False,
    }


@router.post(
    "/companies/{company_id}/inventory/transfers",
    status_code=201,
)
def transfer_inventory_stock(
    company_id: str,
    data: StockTransferCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_membership(db, company_id, user, WRITE_ROLES)

    if data.source_warehouse_id == data.destination_warehouse_id:
        raise HTTPException(
            422,
            "Source and destination warehouses must be different",
        )

    # Lock both warehouses in a stable order.
    warehouse_ids = sorted([
        data.source_warehouse_id,
        data.destination_warehouse_id,
    ])

    locked_warehouses = {}

    for warehouse_id in warehouse_ids:
        locked_warehouses[warehouse_id] = get_warehouse(
            db,
            company_id,
            warehouse_id,
            lock=True,
        )

    source = locked_warehouses[data.source_warehouse_id]
    destination = locked_warehouses[data.destination_warehouse_id]
    source_bin = resolve_inventory_bin(db, company_id, source.id, data.source_bin_id)
    destination_bin = resolve_inventory_bin(db, company_id, destination.id, data.destination_bin_id)

    item = db.scalar(
        select(InventoryItem).where(
            InventoryItem.id == data.item_id,
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        )
    )

    if item is None:
        raise HTTPException(404, "Inventory item not found or inactive")

    balances = {}

    # Lock existing balances in a stable order.
    for warehouse_id in sorted([source.id, destination.id]):
        balances[warehouse_id] = db.scalar(
            select(InventoryBalance)
            .where(
                InventoryBalance.company_id == company_id,
                InventoryBalance.warehouse_id == warehouse_id,
                InventoryBalance.item_id == item.id,
                InventoryBalance.bin_id == (source_bin.id if warehouse_id == source.id else destination_bin.id),
            )
            .with_for_update()
        )

    source_balance = balances[source.id]
    destination_balance = balances[destination.id]
    quantity = Decimal(str(data.quantity))
    reference = data.reference.strip() if data.reference and data.reference.strip() else None
    transfer_id = (
        str(uuid5(NAMESPACE_URL, f"nova-stock-transfer:{company_id}:{source.id}:{destination.id}:{item.id}:{reference.casefold()}"))
        if reference else make_id()
    )
    existing_outgoing = db.scalar(select(InventoryMovement).where(
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type == "transfer_out",
        InventoryMovement.reference_type == "stock_transfer",
        InventoryMovement.reference_id == transfer_id,
    )) if reference else None
    if existing_outgoing is not None:
        existing_incoming = db.scalar(select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type == "transfer_in",
            InventoryMovement.reference_type == "stock_transfer",
            InventoryMovement.reference_id == transfer_id,
        ))
        if (
            Decimal(str(existing_outgoing.quantity)) != quantity
            or existing_outgoing.warehouse_id != source.id
            or existing_outgoing.item_id != item.id
            or existing_outgoing.reference_type != "stock_transfer"
            or existing_outgoing.reference_id != transfer_id
            or (data.source_bin_id is not None and existing_outgoing.bin_id != source_bin.id)
            or existing_incoming is None
            or existing_incoming.warehouse_id != destination.id
            or existing_incoming.item_id != item.id
            or existing_incoming.reference_type != "stock_transfer"
            or existing_incoming.reference_id != transfer_id
            or (data.destination_bin_id is not None and existing_incoming.bin_id != destination_bin.id)
            or Decimal(str(existing_incoming.quantity)) != quantity
        ):
            raise HTTPException(409, "This transfer reference conflicts with an existing transfer")
        source_cost = _require_existing_cost_transaction(
            db, company_id=company_id, movement=existing_outgoing, movement_type="transfer_out",
        )
        destination_cost = _require_existing_cost_transaction(
            db, company_id=company_id, movement=existing_incoming,
            movement_type="transfer_in", reference_movement_id=existing_outgoing.id,
        )
        if (
            source_cost.currency != destination_cost.currency
            or Decimal(str(source_cost.total_cost)) != Decimal(str(destination_cost.total_cost))
        ):
            raise HTTPException(409, "The existing transfer has mismatched source and destination valuation records")
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_outgoing,
        )
        _assert_existing_tracking_history(
            db, company_id=company_id, item=item, movement=existing_incoming,
        )
        _assert_replay_tracking_matches_request(
            db, company_id=company_id, item=item, movement=existing_outgoing,
            lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
        )
        _assert_replay_tracking_matches_request(
            db, company_id=company_id, item=item, movement=existing_incoming,
            lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
        )
        replay_source_balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == source.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == existing_outgoing.bin_id,
        ))
        replay_destination_balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == destination.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == existing_incoming.bin_id,
        ))
        return {
            "message": "Stock transfer was already posted",
            "transfer_id": transfer_id,
            "item_id": item.id,
            "item_name": item.name,
            "quantity": str(quantity),
            "unit": item.unit,
            "source_warehouse_id": source.id,
            "source_warehouse_name": source.name,
            "source_balance_after": str(replay_source_balance.quantity if replay_source_balance else 0),
            "destination_warehouse_id": destination.id,
            "destination_warehouse_name": destination.name,
            "destination_balance_after": str(replay_destination_balance.quantity if replay_destination_balance else 0),
            "outgoing_movement_id": existing_outgoing.id,
            "incoming_movement_id": existing_incoming.id,
            "idempotent_replay": True,
        }

    if source_balance is None:
        raise HTTPException(
            409,
            "No stock balance exists in the source warehouse",
        )

    source_quantity = Decimal(str(source_balance.quantity))
    reserved_quantity = get_reserved_quantity(
        db, company_id, source.id, item.id, source_bin.id
    )
    held_quantity = get_held_quantity(
        db, company_id, source.id, item.id, source_bin.id)
    available_quantity = source_quantity - reserved_quantity - held_quantity

    if quantity > available_quantity:
        raise HTTPException(
            409,
            f"Insufficient available stock in source warehouse. "
            f"On hand: {source_quantity}, reserved: {reserved_quantity}, "
            f"available: {available_quantity} {item.unit}",
        )

    if destination_balance is None:
        destination_balance = InventoryBalance(
            company_id=company_id,
            warehouse_id=destination.id,
            item_id=item.id,
            bin_id=destination_bin.id,
            quantity=Decimal("0"),
        )
        db.add(destination_balance)
        db.flush()

    source_balance.quantity = source_quantity - quantity

    destination_balance.quantity = (
        Decimal(str(destination_balance.quantity)) + quantity
    )

    movement_notes = (
        (f"Reference: {reference}" if reference else "")
        + ((" | " + data.notes.strip()) if data.notes and data.notes.strip() else "")
    ) or None

    # One linked outgoing movement.
    outgoing = InventoryMovement(
        company_id=company_id,
        warehouse_id=source.id,
        item_id=item.id,
        bin_id=source_bin.id,
        movement_type="transfer_out",
        quantity=quantity,
        reference_type="stock_transfer",
        reference_id=transfer_id,
        notes=movement_notes,
        created_by=user.id,
    )

    # One linked incoming movement.
    incoming = InventoryMovement(
        company_id=company_id,
        warehouse_id=destination.id,
        item_id=item.id,
        bin_id=destination_bin.id,
        movement_type="transfer_in",
        quantity=quantity,
        reference_type="stock_transfer",
        reference_id=transfer_id,
        notes=movement_notes,
        created_by=user.id,
    )

    db.add_all([outgoing, incoming])
    db.flush()
    apply_transfer_tracking(
        db=db, company_id=company_id, item=item,
        source_warehouse_id=source.id, source_bin_id=source_bin.id,
        destination_warehouse_id=destination.id, destination_bin_id=destination_bin.id,
        quantity=quantity, outgoing=outgoing, incoming=incoming,
        lot_allocations=data.lot_allocations, serial_ids=data.serial_ids,
    )
    transfer_cost(
        db, company_id=company_id, source_warehouse_id=source.id,
        destination_warehouse_id=destination.id, item_id=item.id,
        outgoing=outgoing, incoming=incoming, quantity=quantity, user_id=user.id,
    )

    try:
        db.commit()
        db.refresh(outgoing)
        db.refresh(incoming)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Stock transfer could not be posted",
        )

    return {
        "message": "Stock transfer posted successfully",
        "transfer_id": transfer_id,
        "item_id": item.id,
        "item_name": item.name,
        "quantity": str(quantity),
        "unit": item.unit,
        "source_warehouse_id": source.id,
        "source_warehouse_name": source.name,
        "source_balance_after": str(source_balance.quantity),
        "destination_warehouse_id": destination.id,
        "destination_warehouse_name": destination.name,
        "destination_balance_after": str(destination_balance.quantity),
        "outgoing_movement_id": outgoing.id,
        "incoming_movement_id": incoming.id,
        "idempotent_replay": False,
    }
