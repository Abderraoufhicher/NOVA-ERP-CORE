"""Manufacturing batch M2: production orders and execution."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import AuditEvent, Notification
from app.main import app
from app.models import User
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, LedgerAccount,
)
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem, InventoryLot,
    InventoryLotBalance, InventoryMovement,
    InventoryValuationBalance,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.project_models import CostCenter, Project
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
        "operator_a": ("a", "production_operator"),
        "finance_a": ("a", "finance_manager"),
        "gm_a": ("a", "general_manager"),
        "sales_a": ("a", "sales_user"),
        "quality_a": ("a", "quality_user"),
        "accounts_a": ("a", "accounts_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "hr_a": ("a", "hr_manager"),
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
        for name, (company_key, role) in people.items():
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            db.add(CompanyMembership(
                company_id=companies[company_key].id, user_id=user.id,
                role=role, is_active=True))
            tokens[name] = create_access_token(str(user.id),
                                               mfa_verified=True)
        a, b = companies["a"].id, companies["b"].id
        warehouse = InventoryWarehouseSeed(db, a, users["admin_a"])
        items = {}
        for sku, tracking in (("FG", "none"), ("RAW1", "none"),
                              ("RAW2", "none"), ("FGLOT", "lot"),
                              ("RAWLOT", "lot"), ("NOBOM", "none")):
            item = InventoryItem(
                company_id=a, sku=sku, name=sku, unit="ea",
                tracking_mode=tracking, created_by=users["admin_a"])
            db.add(item)
            items[sku] = item
        item_b = InventoryItem(
            company_id=b, sku="FG", name="Beta FG", unit="ea",
            created_by=users["admin_b"])
        db.add(item_b)
        db.flush()
        # Stock + WAC pools: RAW1 100 @ 10, RAW2 100 @ 5, RAWLOT 50 @ 2.
        for sku, qty, total in (("RAW1", 100, 1000), ("RAW2", 100, 500),
                                ("RAWLOT", 50, 100)):
            db.add(InventoryBalance(
                company_id=a, warehouse_id=warehouse.id,
                item_id=items[sku].id, bin_id=warehouse.bin_id,
                quantity=Decimal(qty)))
            db.add(InventoryValuationBalance(
                company_id=a, warehouse_id=warehouse.id,
                item_id=items[sku].id, currency="AED",
                quantity=Decimal(qty), total_cost=Decimal(total),
                average_unit_cost=Decimal(total) / Decimal(qty)))
        lot = InventoryLot(
            company_id=a, item_id=items["RAWLOT"].id,
            lot_number="LOT-RAW-1", created_by=users["admin_a"])
        db.add(lot)
        db.flush()
        db.add(InventoryLotBalance(
            company_id=a, warehouse_id=warehouse.id,
            item_id=items["RAWLOT"].id, bin_id=warehouse.bin_id,
            lot_id=lot.id, quantity=Decimal(50)))
        project = Project(
            company_id=a, project_code="PRJ-1", name="Plant upgrade",
            currency="AED", created_by=users["admin_a"])
        cost_center = CostCenter(
            company_id=a, code="CC-PROD", name="Production",
            created_by=users["admin_a"])
        db.add_all([project, cost_center])
        today = date.today()
        db.add(FiscalPeriod(
            company_id=a, name="FY current",
            start_date=today - timedelta(days=180),
            end_date=today + timedelta(days=180), status="open"))
        accounts = {}
        for key, code, name, kind, normal, system_key in (
                ("wip", "1210", "Work in progress", "asset", "debit", None),
                ("labor", "2210", "Labor clearing", "liability", "credit",
                 None),
                ("machine", "2220", "Machine clearing", "liability",
                 "credit", None),
                ("overhead", "2230", "Overhead clearing", "liability",
                 "credit", None),
                ("variance", "5100", "Manufacturing variance", "expense",
                 "debit", None),
                ("cogs", "5000", "Cost of goods sold", "expense", "debit",
                 "cogs"),
                ("grni", "2200", "GRNI", "liability", "credit", "accruals")):
            account = LedgerAccount(
                company_id=a, code=code, name=name, account_type=kind,
                normal_balance=normal, system_key=system_key)
            db.add(account)
            accounts[key] = account
        db.commit()
        data = {
            "company_a": a, "company_b": b,
            "warehouse_a": warehouse.id, "bin_a": warehouse.bin_id,
            "items": {sku: item.id for sku, item in items.items()},
            "item_b": item_b.id, "lot_raw": lot.id,
            "project_a": project.id, "cost_center_a": cost_center.id,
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


class _Warehouse:
    pass


def InventoryWarehouseSeed(db, company_id, user_id):
    from app.procurement.inventory_models import InventoryWarehouse
    warehouse = InventoryWarehouse(
        company_id=company_id, warehouse_code="WH1", name="Main",
        created_by=user_id)
    db.add(warehouse)
    db.flush()
    bin_record = InventoryBin(
        company_id=company_id, warehouse_id=warehouse.id,
        bin_code="DEFAULT", name="Default", is_default=True,
        created_by=user_id)
    db.add(bin_record)
    db.flush()
    result = _Warehouse()
    result.id = warehouse.id
    result.bin_id = bin_record.id
    return result


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": f"Bearer {ctx['tokens'][who]}"})


def _base(ctx, company="a"):
    return (f"/procurement/companies/{ctx[f'company_{company}']}"
            "/manufacturing")


def _plant(ctx):
    client, base = ctx["client"], _base(ctx)
    _auth(ctx, "planner_a")
    factory = client.post(f"{base}/factories", json={
        "code": "F1", "name": "Factory 1"}).json()
    line = client.post(f"{base}/production-lines", json={
        "factory_id": factory["id"], "code": "L1", "name": "Line 1",
        "capacity_per_day": "100"}).json()
    work_center = client.post(f"{base}/work-centers", json={
        "factory_id": factory["id"], "production_line_id": line["id"],
        "code": "WC1", "name": "Assembly",
        "labor_rate_per_hour": "60", "machine_rate_per_hour": "30",
        "capacity_hours_per_day": "8"}).json()
    return factory, line, work_center


def _bom_and_routing(ctx, work_center_id, item_sku="FG", lines=None):
    client, base = ctx["client"], _base(ctx)
    _auth(ctx, "planner_a")
    routing = client.post(f"{base}/routings", json={
        "item_id": ctx["items"][item_sku], "version": 1,
        "name": f"{item_sku} routing", "effective_from": "2026-01-01",
        "batch_quantity": "10",
        "operations": [{
            "sequence": 10, "name": "Assemble",
            "work_center_id": work_center_id, "setup_minutes": "30",
            "run_minutes_per_unit": "6",
            "is_quality_checkpoint": True}]}).json()
    bom = client.post(f"{base}/boms", json={
        "item_id": ctx["items"][item_sku], "version": 1,
        "name": f"{item_sku} BOM", "effective_from": "2026-01-01",
        "output_quantity": "1", "output_unit": "ea",
        "routing_id": routing["id"],
        "lines": lines or [
            {"component_item_id": ctx["items"]["RAW1"], "quantity": "2",
             "unit": "ea", "scrap_allowance_percent": "10"},
            {"component_item_id": ctx["items"]["RAW2"], "quantity": "1",
             "unit": "ea"}]}).json()
    _auth(ctx, "mgr_a")
    assert client.post(
        f"{base}/routings/{routing['id']}/activate").status_code == 200
    assert client.post(
        f"{base}/boms/{bom['id']}/activate").status_code == 200
    return bom, routing


def _order(ctx, number="PO-1", quantity="10", item_sku="FG", **extra):
    _auth(ctx, "planner_a")
    payload = {
        "order_number": number, "item_id": ctx["items"][item_sku],
        "source_warehouse_id": ctx["warehouse_a"],
        "planned_quantity": quantity,
        "supervisor_user_id": ctx["users"]["supervisor_a"],
        "project_id": ctx["project_a"],
        "cost_center_id": ctx["cost_center_a"],
        "overhead_percent": "10",
        "due_date": (date.today() + timedelta(days=7)).isoformat(),
    }
    payload.update(extra)
    response = ctx["client"].post(
        f"{_base(ctx)}/production-orders", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _released_order(ctx, number="PO-1", quantity="10"):
    factory, line, work_center = _plant(ctx)
    bom, routing = _bom_and_routing(ctx, work_center["id"])
    order = _order(ctx, number, quantity, factory_id=factory["id"],
                   production_line_id=line["id"],
                   work_center_id=work_center["id"])
    client, base = ctx["client"], _base(ctx)
    _auth(ctx, "planner_a")
    planned = client.post(
        f"{base}/production-orders/{order['id']}/plan")
    assert planned.status_code == 200, planned.text
    _auth(ctx, "mgr_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/approve"
    ).status_code == 200
    _auth(ctx, "planner_a")
    released = client.post(
        f"{base}/production-orders/{order['id']}/release")
    assert released.status_code == 200, released.text
    return released.json(), work_center


def _material(ctx, order_id, req_id, txn_type, quantity, who="operator_a",
              **extra):
    _auth(ctx, who)
    payload = {"requirement_id": req_id, "transaction_type": txn_type,
               "quantity": quantity}
    payload.update(extra)
    return ctx["client"].post(
        f"{_base(ctx)}/production-orders/{order_id}/material-transactions",
        json=payload)


def test_lifecycle_partial_quality_costing_and_accounting(ctx):
    order, work_center = _released_order(ctx)
    client, base = ctx["client"], _base(ctx)
    assert order["status"] == "released"
    assert order["shortages"] == []
    reqs = {r["component_item_id"]: r for r in order["requirements"]}
    raw1 = reqs[ctx["items"]["RAW1"]]
    raw2 = reqs[ctx["items"]["RAW2"]]
    # BOM explosion: 10 x 2 x 1.10 scrap allowance = 22; RAW2 = 10.
    assert Decimal(raw1["required_quantity"]) == Decimal("22")
    assert Decimal(raw1["reserved_quantity"]) == Decimal("22")
    assert Decimal(raw2["required_quantity"]) == Decimal("10")
    # Planner release response carries no cost fields (M6 gate);
    # estimate read back as production manager: material 270,
    # labor 90, machine 45, overhead 13.5.
    assert "estimated_total_cost" not in order
    assert "costing" not in order
    _auth(ctx, "mgr_a")
    order = client.get(
        f"{base}/production-orders/{order['id']}").json()
    assert Decimal(order["estimated_material_cost"]) == Decimal("270")
    assert Decimal(order["estimated_labor_cost"]) == Decimal("90")
    assert Decimal(order["estimated_machine_cost"]) == Decimal("45")
    assert Decimal(order["estimated_overhead_cost"]) == Decimal("13.5")
    assert Decimal(order["estimated_total_cost"]) == Decimal("418.5")
    operation = order["operations"][0]

    # Quantities never exceed the requirement / WIP balance.
    assert _material(ctx, order["id"], raw1["id"], "issue",
                     "23").status_code == 409
    assert _material(ctx, order["id"], raw1["id"], "reserve",
                     "1").status_code == 409
    issued = _material(ctx, order["id"], raw1["id"], "issue", "22")
    assert issued.status_code == 201, issued.text
    assert issued.json()["order_status"] == "in_progress"
    assert _material(ctx, order["id"], raw1["id"], "return",
                     "23").status_code == 409
    assert _material(ctx, order["id"], raw1["id"], "return",
                     "2").status_code == 201
    assert _material(ctx, order["id"], raw1["id"], "scrap",
                     "21").status_code == 409
    assert _material(ctx, order["id"], raw1["id"], "consume",
                     "18").status_code == 201
    assert _material(ctx, order["id"], raw1["id"], "scrap",
                     "2").status_code == 201
    assert _material(ctx, order["id"], raw2["id"], "issue",
                     "10").status_code == 201
    assert _material(ctx, order["id"], raw2["id"], "consume",
                     "10").status_code == 201

    # Operations + time (labor/machine/downtime) + capacity.
    _auth(ctx, "supervisor_a")
    started = client.post(
        f"{base}/production-orders/{order['id']}/operations/"
        f"{operation['id']}/start", json={})
    assert started.status_code == 200, started.text
    for entry_type, minutes in (("labor", "120"), ("machine", "60"),
                                ("downtime", "15")):
        _auth(ctx, "operator_a")
        entry = client.post(
            f"{base}/production-orders/{order['id']}/operations/"
            f"{operation['id']}/time-entries",
            json={"entry_type": entry_type, "minutes": minutes,
                  "downtime_reason": "changeover"
                  if entry_type == "downtime" else None})
        assert entry.status_code == 201, entry.text
    _auth(ctx, "supervisor_a")
    completed_op = client.post(
        f"{base}/production-orders/{order['id']}/operations/"
        f"{operation['id']}/complete",
        json={"quantity_completed": "10"})
    assert completed_op.status_code == 200, completed_op.text
    assert completed_op.json()["inspection_id"]  # quality checkpoint
    _auth(ctx, "planner_a")
    capacity = client.get(f"{base}/capacity").json()
    wc = next(c for c in capacity if c["work_center_id"]
              == work_center["id"])
    # Operation completed: no remaining planned load, actuals remain.
    assert Decimal(wc["planned_minutes"]) == Decimal("0")
    assert Decimal(wc["actual_minutes"]) == Decimal("180")
    assert Decimal(wc["downtime_minutes"]) == Decimal("15")
    assert Decimal(wc["capacity_minutes"]) == Decimal(8*60*7)

    # Accounting is honestly blocked: no chart config yet.
    _auth(ctx, "mgr_a")
    costing = client.get(
        f"{base}/production-orders/{order['id']}/costing").json()
    assert costing["accounting_status"] == "blocked_missing_config"
    assert Decimal(costing["actual"]["material"]) == Decimal("250")
    assert Decimal(costing["actual"]["labor"]) == Decimal("120")
    assert Decimal(costing["actual"]["machine"]) == Decimal("30")
    assert Decimal(costing["actual"]["overhead"]) == Decimal("15")
    assert Decimal(costing["actual"]["total"]) == Decimal("415")
    assert Decimal(costing["wip_value"]) == Decimal("415")
    assert all(e["journal_entry_id"] is None
               for e in costing["accounting_entries"]
               if e["status"].startswith("blocked"))

    # Partial FG receipt with rejected quantity quarantined.
    _auth(ctx, "supervisor_a")
    receipt = client.post(
        f"{base}/production-orders/{order['id']}"
        "/finished-goods-receipts",
        json={"accepted_quantity": "4", "rejected_quantity": "1",
              "lot_number": "BATCH-1"})
    assert receipt.status_code == 201, receipt.text
    receipt = receipt.json()
    assert receipt["order_status"] == "partially_completed"
    # Supervisor receipt response is cost-free; values via manager.
    assert "unit_cost" not in receipt and "total_value" not in receipt
    _auth(ctx, "mgr_a")
    fg = client.get(
        f"{base}/production-orders/{order['id']}"
        "/finished-goods-receipts").json()
    assert Decimal(fg[0]["unit_cost"]) == Decimal("41.5")
    assert Decimal(fg[0]["total_value"]) == Decimal("207.5")
    _auth(ctx, "supervisor_a")
    assert receipt["inspection_id"] and receipt["quality_hold_id"]
    # Rejected unit is on hand but NOT available.
    assert Decimal(receipt["stock"]["on_hand"]) == Decimal("5")
    assert Decimal(receipt["stock"]["quality_held"]) == Decimal("1")
    assert Decimal(receipt["stock"]["available"]) == Decimal("4")
    # Over-receipt is refused.
    over = client.post(
        f"{base}/production-orders/{order['id']}"
        "/finished-goods-receipts", json={"accepted_quantity": "6"})
    assert over.status_code == 409

    # Configure chart accounts (finance) and post; retry is idempotent.
    _auth(ctx, "finance_a")
    config = client.put(f"{base}/accounting-config", json={
        "wip_account_id": ctx["accounts"]["wip"],
        "labor_clearing_account_id": ctx["accounts"]["labor"],
        "machine_clearing_account_id": ctx["accounts"]["machine"],
        "overhead_clearing_account_id": ctx["accounts"]["overhead"],
        "variance_account_id": ctx["accounts"]["variance"]})
    assert config.status_code == 200, config.text
    posted = client.post(
        f"{base}/production-orders/{order['id']}/accounting/post")
    assert posted.status_code == 200, posted.text
    entries = posted.json()["accounting_entries"]
    assert entries and all(
        e["status"] in ("draft_created", "zero_value") for e in entries)
    journal_ids = {e["journal_entry_id"] for e in entries
                   if e["journal_entry_id"]}
    with ctx["session_factory"]() as db:
        count_before = len(db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == ctx["company_a"],
            JournalEntry.reference_type == "manufacturing")).all())
    assert count_before == len(journal_ids)
    again = client.post(
        f"{base}/production-orders/{order['id']}/accounting/post")
    assert again.status_code == 200
    with ctx["session_factory"]() as db:
        count_after = len(db.scalars(select(JournalEntry).where(
            JournalEntry.company_id == ctx["company_a"],
            JournalEntry.reference_type == "manufacturing")).all())
        holds = db.scalars(select(InventoryQualityHold).where(
            InventoryQualityHold.company_id == ctx["company_a"],
            InventoryQualityHold.status == "active")).all()
        assert len(holds) == 1 and Decimal(str(holds[0].quantity)) == 1
    assert count_after == count_before  # no duplicate postings

    # Complete the remaining quantity, then close (variance zero).
    _auth(ctx, "supervisor_a")
    final = client.post(
        f"{base}/production-orders/{order['id']}"
        "/finished-goods-receipts", json={"accepted_quantity": "5"})
    assert final.status_code == 201, final.text
    assert final.json()["order_status"] == "completed"
    _auth(ctx, "mgr_a")
    closed = client.post(f"{base}/production-orders/{order['id']}/close",
                         json={})
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert Decimal(closed.json()["costing"]["wip_value"]) == 0
    assert Decimal(
        closed.json()["costing"]["finished_goods_value"]) == Decimal("415")
    # Controlled reopen and re-close.
    reopened = client.post(
        f"{base}/production-orders/{order['id']}/reopen",
        json={"reason": "late cost correction"})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "completed"
    assert client.post(
        f"{base}/production-orders/{order['id']}/close",
        json={}).status_code == 200
    # Raw stock reflects issue/return through inventory movements.
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.company_id == ctx["company_a"],
            InventoryBalance.item_id == ctx["items"]["RAW1"]))
        assert Decimal(str(balance.quantity)) == Decimal("80")
        movements = db.scalars(select(InventoryMovement).where(
            InventoryMovement.company_id == ctx["company_a"])).all()
        types = {m.movement_type for m in movements}
        assert {"stock_reservation", "stock_reservation_release",
                "issue", "stock_return", "receipt"} <= types
        audits = db.scalars(select(AuditEvent).where(
            AuditEvent.company_id == ctx["company_a"],
            AuditEvent.module == "manufacturing")).all()
        assert len(audits) >= 10


def test_permissions_and_lifecycle_guards(ctx):
    factory, line, work_center = _plant(ctx)
    _bom_and_routing(ctx, work_center["id"])
    client, base = ctx["client"], _base(ctx)
    # Operator/supervisor cannot create orders; HR has no access.
    for who in ("operator_a", "supervisor_a", "hr_a", "auditor_a"):
        _auth(ctx, who)
        response = client.post(f"{base}/production-orders", json={
            "order_number": "PO-X", "item_id": ctx["items"]["FG"],
            "source_warehouse_id": ctx["warehouse_a"],
            "planned_quantity": "1"})
        assert response.status_code == 403, who
    _auth(ctx, "hr_a")
    assert client.get(f"{base}/production-orders").status_code == 403
    order = _order(ctx, "PO-PERM", "5")
    # Approve before plan, release before approve: 409.
    _auth(ctx, "mgr_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/approve"
    ).status_code == 409
    # Planner cannot approve own order.
    _auth(ctx, "planner_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/plan").status_code == 200
    assert client.post(
        f"{base}/production-orders/{order['id']}/approve"
    ).status_code == 403
    assert client.post(
        f"{base}/production-orders/{order['id']}/release"
    ).status_code == 409
    # No BOM for NOBOM item: planning is an honest 422.
    nobom = _order(ctx, "PO-NOBOM", "1", item_sku="NOBOM")
    _auth(ctx, "planner_a")
    assert client.post(
        f"{base}/production-orders/{nobom['id']}/plan").status_code == 422
    # Cancel + reopen a draft.
    cancelled = client.post(
        f"{base}/production-orders/{nobom['id']}/cancel", json={})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    _auth(ctx, "mgr_a")
    reopened = client.post(
        f"{base}/production-orders/{nobom['id']}/reopen",
        json={"reason": "needed again"})
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "draft"


def test_shortage_release_cancel_releases_reservations_and_delay(ctx):
    factory, line, work_center = _plant(ctx)
    _bom_and_routing(ctx, work_center["id"])
    client, base = ctx["client"], _base(ctx)
    # 100 FG needs 220 RAW1 but only 100 on hand: shortage reported.
    order = _order(ctx, "PO-SHORT", "100",
                   due_date=(date.today() - timedelta(days=1)).isoformat())
    _auth(ctx, "planner_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/plan").status_code == 200
    _auth(ctx, "mgr_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/approve"
    ).status_code == 200
    _auth(ctx, "planner_a")
    released = client.post(
        f"{base}/production-orders/{order['id']}/release").json()
    assert released["status"] == "released"
    assert released["shortages"]
    assert released["is_overdue"] is True
    # Delay notification is deduped per day.
    for _ in range(2):
        _auth(ctx, "planner_a")
        result = client.post(
            f"{base}/production-orders/{order['id']}/notify-delay")
        assert result.status_code == 200
        assert result.json()["is_overdue"] is True
    with ctx["session_factory"]() as db:
        notes = db.scalars(select(Notification).where(
            Notification.company_id == ctx["company_a"],
            Notification.type == "manufacturing_order_delayed")).all()
        assert notes
        keys = {(n.user_id, n.dedupe_key) for n in notes}
        assert len(keys) == len(notes)
    # Cancel releases every reservation.
    _auth(ctx, "mgr_a")
    cancelled = client.post(
        f"{base}/production-orders/{order['id']}/cancel",
        json={"reason": "customer cancelled"})
    assert cancelled.status_code == 200, cancelled.text
    assert all(Decimal(r["reserved_quantity"]) == 0
               for r in cancelled.json()["requirements"])


def test_lot_tracked_component_and_finished_goods(ctx):
    factory, line, work_center = _plant(ctx)
    _bom_and_routing(ctx, work_center["id"], item_sku="FGLOT", lines=[
        {"component_item_id": ctx["items"]["RAWLOT"], "quantity": "2",
         "unit": "ea"}])
    client, base = ctx["client"], _base(ctx)
    order = _order(ctx, "PO-LOT", "5", item_sku="FGLOT")
    _auth(ctx, "planner_a")
    planned = client.post(
        f"{base}/production-orders/{order['id']}/plan").json()
    req = planned["requirements"][0]
    assert Decimal(req["required_quantity"]) == Decimal("10")
    _auth(ctx, "mgr_a")
    assert client.post(
        f"{base}/production-orders/{order['id']}/approve"
    ).status_code == 200
    _auth(ctx, "planner_a")
    released = client.post(
        f"{base}/production-orders/{order['id']}/release").json()
    # Lot-tracked stock is not auto-reserved without allocations.
    assert released["shortages"]
    allocations = [{"lot_id": ctx["lot_raw"], "quantity": "10"}]
    reserved = _material(ctx, order["id"], req["id"], "reserve", "10",
                         who="supervisor_a", lot_allocations=allocations)
    assert reserved.status_code == 201, reserved.text
    issued = _material(ctx, order["id"], req["id"], "issue", "10",
                       lot_allocations=allocations)
    assert issued.status_code == 201, issued.text
    assert _material(ctx, order["id"], req["id"], "consume",
                     "10").status_code == 201
    _auth(ctx, "supervisor_a")
    receipt = client.post(
        f"{base}/production-orders/{order['id']}"
        "/finished-goods-receipts",
        json={"accepted_quantity": "5", "lot_number": "FG-LOT-1"})
    assert receipt.status_code == 201, receipt.text
    assert receipt.json()["order_status"] == "completed"
    with ctx["session_factory"]() as db:
        fg_lot = db.scalar(select(InventoryLot).where(
            InventoryLot.company_id == ctx["company_a"],
            InventoryLot.item_id == ctx["items"]["FGLOT"],
            InventoryLot.lot_number == "FG-LOT-1"))
        assert fg_lot is not None
        raw_lot_balance = db.scalar(select(InventoryLotBalance).where(
            InventoryLotBalance.company_id == ctx["company_a"],
            InventoryLotBalance.lot_id == ctx["lot_raw"]))
        assert Decimal(str(raw_lot_balance.quantity)) == Decimal("40")


def test_cross_company_adversarial(ctx):
    order, _ = _released_order(ctx)
    client = ctx["client"]
    base_b = _base(ctx, "b")
    _auth(ctx, "planner_b")
    # Path ids from company A are 404 under company B.
    for suffix in ("", "/costing", "/material-transactions",
                   "/finished-goods-receipts", "/time-entries"):
        assert client.get(
            f"{base_b}/production-orders/{order['id']}{suffix}"
        ).status_code == 404, suffix
    assert client.post(
        f"{base_b}/production-orders/{order['id']}/cancel",
        json={"reason": "x"}).status_code in (403, 404)
    assert client.get(f"{base_b}/production-orders").json() == []
    # Link ids from company A are 422 on create under B.
    response = client.post(f"{base_b}/production-orders", json={
        "order_number": "PO-B1", "item_id": ctx["items"]["FG"],
        "source_warehouse_id": ctx["warehouse_a"],
        "planned_quantity": "1"})
    assert response.status_code == 422
    response = client.post(f"{base_b}/production-orders", json={
        "order_number": "PO-B2", "item_id": ctx["item_b"],
        "source_warehouse_id": ctx["warehouse_a"],
        "planned_quantity": "1"})
    assert response.status_code == 422
    # Accounting config is per-company.
    _auth(ctx, "admin_b")
    config_b = client.get(f"{base_b}/accounting-config").json()
    assert config_b["configured"] is False
    response = client.put(f"{base_b}/accounting-config", json={
        "wip_account_id": ctx["accounts"]["wip"]})
    assert response.status_code == 422
    # Company A order is untouched.
    _auth(ctx, "planner_a")
    fetched = client.get(
        f"{_base(ctx)}/production-orders/{order['id']}").json()
    assert fetched["status"] == "released"


def test_cost_fields_gated_to_cost_authorized_roles(ctx):
    """M6: costing/detail/BOM estimated-cost server-side gate."""
    order, _ = _released_order(ctx)
    client, base = ctx["client"], _base(ctx)
    oid, bom_id = order["id"], order["bom_id"]
    req = order["requirements"][0]
    operation = order["operations"][0]
    # Populate material/time/FG cost-bearing subresources.
    issued = _material(ctx, oid, req["id"], "issue", "1")
    assert issued.status_code == 201, issued.text
    assert "unit_cost" not in issued.json()["transactions"][0]
    assert "estimated_unit_cost" not in issued.json()["requirement"]
    _auth(ctx, "operator_a")
    entry = client.post(
        f"{base}/production-orders/{oid}/operations/"
        f"{operation['id']}/time-entries",
        json={"entry_type": "labor", "minutes": "60"})
    assert entry.status_code == 201, entry.text
    assert "cost" not in entry.json()
    assert "amount" not in entry.json()["accounting"]
    _auth(ctx, "supervisor_a")
    receipt = client.post(
        f"{base}/production-orders/{oid}/finished-goods-receipts",
        json={"accepted_quantity": "1"})
    assert receipt.status_code == 201, receipt.text
    assert "unit_cost" not in receipt.json()

    order_cost_keys = {
        "overhead_percent", "estimated_material_cost",
        "estimated_labor_cost", "estimated_machine_cost",
        "estimated_overhead_cost", "estimated_total_cost", "costing"}
    # Manufacturing readers without cost authorization: detail/list
    # succeed cost-free, costing + estimated-cost are 403.
    for who in ("planner_a", "supervisor_a", "operator_a", "sales_a",
                "quality_a", "auditor_a"):
        _auth(ctx, who)
        detail = client.get(f"{base}/production-orders/{oid}")
        assert detail.status_code == 200, (who, detail.text)
        detail = detail.json()
        assert not (order_cost_keys & detail.keys()), who
        assert detail["status"] and detail["requirements"], who
        for requirement in detail["requirements"]:
            assert "estimated_unit_cost" not in requirement, who
            assert "estimated_total_cost" not in requirement, who
        for op in detail["operations"]:
            assert "labor_rate_per_hour" not in op, who
            assert "machine_rate_per_hour" not in op, who
        listed = client.get(f"{base}/production-orders").json()
        assert listed and not (order_cost_keys & listed[0].keys()), who
        assert client.get(
            f"{base}/production-orders/{oid}/costing"
        ).status_code == 403, who
        assert client.get(
            f"{base}/boms/{bom_id}/estimated-cost"
        ).status_code == 403, who
        txns = client.get(
            f"{base}/production-orders/{oid}/material-transactions"
        ).json()
        assert txns and "unit_cost" not in txns[0], who
        assert "total_cost" not in txns[0], who
        entries = client.get(
            f"{base}/production-orders/{oid}/time-entries").json()
        assert entries and "cost" not in entries[0], who
        assert "rate_per_hour" not in entries[0], who
        receipts = client.get(
            f"{base}/production-orders/{oid}/finished-goods-receipts"
        ).json()
        assert receipts and "unit_cost" not in receipts[0], who
        assert "total_value" not in receipts[0], who
    # Cost-authorized roles see everything.
    for who in ("admin_a", "mgr_a", "finance_a", "gm_a"):
        _auth(ctx, who)
        detail = client.get(f"{base}/production-orders/{oid}").json()
        assert order_cost_keys <= detail.keys(), who
        assert Decimal(detail["estimated_total_cost"]) > 0, who
        assert detail["costing"]["estimated"]["total"], who
        costing = client.get(f"{base}/production-orders/{oid}/costing")
        assert costing.status_code == 200, (who, costing.text)
        estimate = client.get(f"{base}/boms/{bom_id}/estimated-cost")
        assert estimate.status_code == 200, (who, estimate.text)
        assert Decimal(estimate.json()["total_cost"]) > 0, who
    # accounts_manager has no manufacturing matrix access at all:
    # no detail, no costing, no estimated cost, no accounting post
    # (which returns the costing summary).
    _auth(ctx, "accounts_a")
    assert client.get(
        f"{base}/production-orders/{oid}").status_code == 403
    assert client.get(
        f"{base}/production-orders/{oid}/costing").status_code == 403
    assert client.get(
        f"{base}/boms/{bom_id}/estimated-cost").status_code == 403
    assert client.post(
        f"{base}/production-orders/{oid}/accounting/post"
    ).status_code == 403
