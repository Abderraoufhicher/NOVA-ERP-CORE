"""Enterprise batch 6: quality inspections, holds, NCR/CAPA."""

import importlib.util
import pathlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.ar_models import ARCustomer
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem, InventoryMovement,
    InventoryValuationBalance, InventoryWarehouse, ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder, ManualPurchaseOrderItem,
)
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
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
        "quality_mgr_a": ("a", "quality_manager"),
        "quality_user_a": ("a", "quality_user"),
        "procurement_a": ("a", "procurement_manager"),
        "procurement_user_a": ("a", "procurement_user"),
        "warehouse_mgr_a": ("a", "warehouse_manager"),
        "warehouse_user_a": ("a", "warehouse_user"),
        "auditor_a": ("a", "internal_auditor"),
        "gm_a": ("a", "general_manager"),
        "sales_mgr_a": ("a", "sales_manager"),
        "sales_user_a": ("a", "sales_user"),
        "hr_a": ("a", "hr_manager"),
        "admin_b": ("b", "company_admin"),
        "quality_b": ("b", "quality_manager"),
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
        a = companies["a"].id
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Main",
            created_by=users["admin_a"])
        db.add(warehouse)
        db.flush()
        bin_record = InventoryBin(
            company_id=a, warehouse_id=warehouse.id, bin_code="MAIN",
            name="Main bin", is_default=True, created_by=users["admin_a"])
        item = InventoryItem(
            company_id=a, sku="SKU-1", name="Widget", unit="ea",
            created_by=users["admin_a"])
        supplier = ProcurementSupplier(
            company_id=a, supplier_code="SUP-1", name="Supplier One")
        supplier_b = ProcurementSupplier(
            company_id=companies["b"].id, supplier_code="SUP-1",
            name="Beta Supplier")
        customer = ARCustomer(
            company_id=a, customer_code="C-1", name="Customer One",
            credit_limit=Decimal(0), payment_terms_days=30)
        db.add_all([bin_record, item, supplier, supplier_b, customer])
        db.flush()
        # Posted goods receipt of 10 units against a manual PO: the
        # stock is already on hand when quality inspects it.
        db.add(InventoryBalance(
            company_id=a, warehouse_id=warehouse.id, item_id=item.id,
            bin_id=bin_record.id, quantity=Decimal(10)))
        db.add(InventoryValuationBalance(
            company_id=a, warehouse_id=warehouse.id, item_id=item.id,
            currency="AED", quantity=Decimal(10),
            total_cost=Decimal(400), average_unit_cost=Decimal(40)))
        po = ManualPurchaseOrder(
            company_id=a, supplier_id=supplier.id, po_number="MPO-1",
            status="issued", currency="AED", subtotal=Decimal(400),
            total_amount=Decimal(400),
            supplier_name_snapshot=supplier.name,
            created_by=users["admin_a"])
        db.add(po)
        db.flush()
        po_item = ManualPurchaseOrderItem(
            company_id=a, purchase_order_id=po.id,
            item_description="Widget", quantity=Decimal(10), unit="ea",
            unit_price=Decimal(40), line_total=Decimal(400), currency="AED")
        receipt = ManualInventoryReceipt(
            company_id=a, warehouse_id=warehouse.id, purchase_order_id=po.id,
            receipt_number="GRN-1", status="posted",
            received_by=users["warehouse_mgr_a"])
        db.add_all([po_item, receipt])
        db.flush()
        db.add(ManualInventoryReceiptLine(
            company_id=a, receipt_id=receipt.id, purchase_order_id=po.id,
            purchase_order_item_id=po_item.id, item_id=item.id,
            quantity=Decimal(10), unit="ea"))
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "warehouse_a": warehouse.id, "bin_a": bin_record.id,
            "item_a": item.id, "supplier_a": supplier.id,
            "supplier_b": supplier_b.id, "customer_a": customer.id,
            "po_a": po.id, "receipt_a": receipt.id,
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
    return f"/procurement/companies/{ctx[f'company_{company}']}/quality"


def _receipt_inspection(ctx, number="QI-1", who="quality_user_a"):
    _auth(ctx, who)
    response = ctx["client"].post(f"{_base(ctx)}/inspections", json={
        "inspection_number": number, "inspection_type": "goods_receipt",
        "manual_receipt_id": ctx["receipt_a"],
        "checklist_results": [
            {"check": "Visual", "result": "fail", "notes": "Damage"},
            {"check": "Dimensions", "result": "pass"}],
        "inspected_quantity": "10", "unit": "ea"})
    assert response.status_code == 201, response.text
    return response.json()


def _approved_sales_order(ctx, number="SO-1", quantity="10"):
    _auth(ctx, "sales_user_a")
    order = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders", json={
            "customer_id": ctx["customer_a"], "order_number": number,
            "warehouse_id": ctx["warehouse_a"],
            "lines": [{"item_id": ctx["item_a"], "quantity": quantity,
                       "unit_price": "100"}]})
    assert order.status_code == 201, order.text
    order = order.json()
    assert ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders/"
        f"{order['id']}/submit").status_code == 200
    _auth(ctx, "sales_mgr_a")
    approved = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders/"
        f"{order['id']}/approve")
    assert approved.status_code == 200, approved.text
    return approved.json()


def _confirm(ctx, order_id):
    _auth(ctx, "sales_user_a")
    response = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders/"
        f"{order_id}/confirm", json={})
    assert response.status_code == 200, response.text
    return response.json()


def _deliver(ctx, order, quantity, number="DN-1"):
    _auth(ctx, "sales_user_a")
    return ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders/"
        f"{order['id']}/deliveries", json={
            "delivery_number": number,
            "lines": [{"order_line_id": order["lines"][0]["id"],
                       "quantity": quantity}]})


def test_failed_receipt_inspection_holds_stock_and_return_issues_it(ctx):
    client = ctx["client"]
    inspection = _receipt_inspection(ctx)
    # Links derived from the posted receipt, not re-entered.
    assert inspection["supplier_id"] == ctx["supplier_a"]
    assert inspection["manual_purchase_order_id"] == ctx["po_a"]
    assert inspection["item_id"] == ctx["item_a"]
    assert inspection["warehouse_id"] == ctx["warehouse_a"]
    assert inspection["status"] == "draft"

    _auth(ctx, "quality_user_a")
    completed = client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/complete", json={
            "status": "failed", "accepted_quantity": "4",
            "rejected_quantity": "6"})
    assert completed.status_code == 200, completed.text
    completed = completed.json()
    assert completed["status"] == "failed"
    assert completed["hold_shortfall_quantity"] == "0"
    assert len(completed["holds"]) == 1
    hold = completed["holds"][0]
    assert hold["status"] == "active"
    assert Decimal(hold["quantity"]) == Decimal(6)

    # Sales can reserve only the 4 accepted units.
    order = _approved_sales_order(ctx)
    confirmed = _confirm(ctx, order["id"])
    assert Decimal(confirmed["lines"][0]["reserved_quantity"]) == Decimal(4)
    assert Decimal(confirmed["shortages"][0]["shortage_quantity"]) == Decimal(6)
    # Delivering the good 4 works; the held 6 cannot ship.
    assert _deliver(ctx, confirmed, "4").status_code == 201
    assert _deliver(ctx, confirmed, "1", "DN-2").status_code == 409

    # Quality user / GM cannot disposition; quality manager can.
    for who in ("quality_user_a", "gm_a", "procurement_a"):
        _auth(ctx, who)
        assert client.post(
            f"{_base(ctx)}/inspections/{inspection['id']}/disposition",
            json={"disposition": "return"}).status_code == 403
    _auth(ctx, "quality_mgr_a")
    returned = client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/disposition",
        json={"disposition": "return", "notes": "Back to supplier"})
    assert returned.status_code == 200, returned.text
    returned = returned.json()
    assert returned["disposition"] == "return"
    assert returned["holds"][0]["status"] == "returned"
    assert len(returned["return_movement_ids"]) == 1
    # Terminal disposition cannot be changed.
    assert client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/disposition",
        json={"disposition": "accept"}).status_code == 409
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["item_a"]))
        assert Decimal(str(balance.quantity)) == Decimal(0)
        movement = db.scalar(select(InventoryMovement).where(
            InventoryMovement.id == returned["return_movement_ids"][0]))
        assert movement.movement_type == "issue"
        assert movement.reference_type == "quality_return"
        assert Decimal(str(movement.quantity)) == Decimal(6)


def test_hold_blocks_delivery_of_pre_reserved_stock_until_released(ctx):
    client = ctx["client"]
    order = _approved_sales_order(ctx)
    confirmed = _confirm(ctx, order["id"])
    assert Decimal(confirmed["lines"][0]["reserved_quantity"]) == Decimal(10)

    inspection = _receipt_inspection(ctx)
    _auth(ctx, "quality_user_a")
    completed = client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/complete", json={
            "status": "conditional", "accepted_quantity": "0",
            "rejected_quantity": "10"})
    assert completed.status_code == 200, completed.text
    # Reservation predates the hold, yet delivery is blocked.
    blocked = _deliver(ctx, confirmed, "10")
    assert blocked.status_code == 409, blocked.text
    assert "quarantine" in blocked.json()["detail"]

    # Reject keeps the quarantine; use-as-is then releases it.
    _auth(ctx, "quality_mgr_a")
    rejected = client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/disposition",
        json={"disposition": "reject"})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["holds"][0]["status"] == "active"
    assert _deliver(ctx, confirmed, "10").status_code == 409
    _auth(ctx, "quality_mgr_a")
    released = client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/disposition",
        json={"disposition": "use_as_is", "notes": "Cosmetic only"})
    assert released.status_code == 200, released.text
    assert released.json()["holds"][0]["status"] == "released"
    assert _deliver(ctx, confirmed, "10").status_code == 201


def test_ncr_capa_certificate_lifecycle(ctx):
    client = ctx["client"]
    inspection = _receipt_inspection(ctx)
    _auth(ctx, "quality_user_a")
    assert client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/complete", json={
            "status": "failed", "accepted_quantity": "4",
            "rejected_quantity": "6"}).status_code == 200
    ncr = client.post(f"{_base(ctx)}/ncrs", json={
        "ncr_number": "NCR-1", "inspection_id": inspection["id"],
        "severity": "critical", "description": "Damaged goods received",
        "containment_action": "Quarantined 6 units"})
    assert ncr.status_code == 201, ncr.text
    ncr = ncr.json()
    assert ncr["supplier_id"] == ctx["supplier_a"]
    assert ncr["status"] == "open"

    capa = client.post(f"{_base(ctx)}/ncrs/{ncr['id']}/capa-actions", json={
        "action_type": "corrective", "description": "Supplier packaging fix",
        "owner_user_id": ctx["users"]["procurement_a"],
        "due_date": (date.today() - timedelta(days=1)).isoformat()})
    assert capa.status_code == 201, capa.text
    capa = capa.json()
    assert capa["overdue"] is True
    # Owner was notified.
    _auth(ctx, "procurement_a")
    notifications = client.get(
        f"/procurement/companies/{ctx['company_a']}/notifications")
    assert any(n["type"] == "quality_capa_assigned"
               for n in notifications.json())

    _auth(ctx, "quality_user_a")
    # Cannot close with open CAPA, nor without root cause.
    assert client.put(f"{_base(ctx)}/ncrs/{ncr['id']}", json={
        "status": "closed", "root_cause": "Poor packaging"}
    ).status_code == 409
    done = client.put(
        f"{_base(ctx)}/ncrs/{ncr['id']}/capa-actions/{capa['id']}",
        json={"status": "completed", "completion_notes": "Verified"})
    assert done.status_code == 200, done.text
    assert done.json()["completed_at"] is not None
    assert client.put(f"{_base(ctx)}/ncrs/{ncr['id']}", json={
        "status": "closed"}).status_code == 422
    closed = client.put(f"{_base(ctx)}/ncrs/{ncr['id']}", json={
        "status": "closed", "root_cause": "Poor packaging"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert closed.json()["capa_actions"][0]["status"] == "completed"

    certificate = client.post(f"{_base(ctx)}/certificates", json={
        "kind": "certificate", "certificate_type": "ISO 9001",
        "title": "Supplier ISO certificate", "reference": "files/iso.pdf",
        "issuer": "Certifier", "inspection_id": inspection["id"],
        "issued_date": "2026-01-01", "expiry_date": "2027-01-01"})
    assert certificate.status_code == 201, certificate.text
    assert certificate.json()["supplier_id"] == ctx["supplier_a"]
    listed = client.get(
        f"{_base(ctx)}/certificates?supplier_id={ctx['supplier_a']}")
    assert len(listed.json()) == 1


def test_permissions_and_cross_company_isolation(ctx):
    client = ctx["client"]
    # Warehouse may create a draft goods-receipt inspection only.
    inspection = _receipt_inspection(ctx, who="warehouse_user_a")
    _auth(ctx, "warehouse_user_a")
    assert client.post(f"{_base(ctx)}/inspections", json={
        "inspection_number": "QI-SUP", "inspection_type": "supplier",
        "supplier_id": ctx["supplier_a"]}).status_code == 403
    # ...but cannot complete it.
    assert client.post(
        f"{_base(ctx)}/inspections/{inspection['id']}/complete", json={
            "status": "passed", "accepted_quantity": "10",
            "rejected_quantity": "0"}).status_code == 403
    # Procurement + auditor read; sales/HR denied entirely.
    for who in ("procurement_a", "procurement_user_a", "auditor_a",
                "warehouse_mgr_a"):
        _auth(ctx, who)
        assert client.get(f"{_base(ctx)}/inspections").status_code == 200, who
    for who in ("sales_user_a", "sales_mgr_a", "hr_a"):
        _auth(ctx, who)
        assert client.get(f"{_base(ctx)}/inspections").status_code == 403, who
    # Procurement/auditor cannot write.
    for who in ("procurement_a", "auditor_a"):
        _auth(ctx, who)
        assert client.post(f"{_base(ctx)}/inspections", json={
            "inspection_number": f"QI-{who}",
            "inspection_type": "supplier",
            "supplier_id": ctx["supplier_a"]}).status_code == 403, who
    # Cross-company: company B quality manager sees nothing of A,
    # and A's ids are 404/422 under B (and vice versa).
    _auth(ctx, "quality_b")
    assert client.get(f"{_base(ctx, 'b')}/inspections").json() == []
    assert client.get(
        f"{_base(ctx, 'b')}/inspections/{inspection['id']}"
    ).status_code == 404
    assert client.post(f"{_base(ctx, 'b')}/inspections", json={
        "inspection_number": "QI-X", "inspection_type": "supplier",
        "supplier_id": ctx["supplier_a"]}).status_code == 422
    assert client.post(f"{_base(ctx, 'b')}/inspections", json={
        "inspection_number": "QI-Y", "inspection_type": "goods_receipt",
        "manual_receipt_id": ctx["receipt_a"]}).status_code == 422
    assert client.get(
        f"{_base(ctx, 'b')}/suppliers/{ctx['supplier_a']}/quality-score"
    ).status_code == 404
    # Validation: passed with rejected quantity, duplicate number.
    _auth(ctx, "quality_user_a")
    draft = client.post(f"{_base(ctx)}/inspections", json={
        "inspection_number": "QI-2", "inspection_type": "product",
        "item_id": ctx["item_a"], "warehouse_id": ctx["warehouse_a"],
        "inspected_quantity": "5"})
    assert draft.status_code == 201, draft.text
    assert client.post(f"{_base(ctx)}/inspections", json={
        "inspection_number": "QI-2", "inspection_type": "product"}
    ).status_code == 409
    assert client.post(
        f"{_base(ctx)}/inspections/{draft.json()['id']}/complete", json={
            "status": "passed", "accepted_quantity": "4",
            "rejected_quantity": "1"}).status_code == 422


def test_supplier_quality_score_evaluation_feed_and_trends(ctx):
    client = ctx["client"]
    _auth(ctx, "quality_user_a")
    # No completed inspections yet: insufficient data, no score.
    score = client.get(
        f"{_base(ctx)}/suppliers/{ctx['supplier_a']}/quality-score")
    assert score.json()["status"] == "insufficient_data"
    assert score.json()["quality_score"] is None
    for number, status, accepted, rejected in (
            ("QI-P1", "passed", "10", "0"), ("QI-P2", "passed", "10", "0"),
            ("QI-F1", "failed", "4", "6"), ("QI-C1", "conditional", "8", "2")):
        created = client.post(f"{_base(ctx)}/inspections", json={
            "inspection_number": number, "inspection_type": "supplier",
            "supplier_id": ctx["supplier_a"], "inspected_quantity": "10"})
        assert created.status_code == 201, created.text
        completed = client.post(
            f"{_base(ctx)}/inspections/{created.json()['id']}/complete",
            json={"status": status, "accepted_quantity": accepted,
                  "rejected_quantity": rejected})
        assert completed.status_code == 200, completed.text
    score = client.get(
        f"{_base(ctx)}/suppliers/{ctx['supplier_a']}/quality-score").json()
    assert score["status"] == "scored"
    assert score["inspections_total"] == 4
    assert Decimal(score["quality_score"]) == Decimal("50.00")

    trends = client.get(f"{_base(ctx)}/reports/trends").json()["trends"]
    assert len(trends) == 1
    assert trends[0]["supplier_id"] == ctx["supplier_a"]
    assert trends[0]["total"] == 4
    assert Decimal(trends[0]["pass_rate_percent"]) == Decimal("50.00")
    assert Decimal(trends[0]["rejected_quantity"]) == Decimal(8)

    # Evaluation: default quality criterion is computed from the
    # feed; delivery criterion deactivated (no delivery data), the
    # rest manual. Weighted: (50*30 + 70*20 + 90*10) / 60 = 63.33.
    _auth(ctx, "procurement_a")
    base = f"/procurement/companies/{ctx['company_a']}"
    criteria = client.get(f"{base}/supplier-evaluation-criteria").json()
    quality_criterion = next(c for c in criteria if c["key"] == "quality")
    assert quality_criterion["source"] == "quality"
    delivery = next(c for c in criteria if c["key"] == "delivery_performance")
    updated = client.put(
        f"{base}/supplier-evaluation-criteria/{delivery['id']}", json={
            "key": delivery["key"], "name": delivery["name"],
            "weight": str(delivery["weight"]), "source": delivery["source"],
            "is_active": False})
    assert updated.status_code == 200, updated.text
    evaluation = client.post(
        f"{base}/suppliers/{ctx['supplier_a']}/evaluations", json={
            "manual_scores": {"price_competitiveness": "70",
                              "service_responsiveness": "90"}})
    assert evaluation.status_code == 201, evaluation.text
    evaluation = evaluation.json()
    assert evaluation["status"] == "scored"
    assert Decimal(str(evaluation["overall_score"])) == Decimal("63.33")
    snapshot = {row["key"]: row for row in evaluation["criteria_snapshot"]}
    assert snapshot["quality"]["score_origin"] == "computed_quality"
    assert Decimal(snapshot["quality"]["score"]) == Decimal("50.00")
    assert evaluation["computed_metrics"]["quality"]["inspections_total"] == 4


def test_migration_shape():
    path = (pathlib.Path(__file__).resolve().parents[1]
            / "migrations" / "versions" / "ent20261213f_quality.py")
    spec = importlib.util.spec_from_file_location("ent_f", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213f"
    assert module.down_revision == "ent20261213e"
    assert set(module.NEW_TABLES) == {
        "quality_inspections", "quality_ncrs", "quality_capa_actions",
        "quality_certificates", "inventory_quality_holds"}
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "tenant_isolation" in source
    assert "ck_supplier_eval_criterion_source" in source
