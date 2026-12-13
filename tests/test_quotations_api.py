
"""API tests for NOVA supplier quotations."""

from decimal import Decimal
from uuid import uuid4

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
from app.procurement.models import CompanyMembership
from app.security import get_current_user


@pytest.fixture
def quotation_client():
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
            phone="+971511000001",
            full_name="Quotation Admin",
            hashed_password="test-hash",
            role="client",
        )
        user_two = User(
            phone="+971511000002",
            full_name="Quotation Viewer",
            hashed_password="test-hash",
            role="client",
        )
        db.add_all([user_one, user_two])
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
        yield client, active_user, user_one, user_two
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


_company_counter = [0]


def prepare_issued_rfq(client):
    # Batch 8: duplicate normalized company names are rejected (409),
    # so each fixture company gets a unique name.
    _company_counter[0] += 1
    suffix = "" if _company_counter[0] == 1 else f" {_company_counter[0]}"
    company_response = client.post(
        "/procurement/companies",
        json={
            "name": f"Quotation Test Company{suffix}",
            "legal_name": f"Quotation Test Company{suffix} LLC",
            "country": "AE",
            "currency": "AED",
        },
    )
    assert company_response.status_code == 201
    company = company_response.json()
    company_id = company["id"]

    supplier_response = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={
            "supplier_code": "QUOT-SUP-001",
            "name": "Steel Supplier",
            "country": "AE",
            "email": "supplier@example.com",
            "phone": "+971511000003",
        },
    )
    assert supplier_response.status_code == 201
    supplier = supplier_response.json()

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "department": "Procurement",
            "description": "Steel materials",
            "priority": "normal",
            "items": [
                {
                    "item_description": "Steel round bar",
                    "specification": "ASTM A36",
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
            "title": "Steel Round Bar RFQ",
            "description": "Request for supplier quotation",
            "currency": "AED",
            "supplier_ids": [supplier["id"]],
        },
    )
    assert rfq_response.status_code == 201
    rfq = rfq_response.json()

    assert len(rfq["items"]) == 1
    assert len(rfq["suppliers"]) == 1

    issue_response = client.post(
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}/issue"
    )
    assert issue_response.status_code == 200

    return {
        "company_id": company_id,
        "supplier": supplier,
        "rfq": rfq,
        "rfq_item": rfq["items"][0],
        "invitation": rfq["suppliers"][0],
    }


def quotation_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}"
        f"/suppliers/{data['invitation']['id']}/quotation"
    )


def quotations_list_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}/quotations"
    )


def quotation_payload(data):
    return {
        "quotation_number": "SUP-QUOT-001",
        "currency": "AED",
        "tax_amount": 5,
        "discount_amount": 2,
        "delivery_days": 7,
        "payment_terms": "30 days",
        "delivery_terms": "Delivered to site",
        "supplier_notes": "Offer valid for 15 days",
        "items": [
            {
                "rfq_item_id": data["rfq_item"]["id"],
                "quoted_description": "Steel round bar",
                "quoted_specification": "ASTM A36",
                "quantity": 10,
                "unit": "pcs",
                "unit_price": 25,
                "lead_time_days": 7,
                "notes": "Standard material",
            }
        ],
    }


def test_create_quotation_calculates_totals_and_returns_items(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)

    response = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )

    assert response.status_code == 201
    result = response.json()

    assert result["quotation_number"] == "SUP-QUOT-001"
    assert result["currency"] == "AED"
    assert Decimal(str(result["subtotal"])) == Decimal("250")
    assert Decimal(str(result["tax_amount"])) == Decimal("5")
    assert Decimal(str(result["discount_amount"])) == Decimal("2")
    assert Decimal(str(result["total_amount"])) == Decimal("253")
    assert result["delivery_days"] == 7
    assert len(result["items"]) == 1
    assert Decimal(str(result["items"][0]["line_total"])) == Decimal("250")


def test_duplicate_quotation_is_rejected(quotation_client):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)
    payload = quotation_payload(data)

    first = client.post(quotation_url(data), json=payload)
    assert first.status_code == 201

    second = client.post(quotation_url(data), json=payload)
    assert second.status_code == 409


def test_quotation_rejects_item_not_belonging_to_rfq(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)
    payload = quotation_payload(data)

    payload["items"][0]["rfq_item_id"] = str(uuid4())

    response = client.post(
        quotation_url(data),
        json=payload,
    )

    assert response.status_code == 422


def test_quotation_rejects_currency_different_from_rfq(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)
    payload = quotation_payload(data)

    payload["currency"] = "USD"

    response = client.post(
        quotation_url(data),
        json=payload,
    )

    assert response.status_code == 422


def test_non_member_cannot_submit_quotation(quotation_client):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)

    active_user["user"] = user_two

    response = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )

    assert response.status_code == 403


def test_viewer_cannot_read_quotations_or_submit(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)

    created = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )
    assert created.status_code == 201
    quotation_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "viewer",
    )
    active_user["user"] = user_two

    listing = client.get(quotations_list_url(data))
    assert listing.status_code == 403

    detail = client.get(
        f"{quotations_list_url(data)}/{quotation_id}"
    )
    assert detail.status_code == 403

    denied = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )
    assert denied.status_code == 403


def test_quotation_detail_cannot_be_read_from_another_rfq(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)

    created = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )
    assert created.status_code == 201
    quotation_id = created.json()["id"]

    other_rfq = prepare_issued_rfq(client)

    response = client.get(
        f"{quotations_list_url(other_rfq)}/{quotation_id}"
    )

    assert response.status_code == 404



def test_quotation_discount_cannot_exceed_merchandise_subtotal(
    quotation_client,
):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)
    payload = quotation_payload(data)
    # This used to pass because the old validation included tax in the limit.
    payload["discount_amount"] = 252

    response = client.post(quotation_url(data), json=payload)

    assert response.status_code == 422
    assert "merchandise subtotal" in response.json()["detail"].lower()



def test_quotation_rejects_zero_merchandise_subtotal(quotation_client):
    client, active_user, user_one, user_two = quotation_client
    data = prepare_issued_rfq(client)
    payload = quotation_payload(data)
    payload["items"][0]["unit_price"] = 0
    payload["tax_amount"] = 5
    payload["discount_amount"] = 0

    response = client.post(quotation_url(data), json=payload)

    assert response.status_code == 422
    assert "subtotal" in response.json()["detail"].lower()
