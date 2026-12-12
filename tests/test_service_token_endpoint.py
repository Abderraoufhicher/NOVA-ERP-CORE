from datetime import datetime, timedelta, timezone
from hashlib import sha256

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.models import APIKey, User
from app.security import JWT_ALGORITHM, get_current_user


def test_service_token_endpoint_issues_revocable_api_key(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    from app.auth_router import router as auth_router
    application = FastAPI()
    application.include_router(auth_router)
    application.dependency_overrides[get_db] = override_get_db

    from app.security import hash_password
    password = "StrongServicePassword123"
    with Session(engine) as db:
        db.add(User(
            email="agents-service@nova.local",
            email_verified=True,
            full_name="Agent Service",
            hashed_password=hash_password(password),
            role="service",
        ))
        db.commit()

    client = TestClient(application)
    response = client.post(
        "/auth/service-token",
        data={"username": "agents-service@nova.local", "password": password},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "api_key"
    assert body["expires_in"] == 90 * 24 * 60 * 60

    raw_key = body["access_token"]
    with Session(engine) as db:
        record = db.query(APIKey).one()
        assert record.key_hash == sha256(raw_key.encode()).hexdigest()
        assert record.expires_at is not None

    revoke = client.post("/auth/service-token/revoke", headers={"X-API-Key": raw_key})
    assert revoke.status_code == 200
    assert revoke.json() == {"revoked": True}
    rejected = client.get("/auth/me", headers={"X-API-Key": raw_key})
    assert rejected.status_code == 401

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
