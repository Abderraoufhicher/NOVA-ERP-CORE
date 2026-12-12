"""Physical stock count, adjustments and receipt progress endpoints."""

from decimal import Decimal
from uuid import uuid5, NAMESPACE_URL

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.security import get_current_user

from app.procurement.inventory import (
    router,
    check_membership,
    get_warehouse,
    make_id,
    MANAGER_ROLES,
)
from app.procurement.inventory_bins import get_default_bin, get_inventory_bin

from app.procurement.general_ledger_models import JournalEntry

from app.procurement.inventory_models import (
    InventoryItem,
    InventoryBalance,
    InventoryMovement,
    InventoryLot,
    InventoryLotBalance,
    InventoryMovementTracking,
    InventorySerial,
    InventoryCostTransaction,
    InventoryValuationBalance,
)

from app.procurement.inventory_operations import get_reserved_quantity
from app.procurement.inventory_costing import adjustment_in_cost, issue_cost


def _assert_stock_adjustment_replay_bin_matches(existing_bin_id: str, resolved_bin_id: str):
    if existing_bin_id != resolved_bin_id:
        raise HTTPException(
            status_code=409,
            detail="This stock-count reference was already used for a different resolved bin",
        )


class LotCountInput(BaseModel):
    lot_id: str
    counted_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class StockAdjustmentCreate(BaseModel):
    warehouse_id: str
    bin_id: str | None = None
    item_id: str
    counted_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    lot_counts: list[LotCountInput] = Field(default_factory=list)
    serial_ids: list[str] = Field(default_factory=list)
    serial_numbers: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=3, max_length=1000)
    # Required: every stock adjustment must carry an auditable count reference
    # (also the idempotency key). Clients must send a non-empty value.
    reference: str = Field(min_length=1, max_length=120)


@router.post(
    "/companies/{company_id}/inventory/adjustments",
    status_code=201,
)
def create_stock_adjustment(
    company_id: str,
    data: StockAdjustmentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # H6: stock adjustments write off / fabricate stock and valuation, so
    # they are manager-only; procurement_user must not post them.
    check_membership(db, company_id, user, MANAGER_ROLES)

    warehouse = get_warehouse(
        db,
        company_id,
        data.warehouse_id,
        lock=True,
    )

    bin_record = (
        get_inventory_bin(db, company_id, warehouse.id, data.bin_id, lock=True)
        if data.bin_id else get_default_bin(db, company_id, warehouse.id, lock=True)
    )
    item = db.scalar(
        select(InventoryItem).where(
            InventoryItem.id == data.item_id,
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        )
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory item not found or inactive",
        )
    if item.tracking_mode == "lot" and (data.serial_ids or data.serial_numbers):
        raise HTTPException(422, "Lot-tracked adjustments cannot contain serial selections")
    if item.tracking_mode == "serial" and data.lot_counts:
        raise HTTPException(422, "Serial-tracked adjustments cannot contain lot counts")
    if item.tracking_mode == "serial" and data.serial_ids:
        raise HTTPException(422, "Use serial_numbers for physical counts, not serial_ids")
    if item.tracking_mode == "none" and (data.lot_counts or data.serial_ids or data.serial_numbers):
        raise HTTPException(422, "Untracked items cannot contain lot or serial count selections")

    # H6: never trust a client-supplied unit cost when a valuation pool
    # exists; derive it server-side from the moving weighted average.
    # A supplied cost is only honoured to seed valuation for an item with
    # no pool yet (adjustment_in_cost raises if it is missing then).
    _valuation_pool = db.scalar(
        select(InventoryValuationBalance).where(
            InventoryValuationBalance.company_id == company_id,
            InventoryValuationBalance.warehouse_id == warehouse.id,
            InventoryValuationBalance.item_id == item.id,
        )
    )
    supplied_unit_cost = None if _valuation_pool is not None else data.unit_cost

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

    system_quantity = (
        Decimal(str(balance.quantity))
        if balance is not None
        else Decimal("0")
    )

    counted_quantity = Decimal(str(data.counted_quantity))
    lot_signature = None
    serial_numbers = []
    serial_signature = None
    if item.tracking_mode == "serial":
        serial_numbers = [str(value).strip().upper() for value in data.serial_numbers]
        if (
            counted_quantity != counted_quantity.to_integral_value()
            or len(serial_numbers) != int(counted_quantity)
            or any(not value or len(value) > 120 for value in serial_numbers)
            or len(set(serial_numbers)) != len(serial_numbers)
        ):
            raise HTTPException(422, "Enter one unique serial number per counted unit; quantity must be a whole number")
        serial_signature = ";".join(sorted(serial_numbers))
    if item.tracking_mode == "lot":
        if not data.lot_counts or len({row.lot_id for row in data.lot_counts}) != len(data.lot_counts):
            raise HTTPException(422, "Enter one physical count for each lot, without duplicates")
        if any(Decimal(str(row.counted_quantity)) < 0 for row in data.lot_counts):
            raise HTTPException(422, "Lot counted quantities cannot be negative")
        if sum((Decimal(str(row.counted_quantity)) for row in data.lot_counts), Decimal("0")) != counted_quantity:
            raise HTTPException(422, "The sum of lot counts must equal the total physical count")
        lot_signature = ";".join(
            f"{row.lot_id}={Decimal(str(row.counted_quantity)).normalize()}"
            for row in sorted(data.lot_counts, key=lambda row: row.lot_id)
        )
    reserved_quantity = get_reserved_quantity(
        db, company_id, warehouse.id, item.id, bin_record.id
    )
    if counted_quantity < reserved_quantity:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Physical count cannot be lower than reserved stock. "
                f"Reserved: {reserved_quantity} {item.unit}"
            ),
        )
    difference = counted_quantity - system_quantity
    reference = data.reference.strip() if data.reference and data.reference.strip() else None
    adjustment_id = (
        str(uuid5(
            NAMESPACE_URL,
            f"nova-stock-adjustment:{company_id}:{warehouse.id}:{item.id}:{reference.casefold()}",
        ))
        if reference else make_id()
    )
    existing_adjustment = db.scalar(select(InventoryMovement).where(
        InventoryMovement.id == adjustment_id,
        InventoryMovement.company_id == company_id,
        InventoryMovement.movement_type.in_(("adjustment_in", "adjustment_out")),
        InventoryMovement.reference_type == "inventory_count",
    )) if reference else None
    if existing_adjustment is not None:
        recorded_count = None
        for part in (existing_adjustment.notes or "").split(" | "):
            if part.startswith("Counted quantity: "):
                try:
                    recorded_count = Decimal(part.split(": ", 1)[1])
                except Exception:
                    recorded_count = None
                break
        if item.tracking_mode == "lot":
            recorded_signature = next(
                (part.split(": ", 1)[1] for part in (existing_adjustment.notes or "").split(" | ")
                 if part.startswith("Lot count signature: ")),
                None,
            )
            if recorded_signature != lot_signature:
                raise HTTPException(409, detail="This stock-count reference was already used with different lot counts")
        if item.tracking_mode == "serial":
            recorded_signature = next(
                (part.split(": ", 1)[1] for part in (existing_adjustment.notes or "").split(" | ")
                 if part.startswith("Serial count signature: ")),
                None,
            )
            if recorded_signature != serial_signature:
                raise HTTPException(409, detail="This stock-count reference was already used with different serial numbers")
        if recorded_count != counted_quantity:
            raise HTTPException(
                status_code=409,
                detail="This stock-count reference was already used with a different counted quantity",
            )
        _assert_stock_adjustment_replay_bin_matches(existing_adjustment.bin_id, bin_record.id)

        existing_movements = list(db.scalars(select(InventoryMovement).where(
            InventoryMovement.company_id == company_id,
            InventoryMovement.warehouse_id == warehouse.id,
            InventoryMovement.item_id == item.id,
            InventoryMovement.bin_id == existing_adjustment.bin_id,
            InventoryMovement.reference_type == "inventory_count",
            InventoryMovement.reference_id == adjustment_id,
            InventoryMovement.movement_type.in_(("adjustment_in", "adjustment_out")),
        )).all())
        if not existing_movements or existing_adjustment.id not in {row.id for row in existing_movements}:
            raise HTTPException(409, "The existing stock-count adjustment has incomplete movement history")
        for movement in existing_movements:
            cost_tx = db.scalar(select(InventoryCostTransaction).where(
                InventoryCostTransaction.company_id == company_id,
                InventoryCostTransaction.movement_id == movement.id,
            ))
            if (
                cost_tx is None
                or cost_tx.warehouse_id != warehouse.id
                or cost_tx.item_id != item.id
                or cost_tx.movement_type != movement.movement_type
                or Decimal(str(cost_tx.quantity)) != Decimal(str(movement.quantity))
                or cost_tx.reference_movement_id is not None
                or cost_tx.source_currency != cost_tx.currency
                or cost_tx.exchange_rate is None
                or Decimal(str(cost_tx.exchange_rate)) != Decimal("1")
                or (
                    movement.movement_type == "adjustment_in"
                    and supplied_unit_cost is not None
                    and Decimal(str(cost_tx.unit_cost)) != Decimal(str(supplied_unit_cost))
                )
            ):
                raise HTTPException(409, "The existing stock-count adjustment is missing matching inventory valuation records")
            if cost_tx.journal_entry_id:
                journal = db.scalar(select(JournalEntry).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.id == cost_tx.journal_entry_id,
                ))
                expected_status = "posted" if journal is not None and journal.status == "posted" else "draft_created"
                if (
                    journal is None
                    or journal.reference_type != "inventory_cost"
                    or journal.reference_id != movement.id
                    or journal.idempotency_key != f"inventory_cost:{movement.id}"
                    or journal.status not in ("draft", "posted")
                    or cost_tx.accounting_status != expected_status
                ):
                    raise HTTPException(409, "The existing stock-count adjustment has an inconsistent inventory-cost journal link")
                if journal.status == "posted" and db.scalar(select(JournalEntry.id).where(
                    JournalEntry.company_id == company_id,
                    JournalEntry.reference_type == "reversal",
                    JournalEntry.reference_id == journal.id,
                    JournalEntry.status == "posted",
                )):
                    raise HTTPException(409, "The existing stock-count adjustment valuation journal has been reversed; reconcile the adjustment before retrying")
            elif cost_tx.accounting_status in ("draft_created", "posted"):
                raise HTTPException(409, "The existing stock-count adjustment is missing its referenced inventory-cost journal")
            elif cost_tx.accounting_status not in ("pending_period", "zero_value"):
                raise HTTPException(409, "The existing stock-count adjustment has an unsupported accounting status")

            tracking_rows = list(db.scalars(select(InventoryMovementTracking).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.movement_id == movement.id,
            )).all())
            movement_quantity = Decimal(str(movement.quantity))
            if item.tracking_mode == "none":
                tracking_valid = not tracking_rows
            elif item.tracking_mode == "lot":
                lot_ids_for_movement = {row.lot_id for row in tracking_rows if row.lot_id}
                valid_lots = set(db.scalars(select(InventoryLot.id).where(
                    InventoryLot.company_id == company_id,
                    InventoryLot.item_id == item.id,
                    InventoryLot.id.in_(lot_ids_for_movement),
                )).all()) if lot_ids_for_movement else set()
                tracking_valid = (
                    bool(tracking_rows)
                    and all(row.lot_id is not None and row.serial_id is None for row in tracking_rows)
                    and len(lot_ids_for_movement) == len(tracking_rows)
                    and valid_lots == lot_ids_for_movement
                    and sum((Decimal(str(row.quantity)) for row in tracking_rows), Decimal("0")) == movement_quantity
                )
            elif item.tracking_mode == "serial":
                serial_ids_for_movement = {row.serial_id for row in tracking_rows if row.serial_id}
                valid_serials = set(db.scalars(select(InventorySerial.id).where(
                    InventorySerial.company_id == company_id,
                    InventorySerial.item_id == item.id,
                    InventorySerial.id.in_(serial_ids_for_movement),
                )).all()) if serial_ids_for_movement else set()
                tracking_valid = (
                    movement_quantity == movement_quantity.to_integral_value()
                    and len(tracking_rows) == int(movement_quantity)
                    and all(
                        row.serial_id is not None and row.lot_id is None
                        and Decimal(str(row.quantity)) == Decimal("1")
                        for row in tracking_rows
                    )
                    and len(serial_ids_for_movement) == len(tracking_rows)
                    and valid_serials == serial_ids_for_movement
                )
            else:
                tracking_valid = False
            if not tracking_valid:
                raise HTTPException(409, "The existing stock-count adjustment has incomplete lot/serial tracking history")

        current_balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == company_id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == item.id,
            InventoryBalance.bin_id == existing_adjustment.bin_id,
        ))
        return {
            "message": "Stock count adjustment was already recorded",
            "adjusted": True,
            "adjustment_id": adjustment_id,
            "movement_id": existing_adjustment.id,
            "movement_type": existing_adjustment.movement_type,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "item_id": item.id,
            "item_name": item.name,
            "unit": item.unit,
            "counted_quantity": str(recorded_count),
            "balance_after": str(current_balance.quantity if current_balance else 0),
            "idempotent_replay": True,
        }

    if item.tracking_mode == "serial":
        current_serials = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id,
            InventorySerial.item_id == item.id,
            InventorySerial.current_warehouse_id == warehouse.id,
            InventorySerial.current_bin_id == bin_record.id,
            InventorySerial.status.in_(("in_stock", "returned", "reserved")),
        ).with_for_update()).all())
        if Decimal(len(current_serials)) != system_quantity:
            raise HTTPException(
                409,
                "Aggregate stock and registered serial records are inconsistent; reconcile the serial register before counting",
            )
        requested_records = list(db.scalars(select(InventorySerial).where(
            InventorySerial.company_id == company_id,
            InventorySerial.item_id == item.id,
            func.upper(InventorySerial.serial_number).in_(serial_numbers),
        ).with_for_update()).all()) if serial_numbers else []
        by_number = {row.serial_number.upper(): row for row in requested_records}
        if len(by_number) != len(requested_records):
            raise HTTPException(409, "Duplicate registered serial numbers differ only by case")
        for number, serial in by_number.items():
            if serial.status != "missing" and (
                serial.current_warehouse_id != warehouse.id
                or serial.current_bin_id != bin_record.id
                or serial.status not in ("in_stock", "returned", "reserved")
            ):
                raise HTTPException(409, f"Serial '{number}' is registered at another location or is currently issued")
        submitted = set(serial_numbers)
        missing_records = [row for row in current_serials if row.serial_number.upper() not in submitted]
        if any(row.status == "reserved" for row in missing_records):
            raise HTTPException(409, "A reserved serial number cannot be marked missing by a physical count")
        present_records = [by_number[number] for number in serial_numbers if number in by_number]
        new_numbers = [number for number in serial_numbers if number not in by_number]
        changed_in = []
        changed_out = []
        for serial in missing_records:
            serial.status = "missing"
            serial.current_warehouse_id = None
            serial.current_bin_id = None
            changed_out.append(serial)
        for serial in present_records:
            if serial.status == "missing":
                serial.status = "in_stock"
                serial.current_warehouse_id = warehouse.id
                serial.current_bin_id = bin_record.id
                changed_in.append(serial)
        for number in new_numbers:
            serial = InventorySerial(
                company_id=company_id,
                item_id=item.id,
                serial_number=number,
                current_warehouse_id=warehouse.id,
                current_bin_id=bin_record.id,
                status="in_stock",
                created_by=user.id,
            )
            db.add(serial)
            db.flush()
            changed_in.append(serial)
        if not changed_in and not changed_out:
            return {
                "message": "Serial physical count matches registered stock",
                "adjusted": False,
                "warehouse_id": warehouse.id,
                "item_id": item.id,
                "system_quantity": str(system_quantity),
                "counted_quantity": str(counted_quantity),
                "difference": "0",
            }
        if balance is None and counted_quantity > 0:
            balance = InventoryBalance(
                company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                bin_id=bin_record.id, quantity=Decimal("0"),
            )
            db.add(balance)
            db.flush()
        movement_ids = []
        movement_specs = (
            ("adjustment_out", changed_out, "Missing serials"),
            ("adjustment_in", changed_in, "Found serials"),
        )
        next_movement_id = adjustment_id
        for movement_type, serial_rows, label in movement_specs:
            if not serial_rows:
                continue
            movement = InventoryMovement(
                id=next_movement_id,
                company_id=company_id,
                warehouse_id=warehouse.id,
                item_id=item.id,
                bin_id=bin_record.id,
                movement_type=movement_type,
                quantity=Decimal(len(serial_rows)),
                reference_type="inventory_count",
                reference_id=adjustment_id,
                notes=(
                    f"Serial stock count | Counted quantity: {counted_quantity}"
                    + f" | Serial count signature: {serial_signature}"
                    + f" | {label}: {', '.join(row.serial_number for row in serial_rows)}"
                    + f" | Reason: {data.reason.strip()}"
                    + (f" | Reference: {reference}" if reference else "")
                ),
                created_by=user.id,
            )
            db.add(movement)
            db.flush()
            if balance is not None:
                movement_delta = Decimal(str(movement.quantity))
                balance.quantity = (
                    Decimal(str(balance.quantity)) + movement_delta
                    if movement_type == "adjustment_in"
                    else Decimal(str(balance.quantity)) - movement_delta
                )
            if movement_type == "adjustment_in":
                adjustment_in_cost(
                    db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                    movement=movement, quantity=Decimal(str(movement.quantity)),
                    user_id=user.id, supplied_unit_cost=supplied_unit_cost,
                )
            else:
                issue_cost(
                    db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                    movement=movement, quantity=Decimal(str(movement.quantity)), user_id=user.id,
                )
            for serial in serial_rows:
                serial.last_movement_id = movement.id
                db.add(InventoryMovementTracking(
                    company_id=company_id,
                    movement_id=movement.id,
                    serial_id=serial.id,
                    quantity=Decimal("1"),
                ))
            movement_ids.append(movement.id)
            next_movement_id = make_id()
        try:
            db.commit()
            if balance is not None:
                db.refresh(balance)
        except Exception:
            db.rollback()
            raise HTTPException(409, "Serial stock count adjustment could not be saved")
        return {
            "message": "Serial physical count reconciliation posted successfully",
            "adjusted": True,
            "adjustment_id": adjustment_id,
            "movement_id": movement_ids[0],
            "movement_ids": movement_ids,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "item_id": item.id,
            "item_name": item.name,
            "unit": item.unit,
            "system_quantity_before": str(system_quantity),
            "counted_quantity": str(counted_quantity),
            "difference": str(counted_quantity - system_quantity),
            "balance_after": str(balance.quantity if balance else 0),
            "reason": data.reason,
            "created_by": user.id,
            "idempotent_replay": False,
        }

    if item.tracking_mode == "lot":
        lot_ids = {row.lot_id for row in data.lot_counts}
        existing_lot_rows = list(db.scalars(select(InventoryLotBalance).where(
            InventoryLotBalance.company_id == company_id,
            InventoryLotBalance.warehouse_id == warehouse.id,
            InventoryLotBalance.item_id == item.id,
            InventoryLotBalance.bin_id == bin_record.id,
            InventoryLotBalance.quantity > 0,
        ).with_for_update()).all())
        if any(row.lot_id not in lot_ids for row in existing_lot_rows):
            raise HTTPException(422, "Include every lot currently held at this bin; enter zero for lots with no physical stock")
        current_lot_total = sum((Decimal(str(row.quantity)) for row in existing_lot_rows), Decimal("0"))
        if current_lot_total != system_quantity:
            raise HTTPException(409, "Aggregate stock and lot balances are inconsistent; reconcile the lot register before counting")
        if balance is None and counted_quantity > 0:
            balance = InventoryBalance(
                company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                bin_id=bin_record.id, quantity=Decimal("0"),
            )
            db.add(balance)
            db.flush()

        movements = []
        next_movement_id = adjustment_id
        for row in data.lot_counts:
            lot = db.scalar(select(InventoryLot).where(
                InventoryLot.id == row.lot_id,
                InventoryLot.company_id == company_id,
                InventoryLot.item_id == item.id,
            ).with_for_update())
            if lot is None:
                raise HTTPException(404, "One or more lots do not belong to this company and item")
            lot_balance = db.scalar(select(InventoryLotBalance).where(
                InventoryLotBalance.company_id == company_id,
                InventoryLotBalance.warehouse_id == warehouse.id,
                InventoryLotBalance.item_id == item.id,
                InventoryLotBalance.bin_id == bin_record.id,
                InventoryLotBalance.lot_id == lot.id,
            ).with_for_update())
            current_lot_quantity = Decimal(str(lot_balance.quantity)) if lot_balance else Decimal("0")
            reservation_ids = select(InventoryMovement.id).where(
                InventoryMovement.company_id == company_id,
                InventoryMovement.warehouse_id == warehouse.id,
                InventoryMovement.bin_id == bin_record.id,
                InventoryMovement.item_id == item.id,
                InventoryMovement.movement_type == "stock_reservation",
            )
            reserved_lot = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement, InventoryMovement.id == InventoryMovementTracking.movement_id
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.lot_id == lot.id,
                InventoryMovement.warehouse_id == warehouse.id,
                InventoryMovement.bin_id == bin_record.id,
                InventoryMovement.movement_type == "stock_reservation",
            ))
            released_lot = db.scalar(select(func.coalesce(func.sum(InventoryMovementTracking.quantity), 0)).join(
                InventoryMovement, InventoryMovement.id == InventoryMovementTracking.movement_id
            ).where(
                InventoryMovementTracking.company_id == company_id,
                InventoryMovementTracking.lot_id == lot.id,
                InventoryMovement.movement_type == "stock_reservation_release",
                InventoryMovement.reference_id.in_(reservation_ids),
            ))
            reserved_for_lot = Decimal(str(reserved_lot or 0)) - Decimal(str(released_lot or 0))
            new_lot_quantity = Decimal(str(row.counted_quantity))
            if new_lot_quantity < reserved_for_lot:
                raise HTTPException(409, f"Physical count for lot '{lot.lot_number}' cannot be lower than its active reservation")
            lot_difference = new_lot_quantity - current_lot_quantity
            if lot_balance is None and new_lot_quantity > 0:
                lot_balance = InventoryLotBalance(
                    company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                    bin_id=bin_record.id, lot_id=lot.id, quantity=Decimal("0"),
                )
                db.add(lot_balance)
                db.flush()
            if lot_balance is not None:
                lot_balance.quantity = new_lot_quantity
            if lot_difference == 0:
                continue
            movement_type = "adjustment_in" if lot_difference > 0 else "adjustment_out"
            movement = InventoryMovement(
                id=next_movement_id,
                company_id=company_id,
                warehouse_id=warehouse.id,
                item_id=item.id,
                bin_id=bin_record.id,
                movement_type=movement_type,
                quantity=abs(lot_difference),
                reference_type="inventory_count",
                reference_id=adjustment_id,
                notes=(
                    f"Stock count adjustment | Counted quantity: {counted_quantity}"
                    + f" | Lot count signature: {lot_signature}"
                    + f" | Lot: {lot.lot_number} | Reason: {data.reason.strip()}"
                    + (f" | Reference: {reference}" if reference else "")
                ),
                created_by=user.id,
            )
            db.add(movement)
            db.flush()
            if balance is not None:
                movement_delta = Decimal(str(lot_difference))
                balance.quantity = Decimal(str(balance.quantity)) + movement_delta
            if movement_type == "adjustment_in":
                adjustment_in_cost(
                    db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                    movement=movement, quantity=abs(lot_difference),
                    user_id=user.id, supplied_unit_cost=supplied_unit_cost,
                )
            else:
                issue_cost(
                    db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
                    movement=movement, quantity=abs(lot_difference), user_id=user.id,
                )
            db.add(InventoryMovementTracking(
                company_id=company_id,
                movement_id=movement.id,
                lot_id=lot.id,
                quantity=abs(lot_difference),
            ))
            movements.append(movement)
            next_movement_id = make_id()
        if not movements:
            return {
                "message": "Lot physical counts match system balances",
                "adjusted": False,
                "warehouse_id": warehouse.id,
                "item_id": item.id,
                "system_quantity": str(system_quantity),
                "counted_quantity": str(counted_quantity),
                "difference": "0",
            }
        try:
            db.commit()
            if balance is not None:
                db.refresh(balance)
        except Exception:
            db.rollback()
            raise HTTPException(409, "Lot stock adjustment could not be saved")
        return {
            "message": "Lot stock count adjustment posted successfully",
            "adjusted": True,
            "adjustment_id": adjustment_id,
            "movement_id": movements[0].id,
            "movement_ids": [movement.id for movement in movements],
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "item_id": item.id,
            "item_name": item.name,
            "unit": item.unit,
            "system_quantity_before": str(system_quantity),
            "counted_quantity": str(counted_quantity),
            "difference": str(counted_quantity - system_quantity),
            "balance_after": str(balance.quantity if balance else 0),
            "reason": data.reason,
            "created_by": user.id,
            "idempotent_replay": False,
        }

    if difference == 0:
        return {
            "message": "Physical count matches system balance",
            "adjusted": False,
            "warehouse_id": warehouse.id,
            "item_id": item.id,
            "system_quantity": str(system_quantity),
            "counted_quantity": str(counted_quantity),
            "difference": "0",
        }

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

    movement_type = (
        "adjustment_in"
        if difference > 0
        else "adjustment_out"
    )

    movement_notes = (
        f"Stock count adjustment | Counted quantity: {counted_quantity}"
        + f" | Reason: {data.reason.strip()}"
    )

    if reference:
        movement_notes += f" | Reference: {reference}"

    balance.quantity = counted_quantity

    movement = InventoryMovement(
        id=adjustment_id,
        company_id=company_id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_record.id,
        movement_type=movement_type,
        quantity=abs(difference),
        reference_type="inventory_count",
        reference_id=adjustment_id,
        notes=movement_notes,
        created_by=user.id,
    )

    db.add(movement)
    db.flush()
    if movement_type == "adjustment_in":
        adjustment_in_cost(
            db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
            movement=movement, quantity=abs(difference), user_id=user.id,
            supplied_unit_cost=supplied_unit_cost,
        )
    else:
        issue_cost(
            db, company_id=company_id, warehouse_id=warehouse.id, item_id=item.id,
            movement=movement, quantity=abs(difference), user_id=user.id,
        )

    try:
        db.commit()
        db.refresh(balance)
        db.refresh(movement)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Stock adjustment could not be saved",
        )

    return {
        "message": "Stock adjustment posted successfully",
        "adjusted": True,
        "adjustment_id": adjustment_id,
        "movement_id": movement.id,
        "movement_type": movement_type,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "item_id": item.id,
        "item_name": item.name,
        "unit": item.unit,
        "system_quantity_before": str(system_quantity),
        "counted_quantity": str(counted_quantity),
        "difference": str(difference),
        "balance_after": str(balance.quantity),
        "reason": data.reason,
        "created_by": user.id,
        "idempotent_replay": False,
    }
