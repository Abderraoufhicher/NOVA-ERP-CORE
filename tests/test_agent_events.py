import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import ingest_agent_event
from app.models import AgentEvent, User
from app.procurement.models import Company, CompanyMembership, ProcurementRFQ, PurchaseRequest
from app.schemas import AgentEventOut
from app.security import create_access_token


@pytest.fixture
def agent_event_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.add_api_route(
        "/agents/events",
        ingest_agent_event,
        methods=["POST"],
        response_model=AgentEventOut,
        status_code=201,
    )
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        user = User(
            email="agent-user@example.com",
            email_verified=True,
            full_name="NOVA Agent Service User",
            hashed_password="not-used-in-this-test",
            role="client",
        )
        company = Company(name="NOVA Test Company")
        foreign_company = Company(name="Other Tenant")
        db.add_all([user, company, foreign_company])
        db.flush()
        db.add(CompanyMembership(
            company_id=company.id,
            user_id=user.id,
            role="procurement_manager",
            is_active=True,
        ))
        foreign_request = PurchaseRequest(company_id=foreign_company.id, request_number="FOREIGN-PR-001", requested_by=user.id, description="Foreign request")
        db.add(foreign_request)
        db.flush()
        foreign_rfq = ProcurementRFQ(company_id=foreign_company.id, purchase_request_id=foreign_request.id, rfq_number="FOREIGN-RFQ-001", title="Foreign RFQ", created_by=user.id)
        db.add(foreign_rfq)
        db.commit()
        token = create_access_token(str(user.id))
        company_id = company.id
        foreign_rfq_id = foreign_rfq.id

    with TestClient(application) as client:
        client.headers.update({"Authorization": "Bearer " + token})
        yield client, company_id, foreign_rfq_id

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def event_payload(company_id: str) -> dict:
    return {
        "company_id": company_id,
        "event_key": "rfq-001:manager:status:001",
        "event_type": "request_status",
        "request_id": "PR-001",
        "rfq_id": None,
        "source_agent": "procurement_manager",
        "payload": {"status": "in_progress", "agents": [{"agent_key": "quotation_analysis", "status": "waiting"}]},
    }


def test_agent_event_requires_jwt(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    client.headers.pop("Authorization")
    response = client.post("/agents/events", json=event_payload(company_id))
    assert response.status_code == 401


def test_agent_event_is_persisted_and_idempotent(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    payload = event_payload(company_id)

    first = client.post("/agents/events", json=payload)
    second = client.post("/agents/events", json=payload)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["event_type"] == "request_status"
    assert first.json()["payload"]["status"] == "in_progress"


def test_agent_event_rejects_reused_key_with_different_content(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    payload = event_payload(company_id)
    assert client.post("/agents/events", json=payload).status_code == 201

    payload["payload"]["status"] = "completed"
    response = client.post("/agents/events", json=payload)
    assert response.status_code == 409



def test_agent_event_accepts_all_supported_procurement_event_types(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    event_sources = {
        "request_status": "procurement_manager",
        "agent_status": "procurement_manager",
        "quotation_received": "quotation_analysis",
        "quotation_analysis": "quotation_analysis",
        "purchase_order": "purchase_orders",
        "purchase_order_draft": "purchase_orders",
        "negotiation_plan": "negotiation",
        "follow_up_update": "supplier_follow_up",
        "inventory_update": "inventory_demand_forecasting",
        "demand_forecast": "inventory_demand_forecasting",
    }
    for index, (event_type, source_agent) in enumerate(event_sources.items()):
        payload = event_payload(company_id)
        payload["event_key"] = "supported-event-{}".format(index)
        payload["event_type"] = event_type
        payload["source_agent"] = source_agent
        response = client.post("/agents/events", json=payload)
        assert response.status_code == 201, (event_type, response.text)
        assert response.json()["event_type"] == event_type


def test_agent_event_rejects_rfq_owned_by_another_company(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    payload = event_payload(company_id)
    payload["rfq_id"] = foreign_rfq_id
    response = client.post("/agents/events", json=payload)
    assert response.status_code == 404
    assert "RFQ not found" in response.json()["detail"]


def test_agent_event_rejects_oversized_payload(agent_event_client):
    client, company_id, foreign_rfq_id = agent_event_client
    payload = event_payload(company_id)
    payload["payload"] = {"details": "x" * 25_000}
    response = client.post("/agents/events", json=payload)
    assert response.status_code == 422
