"""Lot, batch and serial tracking APIs and posting helpers."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import get_current_user
from app.procurement.inventory import router, check_membership
from app.procurement.inventory_models import (
    InventoryItem, InventoryLot, InventoryLotBalance, InventorySerial,
    InventoryMovement, InventoryMovementTracking,
)


class TrackingLotAllocationInput(BaseModel):
    lot_id: str
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class InventoryLotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    item_id: str
    lot_number: str
    manufacture_date: datetime | None
    expiry_date: datetime | None
    created_at: datetime


class InventorySerialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    company_id: str
    item_id: str
    serial_number: str
    lot_id: str | None
    current_warehouse_id: str | None
    current_bin_id: str | None
    status: str
    last_movement_id: str | None
    created_at: datetime


def _naive(value):
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo else value


def _tracking_error(message: str):
    raise HTTPException(status_code=409, detail=message)


def apply_receipt_tracking(
    *, db: Session, company_id: str, item: InventoryItem,
    warehouse_id: str, bin_id: str, quantity: Decimal,
    movement: InventoryMovement, lot_allocations, serial_numbers, created_by: int,
):
    """Apply tracked receipt allocations atomically with the aggregate receipt."""
    lots = list(lot_allocations or [])
    serials = [str(value).strip().upper() for value in (serial_numbers or [])]
    if item.tracking_mode == "none":
        if lots or serials:
            raise HTTPException(422, "This item does not use lot or serial tracking")
        return
    if item.tracking_mode == "lot":
        if serials or not lots:
            raise HTTPException(422, "A lot-tracked item requires lot allocations only")
        if any(Decimal(str(x.quantity)) <= 0 for x in lots):
            raise HTTPException(422, "Every lot allocation quantity must be greater than zero")
        if sum((Decimal(str(x.quantity)) for x in lots), Decimal("0")) != quantity:
            raise HTTPException(422, "Lot allocation quantities must equal the received quantity")
        seen = set()
        for allocation in lots:
            number = allocation.lot_number.strip().upper()
            key = number.casefold()
            if not number or key in seen:
                raise HTTPException(422, "Lot numbers must be non-empty and unique within the receipt line")
            seen.add(key)
            manufacture = _naive(allocation.manufacture_date)
            expiry = _naive(allocation.expiry_date)
            if manufacture and expiry and expiry < manufacture:
                raise HTTPException(422, "Lot expiry date cannot be earlier than its manufacture date")
            lot = db.scalar(select(InventoryLot).where(
                InventoryLot.company_id == company_id,
                InventoryLot.item_id == item.id,
                func.lower(InventoryLot.lot_number) == key,
            ).with_for_update())
            if lot is None:
                lot = InventoryLot(
                    id=str(uuid4()), company_id=company_id, item_id=item.id,
                    lot_number=number, manufacture_date=manufacture,
                    expiry_date=expiry, created_by=created_by,
                )
                db.add(lot)
                db.flush()
            elif (manufacture and lot.manufacture_date and lot.manufacture_date != manufacture) or (expiry and lot.expiry_date and lot.expiry_date != expiry):
                _tracking_error("The lot number already exists with different date details")
            else:
                if manufacture and lot.manufacture_date is None:
                    lot.manufacture_date = manufacture
                if expiry and lot.expiry_date is None:
                    lot.expiry_date = expiry
            lot_balance = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id,
                InventoryLotBalance.warehouse_id == warehouse_id,
                InventoryLotBalance.item_id == item.id,
                InventoryLotBalance.bin_id == bin_id,
                InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            if lot_balance is None:
                lot_balance = InventoryLotBalance(
                    company_id=company_id, warehouse_id=warehouse_id,
                    item_id=item.id, bin_id=bin_id, lot_id=lot.id,
                    quantity=Decimal("0"),
                )
                db.add(lot_balance)
                db.flush()
            lot_balance.quantity = Decimal(str(lot_balance.quantity)) + Decimal(str(allocation.quantity))
            db.add(InventoryMovementTracking(
                company_id=company_id, item_id=item.id, movement_id=movement.id,
                lot_id=lot.id, quantity=Decimal(str(allocation.quantity)),
            ))
        return
    if item.tracking_mode == "serial":
        if lots or not serials:
            raise HTTPException(422, "A serial-tracked item requires serial numbers only")
        if quantity != quantity.to_integral_value() or len(serials) != int(quantity):
            raise HTTPException(422, "Serial-tracked receipts require one unique serial number per unit")
        if any(not value for value in serials) or len({v.casefold() for v in serials}) != len(serials):
            raise HTTPException(422, "Serial numbers must be non-empty and unique")
        for number in serials:
            duplicate = db.scalar(select(InventorySerial.id).where(
                InventorySerial.company_id == company_id,
                InventorySerial.item_id == item.id,
                func.lower(InventorySerial.serial_number) == number.casefold(),
            ).with_for_update())
            if duplicate:
                _tracking_error(f"Serial number '{number}' has already been received for this item")
            serial = InventorySerial(
                company_id=company_id, item_id=item.id, serial_number=number,
                current_warehouse_id=warehouse_id, current_bin_id=bin_id,
                status="in_stock", last_movement_id=movement.id, created_by=created_by,
            )
            db.add(serial)
            db.flush()
            db.add(InventoryMovementTracking(
                company_id=company_id, item_id=item.id, movement_id=movement.id,
                serial_id=serial.id, quantity=Decimal("1"),
            ))
        return
    raise HTTPException(409, "Unsupported inventory tracking mode")


@router.get("/companies/{company_id}/inventory/lots", response_model=list[InventoryLotOut])
def list_inventory_lots(
    company_id: str, item_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    stmt = select(InventoryLot).where(InventoryLot.company_id == company_id)
    if item_id:
        stmt = stmt.where(InventoryLot.item_id == item_id)
    return list(db.scalars(stmt.order_by(InventoryLot.item_id, InventoryLot.lot_number)).all())


@router.get("/companies/{company_id}/inventory/lot-balances")
def list_inventory_lot_balances(
    company_id: str, warehouse_id: str | None = None, item_id: str | None = None,
    include_expired: bool = True,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    stmt = select(InventoryLotBalance, InventoryLot).join(
        InventoryLot, InventoryLot.id == InventoryLotBalance.lot_id
    ).where(InventoryLotBalance.company_id == company_id, InventoryLotBalance.quantity > 0)
    if warehouse_id:
        stmt = stmt.where(InventoryLotBalance.warehouse_id == warehouse_id)
    if item_id:
        stmt = stmt.where(InventoryLotBalance.item_id == item_id)
    if not include_expired:
        stmt = stmt.where((InventoryLot.expiry_date.is_(None)) | (InventoryLot.expiry_date >= datetime.now()))
    rows = db.execute(stmt.order_by(InventoryLot.expiry_date.asc().nullslast(), InventoryLot.lot_number)).all()
    return [{
        "id": balance.id, "company_id": balance.company_id,
        "warehouse_id": balance.warehouse_id, "item_id": balance.item_id,
        "bin_id": balance.bin_id, "lot_id": lot.id, "lot_number": lot.lot_number,
        "manufacture_date": lot.manufacture_date, "expiry_date": lot.expiry_date,
        "quantity": balance.quantity,
    } for balance, lot in rows]


@router.get("/companies/{company_id}/inventory/serials", response_model=list[InventorySerialOut])
def list_inventory_serials(
    company_id: str, item_id: str | None = None, warehouse_id: str | None = None,
    status: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    stmt = select(InventorySerial).where(InventorySerial.company_id == company_id)
    if item_id:
        stmt = stmt.where(InventorySerial.item_id == item_id)
    if warehouse_id:
        stmt = stmt.where(InventorySerial.current_warehouse_id == warehouse_id)
    if status:
        if status not in {"in_stock", "reserved", "issued", "returned", "missing"}:
            raise HTTPException(422, "Invalid serial status filter")
        stmt = stmt.where(InventorySerial.status == status)
    return list(db.scalars(stmt.order_by(InventorySerial.item_id, InventorySerial.serial_number)).all())


@router.get("/companies/{company_id}/inventory/tracking-history")
def list_inventory_tracking_history(
    company_id: str, lot_id: str | None = None, serial_id: str | None = None,
    item_id: str | None = None,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    check_membership(db, company_id, user)
    stmt = select(InventoryMovementTracking, InventoryMovement).join(
        InventoryMovement,
        (InventoryMovement.id == InventoryMovementTracking.movement_id)
        & (InventoryMovement.company_id == InventoryMovementTracking.company_id),
    ).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovement.company_id == company_id,
    )
    if lot_id:
        stmt = stmt.where(InventoryMovementTracking.lot_id == lot_id)
    if serial_id:
        stmt = stmt.where(InventoryMovementTracking.serial_id == serial_id)
    if item_id:
        stmt = stmt.where(InventoryMovement.item_id == item_id)
    rows = db.execute(stmt.order_by(InventoryMovement.created_at.desc()).limit(500)).all()
    return [{
        "tracking_id": allocation.id, "movement_id": movement.id,
        "movement_type": movement.movement_type, "item_id": movement.item_id,
        "warehouse_id": movement.warehouse_id, "bin_id": movement.bin_id,
        "lot_id": allocation.lot_id, "serial_id": allocation.serial_id,
        "quantity": allocation.quantity, "reference_type": movement.reference_type,
        "reference_id": movement.reference_id, "notes": movement.notes,
        "created_at": movement.created_at,
    } for allocation, movement in rows]



def _validated_lot_allocations(db, company_id, item, warehouse_id, bin_id, quantity, allocations):
    rows = list(allocations or [])
    if not rows or any(Decimal(str(x.quantity)) <= 0 for x in rows):
        raise HTTPException(422, "Every lot allocation quantity must be greater than zero")
    if sum((Decimal(str(x.quantity)) for x in rows), Decimal("0")) != quantity:
        raise HTTPException(422, "Lot allocations must add up exactly to the stock movement quantity")
    seen = set()
    for allocation in rows:
        if allocation.lot_id in seen:
            raise HTTPException(422, "A lot may appear only once in one movement")
        seen.add(allocation.lot_id)
        lot = db.scalar(select(InventoryLot).where(
            InventoryLot.id == allocation.lot_id, InventoryLot.company_id == company_id,
            InventoryLot.item_id == item.id,
        ).with_for_update())
        if lot is None: raise HTTPException(404, "Lot not found for this item and company")
        if lot.expiry_date and lot.expiry_date.date() < datetime.now().date():
            raise HTTPException(409, f"Expired lot '{lot.lot_number}' cannot be issued or transferred")
        balance = db.scalar(select(InventoryLotBalance).where(
            InventoryLotBalance.company_id == company_id, InventoryLotBalance.warehouse_id == warehouse_id,
            InventoryLotBalance.item_id == item.id, InventoryLotBalance.bin_id == bin_id,
            InventoryLotBalance.lot_id == lot.id,
        ).with_for_update())
        amount = Decimal(str(allocation.quantity))
        if balance is None:
            raise HTTPException(409, f"No stock balance exists for lot '{lot.lot_number}' at the selected bin")
        reservation_ids = select(InventoryMovement.id).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse_id,
            InventoryMovement.bin_id == bin_id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.movement_type == "stock_reservation",
        )
        reserved = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
            InventoryMovement,
            (InventoryMovement.id == InventoryMovementTracking.movement_id)
            & (InventoryMovement.company_id == InventoryMovementTracking.company_id),
        ).where(
            InventoryMovementTracking.company_id == company_id,
            InventoryMovementTracking.lot_id == lot.id,
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse_id,
            InventoryMovement.bin_id == bin_id,
            InventoryMovement.movement_type == "stock_reservation",
        ))
        released = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
            InventoryMovement,
            (InventoryMovement.id == InventoryMovementTracking.movement_id)
            & (InventoryMovement.company_id == InventoryMovementTracking.company_id),
        ).where(
            InventoryMovementTracking.company_id == company_id,
            InventoryMovementTracking.lot_id == lot.id,
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse_id,
            InventoryMovement.bin_id == bin_id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.movement_type == "stock_reservation_release",
            InventoryMovement.reference_id.in_(reservation_ids),
        ))
        available = Decimal(str(balance.quantity)) - Decimal(str(reserved or 0)) + Decimal(str(released or 0))
        if available < amount:
            raise HTTPException(409, f"Insufficient unreserved quantity in lot '{lot.lot_number}' at the selected bin")
        yield lot, balance, amount


def apply_issue_tracking(*, db, company_id, item, warehouse_id, bin_id, quantity, movement, lot_allocations, serial_ids):
    lots, serials = list(lot_allocations or []), list(serial_ids or [])
    if item.tracking_mode == "none":
        if lots or serials: raise HTTPException(422, "This item does not use lot or serial tracking")
        return
    if item.tracking_mode == "lot":
        if serials: raise HTTPException(422, "Lot-tracked items cannot use serial selections")
        for lot, balance, amount in _validated_lot_allocations(db, company_id, item, warehouse_id, bin_id, quantity, lots):
            balance.quantity = Decimal(str(balance.quantity)) - amount
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, lot_id=lot.id, quantity=amount))
        return
    if item.tracking_mode == "serial":
        if lots or quantity != quantity.to_integral_value() or len(serials) != int(quantity) or len(set(serials)) != len(serials):
            raise HTTPException(422, "Select one unique serial number for each issued unit")
        records = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id, InventorySerial.item_id == item.id,
            InventorySerial.id.in_(serials),
        ).with_for_update()).all())
        if len(records) != len(serials): raise HTTPException(404, "One or more serial numbers were not found for this item")
        for serial in records:
            if serial.current_warehouse_id != warehouse_id or serial.current_bin_id != bin_id or serial.status not in {"in_stock", "returned"}:
                raise HTTPException(409, f"Serial '{serial.serial_number}' is not available at the selected bin")
        for serial in records:
            serial.status, serial.current_warehouse_id, serial.current_bin_id = "issued", None, None
            serial.last_movement_id = movement.id
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, serial_id=serial.id, quantity=Decimal("1")))
        return
    raise HTTPException(409, "Unsupported inventory tracking mode")


def apply_transfer_tracking(*, db, company_id, item, source_warehouse_id, source_bin_id, destination_warehouse_id, destination_bin_id, quantity, outgoing, incoming, lot_allocations, serial_ids):
    lots, serials = list(lot_allocations or []), list(serial_ids or [])
    if item.tracking_mode == "none":
        if lots or serials: raise HTTPException(422, "This item does not use lot or serial tracking")
        return
    if item.tracking_mode == "lot":
        if serials: raise HTTPException(422, "Lot-tracked items cannot use serial selections")
        for lot, source_balance, amount in _validated_lot_allocations(db, company_id, item, source_warehouse_id, source_bin_id, quantity, lots):
            source_balance.quantity = Decimal(str(source_balance.quantity)) - amount
            dest = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id, InventoryLotBalance.warehouse_id == destination_warehouse_id,
                InventoryLotBalance.item_id == item.id, InventoryLotBalance.bin_id == destination_bin_id,
                InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            if dest is None:
                dest = InventoryLotBalance(company_id=company_id, warehouse_id=destination_warehouse_id, item_id=item.id, bin_id=destination_bin_id, lot_id=lot.id, quantity=Decimal("0"))
                db.add(dest)
                db.flush()
            dest.quantity = Decimal(str(dest.quantity)) + amount
            db.add_all([
                InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=outgoing.id, lot_id=lot.id, quantity=amount),
                InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=incoming.id, lot_id=lot.id, quantity=amount),
            ])
        return
    if item.tracking_mode == "serial":
        if lots or quantity != quantity.to_integral_value() or len(serials) != int(quantity) or len(set(serials)) != len(serials):
            raise HTTPException(422, "Select one unique serial number for each transferred unit")
        records = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id, InventorySerial.item_id == item.id,
            InventorySerial.id.in_(serials),
        ).with_for_update()).all())
        if len(records) != len(serials): raise HTTPException(404, "One or more serial numbers were not found for this item")
        for serial in records:
            if serial.current_warehouse_id != source_warehouse_id or serial.current_bin_id != source_bin_id or serial.status not in {"in_stock", "returned"}:
                raise HTTPException(409, f"Serial '{serial.serial_number}' is not available at the source bin")
        for serial in records:
            serial.current_warehouse_id, serial.current_bin_id = destination_warehouse_id, destination_bin_id
            serial.last_movement_id = incoming.id
            db.add_all([
                InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=outgoing.id, serial_id=serial.id, quantity=Decimal("1")),
                InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=incoming.id, serial_id=serial.id, quantity=Decimal("1")),
            ])
        return
    raise HTTPException(409, "Unsupported inventory tracking mode")


def apply_return_tracking(*, db, company_id, item, issue_movement_id, warehouse_id, bin_id, quantity, movement, lot_allocations, serial_ids):
    lots, serials = list(lot_allocations or []), list(serial_ids or [])
    if item.tracking_mode == "none":
        if lots or serials: raise HTTPException(422, "This item does not use lot or serial tracking")
        return
    if item.tracking_mode == "lot":
        if serials or not lots or any(Decimal(str(x.quantity)) <= 0 for x in lots):
            raise HTTPException(422, "Every returned lot allocation quantity must be greater than zero")
        if sum((Decimal(str(x.quantity)) for x in lots), Decimal("0")) != quantity:
            raise HTTPException(422, "Returned lot allocations must equal the return quantity")
        if len({x.lot_id for x in lots}) != len(lots):
            raise HTTPException(422, "A lot may appear only once in one return")
        for allocation in lots:
            issued = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id),
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovement.company_id == company_id,
                InventoryMovement.id == issue_movement_id,
                InventoryMovement.movement_type == "issue",
                InventoryMovementTracking.lot_id == allocation.lot_id,
            ))
            returned = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id),
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovement.company_id == company_id,
                InventoryMovement.movement_type == "stock_return",
                InventoryMovement.reference_id == issue_movement_id,
                InventoryMovementTracking.lot_id == allocation.lot_id,
            ))
            amount = Decimal(str(allocation.quantity))
            if amount <= 0:
                raise HTTPException(422, "Return lot quantities must be greater than zero")
            if amount > Decimal(str(issued or 0)) - Decimal(str(returned or 0)):
                raise HTTPException(409, "Return exceeds the unreturned quantity for one or more lots")
            lot = db.scalar(select(InventoryLot).where(
                InventoryLot.id == allocation.lot_id, InventoryLot.company_id == company_id, InventoryLot.item_id == item.id
            ))
            if lot is None: raise HTTPException(404, "Return lot not found")
            balance = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id, InventoryLotBalance.warehouse_id == warehouse_id,
                InventoryLotBalance.item_id == item.id, InventoryLotBalance.bin_id == bin_id, InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            if balance is None:
                balance = InventoryLotBalance(company_id=company_id, warehouse_id=warehouse_id, item_id=item.id, bin_id=bin_id, lot_id=lot.id, quantity=Decimal("0"))
                db.add(balance)
                db.flush()
            balance.quantity = Decimal(str(balance.quantity)) + amount
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, lot_id=lot.id, quantity=amount))
        return
    if item.tracking_mode == "serial":
        if lots or quantity != quantity.to_integral_value() or len(serials) != int(quantity) or len(set(serials)) != len(serials):
            raise HTTPException(422, "Select one unique serial number for each returned unit")
        records = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id, InventorySerial.item_id == item.id, InventorySerial.id.in_(serials),
        ).with_for_update()).all())
        if len(records) != len(serials): raise HTTPException(404, "One or more serial numbers were not found")
        for serial in records:
            issued = db.scalar(select(InventoryMovementTracking.id).where(
                InventoryMovementTracking.company_id == company_id, InventoryMovementTracking.movement_id == issue_movement_id,
                InventoryMovementTracking.serial_id == serial.id,
            ))
            if (
                not issued
                or serial.status != "issued"
                or serial.last_movement_id != issue_movement_id
            ):
                raise HTTPException(
                    409,
                    f"Serial '{serial.serial_number}' is not currently issued by the referenced stock issue",
                )
        for serial in records:
            serial.status, serial.current_warehouse_id, serial.current_bin_id = "returned", warehouse_id, bin_id
            serial.last_movement_id = movement.id
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, serial_id=serial.id, quantity=Decimal("1")))
        return
    raise HTTPException(409, "Unsupported inventory tracking mode")



def apply_reservation_tracking(*, db, company_id, item, warehouse_id, bin_id, quantity, movement, lot_allocations, serial_ids):
    lots, serials = list(lot_allocations or []), list(serial_ids or [])
    if item.tracking_mode == "none":
        if lots or serials: raise HTTPException(422, "This item does not use lot or serial tracking")
        return
    if item.tracking_mode == "lot":
        if serials or not lots or any(Decimal(str(x.quantity)) <= 0 for x in lots):
            raise HTTPException(422, "Positive lot allocations are required for this reservation")
        if sum((Decimal(str(x.quantity)) for x in lots), Decimal("0")) != quantity:
            raise HTTPException(422, "Lot allocations must equal the reservation quantity")
        if len({x.lot_id for x in lots}) != len(lots):
            raise HTTPException(422, "A lot may appear only once in one reservation")
        for allocation in lots:
            lot = db.scalar(select(InventoryLot).where(
                InventoryLot.id == allocation.lot_id, InventoryLot.company_id == company_id,
                InventoryLot.item_id == item.id,
            ).with_for_update())
            if lot is None: raise HTTPException(404, "Lot not found for this item and company")
            if lot.expiry_date and lot.expiry_date.date() < datetime.now().date():
                raise HTTPException(409, f"Expired lot '{lot.lot_number}' cannot be reserved")
            balance = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id, InventoryLotBalance.warehouse_id == warehouse_id,
                InventoryLotBalance.item_id == item.id, InventoryLotBalance.bin_id == bin_id,
                InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            if balance is None: raise HTTPException(409, f"No stock balance exists for lot '{lot.lot_number}' at this bin")
            reserved = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id)
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.lot_id == lot.id,
                InventoryMovement.company_id == company_id,
                InventoryMovement.warehouse_id == warehouse_id,
                InventoryMovement.bin_id == bin_id,
                InventoryMovement.movement_type == "stock_reservation",
            ))
            reservation_ids = select(InventoryMovement.id).where(
                InventoryMovement.company_id == company_id,
                InventoryMovement.warehouse_id == warehouse_id,
                InventoryMovement.bin_id == bin_id,
                InventoryMovement.item_id == item.id,
                InventoryMovement.movement_type == "stock_reservation",
            )
            released = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id)
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.lot_id == lot.id,
                InventoryMovement.company_id == company_id,
                InventoryMovement.movement_type == "stock_reservation_release",
                InventoryMovement.reference_id.in_(reservation_ids),
            ))
            available = Decimal(str(balance.quantity)) - Decimal(str(reserved or 0)) + Decimal(str(released or 0))
            amount = Decimal(str(allocation.quantity))
            if amount > available:
                raise HTTPException(409, f"Insufficient unreserved quantity in lot '{lot.lot_number}'")
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, lot_id=lot.id, quantity=amount))
        return
    if item.tracking_mode == "serial":
        if lots or quantity != quantity.to_integral_value() or len(serials) != int(quantity) or len(set(serials)) != len(serials):
            raise HTTPException(422, "Select one unique serial number for each reserved unit")
        records = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id, InventorySerial.item_id == item.id,
            InventorySerial.id.in_(serials),
        ).with_for_update()).all())
        if len(records) != len(serials): raise HTTPException(404, "One or more serial numbers were not found")
        for serial in records:
            if serial.current_warehouse_id != warehouse_id or serial.current_bin_id != bin_id or serial.status not in {"in_stock", "returned"}:
                raise HTTPException(409, f"Serial '{serial.serial_number}' is not available for reservation at this bin")
        for serial in records:
            serial.status = "reserved"
            serial.last_movement_id = movement.id
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=movement.id, serial_id=serial.id, quantity=Decimal("1")))
        return
    raise HTTPException(409, "Unsupported inventory tracking mode")


def apply_reservation_release_tracking(
    *, db, company_id, item, reservation, release_movement,
    lot_allocations=None, serial_ids=None,
):
    allocations = list(db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.company_id == company_id,
        InventoryMovementTracking.movement_id == reservation.id,
    ).with_for_update()).all())
    if item.tracking_mode == "none":
        if allocations: raise HTTPException(409, "Untracked reservation unexpectedly contains tracking allocations")
        return
    if item.tracking_mode == "lot":
        original_by_lot = {}
        for allocation in allocations:
            if allocation.lot_id:
                original_by_lot[allocation.lot_id] = original_by_lot.get(allocation.lot_id, Decimal("0")) + Decimal(str(allocation.quantity))
            elif allocation.serial_id:
                raise HTTPException(409, "Lot-tracked reservation contains serial allocations")
        requested = (
            {x.lot_id: Decimal(str(x.quantity)) for x in lot_allocations}
            if lot_allocations else {}
        )
        if lot_allocations and len(requested) != len(lot_allocations):
            raise HTTPException(422, "A lot can appear only once in a release allocation")
        for lot_id, original_quantity in original_by_lot.items():
            already_released = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id)
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.lot_id == lot_id,
                InventoryMovement.company_id == company_id,
                InventoryMovement.movement_type == "stock_reservation_release",
                InventoryMovement.reference_id == reservation.id,
            ))
            remaining = original_quantity - Decimal(str(already_released or 0))
            take = requested.get(lot_id, Decimal("0")) if lot_allocations else remaining
            if take < 0 or take > remaining:
                raise HTTPException(409, "Lot release exceeds the reserved quantity remaining for that lot")
            if take > 0:
                db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=release_movement.id, lot_id=lot_id, quantity=take))
        unknown_lots = set(requested) - set(original_by_lot)
        if unknown_lots:
            raise HTTPException(422, "A selected lot is not part of this reservation")
        return
    if item.tracking_mode == "serial":
        original_serials = {x.serial_id for x in allocations if x.serial_id}
        if len(original_serials) != len(allocations):
            raise HTTPException(409, "Serial-tracked reservation contains invalid tracking allocations")
        already_released = set(db.scalars(select(InventoryMovementTracking.serial_id).join(
            InventoryMovement,
                (InventoryMovement.id == InventoryMovementTracking.movement_id)
                & (InventoryMovement.company_id == InventoryMovementTracking.company_id)
        ).where(
            InventoryMovementTracking.company_id == company_id,
            InventoryMovementTracking.serial_id.is_not(None),
            InventoryMovement.company_id == company_id,
            InventoryMovement.movement_type == "stock_reservation_release",
            InventoryMovement.reference_id == reservation.id,
        )).all())
        remaining_serials = original_serials - already_released
        selected = set(serial_ids) if serial_ids else remaining_serials
        if not selected.issubset(remaining_serials):
            raise HTTPException(422, "A selected serial is not part of the reservation's remaining quantity")
        if len(selected) != int(Decimal(str(release_movement.quantity))):
            raise HTTPException(409, "Selected serial count does not equal the reservation release quantity")
        for serial_id in selected:
            serial = db.scalar(select(InventorySerial).where(
                InventorySerial.id == serial_id,
                InventorySerial.company_id == company_id,
                InventorySerial.item_id == item.id,
            ).with_for_update())
            if serial is None or serial.status != "reserved":
                raise HTTPException(409, "A selected reserved serial is no longer in the reserved state")
            serial.status = "in_stock"
            serial.last_movement_id = release_movement.id
            db.add(InventoryMovementTracking(company_id=company_id, item_id=item.id, movement_id=release_movement.id, serial_id=serial.id, quantity=Decimal("1")))
        return
    raise HTTPException(409, "Unsupported reservation tracking mode")
