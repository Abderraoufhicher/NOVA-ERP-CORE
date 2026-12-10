from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base
from app.models import APIKey, User
from app.security import JWT_ALGORITHM, create_access_token, get_current_user


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def make_request(path="/agent-service/companies", method="GET"):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    })


def test_service_token_has_ninety_day_expiry():
    token = create_access_token(
        "42",
        expires_minutes=90 * 24 * 60,
        token_type="service",
    )
    payload = jwt.decode(
        token,
        settings.secret_key,
        algorithms=[JWT_ALGORITHM],
    )
    assert payload["type"] == "service"
    assert payload["exp"] - payload["iat"] == 90 * 24 * 60 * 60


def test_api_key_authenticates_and_only_hash_is_stored(db):
    user = User(
        email="agents-service@nova.local",
        email_verified=True,
        full_name="Agent Service",
        hashed_password="not-used",
        role="service",
    )
    raw_key = "nova_test_key_material"
    record = APIKey(
        user_id=1,
        name="test",
        key_hash=sha256(raw_key.encode()).hexdigest(),
        key_prefix=raw_key[:12],
        expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db.add(user)
    db.flush()
    record.user_id = user.id
    db.add(record)
    db.commit()

    authenticated = get_current_user(
        request=make_request(),
        token=None,
        api_key=raw_key,
        db=db,
    )
    assert authenticated.id == user.id
    assert record.key_hash != raw_key
    assert record.last_used_at is not None


def test_service_account_cannot_access_admin_routes(db):
    user = User(
        email="agents-service@nova.local",
        email_verified=True,
        full_name="Agent Service",
        hashed_password="not-used",
        role="service",
    )
    db.add(user)
    db.commit()
    token = create_access_token(str(user.id))

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        get_current_user(
            request=make_request("/admin/stores"),
            token=token,
            api_key=None,
            db=db,
        )
    assert error.value.status_code == 403


def test_revoked_api_key_is_rejected(db):
    user = User(
        email="agents-service@nova.local",
        email_verified=True,
        full_name="Agent Service",
        hashed_password="not-used",
        role="service",
    )
    db.add(user)
    db.flush()
    raw_key = "nova_revoked_key_material"
    db.add(APIKey(
        user_id=user.id,
        name="revoked",
        key_hash=sha256(raw_key.encode()).hexdigest(),
        key_prefix=raw_key[:12],
        revoked_at=datetime.now(timezone.utc),
    ))
    db.commit()

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        get_current_user(
            request=make_request(),
            token=None,
            api_key=raw_key,
            db=db,
        )
    assert error.value.status_code == 401



def test_cors_preflight_allows_api_key_header():
    from app.main import app

    client = TestClient(app)
    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-api-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "x-api-key" in response.headers["access-control-allow-headers"].lower()


def test_shared_pagination_middleware_applies_limit_offset_and_headers():
    from app.main import rate_limit_and_paginate

    application = FastAPI()
    application.middleware("http")(rate_limit_and_paginate)

    @application.get("/procurement/test-list")
    def test_list():
        return [{"id": 1}, {"id": 2}, {"id": 3}]

    response = TestClient(application).get(
        "/procurement/test-list?limit=1&offset=1"
    )
    assert response.status_code == 200
    assert response.json() == [{"id": 2}]
    assert response.headers["x-total-count"] == "3"
    assert "rel=self" in response.headers["link"]
    assert "rel=next" in response.headers["link"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"



def test_rate_limit_returns_429_and_headers():
    from app.main import rate_limit_and_paginate

    application = FastAPI()
    application.middleware("http")(rate_limit_and_paginate)

    @application.get("/health-test")
    def health_test():
        return {"status": "ok"}

    client = TestClient(application)
    for _ in range(60):
        assert client.get("/health-test").status_code == 200
    response = client.get("/health-test")
    assert response.status_code == 429
    assert response.headers["x-ratelimit-limit"] == "60"
    assert response.headers["x-ratelimit-remaining"] == "0"



def test_service_account_cannot_create_companies(db):
    user = User(
        email="agents-service@nova.local",
        email_verified=True,
        full_name="Agent Service",
        hashed_password="not-used",
        role="service",
    )
    db.add(user)
    db.commit()
    token = create_access_token(str(user.id))

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        get_current_user(
            request=make_request("/procurement/companies", method="POST"),
            token=token,
            api_key=None,
            db=db,
        )
    assert error.value.status_code == 403
