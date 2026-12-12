"""Regression tests for H1: API-key expiry and scope restrictions."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import APIKey, User
from app.security import create_access_token, hash_password


@pytest.fixture
def client_and_user():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import routers first so all tables are registered on Base.metadata.
    from app.auth_2fa import router as auth_2fa_router
    from app.auth_router import router as auth_router
    from app.platform_admin import router as platform_admin_router
    from app.token_router import router as token_router

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(auth_router)
    application.include_router(auth_2fa_router)
    application.include_router(token_router)
    application.include_router(platform_admin_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        user = User(
            email="admin@example.com",
            email_verified=True,
            full_name="Company Admin",
            hashed_password=hash_password("Correct-Horse-42!"),
            role="client",
        )
        db.add(user)
        db.commit()
        user_id = user.id

    yield TestClient(application), engine, user_id

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _jwt(user_id):
    return {"Authorization": f"Bearer {create_access_token(str(user_id))}"}


def _seed_key(engine, user_id, raw_key, expires_at):
    with Session(engine) as db:
        db.add(
            APIKey(
                user_id=user_id,
                name="seeded",
                key_hash=sha256(raw_key.encode()).hexdigest(),
                key_prefix=raw_key[:12],
                expires_at=expires_at,
            )
        )
        db.commit()
    return {"X-API-Key": raw_key}


def test_null_expiry_is_rejected(client_and_user):
    client, _engine, user_id = client_and_user
    response = client.post(
        "/tokens",
        json={"name": "forever", "expires_in_days": None},
        headers=_jwt(user_id),
    )
    assert response.status_code == 422


def test_created_key_always_has_expiry(client_and_user):
    client, _engine, user_id = client_and_user
    response = client.post(
        "/tokens", json={"name": "default"}, headers=_jwt(user_id)
    )
    assert response.status_code == 201
    assert response.json()["expires_at"] is not None


def test_legacy_key_without_expiry_no_longer_authenticates(client_and_user):
    client, engine, user_id = client_and_user
    headers = _seed_key(engine, user_id, "nova_legacy_no_expiry", None)
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 401


def test_api_key_cannot_manage_keys(client_and_user):
    client, engine, user_id = client_and_user
    headers = _seed_key(
        engine,
        user_id,
        "nova_valid_key_material",
        datetime.now(timezone.utc) + timedelta(days=30),
    )
    create = client.post(
        "/tokens", json={"name": "child", "expires_in_days": 30}, headers=headers
    )
    assert create.status_code == 403
    listing = client.get("/tokens", headers=headers)
    assert listing.status_code == 403
    revoke = client.delete("/tokens/1", headers=headers)
    assert revoke.status_code == 403


def test_api_key_cannot_access_platform_admin_or_2fa(client_and_user):
    client, engine, user_id = client_and_user
    headers = _seed_key(
        engine,
        user_id,
        "nova_valid_key_material",
        datetime.now(timezone.utc) + timedelta(days=30),
    )
    assert client.get("/platform-admin/permissions", headers=headers).status_code == 403
    assert client.get("/auth/2fa/status", headers=headers).status_code == 403


def test_normal_api_key_still_authenticates(client_and_user):
    client, engine, user_id = client_and_user
    headers = _seed_key(
        engine,
        user_id,
        "nova_valid_key_material",
        datetime.now(timezone.utc) + timedelta(days=30),
    )
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["email"] == "admin@example.com"
