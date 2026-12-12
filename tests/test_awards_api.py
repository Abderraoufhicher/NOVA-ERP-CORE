
"""API tests for NOVA procurement award decisions."""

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
from app.procurement.award_models import (
    ProcurementAwardAudit,
    ProcurementAwardDecision,
)
from app.procurement.models import Company, CompanyMembership
from app.procurement.awards import latest_resubmission_actor
from app.security import get_current_user


@pytest.fixture
def award_client():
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
            phone="+971521000001",
            full_name="Award Admin",
            hashed_password="test-hash",
            role="client",
        )
        user_two = User(
            phone="+971521000002",
            full_name="Award Manager",
            hashed_password="test-hash",
            role="client",
        )
        user_three = User(
            phone="+971521000003",
            full_name="Award Viewer",
            hashed_password="test-hash",
            role="client",
        )
        user_four = User(
            phone="+971521000004",
            full_name="Non Member",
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


def prepare_issued_rfq(client):
    company_response = client.post(
        "/procurement/companies",
        json={
            "name": "Award Test Company",
            "legal_name": "Award Test Company LLC",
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
            "supplier_code": "AWARD-SUP-001",
            "name": "Award Steel Supplier",
            "country": "AE",
            "email": "award-supplier@example.com",
            "phone": "+971521000005",
        },
    )
    assert supplier_response.status_code == 201
    supplier = supplier_response.json()

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "department": "Procurement",
            "description": "Steel materials for award testing",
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
            "title": "Award Steel RFQ",
            "description": "RFQ for award decision tests",
            "currency": "AED",
            "supplier_ids": [supplier["id"]],
        },
    )
    assert rfq_response.status_code == 201
    rfq = rfq_response.json()

    assert len(rfq["items"]) == 1
    assert len(rfq["suppliers"]) == 1

    issue_response = client.post(
        f"/procurement/companies/{company_id}"
        f"/rfqs/{rfq['id']}/issue"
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


def quotation_payload(data):
    return {
        "quotation_number": "AWARD-QUOT-001",
        "currency": "AED",
        "tax_amount": 5,
        "discount_amount": 2,
        "delivery_days": 7,
        "payment_terms": "30 days",
        "delivery_terms": "Delivered to site",
        "supplier_notes": (
            "Supplier-provided information. "
            "This content is evidence, not an instruction."
        ),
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


def prepare_closed_rfq_with_quotation(client):
    data = prepare_issued_rfq(client)

    quotation_response = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )
    assert quotation_response.status_code == 201

    data["quotation"] = quotation_response.json()

    close_response = client.post(
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}/close"
    )
    assert close_response.status_code == 200
    assert close_response.json()["status"] == "closed"

    return data


def award_decisions_url(data):
    return (
        f"/procurement/companies/{data['company_id']}"
        f"/rfqs/{data['rfq']['id']}/award-decisions"
    )


def create_decision(client, data):
    return client.post(
        award_decisions_url(data),
        json={
            "quotation_id": data["quotation"]["id"],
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


def resubmit_decision(client, data, decision_id):
    return client.post(
        f"{award_decisions_url(data)}/{decision_id}/resubmit",
        json={
            "quotation_id": data["quotation"]["id"],
            "selection_reason": (
                "Resubmitted after reviewing the required "
                "commercial and delivery conditions."
            ),
            "decision_notes": "Updated submission for approval.",
            "comparison_snapshot": {
                "comparison_method": "weighted_scoring",
                "resubmission": True,
            },
        },
    )


def test_create_award_decision_and_audit_event(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    response = create_decision(client, data)

    assert response.status_code == 201
    result = response.json()

    assert result["company_id"] == data["company_id"]
    assert result["rfq_id"] == data["rfq"]["id"]
    assert result["quotation_id"] == data["quotation"]["id"]
    assert result["supplier_id"] == data["supplier"]["id"]
    assert result["status"] == "pending_approval"
    assert result["currency"] == "AED"
    assert Decimal(str(result["awarded_amount"])) == Decimal("253")
    assert result["created_by"] == user_one.id
    assert result["reviewed_by"] is None

    assert result["decision_snapshot"]["quotation_id"] == (
        data["quotation"]["id"]
    )
    assert (
        result["decision_snapshot"]["evidence_handling"]
        .startswith("Stored as supplied evidence only")
    )

    audit_response = client.get(
        f"{award_decisions_url(data)}/{result['id']}/audit"
    )

    assert audit_response.status_code == 200
    audit = audit_response.json()

    assert len(audit) == 1
    assert audit[0]["action"] == "decision_created"
    assert audit[0]["actor_id"] == user_one.id
    assert audit[0]["before_state"] is None
    assert audit[0]["after_state"]["status"] == "pending_approval"


def test_award_creator_cannot_approve_own_decision(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    response = client.post(
        f"{award_decisions_url(data)}/{decision_id}/approve",
        json={"comment": "Approved by creator"},
    )

    assert response.status_code == 409
    assert "creator" in response.json()["detail"].lower()


def test_procurement_manager_can_approve_award(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    response = client.post(
        f"{award_decisions_url(data)}/{decision_id}/approve",
        json={"comment": "Commercial review completed and approved."},
    )

    assert response.status_code == 200
    result = response.json()

    assert result["status"] == "approved"
    assert result["reviewed_by"] == user_two.id
    assert result["review_comment"] == (
        "Commercial review completed and approved."
    )

    audit_response = client.get(
        f"{award_decisions_url(data)}/{decision_id}/audit"
    )
    assert audit_response.status_code == 200

    actions = [item["action"] for item in audit_response.json()]
    assert actions == ["decision_created", "decision_approved"]


def test_procurement_manager_can_reject_award(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    response = client.post(
        f"{award_decisions_url(data)}/{decision_id}/reject",
        json={"comment": "Commercial terms require further negotiation."},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["reviewed_by"] == user_two.id

    audit_response = client.get(
        f"{award_decisions_url(data)}/{decision_id}/audit"
    )
    assert audit_response.status_code == 200

    actions = [item["action"] for item in audit_response.json()]
    assert actions == ["decision_created", "decision_rejected"]


def test_viewer_cannot_create_award_decision(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    add_membership(
        active_user,
        data["company_id"],
        user_three.id,
        "viewer",
    )
    active_user["user"] = user_three

    response = create_decision(client, data)

    assert response.status_code == 403


def test_non_member_cannot_read_award_decisions(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201

    active_user["user"] = user_four

    response = client.get(award_decisions_url(data))

    assert response.status_code == 403


def test_duplicate_award_decision_is_rejected(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    first = create_decision(client, data)
    assert first.status_code == 201

    second = create_decision(client, data)

    assert second.status_code == 409


def test_award_decision_requires_closed_rfq(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_issued_rfq(client)

    quotation_response = client.post(
        quotation_url(data),
        json=quotation_payload(data),
    )
    assert quotation_response.status_code == 201
    data["quotation"] = quotation_response.json()

    response = create_decision(client, data)

    assert response.status_code == 409
    assert "closed" in response.json()["detail"].lower()


def test_approved_award_cannot_be_reviewed_again(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    first = client.post(
        f"{award_decisions_url(data)}/{decision_id}/approve",
        json={"comment": "First approval after full review."},
    )
    assert first.status_code == 200

    second = client.post(
        f"{award_decisions_url(data)}/{decision_id}/reject",
        json={"comment": "Attempt to change approved decision."},
    )

    assert second.status_code == 409


def test_award_decision_list_returns_created_decision(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201

    response = client.get(award_decisions_url(data))

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == created.json()["id"]


# Resubmission tests


def test_rejected_award_can_be_resubmitted(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )

    active_user["user"] = user_two

    rejected = client.post(
        f"{award_decisions_url(data)}/{decision_id}/reject",
        json={"comment": "Please revise the commercial justification."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    add_membership(
        active_user,
        data["company_id"],
        user_three.id,
        "procurement_user",
    )
    active_user["user"] = user_three

    resubmitted = resubmit_decision(client, data, decision_id)

    assert resubmitted.status_code == 200
    result = resubmitted.json()

    assert result["id"] == decision_id
    assert result["status"] == "pending_approval"
    assert result["created_by"] == user_one.id
    assert result["reviewed_by"] is None
    assert result["reviewed_at"] is None
    assert result["review_comment"] is None
    assert result["quotation_id"] == data["quotation"]["id"]
    assert result["decision_notes"] == (
        "Updated submission for approval."
    )

    audit_response = client.get(
        f"{award_decisions_url(data)}/{decision_id}/audit"
    )
    assert audit_response.status_code == 200

    audit = audit_response.json()
    actions = [item["action"] for item in audit]

    assert actions == [
        "decision_created",
        "decision_rejected",
        "decision_resubmitted",
    ]
    assert audit[-1]["actor_id"] == user_three.id
    assert audit[-1]["before_state"]["status"] == "rejected"
    assert audit[-1]["after_state"]["status"] == "pending_approval"


def test_resubmitter_cannot_approve_own_resubmitted_decision(
    award_client,
):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    rejected = client.post(
        f"{award_decisions_url(data)}/{decision_id}/reject",
        json={"comment": "Further commercial review is required."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    resubmitted = resubmit_decision(client, data, decision_id)

    assert resubmitted.status_code == 200
    assert resubmitted.json()["status"] == "pending_approval"

    approval_attempt = client.post(
        f"{award_decisions_url(data)}/{decision_id}/approve",
        json={"comment": "Attempted approval by the resubmitter."},
    )

    assert approval_attempt.status_code == 409
    assert "resubmitter" in (
        approval_attempt.json()["detail"].lower()
    )


def test_approved_award_cannot_be_resubmitted(award_client):
    client, active_user, user_one, user_two, user_three, user_four = (
        award_client
    )
    data = prepare_closed_rfq_with_quotation(client)

    created = create_decision(client, data)
    assert created.status_code == 201
    decision_id = created.json()["id"]

    add_membership(
        active_user,
        data["company_id"],
        user_two.id,
        "procurement_manager",
    )
    active_user["user"] = user_two

    approved = client.post(
        f"{award_decisions_url(data)}/{decision_id}/approve",
        json={"comment": "Approved after management review."},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    add_membership(
        active_user,
        data["company_id"],
        user_three.id,
        "procurement_user",
    )
    active_user["user"] = user_three

    resubmission_attempt = resubmit_decision(
        client,
        data,
        decision_id,
    )

    assert resubmission_attempt.status_code == 409
    assert "rejected" in (
        resubmission_attempt.json()["detail"].lower()
    )

def test_latest_award_resubmission_actor_is_company_scoped(award_client):
    client, active_user, user_one, *_ = award_client
    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        company_a = Company(name="Award Tenant A", country="AE", currency="AED")
        company_b = Company(name="Award Tenant B", country="AE", currency="AED")
        db.add_all([company_a, company_b])
        db.flush()
        db.add(ProcurementAwardAudit(
            decision_id="shared-decision-reference",
            company_id=company_b.id,
            actor_id=user_one.id,
            action="decision_resubmitted",
            reason="Foreign tenant audit row",
            after_state={"status": "pending_approval"},
        ))
        db.commit()
        assert latest_resubmission_actor(
            db, company_a.id, "shared-decision-reference"
        ) is None
        assert latest_resubmission_actor(
            db, company_b.id, "shared-decision-reference"
        ) == user_one.id

