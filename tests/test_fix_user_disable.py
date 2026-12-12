"""Regression tests: platform-wide user disable (users.is_active)."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.models import APIKey, User
from app.security import create_access_token, hash_password

PASSWORD = "Str0ngPass!"


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(settings, "nova_platform_owner_email", "owner@example.com")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app.auth_router import router as auth_router
    from app.platform_admin import router as platform_admin_router

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(auth_router)
    application.include_router(platform_admin_router)
    application.dependency_overrides[get_db] = override_get_db

    ids = {}
    with Session(engine) as db:
        for key, email in (
            ("owner", "owner@example.com"),
            ("victim", "victim@example.com"),
            ("other", "other@example.com"),
        ):
            user = User(
                email=email,
                email_verified=True,
                full_name=key.title(),
                hashed_password=hash_password(PASSWORD),
                role="client",
            )
            db.add(user)
            db.flush()
            ids[key] = user.id
        db.commit()

    yield TestClient(application), engine, ids

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _jwt(user_id, auth_version=0):
    token = create_access_token(str(user_id), auth_version=auth_version)
    return {"Authorization": f"Bearer {token}"}


def _seed_key(engine, user_id, raw_key="nova_disable_test_key"):
    with Session(engine) as db:
        db.add(
            APIKey(
                user_id=user_id,
                name="seeded",
                key_hash=sha256(raw_key.encode()).hexdigest(),
                key_prefix=raw_key[:12],
                expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            )
        )
        db.commit()
    return {"X-API-Key": raw_key}


def _login(client, email="victim@example.com"):
    return client.post(
        "/auth/login", data={"username": email, "password": PASSWORD}
    )


def _set_active(client, ids, user_id, is_active, actor="owner"):
    return client.patch(
        f"/platform-admin/users/{user_id}/active",
        json={"is_active": is_active},
        headers=_jwt(ids[actor]),
    )


def test_disabled_user_jwt_api_key_and_login_rejected(ctx):
    client, engine, ids = ctx
    key_headers = _seed_key(engine, ids["victim"])
    assert client.get("/auth/me", headers=_jwt(ids["victim"])).status_code == 200
    assert client.get("/auth/me", headers=key_headers).status_code == 200

    with Session(engine) as db:
        db.get(User, ids["victim"]).is_active = False
        db.commit()

    assert client.get("/auth/me", headers=_jwt(ids["victim"])).status_code == 401
    assert client.get("/auth/me", headers=key_headers).status_code == 401
    login = _login(client)
    assert login.status_code == 401
    # Generic credential error: no hint the account is disabled.
    assert login.json()["detail"] == "Incorrect email or password"


def test_owner_disable_revokes_keys_and_kills_jwt(ctx):
    client, engine, ids = ctx
    key_headers = _seed_key(engine, ids["victim"])
    old_jwt = _jwt(ids["victim"])

    response = _set_active(client, ids, ids["victim"], False)
    assert response.status_code == 200
    assert response.json() == {
        "id": ids["victim"],
        "email": "victim@example.com",
        "is_active": False,
    }
    with Session(engine) as db:
        victim = db.get(User, ids["victim"])
        assert victim.is_active is False
        assert victim.auth_version == 1
        keys = db.query(APIKey).filter_by(user_id=ids["victim"]).all()
        assert keys and all(key.revoked_at is not None for key in keys)

    assert client.get("/auth/me", headers=old_jwt).status_code == 401
    assert client.get("/auth/me", headers=key_headers).status_code == 401
    assert _login(client).status_code == 401


def test_non_owner_cannot_disable_and_owner_cannot_disable_self(ctx):
    client, _engine, ids = ctx
    assert _set_active(client, ids, ids["victim"], False, actor="other").status_code == 403
    assert _set_active(client, ids, ids["owner"], False).status_code == 400
    # API keys cannot reach platform-admin at all (batch-1 rule still holds).
    assert _login(client).status_code == 200


def test_reenable_allows_fresh_login_but_old_key_stays_dead(ctx):
    client, engine, ids = ctx
    key_headers = _seed_key(engine, ids["victim"])
    assert _set_active(client, ids, ids["victim"], False).status_code == 200
    response = _set_active(client, ids, ids["victim"], True)
    assert response.status_code == 200
    assert response.json()["is_active"] is True

    login = _login(client)
    assert login.status_code == 200
    fresh = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/auth/me", headers=fresh).status_code == 200
    # Revoked keys are not resurrected, and pre-disable JWTs stay invalid
    # because auth_version was bumped.
    assert client.get("/auth/me", headers=key_headers).status_code == 401
    assert client.get("/auth/me", headers=_jwt(ids["victim"])).status_code == 401
