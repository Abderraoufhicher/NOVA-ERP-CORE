"""Manufacturing batch M1: master data, BOM/routing, estimated cost."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import AuditEvent
from app.main import app
from app.models import User
from app.permissions import MODULES, role_has_access
from app.procurement.finance_models import FixedAsset
from app.procurement.inventory_models import (
    InventoryItem, InventoryValuationBalance, InventoryWarehouse,
)
from app.procurement.member_schemas import KNOWN_ROLES
from app.procurement.models import Company, CompanyMembership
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
        "prod_mgr_a": ("a", "production_manager"),
        "planner_a": ("a", "production_planner"),
        "supervisor_a": ("a", "production_supervisor"),
        "operator_a": ("a", "production_operator"),
        "gm_a": ("a", "general_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "sales_a": ("a", "sales_user"),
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
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        a, b = companies["a"].id, companies["b"].id
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Main",
            created_by=users["admin_a"])
        db.add(warehouse)
        db.flush()
        items = {}
        for sku in ("FG", "SUB", "RAW1", "RAW2", "ALT1", "NOCOST",
                    "CYC-A", "CYC-B", "CYC-C"):
            item = InventoryItem(
                company_id=a, sku=sku, name=sku, unit="ea",
                created_by=users["admin_a"])
            db.add(item)
            items[sku] = item
        item_b = InventoryItem(
            company_id=b, sku="FG", name="Beta FG", unit="ea",
            created_by=users["admin_b"])
        db.add(item_b)
        db.flush()
        # WAC pools: RAW1 = 10/unit, RAW2 = 5/unit. NOCOST has none.
        db.add_all([
            InventoryValuationBalance(
                company_id=a, warehouse_id=warehouse.id,
                item_id=items["RAW1"].id, currency="AED",
                quantity=Decimal(10), total_cost=Decimal(100),
                average_unit_cost=Decimal(10)),
            InventoryValuationBalance(
                company_id=a, warehouse_id=warehouse.id,
                item_id=items["RAW2"].id, currency="AED",
                quantity=Decimal(10), total_cost=Decimal(50),
                average_unit_cost=Decimal(5)),
        ])
        asset = FixedAsset(
            company_id=a, asset_code="FA-1", name="CNC mill",
            category="machinery", acquisition_date=date(2026, 1, 1),
            acquisition_cost=Decimal(100000), currency="AED",
            useful_life_months=120, created_by=users["admin_a"])
        asset_b = FixedAsset(
            company_id=b, asset_code="FA-1", name="Beta mill",
            category="machinery", acquisition_date=date(2026, 1, 1),
            acquisition_cost=Decimal(100000), currency="AED",
            useful_life_months=120, created_by=users["admin_b"])
        db.add_all([asset, asset_b])
        db.commit()
        data = {
            "company_a": a, "company_b": b, "warehouse_a": warehouse.id,
            "items": {sku: item.id for sku, item in items.items()},
            "item_b": item_b.id, "asset_a": asset.id, "asset_b": asset_b.id,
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
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def _base(ctx, company="a"):
    return f"/procurement/companies/{ctx[f'company_{company}']}/manufacturing"


def _plant(ctx, who="planner_a"):
    """Factory + line + work center + machine in company A."""
    _auth(ctx, who)
    client, base = ctx["client"], _base(ctx)
    factory = client.post(f"{base}/factories", json={
        "code": "F1", "name": "Plant One", "location": "Dubai"})
    assert factory.status_code == 201, factory.text
    factory = factory.json()
    line = client.post(f"{base}/production-lines", json={
        "factory_id": factory["id"], "code": "L1", "name": "Line One",
        "capacity_per_day": "100"})
    assert line.status_code == 201, line.text
    line = line.json()
    work_center = client.post(f"{base}/work-centers", json={
        "factory_id": factory["id"], "production_line_id": line["id"],
        "code": "WC1", "name": "Assembly", "labor_rate_per_hour": "60",
        "machine_rate_per_hour": "0", "capacity_hours_per_day": "16"})
    assert work_center.status_code == 201, work_center.text
    work_center = work_center.json()
    machine = client.post(f"{base}/machines", json={
        "work_center_id": work_center["id"],
        "fixed_asset_id": ctx["asset_a"], "code": "M1", "name": "CNC mill",
        "hourly_cost_rate": "0"})
    assert machine.status_code == 201, machine.text
    return factory, line, work_center, machine.json()


def _bom(ctx, item_sku, lines, version=1, who="planner_a", **extra):
    _auth(ctx, who)
    payload = {
        "item_id": ctx["items"][item_sku], "version": version,
        "name": f"{item_sku} BOM v{version}",
        "effective_from": "2026-01-01", "output_quantity": "1",
        "output_unit": "ea", "lines": lines}
    payload.update(extra)
    return ctx["client"].post(f"{_base(ctx)}/boms", json=payload)


def _line(ctx, sku, quantity, **extra):
    line = {"component_item_id": ctx["items"][sku],
            "quantity": str(quantity), "unit": "ea"}
    line.update(extra)
    return line


def test_master_data_and_fixed_asset_reference(ctx):
    factory, line, work_center, machine = _plant(ctx)
    assert machine["fixed_asset_id"] == ctx["asset_a"]
    client, base = ctx["client"], _base(ctx)
    # One machine per fixed asset: no duplicate register entry.
    duplicate = client.post(f"{base}/machines", json={
        "work_center_id": work_center["id"],
        "fixed_asset_id": ctx["asset_a"], "code": "M2", "name": "Clone"})
    assert duplicate.status_code == 409, duplicate.text
    # Duplicate codes conflict.
    assert client.post(f"{base}/factories", json={
        "code": "F1", "name": "Again"}).status_code == 409
    # Product config on an existing item.
    config = client.post(f"{base}/product-configs", json={
        "item_id": ctx["items"]["FG"], "procurement_type": "make",
        "default_factory_id": factory["id"],
        "default_production_line_id": line["id"],
        "default_warehouse_id": ctx["warehouse_a"],
        "lot_sizing_rule": "fixed", "fixed_lot_size": "50",
        "lead_time_days": 7, "safety_stock": "10"})
    assert config.status_code == 201, config.text
    assert client.post(f"{base}/product-configs", json={
        "item_id": ctx["items"]["FG"]}).status_code == 409
    # Fixed lot sizing without a lot size is rejected.
    assert client.post(f"{base}/product-configs", json={
        "item_id": ctx["items"]["SUB"],
        "lot_sizing_rule": "fixed"}).status_code == 422
    # Audit events were written for the creates.
    with ctx["session_factory"]() as db:
        events = db.scalars(select(AuditEvent).where(
            AuditEvent.company_id == ctx["company_a"],
            AuditEvent.module == "manufacturing")).all()
    assert {e.record_type for e in events} >= {
        "factory", "production_line", "work_center", "machine",
        "product_config"}
    assert all(e.actor_role == "production_planner" for e in events)


def test_permission_matrix_and_role_gates(ctx):
    assert "manufacturing" in MODULES
    for role in ("production_manager", "production_planner",
                 "production_supervisor", "production_operator"):
        assert role in KNOWN_ROLES
    assert role_has_access("production_manager", "manufacturing", "approve")
    assert not role_has_access("hr_manager", "manufacturing", "read")
    assert not role_has_access("internal_auditor", "manufacturing", "create")

    factory, *_ = _plant(ctx)
    client, base = ctx["client"], _base(ctx)
    for who in ("supervisor_a", "operator_a", "auditor_a", "sales_a",
                "gm_a"):
        _auth(ctx, who)
        assert client.get(f"{base}/factories").status_code == 200, who
        # Master-data writes are gated beyond the matrix.
        assert client.post(f"{base}/factories", json={
            "code": "FX", "name": "Nope"}).status_code == 403, who
    _auth(ctx, "hr_a")
    assert client.get(f"{base}/factories").status_code == 403
    # Activation: planner and GM (matrix approve) are gated out,
    # production manager may activate.
    bom = _bom(ctx, "FG", [_line(ctx, "RAW1", 1)])
    assert bom.status_code == 201, bom.text
    bom = bom.json()
    for who in ("planner_a", "gm_a", "supervisor_a"):
        _auth(ctx, who)
        assert client.post(
            f"{base}/boms/{bom['id']}/activate").status_code == 403, who
    _auth(ctx, "prod_mgr_a")
    activated = client.post(f"{base}/boms/{bom['id']}/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"
    assert factory["code"] == "F1"


def test_cross_company_adversarial(ctx):
    factory, line, work_center, machine = _plant(ctx)
    client = ctx["client"]
    # Company B cannot see company A records by path id.
    _auth(ctx, "planner_b")
    base_b = _base(ctx, "b")
    for path in (f"factories/{factory['id']}",
                 f"production-lines/{line['id']}",
                 f"work-centers/{work_center['id']}",
                 f"machines/{machine['id']}"):
        assert client.get(f"{base_b}/{path}").status_code == 404, path
    assert client.get(f"{base_b}/factories").json() == []
    # Cross-company link ids on create are 422, never resolved.
    assert client.post(f"{base_b}/production-lines", json={
        "factory_id": factory["id"], "code": "L9",
        "name": "Stolen"}).status_code == 422
    assert client.post(f"{base_b}/machines", json={
        "work_center_id": work_center["id"], "code": "M9",
        "name": "Stolen"}).status_code == 422
    assert client.post(f"{base_b}/product-configs", json={
        "item_id": ctx["items"]["FG"]}).status_code == 422
    # Company A cannot link company B item/asset either.
    _auth(ctx, "planner_a")
    base = _base(ctx)
    assert client.post(f"{base}/product-configs", json={
        "item_id": ctx["item_b"]}).status_code == 422
    assert client.post(f"{base}/machines", json={
        "work_center_id": work_center["id"],
        "fixed_asset_id": ctx["asset_b"], "code": "M8",
        "name": "Stolen asset"}).status_code == 422
    bom = client.post(f"{base}/boms", json={
        "item_id": ctx["items"]["FG"], "version": 1, "name": "FG",
        "effective_from": "2026-01-01", "output_unit": "ea",
        "lines": [{"component_item_id": ctx["item_b"], "quantity": "1",
                   "unit": "ea"}]})
    assert bom.status_code == 422
    routing = client.post(f"{base}/routings", json={
        "item_id": ctx["item_b"], "version": 1, "name": "Stolen",
        "effective_from": "2026-01-01",
        "operations": [{"sequence": 10, "name": "Op",
                        "work_center_id": work_center["id"]}]})
    assert routing.status_code == 422


def test_circular_bom_prevention(ctx):
    # Self-component.
    assert _bom(ctx, "CYC-A", [_line(ctx, "CYC-A", 1)]).status_code == 422
    # A -> B -> C, then C -> A closes the loop.
    assert _bom(ctx, "CYC-A", [_line(ctx, "CYC-B", 1)]).status_code == 201
    assert _bom(ctx, "CYC-B", [_line(ctx, "CYC-C", 1)]).status_code == 201
    cycle = _bom(ctx, "CYC-C", [_line(ctx, "CYC-A", 1)])
    assert cycle.status_code == 422, cycle.text
    assert "Circular BOM" in cycle.json()["detail"]
    # A cycle through an alternative component is also rejected:
    # CYC-C as alternative of RAW1 in a CYC-C BOM would loop via B.
    alt_cycle = _bom(ctx, "CYC-C", [_line(ctx, "RAW1", 1, alternatives=[
        {"alternative_item_id": ctx["items"]["CYC-B"], "priority": 1}])])
    assert alt_cycle.status_code == 422, alt_cycle.text
    # Alternative equal to the component is rejected.
    assert _bom(ctx, "FG", [_line(ctx, "RAW1", 1, alternatives=[
        {"alternative_item_id": ctx["items"]["RAW1"],
         "priority": 1}])]).status_code == 422


def _routing(ctx, item_sku, work_center_id, machine_id=None, **extra):
    _auth(ctx, "planner_a")
    payload = {
        "item_id": ctx["items"][item_sku], "version": 1,
        "name": f"{item_sku} routing", "effective_from": "2026-01-01",
        "operations": [{
            "sequence": 10, "name": "Assemble",
            "work_center_id": work_center_id, "machine_id": machine_id,
            "setup_minutes": extra.pop("setup_minutes", "0"),
            "run_minutes_per_unit": extra.pop("run_minutes", "0"),
            "is_quality_checkpoint": True}]}
    payload.update(extra)
    return ctx["client"].post(f"{_base(ctx)}/routings", json=payload)


def test_multi_level_estimated_cost_rollup(ctx):
    factory, line, work_center, machine = _plant(ctx)
    client, base = ctx["client"], _base(ctx)
    # SUB routing: setup 60, run 30/unit, batch 10, labor 60/h.
    sub_routing = _routing(
        ctx, "SUB", work_center["id"], machine["id"],
        setup_minutes="60", run_minutes="30", batch_quantity="10")
    assert sub_routing.status_code == 201, sub_routing.text
    # FG routing: run 60/unit at labor override 30/h.
    _auth(ctx, "planner_a")
    fg_routing = client.post(f"{base}/routings", json={
        "item_id": ctx["items"]["FG"], "version": 1, "name": "FG routing",
        "effective_from": "2026-01-01",
        "operations": [{"sequence": 10, "name": "Finish",
                        "work_center_id": work_center["id"],
                        "run_minutes_per_unit": "60",
                        "labor_rate_per_hour": "30",
                        "machine_rate_per_hour": "0"}]})
    assert fg_routing.status_code == 201, fg_routing.text
    # SUB BOM: RAW1 x2 (+10% scrap), RAW2 x1.
    sub_bom = _bom(ctx, "SUB", [
        _line(ctx, "RAW1", 2, scrap_allowance_percent="10",
              alternatives=[{"alternative_item_id": ctx["items"]["ALT1"],
                             "priority": 1, "quantity": "2"}]),
        _line(ctx, "RAW2", 1)],
        routing_id=sub_routing.json()["id"])
    assert sub_bom.status_code == 201, sub_bom.text
    sub_bom = sub_bom.json()
    assert sub_bom["lines"][0]["alternatives"][0]["priority"] == 1
    # FG BOM: SUB x2, RAW2 x1, optional RAW1 (excluded from cost).
    fg_bom = _bom(ctx, "FG", [
        _line(ctx, "SUB", 2), _line(ctx, "RAW2", 1),
        _line(ctx, "RAW1", 5, is_optional=True)],
        routing_id=fg_routing.json()["id"])
    assert fg_bom.status_code == 201, fg_bom.text
    fg_bom = fg_bom.json()
    _auth(ctx, "prod_mgr_a")
    for record in (sub_routing.json(), fg_routing.json(), sub_bom, fg_bom):
        kind = "routings" if "operations" in record else "boms"
        response = client.post(f"{base}/{kind}/{record['id']}/activate")
        assert response.status_code == 200, response.text
    # Quantity 10 FG: SUB required 20 -> RAW1 44x10=440, RAW2 20x5=100,
    # SUB ops (2 batches x60 + 20x30)=720min=12h x60=720; SUB total
    # 1260 (63/unit). FG: SUB 1260 + RAW2 10x5=50 + ops 600min x30/h
    # =300. Total 1610, unit 161.
    _auth(ctx, "prod_mgr_a")
    estimate = client.get(
        f"{base}/boms/{fg_bom['id']}/estimated-cost",
        params={"quantity": "10", "as_of": "2026-06-01"})
    assert estimate.status_code == 200, estimate.text
    estimate = estimate.json()
    assert estimate["cost_complete"] is True
    assert estimate["missing_cost_items"] == []
    assert estimate["currency"] == "AED"
    assert Decimal(estimate["material_cost"]) == Decimal("1310")
    assert Decimal(estimate["operation_cost"]) == Decimal("300")
    assert Decimal(estimate["total_cost"]) == Decimal("1610")
    assert Decimal(estimate["unit_cost"]) == Decimal("161")
    sub_line = estimate["lines"][0]
    assert sub_line["cost_source"] == "bom_rollup"
    assert Decimal(sub_line["unit_cost"]) == Decimal("63")
    assert estimate["lines"][2]["cost_source"] == "optional_excluded"


def test_estimated_cost_missing_wac_is_honest(ctx):
    bom = _bom(ctx, "FG", [_line(ctx, "NOCOST", 3), _line(ctx, "RAW1", 1)])
    assert bom.status_code == 201, bom.text
    _auth(ctx, "prod_mgr_a")
    estimate = ctx["client"].get(
        f"{_base(ctx)}/boms/{bom.json()['id']}/estimated-cost",
        params={"quantity": "2", "as_of": "2026-06-01"})
    assert estimate.status_code == 200, estimate.text
    estimate = estimate.json()
    assert estimate["cost_complete"] is False
    assert estimate["missing_cost_items"] == [ctx["items"]["NOCOST"]]
    # Only the costed RAW1 line contributes: 2 x 1 x 10 = 20.
    assert Decimal(estimate["total_cost"]) == Decimal("20")


def test_version_effective_overlap_and_immutability(ctx):
    client, base = ctx["client"], _base(ctx)
    v1 = _bom(ctx, "FG", [_line(ctx, "RAW1", 1)], version=1)
    assert v1.status_code == 201, v1.text
    v1 = v1.json()
    # Duplicate version conflicts; draft header is editable.
    assert _bom(ctx, "FG", [_line(ctx, "RAW1", 1)],
                version=1).status_code == 409
    _auth(ctx, "planner_a")
    patched = client.patch(f"{base}/boms/{v1['id']}",
                           json={"name": "FG BOM renamed"})
    assert patched.status_code == 200, patched.text
    _auth(ctx, "prod_mgr_a")
    assert client.post(
        f"{base}/boms/{v1['id']}/activate").status_code == 200
    # Active BOM is immutable.
    _auth(ctx, "planner_a")
    assert client.patch(f"{base}/boms/{v1['id']}",
                        json={"name": "Nope"}).status_code == 409
    # Overlapping active version cannot activate.
    v2 = _bom(ctx, "FG", [_line(ctx, "RAW2", 1)], version=2,
              effective_from="2026-06-01")
    assert v2.status_code == 201, v2.text
    _auth(ctx, "prod_mgr_a")
    assert client.post(
        f"{base}/boms/{v2.json()['id']}/activate").status_code == 409
    # Obsolete v1, then v2 activates; obsolete is terminal.
    assert client.post(
        f"{base}/boms/{v1['id']}/obsolete").status_code == 200
    assert client.post(
        f"{base}/boms/{v1['id']}/obsolete").status_code == 409
    assert client.post(
        f"{base}/boms/{v2.json()['id']}/activate").status_code == 200
    # Effective-dated selection: before v2, no active FG BOM rolls up
    # (v1 obsolete), so FG as a component falls back to WAC/missing.
    parent = _bom(ctx, "SUB", [_line(ctx, "FG", 1)], version=1)
    assert parent.status_code == 201, parent.text
    _auth(ctx, "prod_mgr_a")
    estimate = client.get(
        f"{base}/boms/{parent.json()['id']}/estimated-cost",
        params={"quantity": "1", "as_of": "2026-03-01"}).json()
    assert estimate["lines"][0]["cost_source"] == "missing"
    estimate = client.get(
        f"{base}/boms/{parent.json()['id']}/estimated-cost",
        params={"quantity": "1", "as_of": "2026-07-01"}).json()
    assert estimate["lines"][0]["cost_source"] == "bom_rollup"
    assert estimate["lines"][0]["bom_version"] == 2
