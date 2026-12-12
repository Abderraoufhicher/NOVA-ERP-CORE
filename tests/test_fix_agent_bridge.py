"""Batch-2 fix: the shared agent bridge secret is no longer an inbound credential.

Inbound /agent-service/* requires the service principal's own API key/JWT.
Outbound bridge calls refuse cleartext URLs so the token never travels over http.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import APIKey, User
from app.procurement.agent_control import _bridge_config
from app.procurement.agent_service import router
from app.procurement.models import Company

SERVICE_API_KEY = "nova_test-service-key-" + ("k" * 32)
BRIDGE_SECRET = "bridge-service-test-secret-" + ("x" * 32)


def build_client():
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
        company = Company(name="Tenant A", country="AE", currency="AED")
        db.add_all([service, company])
        db.flush()
        db.add(APIKey(
            user_id=service.id,
            name="test service key",
            key_hash=sha256(SERVICE_API_KEY.encode()).hexdigest(),
            key_prefix=SERVICE_API_KEY[:12],
            expires_at=datetime.now(timezone.utc) + timedelta(days=90),
        ))
        db.commit()
        company_id = company.id

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_db] = override_get_db
    return TestClient(application), engine, company_id


def test_bridge_token_header_alone_is_rejected(monkeypatch):
    client, engine, _ = build_client()
    try:
        # Even with the env secret set and the service user provisioned,
        # the shared bridge header must not authenticate.
        monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", BRIDGE_SECRET)
        response = client.get(
            "/agent-service/companies",
            headers={"X-NOVA-Agent-Bridge-Token": BRIDGE_SECRET},
        )
        assert response.status_code in (401, 403), response.text
    finally:
        client.close()
        engine.dispose()


def test_service_api_key_still_works():
    client, engine, company_id = build_client()
    try:
        response = client.get(
            "/agent-service/companies",
            headers={"X-API-Key": SERVICE_API_KEY},
        )
        assert response.status_code == 200, response.text
        assert {row["id"] for row in response.json()} == {company_id}
    finally:
        client.close()
        engine.dispose()


def test_bridge_config_refuses_http_url(monkeypatch):
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "http://bridge.example.test")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    with pytest.raises(HTTPException) as exc:
        _bridge_config("not connected")
    assert exc.value.status_code == 503
    assert "https" in exc.value.detail


def test_bridge_config_accepts_https_url(monkeypatch):
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.example.test/")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    url, token = _bridge_config("not connected")
    assert url == "https://bridge.example.test"
    assert token == "T" * 48
