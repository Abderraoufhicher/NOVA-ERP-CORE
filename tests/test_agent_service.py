from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import AgentEvent, User
from app.procurement.agent_service import (
    list_agent_companies,
    get_company_historical_prices,
    ingest_agent_event,
    require_agent_service,
)
from app.procurement.models import Company, ProcurementRFQ, PurchaseRequest
from app.schemas import AgentEventCreate, AgentEventOut


def event_payload(company_id: str) -> dict:
    return {
        "company_id": company_id,
        "event_key": "PR-2026-001:quotation_analysis:result-01",
        "event_type": "quotation_analysis",
        "request_id": "PR-2026-001",
        "rfq_id": None,
        "source_agent": "quotation_analysis",
        "payload": {"status": "completed", "summary": "Scoped test event"},
    }


def build_client(override_service: bool = True):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    with Session(engine) as db:
        service = User(
            email="agents-service@nova.local",
            email_verified=True,
            full_name="Central Agent Service",
            hashed_password="not-used",
            role="service",
        )
        company_a = Company(name="Tenant A", country="AE", currency="AED")
        company_b = Company(name="Tenant B", country="DZ", currency="DZD")
        inactive = Company(name="Inactive Tenant", is_active=False)
        db.add_all([service, company_a, company_b, inactive])
        db.commit()
        service_id = service.id
        a_id, b_id, inactive_id = company_a.id, company_b.id, inactive.id

    from app.procurement.agent_service import router
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_db] = override_get_db

    def service_override():
        with Session(engine) as db:
            return db.get(User, service_id)

    if override_service:
        application.dependency_overrides[require_agent_service] = service_override
    return TestClient(application), engine, a_id, b_id, inactive_id


def test_central_service_lists_active_tenants_without_memberships():
    client, engine, company_a, company_b, inactive_id = build_client()
    try:
        response = client.get("/agent-service/companies")
        assert response.status_code == 200
        ids = {row["id"] for row in response.json()}
        assert ids == {company_a, company_b}
        with Session(engine) as db:
            assert db.query(AgentEvent).count() == 0
    finally:
        client.close()
        engine.dispose()


def test_central_service_persists_idempotent_company_scoped_events():
    client, engine, company_a, company_b, _ = build_client()
    try:
        first = client.post("/agent-service/events", json=event_payload(company_a))
        second = client.post("/agent-service/events", json=event_payload(company_a))
        assert first.status_code == 201, first.text
        assert second.status_code == 201, second.text
        assert first.json()["id"] == second.json()["id"]
        assert first.json()["company_id"] == company_a
        assert first.json()["company_id"] != company_b
        with Session(engine) as db:
            rows = db.query(AgentEvent).all()
            assert len(rows) == 1
            assert rows[0].company_id == company_a
    finally:
        client.close()
        engine.dispose()


def test_agent_event_cannot_reference_another_company_rfq():
    client, engine, company_a, company_b, _ = build_client()
    try:
        with Session(engine) as db:
            service = db.query(User).filter_by(email="agents-service@nova.local").one()
            request = PurchaseRequest(
                company_id=company_b,
                request_number="B-PR-001",
                requested_by=service.id,
                description="Tenant B request",
            )
            db.add(request)
            db.flush()
            rfq = ProcurementRFQ(
                company_id=company_b,
                purchase_request_id=request.id,
                rfq_number="B-RFQ-001",
                title="Tenant B RFQ",
                created_by=service.id,
            )
            db.add(rfq)
            db.commit()
            foreign_rfq_id = rfq.id

        payload = event_payload(company_a)
        payload["rfq_id"] = foreign_rfq_id
        response = client.post("/agent-service/events", json=payload)

        assert response.status_code == 404, response.text
        with Session(engine) as db:
            assert db.query(AgentEvent).count() == 0
    finally:
        client.close()
        engine.dispose()


def test_central_service_cannot_write_events_to_inactive_tenant():
    client, engine, company_a, company_b, inactive_id = build_client()
    try:
        response = client.post(
            "/agent-service/events",
            json=event_payload(inactive_id),
        )
        assert response.status_code == 404
        with Session(engine) as db:
            assert db.query(AgentEvent).count() == 0
    finally:
        client.close()
        engine.dispose()


def test_historical_price_lookup_is_company_scoped_and_active_only():
    client, engine, company_a, company_b, inactive_id = build_client()
    try:
        response = client.get(
            f"/agent-service/companies/{company_a}/historical-prices"
        )
        assert response.status_code == 200
        assert response.json() == []
        inactive = client.get(
            f"/agent-service/companies/{inactive_id}/historical-prices"
        )
        assert inactive.status_code == 404
    finally:
        client.close()
        engine.dispose()



def test_agent_service_rejects_shared_private_bridge_credential(monkeypatch):
    client, engine, company_a, company_b, inactive_id = build_client(override_service=False)
    try:
        shared_secret = "bridge-service-test-secret-" + ("x" * 32)
        monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", shared_secret)
        response = client.get(
            "/agent-service/companies",
            headers={"X-NOVA-Agent-Bridge-Token": shared_secret},
        )
        # Shared bridge secret is no longer an inbound credential (batch-2 fix).
        assert response.status_code == 401, response.text
        denied = client.get("/agent-service/companies")
        assert denied.status_code == 401
    finally:
        client.close()
        engine.dispose()
