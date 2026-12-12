
"""Tests for weighted supplier quotation comparison."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
def comparison_client():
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
            phone="+971522000001",
            full_name="Comparison Admin",
            hashed_password="test-hash",
            role="client",
        )
        user_two = User(
            phone="+971522000002",
            full_name="Comparison Viewer",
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


def prepare_rfq_with_two_suppliers(client):
    company_response = client.post(
        "/procurement/companies",
        json={
            "name": "Comparison Test Company",
            "legal_name": "Comparison Test Company LLC",
            "country": "AE",
            "currency": "AED",
        },
    )
    assert company_response.status_code == 201
    company = company_response.json()
    company_id = company["id"]

    suppliers = []

    for code, name in (
        ("CMP-SUP-001", "Supplier Alpha"),
        ("CMP-SUP-002", "Supplier Beta"),
    ):
        response = client.post(
            f"/procurement/companies/{company_id}/suppliers",
            json={
                "supplier_code": code,
                "name": name,
                "country": "AE",
                "email": "{}@example.com".format(code.lower()),
            },
        )
        assert response.status_code == 201
        suppliers.append(response.json())

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "department": "Procurement",
            "description": "Materials for comparison",
            "priority": "high",
            "items": [
                {
                    "item_description": "Steel round bar",
                    "specification": "ASTM A36",
                    "quantity": 10,
                    "unit": "pcs",
                    "estimated_unit_price": 100,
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
            "title": "Supplier Comparison RFQ",
            "description": "Compare supplier offers",
            "currency": "AED",
            "supplier_ids": [item["id"] for item in suppliers],
        },
    )
    assert rfq_response.status_code == 201
    rfq = rfq_response.json()

    assert len(rfq["items"]) == 1
    assert len(rfq["suppliers"]) == 2

    issue_response = client.post(
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}/issue"
    )
    assert issue_response.status_code == 200

    return {
        "company_id": company_id,
        "rfq": rfq,
        "suppliers": suppliers,
        "rfq_item": rfq["items"][0],
        "invitations": rfq["suppliers"],
    }


def quotation_payload(data, quotation_number, price, delivery_days):
    return {
        "quotation_number": quotation_number,
        "currency": "AED",
        "tax_amount": 0,
        "discount_amount": 0,
        "delivery_days": delivery_days,
        "payment_terms": "30 days",
        "delivery_terms": "Delivered to site",
        "supplier_notes": "Supplier-provided information",
        "items": [
            {
                "rfq_item_id": data["rfq_item"]["id"],
                "quoted_description": "Steel round bar",
                "quoted_specification": "ASTM A36",
                "quantity": 10,
                "unit": "pcs",
                "unit_price": price,
                "lead_time_days": delivery_days,
            }
        ],
    }


def submit_two_quotations(client, data):
    created = []

    supplier_by_code = {
        supplier["supplier_code"]: supplier
        for supplier in data["suppliers"]
    }

    invitation_by_supplier_id = {
        invitation["supplier_id"]: invitation
        for invitation in data["invitations"]
    }

    submissions = (
        ("CMP-SUP-001", "ALPHA-001", 100, 5),
        ("CMP-SUP-002", "BETA-001", 90, 10),
    )

    for supplier_code, number, price, delivery in submissions:
        supplier = supplier_by_code[supplier_code]
        invitation = invitation_by_supplier_id[supplier["id"]]

        url = (
            f"/procurement/companies/{data['company_id']}"
            f"/rfqs/{data['rfq']['id']}"
            f"/suppliers/{invitation['id']}/quotation"
        )

        response = client.post(
            url,
            json=quotation_payload(
                data,
                number,
                price,
                delivery,
            ),
        )

        assert response.status_code == 201
        created.append(response.json())

    return created


def comparison_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}/quotations/compare"
    )


def weights(
    price=0,
    delivery=0,
    payment_terms=0,
    delivery_terms=0,
    validity=0,
    completeness=0,
):
    return {
        "price": price,
        "delivery": delivery,
        "payment_terms": payment_terms,
        "delivery_terms": delivery_terms,
        "validity": validity,
        "completeness": completeness,
    }


def test_comparison_ranks_lowest_price_first_when_price_is_only_weight(
    comparison_client,
):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    quotations = submit_two_quotations(client, data)

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(price=100),
        },
    )

    assert response.status_code == 200
    result = response.json()

    assert result["comparison_method"] == "weighted_scoring"
    assert result["results"][0]["quotation_id"] == quotations[1]["id"]
    assert result["results"][0]["supplier_name"] == "Supplier Beta"
    assert result["results"][0]["rank"] == 1
    assert Decimal(str(result["results"][0]["weighted_score"])) == Decimal("100")

    assert result["results"][1]["quotation_id"] == quotations[0]["id"]
    assert Decimal(str(result["results"][1]["weighted_score"])) == Decimal("90")


def test_manual_payment_assessment_can_change_supplier_ranking(
    comparison_client,
):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    quotations = submit_two_quotations(client, data)

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(
                price=50,
                payment_terms=50,
            ),
            "assessments": [
                {
                    "quotation_id": quotations[0]["id"],
                    "payment_terms_score": 100,
                    "delivery_terms_score": 0,
                    "notes": "Better payment conditions",
                },
                {
                    "quotation_id": quotations[1]["id"],
                    "payment_terms_score": 0,
                    "delivery_terms_score": 0,
                    "notes": "Less favorable payment conditions",
                },
            ],
        },
    )

    assert response.status_code == 200
    result = response.json()

    assert result["results"][0]["quotation_id"] == quotations[0]["id"]
    assert result["results"][0]["supplier_name"] == "Supplier Alpha"
    assert Decimal(str(result["results"][0]["weighted_score"])) == Decimal("95")

    assert result["results"][1]["quotation_id"] == quotations[1]["id"]
    assert Decimal(str(result["results"][1]["weighted_score"])) == Decimal("50")


def test_manual_assessment_is_required_when_term_weights_are_enabled(
    comparison_client,
):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    submit_two_quotations(client, data)

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(
                price=50,
                payment_terms=50,
            ),
        },
    )

    assert response.status_code == 422


def test_viewer_cannot_run_weighted_comparison(comparison_client):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    submit_two_quotations(client, data)

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "viewer",
    )
    active_user["user"] = user_two

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(price=100),
        },
    )

    assert response.status_code == 403


def test_non_member_cannot_run_comparison(comparison_client):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    submit_two_quotations(client, data)

    active_user["user"] = user_two

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(price=100),
        },
    )

    assert response.status_code == 403


def test_comparison_rejects_assessment_for_unknown_quotation(
    comparison_client,
):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    submit_two_quotations(client, data)

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(
                price=50,
                payment_terms=50,
            ),
            "assessments": [
                {
                    "quotation_id": "not-a-quotation-id",
                    "payment_terms_score": 90,
                    "delivery_terms_score": 90,
                },
            ],
        },
    )

    assert response.status_code == 422


def test_comparison_rejects_all_zero_weights(comparison_client):
    client, active_user, user_one, user_two = comparison_client
    data = prepare_rfq_with_two_suppliers(client)
    submit_two_quotations(client, data)

    response = client.post(
        comparison_url(data),
        json={
            "weights": weights(),
        },
    )

    assert response.status_code == 422
