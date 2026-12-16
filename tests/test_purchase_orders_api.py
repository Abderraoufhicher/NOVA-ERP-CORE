
"""API tests for purchase orders generated from approved award decisions."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app


@pytest.fixture(autouse=True)
def mock_supplier_rfq_delivery(monkeypatch):
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_outlook_rfq",
        lambda recipient, subject, body: "test-outlook-message",
    )
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_whatsapp_rfq",
        lambda recipient, rfq_number, title, closing_date: "test-whatsapp-message",
    )
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_rfq_email",
        lambda *args, **kwargs: "test-email-message",
    )
from app.models import User
from app.procurement.models import CompanyMembership, ProcurementSupplier
from app.procurement.purchase_orders import PurchaseOrderAudit, PurchaseOrderItem
from app.procurement.inventory_models import InventoryBalance, InventoryMovement
from app.security import get_current_user


@pytest.fixture
def purchase_order_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with TestingSession() as db:
        user_one = User(
            phone="+971531000001",
            full_name="PO Admin",
            hashed_password="test-hash",
            role="client",
        )
        user_two = User(
            phone="+971531000002",
            full_name="PO Manager",
            hashed_password="test-hash",
            role="client",
        )
        user_three = User(
            phone="+971531000003",
            full_name="PO Viewer",
            hashed_password="test-hash",
            role="client",
        )
        user_four = User(
            phone="+971531000004",
            full_name="PO Non Member",
            hashed_password="test-hash",
            role="client",
        )
        db.add_all([user_one, user_two, user_three, user_four])
        db.commit()
        active_user = {"user": user_one}

    active_user["session_factory"] = TestingSession

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    def override_get_current_user():
        return active_user["user"]

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = (
        override_get_current_user
    )

    client = TestClient(app)

    try:
        yield (
            client,
            active_user,
            user_one,
            user_two,
            user_three,
            user_four,
        )
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def add_membership(active_user, company_id, user_id, role):
    SessionFactory = active_user["session_factory"]

    with SessionFactory() as db:
        membership = CompanyMembership(
            company_id=company_id,
            user_id=user_id,
            role=role,
            is_active=True,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership.id


def prepare_closed_rfq_with_quotation(client, with_project=False, active_user=None):
    company_response = client.post(
        "/procurement/companies",
        json={
            "name": "Purchase Order Test Company",
            "legal_name": "Purchase Order Test Company LLC",
            "country": "AE",
            "currency": "AED",
        },
    )
    assert company_response.status_code == 201
    company = company_response.json()
    company_id = company["id"]
    project = None
    if with_project:
        project_response = client.post(
            f"/procurement/companies/{company_id}/projects",
            json={"code": "PO-PROJECT-001", "name": "NOVA Tower Project", "status": "active"},
        )
        assert project_response.status_code == 201, project_response.text
        project = project_response.json()
        assert active_user is not None, "active_user is required for project-linked procurement tests"
        with active_user["session_factory"]() as db:
            owner_membership = db.scalar(select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == active_user["user"].id,
                CompanyMembership.is_active.is_(True),
            ))
        assert owner_membership is not None
        assignment_response = client.post(
            f"/procurement/companies/{company_id}/projects/{project['id']}/members",
            json={"membership_id": owner_membership.id, "project_role": "project_engineer"},
        )
        assert assignment_response.status_code == 201, assignment_response.text

    supplier_response = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={
            "supplier_code": "PO-SUP-001",
            "name": "PO Steel Supplier",
            "country": "AE",
            "email": "po-supplier@example.com",
            "phone": "+971531000005",
        },
    )
    assert supplier_response.status_code == 201
    supplier = supplier_response.json()

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "department": "Procurement",
            "description": "Steel materials for purchase order tests",
            "project_id": project["id"] if project else None,
            "priority": "normal",
            "items": [
                {
                    "item_description": "Steel round bar",
                    "specification": "ASTM A36",
                    "category": "Structural Steel",
                    "quantity": 10,
                    "unit": "pcs",
                    "estimated_unit_price": 25,
                    "currency": "AED",
                }
            ],
        },
    )
    assert request_response.status_code == 201
    purchase_request = request_response.json()
    approval_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{purchase_request['id']}/approve",
        json={},
    )
    assert approval_response.status_code == 200

    rfq_response = client.post(
        f"/procurement/companies/{company_id}/rfqs",
        json={
            "purchase_request_id": purchase_request["id"],
            "title": "Purchase Order Steel RFQ",
            "description": "RFQ for purchase order tests",
            "project_name": "NOVA Tower Project",
            "project_id": project["id"] if project else None,
            "cost_center": "CC-2026-001",
            "currency": "AED",
            "supplier_ids": [supplier["id"]],
        },
    )
    assert rfq_response.status_code == 201
    rfq = rfq_response.json()

    assert len(rfq["items"]) == 1
    assert len(rfq["suppliers"]) == 1

    issue_rfq_response = client.post(
        f"/procurement/companies/{company_id}"
        f"/rfqs/{rfq['id']}/issue"
    )
    assert issue_rfq_response.status_code == 200

    invitation = rfq["suppliers"][0]
    rfq_item = rfq["items"][0]

    quotation_response = client.post(
        f"/procurement/companies/{company_id}"
        f"/rfqs/{rfq['id']}"
        f"/suppliers/{invitation['id']}/quotation",
        json={
            "quotation_number": "PO-QUOT-001",
            "currency": "AED",
            "tax_amount": 5,
            "discount_amount": 2,
            "delivery_days": 7,
            "payment_terms": "30 days",
            "delivery_terms": "Delivered to site",
            "supplier_notes": "Offer for purchase order testing",
            "items": [
                {
                    "rfq_item_id": rfq_item["id"],
                    "quoted_description": "Steel round bar",
                    "quoted_specification": "ASTM A36",
                    "quantity": 10,
                    "unit": "pcs",
                    "unit_price": 25,
                    "lead_time_days": 7,
                    "notes": "Standard material",
                }
            ],
        },
    )
    assert quotation_response.status_code == 201
    quotation = quotation_response.json()

    close_response = client.post(
        f"/procurement/companies/{company_id}"
        f"/rfqs/{rfq['id']}/close"
    )
    assert close_response.status_code == 200
    assert close_response.json()["status"] == "closed"

    award_response = client.post(
        f"/procurement/companies/{company_id}"
        f"/rfqs/{rfq['id']}/award-decisions",
        json={
            "quotation_id": quotation["id"],
            "selection_reason": (
                "Selected after reviewing price, delivery time, "
                "payment terms and delivery conditions."
            ),
            "decision_notes": "Requires management approval.",
            "comparison_snapshot": {
                "comparison_method": "weighted_scoring",
                "recommendation_is_non_binding": True,
            },
        },
    )
    assert award_response.status_code == 201
    award = award_response.json()

    return {
        "company_id": company_id,
        "project": project,
        "supplier": supplier,
        "purchase_request": purchase_request,
        "rfq": rfq,
        "quotation": quotation,
        "award": award,
    }


def award_approval_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}"
        f"/award-decisions/{data['award']['id']}/approve"
    )


def purchase_order_create_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}"
        f"/awards/{data['award']['id']}/purchase-order"
    )


def purchase_orders_list_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/purchase-orders"
    )


def approve_award(client, active_user, user_two, data):
    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    response = client.post(
        award_approval_url(data),
        json={"comment": "Approved after management review."},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"

    return response.json()


def test_purchase_order_cannot_be_created_before_award_approval(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    response = client.post(purchase_order_create_url(data))

    assert response.status_code == 409
    assert "approved" in response.json()["detail"].lower()


def test_create_purchase_order_from_approved_award(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client, with_project=True, active_user=active_user)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    response = client.post(purchase_order_create_url(data))

    assert response.status_code == 201
    result = response.json()

    assert result["company_id"] == data["company_id"]
    assert result["award_decision_id"] == data["award"]["id"]
    assert result["rfq_id"] == data["rfq"]["id"]
    assert result["quotation_id"] == data["quotation"]["id"]
    assert result["supplier_id"] == data["supplier"]["id"]
    assert result["status"] == "draft"
    assert result["currency"] == "AED"

    assert result["project_name"] == "NOVA Tower Project"
    assert result["project_id"] == data["project"]["id"]
    assert data["rfq"]["project_id"] == data["project"]["id"]
    assert result["cost_center"] == "CC-2026-001"

    assert result["supplier_name_snapshot"] == "PO Steel Supplier"
    assert result["supplier_email_snapshot"] == (
        "po-supplier@example.com"
    )
    assert result["quotation_number_snapshot"] == "PO-QUOT-001"

    assert Decimal(str(result["subtotal"])) == Decimal("250")
    assert Decimal(str(result["tax_amount"])) == Decimal("5")
    assert Decimal(str(result["discount_amount"])) == Decimal("2")
    assert Decimal(str(result["total_amount"])) == Decimal("253")

    assert len(result["items"]) == 1
    item = result["items"][0]

    assert item["item_description"] == "Steel round bar"
    assert item["specification"] == "ASTM A36"
    assert item["category"] == "Structural Steel"
    assert Decimal(str(item["quantity"])) == Decimal("10")
    assert Decimal(str(item["unit_price"])) == Decimal("25")
    assert Decimal(str(item["line_total"])) == Decimal("250")

    with active_user["session_factory"]() as db:
        stored_item = db.scalar(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.purchase_order_id == result["id"]
            )
        )
        assert stored_item is not None
        assert stored_item.source_quotation_id == data["quotation"]["id"]
        assert stored_item.source_quotation_item_id == data["quotation"]["items"][0]["id"]

    assert result["award_snapshot"]["award_decision_id"] == (
        data["award"]["id"]
    )
    assert result["award_snapshot"]["currency"] == "AED"


def test_project_and_category_are_preserved_in_rfq(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    rfq = data["rfq"]

    assert rfq["project_name"] == "NOVA Tower Project"
    assert rfq["cost_center"] == "CC-2026-001"

    assert len(rfq["items"]) == 1
    assert rfq["items"][0]["category"] == "Structural Steel"


def test_duplicate_purchase_order_for_same_award_is_rejected(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    first = client.post(purchase_order_create_url(data))
    assert first.status_code == 201

    second = client.post(purchase_order_create_url(data))

    assert second.status_code == 409
    assert "already exists" in second.json()["detail"].lower()


def test_purchase_order_list_and_detail(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    listing = client.get(purchase_orders_list_url(data))

    assert listing.status_code == 200
    assert len(listing.json()) == 1
    assert listing.json()[0]["id"] == order_id

    draft_listing = client.get(
        purchase_orders_list_url(data),
        params={"status": "draft"},
    )
    assert draft_listing.status_code == 200
    assert len(draft_listing.json()) == 1

    issued_listing = client.get(
        purchase_orders_list_url(data),
        params={"status": "issued"},
    )
    assert issued_listing.status_code == 200
    assert issued_listing.json() == []

    detail = client.get(
        f"{purchase_orders_list_url(data)}/{order_id}"
    )

    assert detail.status_code == 200
    assert detail.json()["id"] == order_id


def test_purchase_order_can_be_issued_by_procurement_manager(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    active_user["user"] = user_two

    response = client.post(
        f"{purchase_orders_list_url(data)}/{order_id}/issue",
        json={
            "comment": "Purchase order reviewed and released to supplier."
        },
    )

    assert response.status_code == 200
    result = response.json()

    assert result["id"] == order_id
    assert result["status"] == "issued"
    assert result["issued_by"] == user_two.id
    assert result["issued_at"] is not None


def test_purchase_order_cannot_be_issued_twice(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    active_user["user"] = user_two
    issue_url = (
        f"{purchase_orders_list_url(data)}/{order_id}/issue"
    )

    first = client.post(
        issue_url,
        json={"comment": "First issue to supplier."},
    )
    assert first.status_code == 200
    assert first.json()["status"] == "issued"

    second = client.post(
        issue_url,
        json={"comment": "Attempt to issue again."},
    )

    assert second.status_code == 409


def test_viewer_cannot_issue_purchase_order(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_three.id,
        "viewer",
    )
    active_user["user"] = user_three

    response = client.post(
        f"{purchase_orders_list_url(data)}/{order_id}/issue",
        json={"comment": "Viewer must not issue this order."},
    )

    assert response.status_code == 403


def test_non_member_cannot_read_purchase_orders(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    active_user["user"] = user_four

    response = client.get(purchase_orders_list_url(data))

    assert response.status_code == 403


def test_invalid_purchase_order_status_filter_is_rejected(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    response = client.get(
        purchase_orders_list_url(data),
        params={"status": "pending"},
    )

    assert response.status_code == 422


def test_purchase_order_creation_writes_audit_record(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        audits = db.scalars(
            select(PurchaseOrderAudit).where(
                PurchaseOrderAudit.purchase_order_id == order_id
            )
        ).all()

        assert len(audits) == 1
        assert audits[0].action == "created"
        assert audits[0].actor_id == user_one.id
        assert audits[0].before_state is None
        assert audits[0].after_state["status"] == "draft"


def test_purchase_order_issue_writes_audit_record(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    active_user["user"] = user_two
    issued = client.post(
        f"{purchase_orders_list_url(data)}/{order_id}/issue",
        json={"comment": "Released after final approval."},
    )
    assert issued.status_code == 200

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        audits = db.scalars(
            select(PurchaseOrderAudit)
            .where(PurchaseOrderAudit.purchase_order_id == order_id)
            .order_by(PurchaseOrderAudit.created_at)
        ).all()

        assert len(audits) == 2
        assert [audit.action for audit in audits] == [
            "created",
            "issued",
        ]
        assert audits[1].actor_id == user_two.id
        assert audits[1].before_state["status"] == "draft"
        assert audits[1].after_state["status"] == "issued"



def test_rfq_purchase_order_partial_receipt_rejects_overreceipt_and_closes(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = purchase_order_client
    data = prepare_closed_rfq_with_quotation(client)

    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one
    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order = created.json()

    active_user["user"] = user_two
    issued = client.post(
        f"{purchase_orders_list_url(data)}/{order['id']}/issue",
        json={"comment": "Approved for staged goods receipt."},
    )
    assert issued.status_code == 200

    warehouse = client.post(
        f"/procurement/companies/{data['company_id']}/inventory/warehouses",
        json={"warehouse_code": "STAGED", "name": "Staged receipt warehouse"},
    )
    assert warehouse.status_code == 201
    warehouse_id = warehouse.json()["id"]
    po_line = order["items"][0]

    rejected_only = client.post(
        f"/procurement/companies/{data['company_id']}/inventory/receipts",
        json={
            "warehouse_id": warehouse_id,
            "purchase_order_id": order["id"],
            "purchase_order_type": "rfq",
            "receipt_number": "GRN-RFQ-STAGED-REJECTED-ONLY",
            "lines": [{
                "purchase_order_item_id": po_line["id"],
                "quantity": "0.25",
                "accepted_quantity": "0",
                "rejection_reason": "Damaged packaging",
            }],
        },
    )
    assert rejected_only.status_code == 201, rejected_only.text
    assert Decimal(str(rejected_only.json()["lines"][0]["quantity_received"])) == Decimal("0")
    assert Decimal(str(rejected_only.json()["lines"][0]["quantity_rejected"])) == Decimal("0.25")
    assert rejected_only.json()["lines"][0]["return_status"] == "awaiting_supplier_collection"

    first = client.post(
        f"/procurement/companies/{data['company_id']}/inventory/receipts",
        json={
            "warehouse_id": warehouse_id,
            "purchase_order_id": order["id"],
            "purchase_order_type": "rfq",
            "receipt_number": "GRN-RFQ-STAGED-001",
            "lines": [{
                "purchase_order_item_id": po_line["id"],
                "quantity": "10.00",
                "accepted_quantity": "9.75",
                "rejection_reason": "Quality inspection failed on damaged units",
            }],
        },
    )
    assert first.status_code == 201, first.text
    assert Decimal(str(first.json()["lines"][0]["quantity_received"])) == Decimal("9.75")
    assert Decimal(str(first.json()["lines"][0]["quantity_rejected"])) == Decimal("0.25")
    # RFQ receipts must post only accepted quantities to stock and movements.
    rfq_item_id = first.json()["lines"][0]["item_id"]
    with active_user["session_factory"]() as db:
        balances = db.scalars(select(InventoryBalance).where(
            InventoryBalance.company_id == data["company_id"],
            InventoryBalance.item_id == rfq_item_id,
        )).all()
        movements = db.scalars(select(InventoryMovement).where(
            InventoryMovement.company_id == data["company_id"],
            InventoryMovement.item_id == rfq_item_id,
            InventoryMovement.movement_type == "receipt",
            InventoryMovement.reference_type == "purchase_order",
            InventoryMovement.reference_id == order["id"],
        )).all()
        assert sum((Decimal(str(row.quantity)) for row in balances), Decimal("0")) == Decimal("9.75")
        assert sum((Decimal(str(row.quantity)) for row in movements), Decimal("0")) == Decimal("9.75")

    over_receipt = client.post(
        f"/procurement/companies/{data['company_id']}/inventory/receipts",
        json={
            "warehouse_id": warehouse_id,
            "purchase_order_id": order["id"],
            "purchase_order_type": "rfq",
            "receipt_number": "GRN-RFQ-STAGED-OVER",
            "lines": [{
                "purchase_order_item_id": po_line["id"],
                "quantity": "0.50",
            }],
        },
    )
    assert over_receipt.status_code == 409

    final = client.post(
        f"/procurement/companies/{data['company_id']}/inventory/receipts",
        json={
            "warehouse_id": warehouse_id,
            "purchase_order_id": order["id"],
            "purchase_order_type": "rfq",
            "receipt_number": "GRN-RFQ-STAGED-002",
            "lines": [{
                "purchase_order_item_id": po_line["id"],
                "quantity": "0.25",
            }],
        },
    )
    assert final.status_code == 201
    assert Decimal(str(final.json()["lines"][0]["remaining_after_receipt"])) == Decimal("0")

    with active_user["session_factory"]() as db:
        balances = db.scalars(select(InventoryBalance).where(
            InventoryBalance.company_id == data["company_id"],
            InventoryBalance.item_id == rfq_item_id,
        )).all()
        movements = db.scalars(select(InventoryMovement).where(
            InventoryMovement.company_id == data["company_id"],
            InventoryMovement.item_id == rfq_item_id,
            InventoryMovement.movement_type == "receipt",
            InventoryMovement.reference_type == "purchase_order",
            InventoryMovement.reference_id == order["id"],
        )).all()
        assert sum((Decimal(str(row.quantity)) for row in balances), Decimal("0")) == Decimal("10.00")
        assert sum((Decimal(str(row.quantity)) for row in movements), Decimal("0")) == Decimal("10.00")
    detail = client.get(f"{purchase_orders_list_url(data)}/{order['id']}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "received"

    returns_url = f"/procurement/companies/{data['company_id']}/inventory/supplier-returns"
    returns = client.get(returns_url)
    assert returns.status_code == 200, returns.text
    assert len(returns.json()) == 2
    assert all(row["return_status"] == "awaiting_supplier_collection" for row in returns.json())

    invalid_transition = client.post(
        f"{returns_url}/{returns.json()[0]['id']}/status",
        json={
            "status": "resolved",
            "resolution_reference": "SUP-CN-001",
            "resolution_note": "Credit note issued for rejected goods",
        },
    )
    assert invalid_transition.status_code == 409

    for inspection in returns.json():
        collected = client.post(
            f"{returns_url}/{inspection['id']}/status",
            json={"status": "collected"},
        )
        assert collected.status_code == 200, collected.text
        unresolved = client.post(
            f"{returns_url}/{inspection['id']}/status",
            json={
                "status": "resolved",
                "resolution_reference": "SUP-CN-2026-001",
                "resolution_note": "Supplier credit note settled the rejected quantities.",
            },
        )
        assert unresolved.status_code == 409, unresolved.text
        assert "linked, verified" in unresolved.json()["detail"]
        still_collected = client.get(returns_url)
        assert still_collected.status_code == 200
        assert next(row for row in still_collected.json() if row["id"] == inspection["id"])["return_status"] == "collected"


def test_manual_purchase_order_receipt_runs_quality_inspection_and_supplier_return(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = purchase_order_client

    company_response = client.post(
        "/procurement/companies",
        json={
            "name": "Manual Receipt Test Company",
            "legal_name": "Manual Receipt Test Company LLC",
            "country": "AE",
            "currency": "AED",
        },
    )
    assert company_response.status_code == 201, company_response.text
    company_id = company_response.json()["id"]

    supplier_response = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={
            "supplier_code": "MANUAL-REC-SUP-001",
            "name": "Manual Receipt Supplier",
            "country": "AE",
            "email": "manual-receipt@example.com",
            "phone": "+971531000006",
        },
    )
    assert supplier_response.status_code == 201, supplier_response.text
    supplier_id = supplier_response.json()["id"]

    order_response = client.post(
        f"/procurement/companies/{company_id}/manual-purchase-orders",
        json={
            "supplier_id": supplier_id,
            "currency": "AED",
            "items": [{
                "item_description": "Manual receipt test steel",
                "item_no": "MAN-STEEL-001",
                "quantity": "5",
                "unit": "pcs",
                "unit_price": "20",
            }],
        },
    )
    assert order_response.status_code == 201, order_response.text
    order = order_response.json()
    assert order["status"] == "draft"

    issue = client.post(
        f"/procurement/companies/{company_id}/manual-purchase-orders/{order['id']}/issue",
        json={"comment": "Approved for manual goods receipt."},
    )
    assert issue.status_code == 200, issue.text
    assert issue.json()["status"] == "issued"

    warehouse = client.post(
        f"/procurement/companies/{company_id}/inventory/warehouses",
        json={"warehouse_code": "MANUAL-QA", "name": "Manual QA Warehouse"},
    )
    assert warehouse.status_code == 201, warehouse.text

    po_line = order["items"][0]
    receipt = client.post(
        f"/procurement/companies/{company_id}/inventory/receipts",
        json={
            "warehouse_id": warehouse.json()["id"],
            "purchase_order_id": order["id"],
            "purchase_order_type": "manual",
            "receipt_number": "GRN-MANUAL-QA-001",
            "lines": [{
                "purchase_order_item_id": po_line["id"],
                "quantity": "5",
                "accepted_quantity": "4",
                "rejection_reason": "One unit failed quality inspection",
            }],
        },
    )
    assert receipt.status_code == 201, receipt.text
    receipt_line = receipt.json()["lines"][0]
    assert Decimal(str(receipt_line["quantity_received"])) == Decimal("4")
    assert Decimal(str(receipt_line["quantity_rejected"])) == Decimal("1")
    assert receipt_line["return_status"] == "awaiting_supplier_collection"

    returns_url = f"/procurement/companies/{company_id}/inventory/supplier-returns"
    returns = client.get(returns_url)
    assert returns.status_code == 200, returns.text
    manual_returns = [
        row for row in returns.json()
        if row["purchase_order_id"] == order["id"]
    ]
    assert len(manual_returns) == 1
    inspection = manual_returns[0]
    assert inspection["purchase_order_type"] == "manual"
    assert Decimal(str(inspection["accepted_quantity"])) == Decimal("4")
    assert Decimal(str(inspection["rejected_quantity"])) == Decimal("1")

    collected = client.post(
        f"{returns_url}/{inspection['id']}/status",
        json={"status": "collected"},
    )
    assert collected.status_code == 200, collected.text

    unresolved = client.post(
        f"{returns_url}/{inspection['id']}/status",
        json={
            "status": "resolved",
            "resolution_reference": "SUPPLIER-REPLACEMENT-001",
            "resolution_note": "Supplier collected the rejected unit and confirmed replacement.",
        },
    )
    assert unresolved.status_code == 409, unresolved.text
    assert "linked, verified" in unresolved.json()["detail"]

def test_purchase_order_creation_rejects_supplier_deactivated_after_award(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)
    approve_award(client, active_user, user_two, data)

    with active_user["session_factory"]() as db:
        supplier = db.get(ProcurementSupplier, data["supplier"]["id"])
        supplier.is_active = False
        db.commit()

    active_user["user"] = user_one
    response = client.post(purchase_order_create_url(data))

    assert response.status_code == 409
    assert "supplier is inactive" in response.json()["detail"].lower()


def test_purchase_order_issue_rejects_supplier_deactivated_after_creation(
    purchase_order_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        purchase_order_client
    )
    data = prepare_closed_rfq_with_quotation(client)
    approve_award(client, active_user, user_two, data)
    active_user["user"] = user_one

    created = client.post(purchase_order_create_url(data))
    assert created.status_code == 201
    order_id = created.json()["id"]

    with active_user["session_factory"]() as db:
        supplier = db.get(ProcurementSupplier, data["supplier"]["id"])
        supplier.is_active = False
        db.commit()

    active_user["user"] = user_two
    response = client.post(
        f"{purchase_orders_list_url(data)}/{order_id}/issue",
        json={"comment": "Attempt to issue to a deactivated supplier."},
    )

    assert response.status_code == 409
    assert "supplier" in response.json()["detail"].lower()
    assert "inactive" in response.json()["detail"].lower()

