"""Manufacturing batch M3: sales automation + MRP (spec Part H 1-13)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import Notification
from app.main import app
from app.models import User
from app.procurement.ar_models import ARCustomer
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, LedgerAccount,
)
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem, InventoryMovement,
    InventoryValuationBalance, InventoryWarehouse,
)
from app.procurement.manufacturing_automation_models import (
    ManufacturingAutomationEvent, ManufacturingDemandAllocation,
    ManufacturingMrpRecommendation, ManufacturingProductionDemand,
)
from app.procurement.manufacturing_models import (
    ManufacturingBom, ManufacturingBomLine, ManufacturingFactory,
    ManufacturingProductConfig, ManufacturingProductionLine,
    ManufacturingRouting, ManufacturingRoutingOperation,
    ManufacturingWorkCenter,
)
from app.procurement.manufacturing_production_models import (
    ManufacturingAccountingEntry, ManufacturingProductionOrder,
)
from app.procurement.models import (
    Company, CompanyMembership, PurchaseRequest, ProcurementSupplier,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder, ManualPurchaseOrderItem,
)
from app.procurement.quality_models import InventoryQualityHold
from app.security import create_access_token


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    people = {
        "admin_a": ("a", "company_admin"),
        "mgr_a": ("a", "production_manager"),
        "planner_a": ("a", "production_planner"),
        "supervisor_a": ("a", "production_supervisor"),
        "sales_mgr_a": ("a", "sales_manager"),
        "sales_user_a": ("a", "sales_user"),
        "finance_a": ("a", "finance_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
        "planner_b": ("b", "production_planner"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha", country="AE", currency="AED"),
            "b": Company(name="Beta", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, tokens = {}, {}
        for name, (key, role) in people.items():
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name, hashed_password="<redacted>",
                        role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            db.add(CompanyMembership(
                company_id=companies[key].id, user_id=user.id, role=role,
                is_active=True))
            tokens[name] = create_access_token(str(user.id),
                                               mfa_verified=True)
        a, b = companies["a"].id, companies["b"].id
        warehouses = {}
        for code in ("WH1", "WH2"):
            wh = InventoryWarehouse(
                company_id=a, warehouse_code=code, name=code,
                created_by=users["admin_a"])
            db.add(wh)
            db.flush()
            bin_row = InventoryBin(
                company_id=a, warehouse_id=wh.id, bin_code="DEFAULT",
                name="Default", is_default=True,
                created_by=users["admin_a"])
            db.add(bin_row)
            db.flush()
            warehouses[code] = (wh.id, bin_row.id)
        items = {}
        for sku, minimum in (("FG", 0), ("RAW", 0), ("BUY", 5),
                             ("NOBOM", 0)):
            item = InventoryItem(
                company_id=a, sku=sku, name=sku, unit="ea",
                minimum_stock=Decimal(minimum),
                created_by=users["admin_a"])
            db.add(item)
            items[sku] = item
        db.flush()
        # RAW stock 1000 @ 10 in WH1; FG/BUY/NOBOM start empty.
        db.add(InventoryBalance(
            company_id=a, warehouse_id=warehouses["WH1"][0],
            item_id=items["RAW"].id, bin_id=warehouses["WH1"][1],
            quantity=Decimal(1000)))
        db.add(InventoryValuationBalance(
            company_id=a, warehouse_id=warehouses["WH1"][0],
            item_id=items["RAW"].id, currency="AED",
            quantity=Decimal(1000), total_cost=Decimal(10000),
            average_unit_cost=Decimal(10)))
        factory = ManufacturingFactory(
            company_id=a, code="F1", name="Factory 1",
            created_by=users["admin_a"])
        db.add(factory)
        db.flush()
        line = ManufacturingProductionLine(
            company_id=a, factory_id=factory.id, code="L1", name="Line 1",
            created_by=users["admin_a"])
        db.add(line)
        db.flush()
        work_center = ManufacturingWorkCenter(
            company_id=a, factory_id=factory.id,
            production_line_id=line.id, code="WC1", name="Assembly",
            labor_rate_per_hour=Decimal(60),
            machine_rate_per_hour=Decimal(30),
            capacity_hours_per_day=Decimal(8),
            created_by=users["admin_a"])
        db.add(work_center)
        db.flush()
        routing = ManufacturingRouting(
            company_id=a, item_id=items["FG"].id, factory_id=factory.id,
            version=1, name="FG routing", status="active",
            effective_from=date(2026, 1, 1), batch_quantity=Decimal(10),
            created_by=users["admin_a"])
        db.add(routing)
        db.flush()
        db.add(ManufacturingRoutingOperation(
            company_id=a, routing_id=routing.id, sequence=10,
            name="Assemble", work_center_id=work_center.id,
            setup_minutes=Decimal(30), run_minutes_per_unit=Decimal(6),
            is_quality_checkpoint=True, created_by=users["admin_a"]))
        bom = ManufacturingBom(
            company_id=a, item_id=items["FG"].id, routing_id=routing.id,
            version=1, name="FG BOM", status="active",
            effective_from=date(2026, 1, 1), output_quantity=Decimal(1),
            output_unit="ea", created_by=users["admin_a"])
        db.add(bom)
        db.flush()
        db.add(ManufacturingBomLine(
            company_id=a, bom_id=bom.id,
            component_item_id=items["RAW"].id, quantity=Decimal(2),
            unit="ea", created_by=users["admin_a"]))
        for sku, procurement in (("FG", "make"), ("RAW", "buy"),
                                 ("BUY", "buy"), ("NOBOM", "make")):
            db.add(ManufacturingProductConfig(
                company_id=a, item_id=items[sku].id,
                procurement_type=procurement,
                default_factory_id=factory.id if procurement == "make"
                else None,
                default_production_line_id=line.id
                if procurement == "make" else None,
                default_warehouse_id=warehouses["WH1"][0],
                lead_time_days=3 if sku == "FG" else 0,
                created_by=users["admin_a"]))
        customer = ARCustomer(company_id=a, customer_code="C-1",
                              name="Customer One")
        customer_b = ARCustomer(company_id=b, customer_code="C-1",
                                name="Beta Customer")
        db.add_all([customer, customer_b])
        today = date.today()
        db.add(FiscalPeriod(
            company_id=a, name="FY", start_date=today - timedelta(days=180),
            end_date=today + timedelta(days=180), status="open"))
        accounts = {}
        for key, code, name, kind, normal, system_key in (
                ("wip", "1210", "WIP", "asset", "debit", None),
                ("labor", "2210", "Labor clearing", "liability", "credit",
                 None),
                ("machine", "2220", "Machine clearing", "liability",
                 "credit", None),
                ("overhead", "2230", "Overhead clearing", "liability",
                 "credit", None),
                ("variance", "5100", "Variance", "expense", "debit", None),
                ("cogs", "5000", "COGS", "expense", "debit", "cogs"),
                ("grni", "2200", "GRNI", "liability", "credit",
                 "accruals")):
            account = LedgerAccount(
                company_id=a, code=code, name=name, account_type=kind,
                normal_balance=normal, system_key=system_key)
            db.add(account)
            accounts[key] = account
        db.commit()
        data = {
            "company_a": a, "company_b": b,
            "warehouse_a": warehouses["WH1"][0],
            "bin_a": warehouses["WH1"][1],
            "warehouse2_a": warehouses["WH2"][0],
            "bin2_a": warehouses["WH2"][1],
            "items": {sku: item.id for sku, item in items.items()},
            "customer_a": customer.id, "bom_id": bom.id,
            "accounts": {k: v.id for k, v in accounts.items()},
            "users": users, "tokens": tokens,
            "session_factory": TestingSession,
        }

    def override_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": f"Bearer {ctx['tokens'][who]}"})


def _mfg(ctx, company="a"):
    return f"/procurement/companies/{ctx[f'company_{company}']}/manufacturing"


def _sales(ctx, company="a"):
    return f"/procurement/companies/{ctx[f'company_{company}']}/sales"


def _set_stock(ctx, sku, quantity, warehouse="warehouse_a", bin_key="bin_a"):
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == ctx["company_a"],
            InventoryBalance.warehouse_id == ctx[warehouse],
            InventoryBalance.item_id == ctx["items"][sku]))
        if balance is None:
            balance = InventoryBalance(
                company_id=ctx["company_a"], warehouse_id=ctx[warehouse],
                item_id=ctx["items"][sku], bin_id=ctx[bin_key],
                quantity=Decimal(quantity))
            db.add(balance)
        else:
            balance.quantity = Decimal(quantity)
        db.commit()


def _config(ctx, **overrides):
    _auth(ctx, "planner_a")
    payload = {
        "enabled": True, "trigger_status": "confirmed",
        "auto_create_demand": True, "auto_create_production_order": True,
        "auto_approve_production_order": False,
        "manual_release_approval": True, "consolidation_enabled": True,
        "default_source_warehouse_id": ctx["warehouse_a"],
        "default_destination_warehouse_id": ctx["warehouse_a"],
    }
    payload.update(overrides)
    response = ctx["client"].put(f"{_mfg(ctx)}/automation-config",
                                 json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _sales_order(ctx, number="SO-1", sku="FG", quantity="10",
                 confirm=True, required_in_days=None):
    _auth(ctx, "sales_user_a")
    payload = {
        "customer_id": ctx["customer_a"], "order_number": number,
        "warehouse_id": ctx["warehouse_a"],
        "lines": [{"item_id": ctx["items"][sku], "quantity": quantity,
                   "unit_price": "100"}],
    }
    if required_in_days is not None:
        payload["requested_delivery_date"] = (
            date.today() + timedelta(days=required_in_days)).isoformat()
    response = ctx["client"].post(f"{_sales(ctx)}/orders", json=payload)
    assert response.status_code == 201, response.text
    order = response.json()
    assert ctx["client"].post(
        f"{_sales(ctx)}/orders/{order['id']}/submit").status_code == 200
    _auth(ctx, "sales_mgr_a")
    response = ctx["client"].post(
        f"{_sales(ctx)}/orders/{order['id']}/approve")
    assert response.status_code == 200, response.text
    order = response.json()
    if confirm:
        response = ctx["client"].post(
            f"{_sales(ctx)}/orders/{order['id']}/confirm", json={})
        assert response.status_code == 200, response.text
        order = response.json()
    return order


def _demands(ctx):
    _auth(ctx, "planner_a")
    response = ctx["client"].get(f"{_mfg(ctx)}/production-demands")
    assert response.status_code == 200, response.text
    return response.json()


def _production_orders(ctx):
    _auth(ctx, "planner_a")
    response = ctx["client"].get(f"{_mfg(ctx)}/production-orders")
    assert response.status_code == 200, response.text
    return response.json()


def _fulfillment(ctx, order_id, who="sales_mgr_a"):
    _auth(ctx, who)
    response = ctx["client"].get(
        f"{_mfg(ctx)}/sales-orders/{order_id}/fulfillment")
    assert response.status_code == 200, response.text
    return response.json()


def _release_and_receipt(ctx, production_id, accepted, rejected="0"):
    _auth(ctx, "planner_a")
    order = ctx["client"].get(
        f"{_mfg(ctx)}/production-orders/{production_id}").json()
    if order["status"] == "planned":
        _auth(ctx, "mgr_a")
        assert ctx["client"].post(
            f"{_mfg(ctx)}/production-orders/{production_id}/approve"
        ).status_code == 200
        order = ctx["client"].get(
            f"{_mfg(ctx)}/production-orders/{production_id}").json()
    if order["status"] == "approved":
        _auth(ctx, "supervisor_a")
        response = ctx["client"].post(
            f"{_mfg(ctx)}/production-orders/{production_id}/release")
        assert response.status_code == 200, response.text
    _auth(ctx, "supervisor_a")
    response = ctx["client"].post(
        f"{_mfg(ctx)}/production-orders/{production_id}"
        "/finished-goods-receipts",
        json={"accepted_quantity": accepted,
              "rejected_quantity": rejected})
    assert response.status_code == 201, response.text
    return response.json()


# Part H 1: sufficient stock -> no production order.
def test_h1_sufficient_stock_no_production_order(ctx):
    _config(ctx)
    _set_stock(ctx, "FG", 20)
    order = _sales_order(ctx, quantity="10")
    assert order["lines"][0]["reserved_quantity"] == "10.0000"
    demand = _demands(ctx)[0]
    assert demand["outcome"] == "stock"
    assert demand["stock_allocated_quantity"] == "10.0000"
    assert demand["quantity_to_produce"] == "0.0000"
    assert _production_orders(ctx) == []
    fulfillment = _fulfillment(ctx, order["id"])
    assert fulfillment["fulfillment_status"] == "ready"
    # Sales view carries no cost fields.
    assert "cost" not in str(fulfillment).lower()


# Part H 2: partial stock -> produce only the missing quantity.
def test_h2_partial_stock_produces_missing_only(ctx):
    _config(ctx)
    _set_stock(ctx, "FG", 3)
    order = _sales_order(ctx, quantity="10")
    assert order["purchase_requests_created"] == []
    demand = _demands(ctx)[0]
    assert demand["outcome"] == "partial"
    assert demand["stock_allocated_quantity"] == "3.0000"
    assert demand["production_allocated_quantity"] == "7.0000"
    assert demand["evaluation"]["raw_materials"][0][
        "required_quantity"] == "14.0000"
    production = _production_orders(ctx)
    assert len(production) == 1
    assert production[0]["planned_quantity"] == "7.0000"
    assert production[0]["status"] == "planned"  # awaiting approval
    assert demand["fulfillment_status"] == "awaiting_approval"
    assert demand["bom_version"] == 1
    assert demand["customer_id"] == ctx["customer_a"]


# Part H 3: insufficient stock -> correct demand, batch/min sizing,
# auto-approve with manual release approval.
def test_h3_insufficient_stock_batch_and_auto_approve(ctx):
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=True, batch_size="6",
            minimum_quantity="5", production_lead_time_days=4,
            delivery_buffer_days=1)
    order = _sales_order(ctx, quantity="10", required_in_days=30)
    demand = _demands(ctx)[0]
    assert demand["outcome"] == "production"
    assert demand["production_allocated_quantity"] == "10.0000"
    production = _production_orders(ctx)[0]
    assert production["planned_quantity"] == "12.0000"  # batch of 6
    assert production["status"] == "approved"  # not released (manual)
    assert demand["fulfillment_status"] == "approved"
    assert demand["expected_delivery_date"] == (
        date.today() + timedelta(days=5)).isoformat()


# Part H 4: repeated events -> no duplicates (idempotency + dedup).
def test_h4_repeated_events_no_duplicates(ctx):
    _config(ctx)
    order = _sales_order(ctx, quantity="10")
    _auth(ctx, "sales_mgr_a")
    for _ in range(2):
        assert ctx["client"].post(
            f"{_sales(ctx)}/orders/{order['id']}/confirm",
            json={}).status_code == 200
    _auth(ctx, "planner_a")
    first = ctx["client"].post(
        f"{_mfg(ctx)}/sales-orders/{order['id']}/process-automation",
        json={"idempotency_key": "evt-1", "force": True})
    assert first.status_code == 200, first.text
    second = ctx["client"].post(
        f"{_mfg(ctx)}/sales-orders/{order['id']}/process-automation",
        json={"idempotency_key": "evt-1", "force": True})
    assert second.json()["deduplicated"] is True
    assert len(_demands(ctx)) == 1
    assert len(_production_orders(ctx)) == 1
    with ctx["session_factory"]() as db:
        assert db.scalar(select(func.count(
            ManufacturingProductionDemand.id))) == 1
        assert db.scalar(select(func.count(
            ManufacturingAutomationEvent.id)).where(
            ManufacturingAutomationEvent.idempotency_key == "evt-1")) == 1


# Part H 5: concurrent/competing sales orders never over-allocate
# stock (approved trigger claims; row locks serialize on PostgreSQL).
def test_h5_competing_orders_no_over_allocation(ctx):
    _config(ctx, trigger_status="approved")
    _set_stock(ctx, "FG", 10)
    first = _sales_order(ctx, number="SO-1", quantity="10", confirm=False)
    second = _sales_order(ctx, number="SO-2", quantity="10", confirm=False)
    demands = {d["sales_order_id"]: d for d in _demands(ctx)}
    assert demands[first["id"]]["outcome"] == "stock"
    assert demands[second["id"]]["stock_allocated_quantity"] == "0.0000"
    assert demands[second["id"]]["production_allocated_quantity"] \
        == "10.0000"
    # Confirming the second order cannot reserve the claimed units.
    _auth(ctx, "sales_mgr_a")
    confirmed = ctx["client"].post(
        f"{_sales(ctx)}/orders/{second['id']}/confirm", json={}).json()
    assert confirmed["lines"][0]["reserved_quantity"] == "0.0000"
    confirmed_first = ctx["client"].post(
        f"{_sales(ctx)}/orders/{first['id']}/confirm", json={}).json()
    assert confirmed_first["lines"][0]["reserved_quantity"] == "10.0000"


# Part H 6: shared batch allocations + consolidation traceability.
def test_h6_shared_batch_and_consolidation(ctx):
    _config(ctx, batch_size="10")
    first = _sales_order(ctx, number="SO-1", quantity="6")
    second = _sales_order(ctx, number="SO-2", quantity="4")
    production = _production_orders(ctx)
    assert len(production) == 1
    assert production[0]["planned_quantity"] == "10.0000"
    demands = {d["sales_order_id"]: d for d in _demands(ctx)}
    assert demands[first["id"]]["production_allocated_quantity"] \
        == "6.0000"
    assert demands[second["id"]]["production_allocated_quantity"] \
        == "4.0000"
    with ctx["session_factory"]() as db:
        allocations = db.scalars(select(ManufacturingDemandAllocation)
                                 .where(
            ManufacturingDemandAllocation.allocation_type
            == "production")).all()
        assert len(allocations) == 2
        assert sum(a.quantity for a in allocations) == Decimal(10)


def test_consolidation_grows_unapproved_order(ctx):
    _config(ctx)  # auto-approve off: orders stay planned
    _sales_order(ctx, number="SO-1", quantity="6")
    _sales_order(ctx, number="SO-2", quantity="5")
    production = _production_orders(ctx)
    assert len(production) == 1
    assert production[0]["planned_quantity"] == "11.0000"
    assert len(_demands(ctx)) == 2


# Part H 7: delay updates + notifications to sales/planners.
def test_h7_delay_status_and_notifications(ctx):
    _config(ctx, production_lead_time_days=10)
    order = _sales_order(ctx, quantity="10", required_in_days=2)
    fulfillment = _fulfillment(ctx, order["id"])
    assert fulfillment["fulfillment_status"] == "delayed"
    assert fulfillment["is_delayed"] is True
    with ctx["session_factory"]() as db:
        types = {n.type for n in db.scalars(select(Notification)).all()}
    assert "manufacturing_automation_delayed" in types
    # Moving the production due date updates the expected delivery.
    production = _production_orders(ctx)[0]
    _auth(ctx, "planner_a")
    later = (date.today() + timedelta(days=20)).isoformat()
    response = ctx["client"].patch(
        f"{_mfg(ctx)}/production-orders/{production['id']}",
        json={"due_date": later})
    assert response.status_code == 200, response.text
    fulfillment = _fulfillment(ctx, order["id"])
    assert fulfillment["expected_delivery_date"] == later
    assert fulfillment["fulfillment_status"] == "delayed"


# Part H 8 + 12: partial production -> FG in inventory -> partial
# delivery.
def test_h8_h12_partial_production_partial_delivery(ctx):
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=False)
    order = _sales_order(ctx, quantity="10")
    production = _production_orders(ctx)[0]
    assert production["status"] == "released"  # auto-released
    receipt = _release_and_receipt(ctx, production["id"], "4")
    assert receipt["stock"]["on_hand"] == "4.0000"
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["items"]["FG"]))
        assert balance.quantity == Decimal(4)
        assert db.scalar(select(func.count(InventoryMovement.id)).where(
            InventoryMovement.movement_type == "receipt",
            InventoryMovement.item_id == ctx["items"]["FG"])) == 1
    _auth(ctx, "sales_mgr_a")
    refreshed = ctx["client"].get(
        f"{_sales(ctx)}/orders/{order['id']}").json()
    assert refreshed["lines"][0]["reserved_quantity"] == "4.0000"
    line_id = refreshed["lines"][0]["id"]
    delivery = ctx["client"].post(
        f"{_sales(ctx)}/orders/{order['id']}/deliveries",
        json={"delivery_number": "D-1",
              "lines": [{"order_line_id": line_id, "quantity": "4"}]})
    assert delivery.status_code == 201, delivery.text
    assert delivery.json()["order_status"] == "partially_delivered"
    fulfillment = _fulfillment(ctx, order["id"])
    assert fulfillment["fulfillment_status"] == "partially_delivered"


# Part H 9: sales modification recalculates; released changes need
# approval.
def test_h9_sales_modify_recalculates_and_released_approval(ctx):
    _config(ctx)
    order = _sales_order(ctx, quantity="10")
    line_id = order["lines"][0]["id"]
    _auth(ctx, "sales_mgr_a")
    response = ctx["client"].patch(
        f"{_sales(ctx)}/orders/{order['id']}",
        json={"lines": [{"order_line_id": line_id, "quantity": "6"}]})
    assert response.status_code == 200, response.text
    production = _production_orders(ctx)
    assert len(production) == 1
    assert production[0]["planned_quantity"] == "6.0000"
    assert _demands(ctx)[0]["required_quantity"] == "6.0000"
    _auth(ctx, "sales_mgr_a")
    response = ctx["client"].patch(
        f"{_sales(ctx)}/orders/{order['id']}",
        json={"lines": [{"order_line_id": line_id, "quantity": "14"}]})
    assert response.status_code == 200, response.text
    production = _production_orders(ctx)
    assert len(production) == 1
    assert production[0]["planned_quantity"] == "14.0000"


def test_h9_released_change_requires_approval(ctx):
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=False)
    order = _sales_order(ctx, quantity="10")
    line_id = order["lines"][0]["id"]
    _auth(ctx, "sales_mgr_a")
    response = ctx["client"].patch(
        f"{_sales(ctx)}/orders/{order['id']}",
        json={"lines": [{"order_line_id": line_id, "quantity": "12"}]})
    assert response.status_code == 200, response.text
    demand = _demands(ctx)[0]
    assert demand["change_approval_required"] is True
    assert _production_orders(ctx)[0]["planned_quantity"] == "10.0000"
    _auth(ctx, "mgr_a")
    response = ctx["client"].post(
        f"{_mfg(ctx)}/production-demands/{demand['id']}/approve-change")
    assert response.status_code == 200, response.text
    quantities = sorted(p["planned_quantity"]
                        for p in _production_orders(ctx))
    assert quantities == ["10.0000", "2.0000"]


# Part H 10: cancel stops unstarted only, protects completed.
def test_h10_cancel_protects_completed_and_stops_unstarted(ctx):
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=False)
    order = _sales_order(ctx, number="SO-1", quantity="10")
    production = _production_orders(ctx)[0]
    _release_and_receipt(ctx, production["id"], "10")
    _auth(ctx, "sales_mgr_a")
    response = ctx["client"].post(
        f"{_sales(ctx)}/orders/{order['id']}/cancel",
        json={"reason": "customer cancelled"})
    assert response.status_code == 200, response.text
    production_after = _production_orders(ctx)[0]
    assert production_after["status"] == "completed"
    demand = _demands(ctx)[0]
    assert demand["status"] == "surplus_review"
    assert demand["surplus_review_required"] is True

    _config(ctx)  # back to manual approval for an unstarted order
    second = _sales_order(ctx, number="SO-2", quantity="15")
    _auth(ctx, "sales_mgr_a")
    assert ctx["client"].post(
        f"{_sales(ctx)}/orders/{second['id']}/cancel",
        json={"reason": "changed mind"}).status_code == 200
    statuses = {p["order_number"]: p["status"]
                for p in _production_orders(ctx)}
    assert "cancelled" in statuses.values()
    demands = {d["sales_order_id"]: d for d in _demands(ctx)}
    assert demands[second["id"]]["status"] == "cancelled"


# Part H 11: quality rejection blocks delivery of rejected quantity.
def test_h11_quality_rejection_blocks(ctx):
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=False)
    order = _sales_order(ctx, quantity="10")
    production = _production_orders(ctx)[0]
    _release_and_receipt(ctx, production["id"], "6", rejected="4")
    with ctx["session_factory"]() as db:
        hold = db.scalar(select(InventoryQualityHold).where(
            InventoryQualityHold.status == "active"))
        assert hold is not None and hold.quantity == Decimal(4)
    demand = _demands(ctx)[0]
    assert demand["status"] == "blocked"
    assert "rejected" in demand["blocked_reason"]
    assert _fulfillment(ctx, order["id"])["fulfillment_status"] \
        == "blocked"
    _auth(ctx, "sales_mgr_a")
    refreshed = ctx["client"].get(
        f"{_sales(ctx)}/orders/{order['id']}").json()
    assert refreshed["lines"][0]["reserved_quantity"] == "6.0000"
    line_id = refreshed["lines"][0]["id"]
    too_much = ctx["client"].post(
        f"{_sales(ctx)}/orders/{order['id']}/deliveries",
        json={"delivery_number": "D-X",
              "lines": [{"order_line_id": line_id, "quantity": "7"}]})
    assert too_much.status_code == 409
    # Planner recalculation creates replacement production for 4.
    _auth(ctx, "planner_a")
    response = ctx["client"].post(
        f"{_mfg(ctx)}/production-demands/{demand['id']}/recalculate")
    assert response.status_code == 200, response.text
    quantities = sorted(p["planned_quantity"]
                        for p in _production_orders(ctx)
                        if p["status"] != "cancelled")
    assert quantities == ["10.0000", "4.0000"]


# Part H 13: finance entries are not duplicated by automation retries.
def test_h13_finance_non_duplicate(ctx):
    _auth(ctx, "finance_a")
    response = ctx["client"].put(
        f"{_mfg(ctx)}/accounting-config",
        json={"wip_account_id": ctx["accounts"]["wip"],
              "labor_clearing_account_id": ctx["accounts"]["labor"],
              "machine_clearing_account_id": ctx["accounts"]["machine"],
              "overhead_clearing_account_id": ctx["accounts"]["overhead"],
              "variance_account_id": ctx["accounts"]["variance"]})
    assert response.status_code == 200, response.text
    _config(ctx, auto_approve_production_order=True,
            manual_release_approval=False)
    order = _sales_order(ctx, quantity="10")
    production = _production_orders(ctx)[0]
    _auth(ctx, "supervisor_a")
    detail = ctx["client"].get(
        f"{_mfg(ctx)}/production-orders/{production['id']}").json()
    requirement = detail["requirements"][0]
    issue = ctx["client"].post(
        f"{_mfg(ctx)}/production-orders/{production['id']}"
        "/material-transactions",
        json={"requirement_id": requirement["id"],
              "transaction_type": "issue", "quantity": "20"})
    assert issue.status_code == 201, issue.text
    _release_and_receipt(ctx, production["id"], "10")
    with ctx["session_factory"]() as db:
        entries_before = db.scalar(select(func.count(
            ManufacturingAccountingEntry.id)))
        journals_before = db.scalar(select(func.count(JournalEntry.id)))
    assert entries_before >= 2
    _auth(ctx, "planner_a")
    for _ in range(2):
        assert ctx["client"].post(
            f"{_mfg(ctx)}/sales-orders/{order['id']}/process-automation",
            json={"idempotency_key": "finance-evt", "force": True}
        ).status_code == 200
    with ctx["session_factory"]() as db:
        assert db.scalar(select(func.count(
            ManufacturingAccountingEntry.id))) == entries_before
        assert db.scalar(select(func.count(JournalEntry.id))) \
            == journals_before


def test_blocked_configuration_and_manual_mode(ctx):
    # Manual mode (no config): legacy shortage purchase request.
    order = _sales_order(ctx, number="SO-MANUAL", sku="FG", quantity="5")
    assert len(order["purchase_requests_created"]) == 1
    assert _demands(ctx) == []
    # Make item without an active BOM: blocked configuration.
    _config(ctx)
    _sales_order(ctx, number="SO-NOBOM", sku="NOBOM", quantity="5")
    demand = _demands(ctx)[0]
    assert demand["outcome"] == "blocked_configuration"
    assert demand["status"] == "blocked"
    assert _production_orders(ctx) == []


def test_mrp_netting_dedup_and_purchase_request(ctx):
    _config(ctx)
    _set_stock(ctx, "RAW", 5)  # BOM needs 20 for SO of 10 FG
    _sales_order(ctx, quantity="10")
    _auth(ctx, "planner_a")
    run = ctx["client"].post(f"{_mfg(ctx)}/mrp/runs", json={})
    assert run.status_code == 201, run.text
    recommendations = run.json()["recommendations"]
    raw = [r for r in recommendations
           if r["item_id"] == ctx["items"]["RAW"]]
    assert len(raw) == 1
    assert raw[0]["recommendation_type"] == "purchase_requisition"
    assert raw[0]["gross_requirement"] == "20.0000"
    assert raw[0]["net_requirement"] == "15.0000"
    # Re-run dedupes: same recommendation, no duplicate.
    run2 = ctx["client"].post(f"{_mfg(ctx)}/mrp/runs", json={}).json()
    raw2 = [r for r in run2["recommendations"]
            if r["item_id"] == ctx["items"]["RAW"]]
    assert raw2[0]["id"] == raw[0]["id"]
    # Shortage -> submitted purchase request, idempotent.
    first = ctx["client"].post(
        f"{_mfg(ctx)}/mrp/recommendations/{raw[0]['id']}"
        "/create-purchase-request")
    assert first.status_code == 200, first.text
    assert first.json()["purchase_request_status"] == "submitted"
    second = ctx["client"].post(
        f"{_mfg(ctx)}/mrp/recommendations/{raw[0]['id']}"
        "/create-purchase-request")
    assert second.json()["purchase_request_id"] \
        == first.json()["purchase_request_id"]
    with ctx["session_factory"]() as db:
        assert db.scalar(select(func.count(PurchaseRequest.id))) == 1


def test_mrp_production_transfer_and_open_po(ctx):
    _config(ctx)
    # BUY below minimum stock in WH1, surplus in WH2 -> transfer.
    _set_stock(ctx, "BUY", 20, warehouse="warehouse2_a", bin_key="bin2_a")
    _auth(ctx, "planner_a")
    run = ctx["client"].post(
        f"{_mfg(ctx)}/mrp/runs",
        json={"warehouse_id": ctx["warehouse_a"]}).json()
    transfers = [r for r in run["recommendations"]
                 if r["recommendation_type"] == "transfer"]
    assert transfers and transfers[0]["item_id"] == ctx["items"]["BUY"]
    assert transfers[0]["transfer_from_warehouse_id"] \
        == ctx["warehouse2_a"]
    # Open issued PO expected receipt reduces RAW net requirement.
    with ctx["session_factory"]() as db:
        supplier = ProcurementSupplier(
            company_id=ctx["company_a"], supplier_code="S-1",
            name="Supplier One")
        db.add(supplier)
        db.flush()
        po = ManualPurchaseOrder(
            company_id=ctx["company_a"], supplier_id=supplier.id,
            po_number="PO-RAW-1", status="issued", currency="AED",
            subtotal=Decimal(100), total_amount=Decimal(100),
            supplier_name_snapshot="Supplier One",
            warehouse_id=ctx["warehouse_a"],
            created_by=ctx["users"]["admin_a"])
        db.add(po)
        db.flush()
        db.add(ManualPurchaseOrderItem(
            company_id=ctx["company_a"], purchase_order_id=po.id,
            item_description="RAW", item_code="RAW",
            quantity=Decimal(12), unit="ea", unit_price=Decimal(10),
            line_total=Decimal(120), currency="AED"))
        db.commit()
    _set_stock(ctx, "RAW", 5)
    _sales_order(ctx, quantity="10")
    _auth(ctx, "planner_a")
    run_response = ctx["client"].post(f"{_mfg(ctx)}/mrp/runs", json={})
    assert run_response.status_code == 201, run_response.text
    run = run_response.json()
    raw = [r for r in run["recommendations"]
           if r["item_id"] == ctx["items"]["RAW"]][0]
    assert raw["open_purchase_order_quantity"] == "12.0000"
    assert raw["net_requirement"] == "3.0000"  # 20 - 5 stock - 12 PO


def test_cross_company_and_role_adversarial(ctx):
    _config(ctx)
    order = _sales_order(ctx, quantity="10")
    demand = _demands(ctx)[0]
    _auth(ctx, "planner_b")
    assert ctx["client"].get(
        f"{_mfg(ctx, 'b')}/production-demands/{demand['id']}"
    ).status_code == 404
    assert ctx["client"].get(
        f"{_mfg(ctx, 'b')}/sales-orders/{order['id']}/fulfillment"
    ).status_code == 404
    assert ctx["client"].post(
        f"{_mfg(ctx, 'b')}/sales-orders/{order['id']}/process-automation",
        json={"force": True}).status_code == 404
    assert ctx["client"].get(
        f"{_mfg(ctx, 'b')}/production-demands").json() == []
    # Cross-company warehouse in config is rejected without leaking.
    response = ctx["client"].put(
        f"{_mfg(ctx, 'b')}/automation-config",
        json={"enabled": True,
              "default_source_warehouse_id": ctx["warehouse_a"]})
    assert response.status_code == 422
    # Auditor is read-only; sales user cannot run automation.
    _auth(ctx, "auditor_a")
    assert ctx["client"].get(
        f"{_mfg(ctx)}/production-demands").status_code == 200
    assert ctx["client"].put(
        f"{_mfg(ctx)}/automation-config",
        json={"enabled": True}).status_code == 403
    _auth(ctx, "sales_user_a")
    assert ctx["client"].post(
        f"{_mfg(ctx)}/mrp/runs", json={}).status_code == 403
    # Demand in company A is untouched by company B attempts.
    assert len(_demands(ctx)) == 1
    assert len(_production_orders(ctx)) == 1
