from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register all ORM models
from app.db import Base
from app.models import User
from app.procurement.models import Company
from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine, ChequeRequest, ChequeRequestAttachment
from app.procurement.purchase_orders import PurchaseOrderItem
from app.procurement.manual_purchase_orders import ManualPurchaseOrderItem
from app.procurement import inventory
from app.procurement import inventory_costing
from app.procurement import inventory_operations, inventory_tracking, inventory_adjustments, inventory_bins
from app.procurement.inventory_models import (
    InventoryBin,
    InventoryBalance,
    InventoryItem,
    InventoryMovement,
    InventoryValuationBalance,
    InventoryCostTransaction,
    InventoryCostAdjustment,
    InventoryWACReplayAdjustment,
    InventoryInvoiceCostSettlement,
    InventoryWarehouse,
    InventorySerial,
    InventoryMovementTracking,
    InventoryLotBalance,
    InventoryReceipt,
    InventoryReceiptLine,
    ManualInventoryReceipt,
    ManualInventoryReceiptLine,
    ProcurementReceiptInspection,
)
from app.procurement.inventory_costing import (
    receive_cost,
    issue_cost,
    transfer_cost,
    return_cost,
)


def test_inventory_receipt_and_movement_links_are_company_scoped_in_schema():
    expected = {
        ChequeRequestAttachment: {
            "fk_cheque_attachment_company_request": ("company_id", "cheque_request_id"),
        },
        AccountsInvoiceLine: {
            "fk_accounts_invoice_line_company_invoice_po": ("company_id", "invoice_id", "purchase_order_id"),
            "fk_accounts_invoice_line_company_invoice_manual_po": ("company_id", "invoice_id", "manual_purchase_order_id"),
            "fk_accounts_invoice_line_company_po_line": ("company_id", "purchase_order_id", "purchase_order_item_id"),
            "fk_accounts_invoice_line_company_manual_po_line": ("company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"),
        },
        ProcurementReceiptInspection: {
            "fk_proc_receipt_inspection_company_supplier": ("company_id", "supplier_id"),
            "fk_proc_receipt_inspection_company_item": ("company_id", "item_id"),
            "fk_proc_receipt_inspection_inventory_receipt": ("company_id", "inventory_receipt_id"),
            "fk_proc_receipt_inspection_manual_receipt": ("company_id", "manual_receipt_id"),
            "fk_proc_receipt_inspection_company_rfq_order": ("company_id", "purchase_order_id"),
            "fk_proc_receipt_inspection_company_rfq_order_item": ("company_id", "purchase_order_id", "purchase_order_item_id"),
            "fk_proc_receipt_inspection_company_manual_order": ("company_id", "manual_purchase_order_id"),
            "fk_proc_receipt_inspection_company_manual_order_item": ("company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"),
        },
        InventoryReceipt: {
            "fk_inventory_receipt_company_warehouse": ("company_id", "warehouse_id"),
        },
        InventoryReceiptLine: {
            "fk_inventory_receipt_line_company_receipt_order": ("company_id", "receipt_id", "purchase_order_id"),
            "fk_inventory_receipt_line_company_item": ("company_id", "item_id"),
            "fk_inventory_receipt_line_company_order_po_item": ("company_id", "purchase_order_id", "purchase_order_item_id"),
        },
        ManualInventoryReceipt: {
            "fk_manual_inventory_receipt_company_warehouse": ("company_id", "warehouse_id"),
        },
        ManualInventoryReceiptLine: {
            "fk_manual_inventory_receipt_line_company_receipt_order": ("company_id", "receipt_id", "purchase_order_id"),
            "fk_manual_inventory_receipt_line_company_item": ("company_id", "item_id"),
            "fk_manual_inventory_receipt_line_company_order_po_item": ("company_id", "purchase_order_id", "purchase_order_item_id"),
        },
        InventoryMovement: {
            "fk_inventory_movement_company_warehouse": ("company_id", "warehouse_id"),
            "fk_inventory_movement_company_item": ("company_id", "item_id"),
            "fk_inventory_movement_company_warehouse_bin": ("company_id", "warehouse_id", "bin_id"),
            "fk_inventory_movement_company_receipt_line": ("company_id", "receipt_line_id"),
            "fk_inventory_movement_company_manual_receipt_line": ("company_id", "source_receipt_line_id"),
        },
        InventoryMovementTracking: {
            "fk_inventory_movement_tracking_company_movement": ("company_id", "movement_id"),
        },
        InventoryBalance: {
            "fk_inventory_balance_company_warehouse": ("company_id", "warehouse_id"),
            "fk_inventory_balance_company_item": ("company_id", "item_id"),
            "fk_inventory_balance_company_warehouse_bin": ("company_id", "warehouse_id", "bin_id"),
        },
        InventoryValuationBalance: {
            "fk_inventory_valuation_company_item": ("company_id", "item_id"),
            "fk_inventory_valuation_company_warehouse": ("company_id", "warehouse_id"),
        },
        InventoryCostTransaction: {
            "fk_inventory_cost_company_item": ("company_id", "item_id"),
            "fk_inventory_cost_company_warehouse": ("company_id", "warehouse_id"),
            "fk_inventory_cost_company_movement": ("company_id", "movement_id"),
            "fk_inventory_cost_company_reference_movement": ("company_id", "reference_movement_id"),
            "fk_inventory_cost_company_journal_entry": ("company_id", "journal_entry_id"),
        },
        InventoryCostAdjustment: {
            "fk_inventory_cost_adjustment_company_item": ("company_id", "item_id"),
            "fk_inventory_cost_adjustment_company_warehouse": ("company_id", "warehouse_id"),
            "fk_inventory_cost_adjustment_company_invoice": ("company_id", "invoice_id"),
            "fk_inventory_cost_adjustment_company_invoice_line": ("company_id", "invoice_id", "invoice_line_id"),
            "fk_inventory_cost_adjustment_company_journal": ("company_id", "journal_entry_id"),
        },
        InventoryInvoiceCostSettlement: {
            "fk_inventory_invoice_settlement_company_invoice": ("company_id", "invoice_id"),
            "fk_inventory_invoice_settlement_company_invoice_line": ("company_id", "invoice_id", "invoice_line_id"),
            "fk_inventory_invoice_settlement_company_item": ("company_id", "item_id"),
            "fk_inventory_invoice_settlement_company_journal": ("company_id", "journal_entry_id"),
            "fk_inventory_invoice_settlement_company_po": ("company_id", "purchase_order_id"),
            "fk_inventory_invoice_settlement_company_po_line": ("company_id", "purchase_order_id", "purchase_order_item_id"),
            "fk_inventory_invoice_settlement_company_manual_po": ("company_id", "manual_purchase_order_id"),
            "fk_inventory_invoice_settlement_company_manual_po_line": ("company_id", "manual_purchase_order_id", "manual_purchase_order_item_id"),
        },
        InventoryLotBalance: {
            "fk_inventory_lot_balance_company_warehouse": ("company_id", "warehouse_id"),
            "fk_inventory_lot_balance_company_item": ("company_id", "item_id"),
            "fk_inventory_lot_balance_company_warehouse_bin": ("company_id", "warehouse_id", "bin_id"),
            "fk_inventory_lot_balance_company_item_lot": ("company_id", "item_id", "lot_id"),
        },
        InventorySerial: {
            "fk_inventory_serial_company_item": ("company_id", "item_id"),
            "fk_inventory_serial_company_lot": ("company_id", "lot_id"),
            "fk_inventory_serial_company_item_lot": ("company_id", "item_id", "lot_id"),
            "fk_inventory_serial_company_current_warehouse": ("company_id", "current_warehouse_id"),
            "fk_inventory_serial_company_current_warehouse_bin": ("company_id", "current_warehouse_id", "current_bin_id"),
            "fk_inventory_serial_company_last_movement": ("company_id", "last_movement_id"),
        },
        InventoryWACReplayAdjustment: {
            "fk_inventory_wac_replay_company_item": ("company_id", "item_id"),
            "fk_inventory_wac_replay_company_invoice": ("company_id", "invoice_id"),
            "fk_inventory_wac_replay_company_invoice_line": ("company_id", "invoice_id", "invoice_line_id"),
            "fk_inventory_wac_replay_company_journal": ("company_id", "journal_entry_id"),
        },
    }

    for model, required in expected.items():
        actual = {
            constraint.name: tuple(constraint.column_keys)
            for constraint in model.__table__.foreign_key_constraints
        }
        for name, columns in required.items():
            assert actual.get(name) == columns, (model.__name__, name, actual.get(name))



def test_receipt_inspection_requires_exactly_one_tenant_scoped_po_source():
    checks = {
        constraint.name for constraint in ProcurementReceiptInspection.__table__.constraints
        if constraint.__class__.__name__ == "CheckConstraint"
    }
    assert "ck_proc_receipt_inspection_exactly_one_po_source" in checks
    assert ProcurementReceiptInspection.__table__.c.purchase_order_id.nullable is True
    assert ProcurementReceiptInspection.__table__.c.purchase_order_item_id.nullable is True
    assert ProcurementReceiptInspection.__table__.c.manual_purchase_order_id.nullable is True
    assert ProcurementReceiptInspection.__table__.c.manual_purchase_order_item_id.nullable is True
    unique_constraints = {
        constraint.name: tuple(constraint.columns.keys())
        for constraint in ProcurementReceiptInspection.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert unique_constraints["uq_proc_receipt_inspection_manual_receipt_line"] == (
        "company_id", "manual_receipt_id", "manual_purchase_order_item_id"
    )


def test_receipt_headers_expose_exact_order_unique_keys():
    for model, expected in (
        (InventoryReceipt, ("company_id", "id", "purchase_order_id")),
        (ManualInventoryReceipt, ("company_id", "id", "purchase_order_id")),
    ):
        uniques = {
            tuple(constraint.columns.keys())
            for constraint in model.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        assert expected in uniques

    assert InventoryReceiptLine.__table__.c.purchase_order_id.nullable is False
    assert ManualInventoryReceiptLine.__table__.c.purchase_order_id.nullable is False


def test_invoice_and_settlement_po_source_schema_is_exact_and_tenant_scoped():
    invoice_uniques = {
        tuple(constraint.columns.keys())
        for constraint in AccountsInvoice.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("company_id", "id", "purchase_order_id") in invoice_uniques
    assert ("company_id", "id", "manual_purchase_order_id") in invoice_uniques

    for model, expected in (
        (PurchaseOrderItem, ("company_id", "purchase_order_id", "id")),
        (ManualPurchaseOrderItem, ("company_id", "purchase_order_id", "id")),
    ):
        uniques = {
            tuple(constraint.columns.keys())
            for constraint in model.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        assert expected in uniques

    cheque_request_uniques = {
        tuple(constraint.columns.keys())
        for constraint in ChequeRequest.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("company_id", "id") in cheque_request_uniques

    invoice_line_checks = {
        constraint.name for constraint in AccountsInvoiceLine.__table__.constraints
        if constraint.__class__.__name__ == "CheckConstraint"
    }
    assert "ck_accounts_invoice_line_exactly_one_po_source" in invoice_line_checks

    settlement_checks = {
        constraint.name for constraint in InventoryInvoiceCostSettlement.__table__.constraints
        if constraint.__class__.__name__ == "CheckConstraint"
    }
    assert "ck_inventory_invoice_settlement_exactly_one_po_source" in settlement_checks
    assert "ck_inventory_invoice_settlement_legacy_line_matches_source" in settlement_checks


@pytest.fixture
def costing_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        user = User(
            phone="+971500000091",
            full_name="Inventory Cost Test",
            hashed_password="test-password",
            role="client",
        )
        company = Company(name="Cost Test Company", country="AE", currency="AED")
        db.add_all([user, company])
        db.flush()
        warehouses = [
            InventoryWarehouse(
                company_id=company.id,
                warehouse_code=f"COST-{index}",
                name=f"Cost warehouse {index}",
                created_by=user.id,
                is_active=True,
            )
            for index in (1, 2)
        ]
        item = InventoryItem(
            company_id=company.id,
            sku="COST-ITEM-001",
            name="Weighted average test item",
            unit="EA",
            minimum_stock=Decimal("0"),
            tracking_mode="none",
            created_by=user.id,
            is_active=True,
        )
        db.add_all([*warehouses, item])
        db.flush()
        bins = {
            warehouse.id: InventoryBin(
                company_id=company.id,
                warehouse_id=warehouse.id,
                bin_code="DEFAULT",
                name="Default bin",
                is_default=True,
                is_active=True,
                created_by=user.id,
            )
            for warehouse in warehouses
        }
        db.add_all(list(bins.values()))
        db.commit()
        yield {
            "db": db,
            "user": user,
            "company": company,
            "warehouses": warehouses,
            "bins": bins,
            "item": item,
        }
    Base.metadata.drop_all(engine)
    engine.dispose()


def movement(context, warehouse, movement_type, quantity=Decimal("1")):
    row = InventoryMovement(
        id=str(uuid4()),
        company_id=context["company"].id,
        warehouse_id=warehouse.id,
        item_id=context["item"].id,
        movement_type=movement_type,
        quantity=Decimal(str(quantity)),
        created_by=context["user"].id,
    )
    context["db"].add(row)
    context["db"].flush()
    incoming_types = {"receipt", "opening_balance", "adjustment_in", "transfer_in", "stock_return"}
    outgoing_types = {"issue", "adjustment_out", "transfer_out"}
    if movement_type in incoming_types | outgoing_types:
        balance = context["db"].scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == context["company"].id,
            InventoryBalance.warehouse_id == warehouse.id,
            InventoryBalance.item_id == context["item"].id,
            InventoryBalance.bin_id == context["bins"][warehouse.id].id,
        ))
        if balance is None and movement_type in incoming_types:
            balance = InventoryBalance(
                company_id=context["company"].id,
                warehouse_id=warehouse.id,
                item_id=context["item"].id,
                bin_id=context["bins"][warehouse.id].id,
                quantity=Decimal("0"),
            )
            context["db"].add(balance)
        if balance is not None:
            delta = Decimal(str(quantity))
            balance.quantity += delta if movement_type in incoming_types else -delta
            context["db"].flush()
    return row


def pool_for(context, warehouse):
    return context["db"].scalar(select(InventoryValuationBalance).where(
        InventoryValuationBalance.company_id == context["company"].id,
        InventoryValuationBalance.warehouse_id == warehouse.id,
        InventoryValuationBalance.item_id == context["item"].id,
    ))


def test_moving_weighted_average_receipts_and_issues(costing_db):
    ctx = costing_db
    db, warehouse, item = ctx["db"], ctx["warehouses"][0], ctx["item"]

    first = movement(ctx, warehouse, "receipt", Decimal("10"))
    first_tx = receive_cost(
        db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=first, quantity=Decimal("10"),
        unit_price=Decimal("10"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    repeated_tx = receive_cost(
        db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=first, quantity=Decimal("10"),
        unit_price=Decimal("10"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    assert repeated_tx.id == first_tx.id
    with pytest.raises(HTTPException) as retry_error:
        receive_cost(
            db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=first, quantity=Decimal("10"),
            unit_price=Decimal("11"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )
    assert retry_error.value.status_code == 409

    second = movement(ctx, warehouse, "receipt", Decimal("10"))
    second_tx = receive_cost(
        db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=second, quantity=Decimal("10"),
        unit_price=Decimal("20"), purchase_currency="AED",
        exchange_rate=Decimal("1"), user_id=ctx["user"].id,
    )

    pool = pool_for(ctx, warehouse)
    assert pool.quantity == Decimal("20.0000")
    assert pool.total_cost == Decimal("300.0000")
    assert pool.average_unit_cost == Decimal("15.00000000")
    assert first_tx.total_cost == Decimal("100.0000")
    assert second_tx.total_cost == Decimal("200.0000")

    issue = movement(ctx, warehouse, "issue", Decimal("5"))
    issue_tx = issue_cost(
        db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=issue, quantity=Decimal("5"),
        user_id=ctx["user"].id,
    )
    assert issue_tx.total_cost == Decimal("75.0000")
    assert pool.quantity == Decimal("15.0000")
    assert pool.total_cost == Decimal("225.0000")
    assert pool.average_unit_cost == Decimal("15.00000000")
    assert issue_tx.accounting_status == "pending_period"

    late_replay = receive_cost(
        db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=first, quantity=Decimal("10"),
        unit_price=Decimal("10"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    assert late_replay.id == first_tx.id
    assert pool.quantity == Decimal("15.0000")
    assert pool.total_cost == Decimal("225.0000")


def test_receipt_cost_rejects_unit_cost_above_database_precision(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("1"))

    with pytest.raises(HTTPException, match="supported inventory precision"):
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("1"),
            unit_price=Decimal("1000000000000"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )

    assert pool_for(ctx, warehouse) is None


def test_receipt_cost_rejects_exchange_rate_above_column_precision(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("1"))

    with pytest.raises(HTTPException, match="supported database precision"):
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("1"),
            unit_price=Decimal("1"), purchase_currency="USD",
            exchange_rate=Decimal("10000000000"), user_id=ctx["user"].id,
        )

    assert pool_for(ctx, warehouse) is None


def test_foreign_currency_receipt_is_converted_to_company_base_currency(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("3"))
    tx = receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("3"),
        unit_price=Decimal("10"), purchase_currency="USD",
        exchange_rate=Decimal("3.67"), user_id=ctx["user"].id,
    )
    assert tx.currency == "AED"
    assert tx.unit_cost == Decimal("36.70000000")
    assert tx.total_cost == Decimal("110.1000")
    assert pool_for(ctx, warehouse).average_unit_cost == Decimal("36.70000000")


def test_receipt_cost_blocks_existing_physical_to_valuation_mismatch(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    first = movement(ctx, warehouse, "receipt", Decimal("2"))
    receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=first, quantity=Decimal("2"),
        unit_price=Decimal("5"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    balance = ctx["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == ctx["company"].id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == ctx["bins"][warehouse.id].id,
    ))
    balance.quantity += Decimal("1")
    ctx["db"].flush()
    second = movement(ctx, warehouse, "receipt", Decimal("1"))

    with pytest.raises(HTTPException, match="Physical on-hand quantity does not match"):
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=second, quantity=Decimal("1"),
            unit_price=Decimal("5"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )


def test_issue_cost_blocks_existing_physical_to_valuation_mismatch(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("2"))
    receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("2"),
        unit_price=Decimal("5"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    balance = ctx["db"].scalar(select(InventoryBalance).where(
        InventoryBalance.company_id == ctx["company"].id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == item.id,
        InventoryBalance.bin_id == ctx["bins"][warehouse.id].id,
    ))
    balance.quantity += Decimal("1")
    ctx["db"].flush()
    issue = movement(ctx, warehouse, "issue", Decimal("1"))

    with pytest.raises(HTTPException, match="Physical on-hand quantity does not match"):
        issue_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=issue, quantity=Decimal("1"),
            user_id=ctx["user"].id,
        )


def test_transfer_preserves_cost_without_changing_company_total(costing_db):
    ctx = costing_db
    source, destination = ctx["warehouses"]
    item = ctx["item"]
    receipt = movement(ctx, source, "receipt", Decimal("10"))
    receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=source.id,
        item_id=item.id, movement=receipt, quantity=Decimal("10"),
        unit_price=Decimal("5"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    transfer_reference = "TRANSFER-TEST-001"
    outgoing = movement(ctx, source, "transfer_out", Decimal("4"))
    incoming = movement(ctx, destination, "transfer_in", Decimal("4"))
    outgoing.reference_type = incoming.reference_type = "stock_transfer"
    outgoing.reference_id = incoming.reference_id = transfer_reference
    source_tx, destination_tx = transfer_cost(
        ctx["db"], company_id=ctx["company"].id,
        source_warehouse_id=source.id, destination_warehouse_id=destination.id,
        item_id=item.id, outgoing=outgoing, incoming=incoming,
        quantity=Decimal("4"), user_id=ctx["user"].id,
    )
    assert source_tx.total_cost == Decimal("20.0000")
    assert destination_tx.total_cost == Decimal("20.0000")
    assert pool_for(ctx, source).total_cost == Decimal("30.0000")
    assert pool_for(ctx, destination).total_cost == Decimal("20.0000")
    assert pool_for(ctx, source).total_cost + pool_for(ctx, destination).total_cost == Decimal("50.0000")
    retried_source, retried_destination = transfer_cost(
        ctx["db"], company_id=ctx["company"].id,
        source_warehouse_id=source.id, destination_warehouse_id=destination.id,
        item_id=item.id, outgoing=outgoing, incoming=incoming,
        quantity=Decimal("4"), user_id=ctx["user"].id,
    )
    assert retried_source.id == source_tx.id
    assert retried_destination.id == destination_tx.id
    assert pool_for(ctx, source).quantity == Decimal("6.0000")
    assert pool_for(ctx, destination).quantity == Decimal("4.0000")
    assert source_tx.accounting_status == "not_required"
    assert destination_tx.accounting_status == "not_required"


def test_partial_returns_reinstate_original_issue_cost_without_rounding_drift(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("10"))
    receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("10"),
        unit_price=Decimal("7.25"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    issue = movement(ctx, warehouse, "issue", Decimal("4"))
    issue_tx = issue_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=issue, quantity=Decimal("4"),
        user_id=ctx["user"].id,
    )
    returned = []
    for quantity in (Decimal("1"), Decimal("3")):
        return_movement = movement(ctx, warehouse, "stock_return", quantity)
        return_movement.reference_type = "stock_issue"
        return_movement.reference_id = issue.id
        returned.append(return_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=return_movement,
            issue_movement_id=issue.id, quantity=quantity,
            user_id=ctx["user"].id,
        ))
    assert sum((row.total_cost for row in returned), Decimal("0")) == issue_tx.total_cost
    assert pool_for(ctx, warehouse).quantity == Decimal("10.0000")
    assert pool_for(ctx, warehouse).total_cost == Decimal("72.5000")


def test_return_cost_rejects_movement_quantity_mismatch(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("2"))
    receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("2"),
        unit_price=Decimal("5"), purchase_currency="AED",
        exchange_rate=None, user_id=ctx["user"].id,
    )
    issue = movement(ctx, warehouse, "issue", Decimal("1"))
    issue_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=issue, quantity=Decimal("1"),
        user_id=ctx["user"].id,
    )
    returned = movement(ctx, warehouse, "stock_return", Decimal("1"))
    returned.reference_type = "stock_issue"
    returned.reference_id = issue.id
    with pytest.raises(HTTPException) as error:
        return_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=returned, issue_movement_id=issue.id,
            quantity=Decimal("2"), user_id=ctx["user"].id,
        )
    assert error.value.status_code == 409
    assert "must match the source return movement" in error.value.detail


def test_idempotent_stock_replay_requires_existing_cost_transaction(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    issue = movement(ctx, warehouse, "issue", Decimal("1"))
    with pytest.raises(HTTPException) as error:
        inventory_operations._require_existing_cost_transaction(
            ctx["db"], company_id=ctx["company"].id,
            movement=issue, movement_type="issue",
        )
    assert error.value.status_code == 409
    assert "no matching valuation record" in error.value.detail


def test_stock_replay_rejects_new_tracking_selections_for_untracked_item(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    issue = movement(ctx, warehouse, "issue", Decimal("1"))

    with pytest.raises(HTTPException) as error:
        inventory_operations._assert_replay_tracking_matches_request(
            ctx["db"], company_id=ctx["company"].id, item=item,
            movement=issue,
            lot_allocations=[inventory_tracking.TrackingLotAllocationInput(
                lot_id=str(uuid4()), quantity=Decimal("1"),
            )],
            serial_ids=[],
        )

    assert error.value.status_code == 409
    assert "different lot allocations or serial selections" in error.value.detail


def test_reservation_release_replay_checks_quantity_and_tracking(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    reservation = movement(ctx, warehouse, "stock_reservation", Decimal("2"))
    release = movement(ctx, warehouse, "stock_reservation_release", Decimal("1"))
    release.reference_type = "stock_reservation"
    release.reference_id = reservation.id
    data = inventory_operations.StockReservationRelease(
        quantity=Decimal("1"), request_id="release-1",
    )

    inventory_operations._assert_reservation_release_replay(
        ctx["db"], company_id=ctx["company"].id, item=item,
        reservation=reservation, release=release, data=data,
    )

    with pytest.raises(HTTPException) as error:
        inventory_operations._assert_reservation_release_replay(
            ctx["db"], company_id=ctx["company"].id, item=item,
            reservation=reservation, release=release,
            data=inventory_operations.StockReservationRelease(
                quantity=Decimal("2"), request_id="release-1",
            ),
        )
    assert error.value.status_code == 409


def test_final_serial_reservation_release_defaults_to_only_remaining_serials(costing_db):
    ctx = costing_db
    db, warehouse, item = ctx["db"], ctx["warehouses"][0], ctx["item"]
    item.tracking_mode = "serial"
    bin_row = InventoryBin(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        bin_code="SERIAL-RESERVE",
        name="Serial reservation bin",
        created_by=ctx["user"].id,
    )
    db.add(bin_row)
    db.flush()
    reservation = movement(ctx, warehouse, "stock_reservation", Decimal("2"))
    reservation.bin_id = bin_row.id
    first_release = movement(ctx, warehouse, "stock_reservation_release", Decimal("1"))
    first_release.bin_id = bin_row.id
    first_release.reference_type = "stock_reservation"
    first_release.reference_id = reservation.id
    serials = [
        InventorySerial(
            company_id=ctx["company"].id, item_id=item.id,
            serial_number=f"SERIAL-{index}",
            current_warehouse_id=warehouse.id, current_bin_id=bin_row.id,
            status="reserved", created_by=ctx["user"].id,
        )
        for index in (1, 2)
    ]
    db.add_all(serials)
    db.flush()
    db.add_all([
        InventoryMovementTracking(
            company_id=ctx["company"].id, item_id=item.id, movement_id=reservation.id,
            serial_id=serial.id, quantity=Decimal("1"),
        )
        for serial in serials
    ])
    serials[0].status = "in_stock"
    db.add(InventoryMovementTracking(
        company_id=ctx["company"].id, item_id=item.id, movement_id=first_release.id,
        serial_id=serials[0].id, quantity=Decimal("1"),
    ))
    final_release = movement(ctx, warehouse, "stock_reservation_release", Decimal("1"))
    final_release.bin_id = bin_row.id
    final_release.reference_type = "stock_reservation"
    final_release.reference_id = reservation.id
    db.flush()

    inventory_tracking.apply_reservation_release_tracking(
        db=db, company_id=ctx["company"].id, item=item,
        reservation=reservation, release_movement=final_release,
        lot_allocations=None, serial_ids=None,
    )
    db.flush()

    final_rows = db.scalars(select(InventoryMovementTracking).where(
        InventoryMovementTracking.movement_id == final_release.id,
    )).all()
    assert [row.serial_id for row in final_rows] == [serials[1].id]
    assert serials[1].status == "in_stock"


def test_opening_balance_replay_rejects_changed_tracking_selection(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    opening = movement(ctx, warehouse, "opening_balance", Decimal("1"))

    with pytest.raises(HTTPException) as error:
        inventory_operations._assert_opening_replay_tracking(
            ctx["db"], company_id=ctx["company"].id, item=item,
            movement=opening,
            lot_allocations=[inventory.LotAllocationInput(
                lot_number="LOT-CHANGED", quantity=Decimal("1"),
            )],
            serial_numbers=[],
        )

    assert error.value.status_code == 409
    assert "different or incomplete lot/serial selections" in error.value.detail


def test_stock_replay_accepts_unchanged_untracked_selection(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    issue = movement(ctx, warehouse, "issue", Decimal("1"))

    inventory_operations._assert_replay_tracking_matches_request(
        ctx["db"], company_id=ctx["company"].id, item=item,
        movement=issue, lot_allocations=[], serial_ids=[],
    )


def test_idempotent_stock_replay_requires_complete_serial_tracking(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    item.tracking_mode = "serial"
    issue = movement(ctx, warehouse, "issue", Decimal("1"))
    with pytest.raises(HTTPException) as error:
        inventory_operations._assert_existing_tracking_history(
            ctx["db"], company_id=ctx["company"].id,
            item=item, movement=issue,
        )
    assert error.value.status_code == 409
    assert "incomplete or inconsistent lot/serial tracking" in error.value.detail


def test_issue_cost_rejects_movement_quantity_mismatch(costing_db):
    ctx = costing_db
    warehouse = ctx["warehouses"][0]
    issue = movement(ctx, warehouse, "issue", Decimal("1"))
    with pytest.raises(HTTPException) as error:
        issue_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=ctx["item"].id, movement=issue, quantity=Decimal("2"),
            user_id=ctx["user"].id,
        )
    assert error.value.status_code == 409
    assert "must match the source movement" in error.value.detail


def test_issue_cannot_make_valued_inventory_negative(costing_db):
    ctx = costing_db
    warehouse = ctx["warehouses"][0]
    issue = movement(ctx, warehouse, "issue")
    with pytest.raises(HTTPException) as error:
        issue_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=ctx["item"].id, movement=issue, quantity=Decimal("1"),
            user_id=ctx["user"].id,
        )
    assert error.value.status_code == 409


def test_foreign_currency_receipt_preserves_original_fx_audit(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("2"))
    tx = receive_cost(
        ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, movement=receipt, quantity=Decimal("2"),
        unit_price=Decimal("10"), purchase_currency="USD",
        exchange_rate=Decimal("3.6725"), user_id=ctx["user"].id,
    )
    assert tx.currency == "AED"
    assert tx.source_currency == "USD"
    assert tx.exchange_rate == Decimal("3.67250000")


def test_receipt_cost_rejects_pool_average_above_column_precision(costing_db):
    ctx = costing_db
    db, warehouse, item = ctx["db"], ctx["warehouses"][0], ctx["item"]
    pool = InventoryValuationBalance(
        company_id=ctx["company"].id, warehouse_id=warehouse.id, item_id=item.id,
        currency="AED", quantity=Decimal("0.0001"),
        total_cost=Decimal("1000000000000000"),
        average_unit_cost=Decimal("999999999999.99999999"),
    )
    db.add(pool)
    db.add(InventoryBalance(
        company_id=ctx["company"].id, warehouse_id=warehouse.id,
        item_id=item.id, quantity=Decimal("0.0001"),
    ))
    db.flush()
    receipt = movement(ctx, warehouse, "receipt", Decimal("1"))
    with pytest.raises(HTTPException, match="supported database precision"):
        receive_cost(
            db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("1"),
            unit_price=Decimal("0"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )


def test_receipt_cost_rejects_non_finite_price_and_exchange_rate(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("1"))
    with pytest.raises(HTTPException) as rate_error:
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("1"),
            unit_price=Decimal("10"), purchase_currency="USD",
            exchange_rate=Decimal("NaN"), user_id=ctx["user"].id,
        )
    assert rate_error.value.status_code == 422
    with pytest.raises(HTTPException) as price_error:
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("1"),
            unit_price=Decimal("NaN"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )
    assert price_error.value.status_code == 422


def test_receipt_cost_rejects_movement_quantity_mismatch(costing_db):
    ctx = costing_db
    warehouse, item = ctx["warehouses"][0], ctx["item"]
    receipt = movement(ctx, warehouse, "receipt", Decimal("1"))
    with pytest.raises(HTTPException) as error:
        receive_cost(
            ctx["db"], company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("2"),
            unit_price=Decimal("8"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )
    assert error.value.status_code == 409
    assert "must match the source movement" in error.value.detail
    assert pool_for(ctx, warehouse) is None


def test_receipt_does_not_mix_unvalued_legacy_on_hand_stock(costing_db):
    ctx = costing_db
    db, warehouse, item = ctx["db"], ctx["warehouses"][0], ctx["item"]
    bin_row = InventoryBin(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        bin_code="LEGACY",
        name="Legacy stock bin",
        is_default=True,
        is_active=True,
        created_by=ctx["user"].id,
    )
    db.add(bin_row)
    db.flush()
    db.add(InventoryBalance(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_row.id,
        quantity=Decimal("5"),
    ))
    db.flush()
    receipt = movement(ctx, warehouse, "receipt", Decimal("2"))
    with pytest.raises(HTTPException) as error:
        receive_cost(
            db, company_id=ctx["company"].id, warehouse_id=warehouse.id,
            item_id=item.id, movement=receipt, quantity=Decimal("2"),
            unit_price=Decimal("8"), purchase_currency="AED",
            exchange_rate=None, user_id=ctx["user"].id,
        )
    assert error.value.status_code == 409
    assert pool_for(ctx, warehouse) is None


def test_inventory_reconciliation_reports_physical_to_valuation_mismatch(costing_db, monkeypatch):
    ctx = costing_db
    db = ctx["db"]
    warehouse = ctx["warehouses"][0]
    item = ctx["item"]
    bin_row = InventoryBin(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        bin_code="RECON-01",
        name="Reconciliation bin",
        created_by=ctx["user"].id,
    )
    db.add(bin_row)
    db.flush()
    db.add(InventoryBalance(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        bin_id=bin_row.id,
        quantity=Decimal("8"),
    ))
    db.add(InventoryValuationBalance(
        company_id=ctx["company"].id,
        warehouse_id=warehouse.id,
        item_id=item.id,
        currency="AED",
        quantity=Decimal("7"),
        total_cost=Decimal("70"),
        average_unit_cost=Decimal("10"),
    ))
    db.commit()
    monkeypatch.setattr(inventory, "check_membership", lambda *args, **kwargs: None)

    report = inventory.get_inventory_reconciliation(
        ctx["company"].id, ctx["user"], db,
    )

    assert report["scope"] == "current_balances_not_historical_cutoff"
    assert report["status"] == "missing_inventory_gl_account"
    assert report["summary"]["quantity_mismatch_rows"] == 1
    row = report["items"][0]
    assert row["physical_quantity"] == "8.0000"
    assert row["valuation_quantity"] == "7.0000"
    assert row["quantity_difference"] == "1.0000"
    assert "physical_valuation_quantity_mismatch" in row["issues"]



@pytest.mark.parametrize("movement_type", ["issue", "receipt"])
def test_inventory_cost_journal_replay_rejects_reversed_and_missing_links(movement_type):
    from types import SimpleNamespace

    tx = SimpleNamespace(
        journal_entry_id="journal-1", movement_id="movement-1",
        company_id="company-1", currency="AED", movement_type=movement_type,
        accounting_status="posted",
    )
    journal = SimpleNamespace(
        id="journal-1", reference_type="inventory_cost",
        reference_id="movement-1", idempotency_key="inventory_cost:movement-1",
        currency="AED", base_currency="AED", exchange_rate=Decimal("1"),
        status="posted",
    )
    inventory_costing._assert_inventory_cost_journal_link(
        tx, journal, reversed_posted=False,
    )
    with pytest.raises(HTTPException) as reversed_error:
        inventory_costing._assert_inventory_cost_journal_link(
            tx, journal, reversed_posted=True,
        )
    assert reversed_error.value.status_code == 409

    tx.journal_entry_id = None
    with pytest.raises(HTTPException) as missing_error:
        inventory_costing._assert_inventory_cost_journal_link(
            tx, None, reversed_posted=False,
        )
    assert missing_error.value.status_code == 409


def test_inventory_reconciliation_counts_unposted_cost_journals_as_unresolved():
    assert inventory._count_unresolved_inventory_cost_accounting({
        "posted": {"count": 4},
        "not_required": {"count": 2},
        "zero_value": {"count": 1},
        "pending_period": {"count": 3},
        "draft_created": {"count": 2},
    }) == 5


def test_inventory_reconciliation_treats_unknown_cost_accounting_status_as_unresolved():
    assert inventory._count_unresolved_inventory_cost_accounting({
        "posted": {"count": 1},
        "legacy_unknown": {"count": 2},
    }) == 2


def test_receipt_quantities_enforce_inventory_numeric_precision():
    valid = inventory.ReceiptLineCreate(
        purchase_order_item_id="po-line",
        quantity=Decimal("1.2345"),
    )
    assert valid.quantity == Decimal("1.2345")

    with pytest.raises(ValidationError):
        inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("1.23456"),
        )

    with pytest.raises(ValidationError):
        inventory.LotAllocationInput(
            lot_number="LOT-1",
            quantity=Decimal("0.00001"),
        )



def test_inventory_operations_and_counts_enforce_four_decimal_quantities():
    assert inventory_operations.StockIssueCreate(
        warehouse_id="warehouse", item_id="item", quantity=Decimal("2.1234")
    ).quantity == Decimal("2.1234")

    with pytest.raises(ValidationError):
        inventory_operations.StockTransferCreate(
            source_warehouse_id="source", destination_warehouse_id="destination",
            item_id="item", quantity=Decimal("2.12345"),
        )

    with pytest.raises(ValidationError):
        inventory_tracking.TrackingLotAllocationInput(
            lot_id="lot", quantity=Decimal("0.12345")
        )

    with pytest.raises(ValidationError):
        inventory_adjustments.StockAdjustmentCreate(
            warehouse_id="warehouse", item_id="item",
            counted_quantity=Decimal("1.00001"), reason="physical count",
        )



def test_valuation_seed_replay_rejects_inconsistent_source_and_cost_records():
    from types import SimpleNamespace

    movement = SimpleNamespace(
        id="movement-1", company_id="company-1", warehouse_id="warehouse-1",
        item_id="item-1", movement_type="valuation_seed",
        reference_type="valuation_seed", reference_id="OPEN-1",
        quantity=Decimal("5"),
    )
    tx = SimpleNamespace(
        company_id="company-1", warehouse_id="warehouse-1", item_id="item-1",
        movement_id="movement-1", movement_type="valuation_seed",
        reference_movement_id=None, quantity=Decimal("5"), unit_cost=Decimal("12"),
        total_cost=Decimal("60"), currency="AED", source_currency="AED",
        exchange_rate=Decimal("1"),
    )
    inventory._assert_valuation_seed_replay_integrity(
        movement, tx, company_id="company-1", warehouse_id="warehouse-1",
        item_id="item-1", reference="OPEN-1", currency="AED",
        requested_unit_cost=Decimal("12"),
    )
    tx.total_cost = Decimal("59")
    with pytest.raises(HTTPException) as exc:
        inventory._assert_valuation_seed_replay_integrity(
            movement, tx, company_id="company-1", warehouse_id="warehouse-1",
            item_id="item-1", reference="OPEN-1", currency="AED",
            requested_unit_cost=Decimal("12"),
        )
    assert exc.value.status_code == 409


def test_tracking_history_never_joins_a_foreign_company_movement(costing_db, monkeypatch):
    ctx = costing_db
    db = ctx["db"]
    foreign_company = Company(
        name="Foreign Inventory Company",
        country="AE",
        currency="AED",
    )
    db.add(foreign_company)
    db.flush()
    foreign_warehouse = InventoryWarehouse(
        company_id=foreign_company.id,
        warehouse_code="FOREIGN-TRACK",
        name="Foreign tracking warehouse",
        created_by=ctx["user"].id,
        is_active=True,
    )
    foreign_item = InventoryItem(
        company_id=foreign_company.id,
        sku="FOREIGN-TRACK-ITEM",
        name="Foreign tracking item",
        unit="EA",
        minimum_stock=Decimal("0"),
        tracking_mode="lot",
        created_by=ctx["user"].id,
        is_active=True,
    )
    db.add_all([foreign_warehouse, foreign_item])
    db.flush()
    foreign_serial = InventorySerial(
        company_id=foreign_company.id,
        item_id=foreign_item.id,
        serial_number="FOREIGN-SERIAL-001",
        current_warehouse_id=foreign_warehouse.id,
        status="in_stock",
        created_by=ctx["user"].id,
    )
    db.add(foreign_serial)
    db.flush()
    foreign_movement = InventoryMovement(
        company_id=foreign_company.id,
        warehouse_id=foreign_warehouse.id,
        item_id=foreign_item.id,
        movement_type="receipt",
        quantity=Decimal("1"),
        created_by=ctx["user"].id,
    )
    db.add(foreign_movement)
    db.flush()

    # Simulate a corrupted/malicious cross-tenant tracking reference.
    db.add(
        InventoryMovementTracking(
            company_id=ctx["company"].id,
            item_id=foreign_item.id,
            movement_id=foreign_movement.id,
            serial_id=foreign_serial.id,
            quantity=Decimal("1"),
        )
    )
    db.commit()

    monkeypatch.setattr(
        inventory_tracking,
        "check_membership",
        lambda *args, **kwargs: None,
    )
    rows = inventory_tracking.list_inventory_tracking_history(
        ctx["company"].id,
        user=ctx["user"],
        db=db,
    )
    assert rows == []


def test_foreign_company_balance_does_not_block_bin_deactivation(costing_db, monkeypatch):
    ctx = costing_db
    db = ctx["db"]
    company_id = ctx["company"].id
    target_bin = InventoryBin(
        company_id=company_id,
        warehouse_id=ctx["warehouses"][0].id,
        bin_code="NONDEFAULT",
        name="Non-default bin",
        is_default=False,
        is_active=True,
        created_by=ctx["user"].id,
    )
    foreign_company = Company(
        name="Foreign Bin Balance Company",
        country="AE",
        currency="AED",
    )
    db.add_all([target_bin, foreign_company])
    db.flush()
    foreign_warehouse = InventoryWarehouse(
        company_id=foreign_company.id,
        warehouse_code="FOREIGN-BIN-BALANCE",
        name="Foreign balance warehouse",
        created_by=ctx["user"].id,
        is_active=True,
    )
    foreign_item = InventoryItem(
        company_id=foreign_company.id,
        sku="FOREIGN-BIN-BALANCE-ITEM",
        name="Foreign balance item",
        unit="EA",
        minimum_stock=Decimal("0"),
        tracking_mode="none",
        created_by=ctx["user"].id,
        is_active=True,
    )
    db.add_all([foreign_warehouse, foreign_item])
    db.flush()
    db.add(
        InventoryBalance(
            company_id=foreign_company.id,
            warehouse_id=foreign_warehouse.id,
            item_id=foreign_item.id,
            bin_id=target_bin.id,
            quantity=Decimal("5"),
        )
    )
    db.commit()

    monkeypatch.setattr(
        inventory_bins,
        "check_membership",
        lambda *args, **kwargs: None,
    )
    result = inventory_bins.update_bin(
        company_id,
        target_bin.id,
        inventory_bins.BinUpdate(
            name="Non-default bin",
            is_active=False,
            is_default=False,
        ),
        user=ctx["user"],
        db=db,
    )
    assert result.is_active is False


def test_stock_adjustment_replay_requires_same_resolved_bin():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        inventory_adjustments._assert_stock_adjustment_replay_bin_matches(
            "bin-original", "bin-default"
        )
    assert exc.value.status_code == 409
    inventory_adjustments._assert_stock_adjustment_replay_bin_matches(
        "bin-original", "bin-original"
    )


def test_receipt_number_rejects_whitespace_only_value():
    with pytest.raises(ValidationError):
        inventory.ReceiptCreate(
            warehouse_id="warehouse",
            purchase_order_id="purchase-order",
            receipt_number="   ",
            lines=[inventory.ReceiptLineCreate(
                purchase_order_item_id="po-line",
                quantity=Decimal("1"),
            )],
        )

    valid = inventory.ReceiptCreate(
        warehouse_id="warehouse",
        purchase_order_id="purchase-order",
        receipt_number="  GRN-001  ",
        lines=[inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("1"),
        )],
    )
    assert valid.receipt_number == "GRN-001"



def test_purchase_order_inventory_discount_factor_matches_ap_subtotal_policy():
    class Order:
        subtotal = Decimal("100")
        discount_amount = Decimal("15")

    assert inventory._purchase_order_inventory_discount_factor(Order()) == Decimal("0.85")

    class ExcessDiscountOrder:
        subtotal = Decimal("100")
        discount_amount = Decimal("105")

    with pytest.raises(HTTPException) as exc:
        inventory._purchase_order_inventory_discount_factor(ExcessDiscountOrder())
    assert exc.value.status_code == 409

    class MissingSubtotalOrder:
        subtotal = Decimal("0")
        discount_amount = Decimal("0")

    with pytest.raises(HTTPException) as exc:
        inventory._purchase_order_inventory_discount_factor(MissingSubtotalOrder())
    assert exc.value.status_code == 409


def test_receipt_tracking_identifiers_are_normalized_and_bounded():
    lot = inventory.LotAllocationInput(
        lot_number="  lot-001  ",
        quantity=Decimal("1"),
    )
    assert lot.lot_number == "LOT-001"

    serial_line = inventory.ReceiptLineCreate(
        purchase_order_item_id="po-line",
        quantity=Decimal("2"),
        serial_numbers=[" sn-001 ", "Sn-002"],
    )
    assert serial_line.serial_numbers == ["SN-001", "SN-002"]

    with pytest.raises(ValidationError):
        inventory.LotAllocationInput(
            lot_number="   ",
            quantity=Decimal("1"),
        )

    with pytest.raises(ValidationError):
        inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("1"),
            serial_numbers=["   "],
        )

    with pytest.raises(ValidationError):
        inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("1"),
            serial_numbers=["S" * 121],
        )

    with pytest.raises(ValidationError):
        inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("2"),
            serial_numbers=["serial-1", " SERIAL-1 "],
        )


def test_lot_expiry_date_cannot_precede_manufacture_date():
    with pytest.raises(ValidationError, match="expiry date cannot be earlier"):
        inventory.LotAllocationInput(
            lot_number="LOT-DATE",
            quantity=Decimal("1"),
            manufacture_date=datetime(2026, 5, 2),
            expiry_date=datetime(2026, 5, 1),
        )


def test_receipt_references_respect_inventory_column_lengths():
    valid = inventory.ReceiptCreate(
        warehouse_id="w" * 36,
        purchase_order_id="p" * 36,
        receipt_number="GRN-REF-LIMIT",
        supplier_delivery_note="D" * 120,
        lines=[inventory.ReceiptLineCreate(
            purchase_order_item_id="l" * 36,
            item_id="i" * 36,
            bin_id="b" * 36,
            quantity=Decimal("1"),
        )],
    )
    assert len(valid.supplier_delivery_note) == 120

    with pytest.raises(ValidationError):
        inventory.ReceiptCreate(
            warehouse_id="w" * 37,
            purchase_order_id="purchase-order",
            receipt_number="GRN-TOO-LONG-REF",
            lines=[inventory.ReceiptLineCreate(
                purchase_order_item_id="po-line",
                quantity=Decimal("1"),
            )],
        )

    with pytest.raises(ValidationError):
        inventory.ReceiptCreate(
            warehouse_id="warehouse",
            purchase_order_id="purchase-order",
            receipt_number="GRN-TOO-LONG-NOTE",
            supplier_delivery_note="D" * 121,
            lines=[inventory.ReceiptLineCreate(
                purchase_order_item_id="po-line",
                quantity=Decimal("1"),
            )],
        )

    with pytest.raises(ValidationError):
        inventory.ReceiptLineCreate(
            purchase_order_item_id="L" * 37,
            quantity=Decimal("1"),
        )


def test_receipt_supplier_delivery_note_is_trimmed_and_blank_becomes_null():
    base = {
        "warehouse_id": "warehouse",
        "purchase_order_id": "purchase-order",
        "receipt_number": "GRN-NOTE-NORMALIZE",
        "lines": [inventory.ReceiptLineCreate(
            purchase_order_item_id="po-line",
            quantity=Decimal("1"),
        )],
    }
    assert inventory.ReceiptCreate(
        **base, supplier_delivery_note="  DN-001  "
    ).supplier_delivery_note == "DN-001"
    assert inventory.ReceiptCreate(
        **base, supplier_delivery_note="   "
    ).supplier_delivery_note is None

def test_inventory_receipt_movements_must_reference_the_same_company_item():
    from app.procurement.inventory_models import InventoryMovement, InventoryReceiptLine, ManualInventoryReceiptLine

    movement_fks = {
        constraint.name: (
            tuple(element.parent.name for element in constraint.elements),
            tuple(element.column.name for element in constraint.elements),
        )
        for constraint in InventoryMovement.__table__.foreign_key_constraints
    }
    assert movement_fks["fk_inventory_movement_receipt_line_item"] == (
        ("company_id", "receipt_line_id", "item_id"),
        ("company_id", "id", "item_id"),
    )
    assert movement_fks["fk_inventory_movement_manual_receipt_line_item"] == (
        ("company_id", "source_receipt_line_id", "item_id"),
        ("company_id", "id", "item_id"),
    )
    for table, expected_name in (
        (InventoryReceiptLine.__table__, "uq_inventory_receipt_line_company_item"),
        (ManualInventoryReceiptLine.__table__, "uq_manual_inventory_receipt_line_company_item"),
    ):
        assert any(
            constraint.name == expected_name
            and tuple(constraint.columns.keys()) == ("company_id", "id", "item_id")
            for constraint in table.constraints
        )

def test_receipt_lines_enforce_positive_quantities_and_one_line_per_po_item():
    for table, check_name, unique_name in (
        (
            InventoryReceiptLine.__table__,
            "ck_inventory_receipt_line_quantity_positive",
            "uq_inventory_receipt_line_receipt_po_item",
        ),
        (
            ManualInventoryReceiptLine.__table__,
            "ck_manual_inventory_receipt_line_quantity_positive",
            "uq_manual_inventory_receipt_line_receipt_po_item",
        ),
    ):
        checks = {
            constraint.name: str(constraint.sqltext)
            for constraint in table.constraints
            if constraint.__class__.__name__ == "CheckConstraint"
        }
        assert checks[check_name] == "quantity > 0"
        uniques = {
            constraint.name: tuple(constraint.columns.keys())
            for constraint in table.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        assert uniques[unique_name] == (
            "company_id", "receipt_id", "purchase_order_item_id"
        )



def test_inventory_movement_tracking_is_bound_to_the_exact_item():
    from app.procurement.inventory_models import (
        InventoryMovement,
        InventoryMovementTracking,
        InventoryLot,
        InventorySerial,
        InventoryCostTransaction,
    )

    def foreign_keys(table):
        return {
            constraint.name: (
                tuple(element.parent.name for element in constraint.elements),
                tuple(element.column.name for element in constraint.elements),
            )
            for constraint in table.foreign_key_constraints
        }

    assert "item_id" in InventoryMovementTracking.__table__.columns
    assert InventoryMovement.__table__.constraints
    assert any(
        index.name == "uq_inventory_movement_company_item_id"
        and tuple(column.name for column in index.columns) == ("company_id", "id", "item_id")
        and index.unique
        for index in InventoryMovement.__table__.indexes
    )
    assert any(
        index.name == "uq_inventory_serial_company_item_id"
        and tuple(column.name for column in index.columns) == ("company_id", "item_id", "id")
        and index.unique
        for index in InventorySerial.__table__.indexes
    )

    assert any(
        index.name == "uq_inventory_movement_company_warehouse_item_id"
        and tuple(column.name for column in index.columns) == ("company_id", "id", "warehouse_id", "item_id")
        and index.unique
        for index in InventoryMovement.__table__.indexes
    )

    cost_fks = foreign_keys(InventoryCostTransaction.__table__)
    assert cost_fks["fk_inventory_cost_company_movement_location_item"] == (
        ("company_id", "movement_id", "warehouse_id", "item_id"),
        ("company_id", "id", "warehouse_id", "item_id"),
    )
    assert cost_fks["fk_inventory_cost_company_reference_movement_item"] == (
        ("company_id", "reference_movement_id", "item_id"),
        ("company_id", "id", "item_id"),
    )

    tracking_fks = foreign_keys(InventoryMovementTracking.__table__)
    assert tracking_fks["fk_inventory_movement_tracking_company_movement_item"] == (
        ("company_id", "movement_id", "item_id"),
        ("company_id", "id", "item_id"),
    )
    assert tracking_fks["fk_inventory_movement_tracking_company_item_lot"] == (
        ("company_id", "item_id", "lot_id"),
        ("company_id", "item_id", "id"),
    )
    assert tracking_fks["fk_inventory_movement_tracking_company_item_serial"] == (
        ("company_id", "item_id", "serial_id"),
        ("company_id", "item_id", "id"),
    )
    assert any(
        constraint.name == "uq_inventory_lot_company_item_id"
        and tuple(constraint.columns.keys()) == ("company_id", "item_id", "id")
        for constraint in InventoryLot.__table__.constraints
    )
