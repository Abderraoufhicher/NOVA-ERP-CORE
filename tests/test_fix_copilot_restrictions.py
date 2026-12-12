"""Batch-2: Copilot knowledge admin-only + external AI per-company opt-in."""
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.copilot import router as copilot_router
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.security import create_access_token


@pytest.fixture
def client_ctx(monkeypatch):
    monkeypatch.delenv("COPILOT_EXTERNAL_AI_COMPANY_IDS", raising=False)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(copilot_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        admin = User(email="copilot-fix-admin@example.com", email_verified=True,
                     full_name="Admin", hashed_password="x", role="client")
        buyer = User(email="copilot-fix-buyer@example.com", email_verified=True,
                     full_name="Buyer", hashed_password="x", role="client")
        company = Company(name="Copilot Fix Co")
        db.add_all([admin, buyer, company])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company.id, user_id=admin.id,
                              role="company_admin", is_active=True),
            CompanyMembership(company_id=company.id, user_id=buyer.id,
                              role="procurement_user", is_active=True),
            ProcurementSupplier(company_id=company.id, name="Fix Supplier", is_active=True),
        ])
        db.commit()
        company_id = company.id
        tokens = {
            "admin": create_access_token(str(admin.id), mfa_verified=True),
            "buyer": create_access_token(str(buyer.id), mfa_verified=True),
        }

    with TestClient(application) as client:
        yield client, company_id, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _auth(client, token):
    client.headers.update({"Authorization": "Bearer " + token})


def test_knowledge_and_refresh_are_admin_only(client_ctx):
    client, company_id, tokens = client_ctx
    _auth(client, tokens["buyer"])
    assert client.get(
        f"/procurement/companies/{company_id}/copilot/knowledge"
    ).status_code == 403
    assert client.post(
        f"/procurement/companies/{company_id}/copilot/refresh"
    ).status_code == 403

    _auth(client, tokens["admin"])
    assert client.get(
        f"/procurement/companies/{company_id}/copilot/knowledge"
    ).status_code == 200
    assert client.post(
        f"/procurement/companies/{company_id}/copilot/refresh"
    ).status_code == 200


def test_chat_without_opt_in_never_calls_provider(client_ctx):
    client, company_id, tokens = client_ctx
    _auth(client, tokens["admin"])
    with patch("app.procurement.copilot._provider_answer") as provider:
        response = client.post(
            f"/procurement/companies/{company_id}/copilot/chat",
            json={"message": "How many suppliers are registered?", "language": "en"},
        )
    assert response.status_code == 200, response.text
    provider.assert_not_called()
    body = response.json()
    assert body["ai_status"] == "disabled"
    assert body["ai_used"] is False
    assert "1" in body["answer"]  # local role-scoped live data still answers


def test_chat_with_opt_in_data_question_calls_provider_with_evidence(client_ctx, monkeypatch):
    client, company_id, tokens = client_ctx
    monkeypatch.setenv("COPILOT_EXTERNAL_AI_COMPANY_IDS", f"other-id, {company_id}")
    captured = {}

    def fake_provider(messages, catalog, language, role,
                      operational_context=None, task_type=None, company_evidence=None):
        captured.update(catalog=catalog, operational_context=operational_context,
                        company_evidence=company_evidence)
        return "Enhanced supplier answer"

    _auth(client, tokens["admin"])
    with patch("app.procurement.copilot._provider_answer", side_effect=fake_provider):
        response = client.post(
            f"/procurement/companies/{company_id}/copilot/chat",
            json={"message": "How many suppliers are registered?", "language": "en"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == "Enhanced supplier answer"
    assert body["ai_status"] == "connected"
    assert captured["company_evidence"]
    assert captured["operational_context"]
    assert captured["catalog"]


def test_chat_with_opt_in_generic_question_sends_no_evidence(client_ctx, monkeypatch):
    client, company_id, tokens = client_ctx
    monkeypatch.setenv("COPILOT_EXTERNAL_AI_COMPANY_IDS", company_id)
    captured = {}

    def fake_provider(messages, catalog, language, role,
                      operational_context=None, task_type=None, company_evidence=None):
        captured.update(operational_context=operational_context,
                        company_evidence=company_evidence)
        return "General guidance"

    _auth(client, tokens["admin"])
    with patch("app.procurement.copilot._provider_answer", side_effect=fake_provider):
        response = client.post(
            f"/procurement/companies/{company_id}/copilot/chat",
            json={"message": "What time is it?", "language": "en"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "General guidance"
    assert captured["company_evidence"] is None
    assert captured["operational_context"] is None
