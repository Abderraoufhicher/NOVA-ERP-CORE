"""Batch-4 legacy store lockdown.

The legacy public store is disabled unless LEGACY_STORE_ENABLED=true.
Route-level tests require app/main.py to attach
``Depends(require_legacy_store_enabled)`` to every legacy route and to
serve the public catalogue without seller phone (see
app.order_service.PublicStoreOut); service-level tests pass standalone.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import Product, Store, User
from app.order_service import (
    OrderServiceError,
    assert_legacy_store_admin,
    create_order_transaction,
    is_legacy_store_admin,
    legacy_store_enabled,
    public_store_dict,
    require_legacy_store_enabled,
    update_order_status_transaction,
)
from app.schemas import OrderItemIn


@pytest.fixture
def store_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        client = User(phone="+111", full_name="Client",
                      hashed_password="x", role="client")
        owner = User(phone="+222", full_name="Owner",
                     hashed_password="x", role="store_owner")
        other_owner = User(phone="+333", full_name="Other",
                           hashed_password="x", role="store_owner")
        admin = User(phone="+444", full_name="Admin",
                     hashed_password="x", role="admin",
                     email="legacy-admin@example.com")
        session.add_all([client, owner, other_owner, admin])
        session.flush()
        store = Store(owner_id=owner.id, name="Shop", city="Dubai",
                      phone="+971500000009", is_approved=True)
        session.add(store)
        session.flush()
        product = Product(store_id=store.id, name="Item", category="General",
                          unit="each", price=Decimal("5.00"), stock_qty=10)
        session.add(product)
        session.commit()
        yield session, client, owner, other_owner, admin, store, product
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("LEGACY_STORE_ENABLED", "true")


@pytest.fixture
def disabled(monkeypatch):
    monkeypatch.delenv("LEGACY_STORE_ENABLED", raising=False)


# --- gate -----------------------------------------------------------------

def test_disabled_by_default(disabled):
    assert legacy_store_enabled() is False
    with pytest.raises(HTTPException) as error:
        require_legacy_store_enabled()
    assert error.value.status_code == 404


def test_enabled_only_on_explicit_true(monkeypatch):
    for value in ("true", "TRUE", " true "):
        monkeypatch.setenv("LEGACY_STORE_ENABLED", value)
        assert legacy_store_enabled() is True
    for value in ("false", "0", "", "enabled"):
        monkeypatch.setenv("LEGACY_STORE_ENABLED", value)
        assert legacy_store_enabled() is False


def test_order_service_404_when_disabled(disabled, store_db):
    session, client, owner, _other, _admin, store, product = store_db
    with session.begin():
        with pytest.raises(OrderServiceError) as error:
            create_order_transaction(
                session, client, store.id, None,
                [OrderItemIn(product_id=product.id, qty=1)],
            )
    assert error.value.status_code == 404
    with session.begin():
        with pytest.raises(OrderServiceError) as error:
            update_order_status_transaction(session, 1, owner, "confirmed")
    assert error.value.status_code == 404


# --- public serializer ------------------------------------------------------

def test_public_store_dict_has_no_phone_or_email(store_db):
    _s, _c, _o, _oo, _a, store, _p = store_db
    data = public_store_dict(store)
    assert set(data) == {"id", "name", "description", "city"}
    assert "phone" not in data and "email" not in data
    assert "+971500000009" not in str(data.values())


# --- admin restriction ------------------------------------------------------

def test_global_admin_role_is_not_store_admin(enabled, monkeypatch):
    monkeypatch.setenv("NOVA_PLATFORM_OWNER_EMAIL", "owner@example.com")
    admin = SimpleNamespace(role="admin", email="legacy-admin@example.com")
    assert is_legacy_store_admin(admin) is False
    with pytest.raises(HTTPException) as error:
        assert_legacy_store_admin(admin)
    assert error.value.status_code == 403


def test_platform_owner_is_store_admin(enabled, monkeypatch):
    monkeypatch.setenv("NOVA_PLATFORM_OWNER_EMAIL", "Owner@Example.com")
    owner = SimpleNamespace(role="client", email="owner@example.com")
    assert is_legacy_store_admin(owner) is True
    assert assert_legacy_store_admin(owner) is owner


def test_admin_check_fails_closed_without_owner_email(enabled, monkeypatch):
    monkeypatch.delenv("NOVA_PLATFORM_OWNER_EMAIL", raising=False)
    monkeypatch.setattr(
        "app.config.settings.nova_platform_owner_email", None, raising=False
    )
    admin = SimpleNamespace(role="admin", email="legacy-admin@example.com")
    assert is_legacy_store_admin(admin) is False


def test_admin_assert_404_when_disabled(disabled, monkeypatch):
    monkeypatch.setenv("NOVA_PLATFORM_OWNER_EMAIL", "owner@example.com")
    owner = SimpleNamespace(role="admin", email="owner@example.com")
    with pytest.raises(HTTPException) as error:
        assert_legacy_store_admin(owner)
    assert error.value.status_code == 404


# --- owner isolation (enabled) ----------------------------------------------

def test_cross_owner_cannot_update_order(enabled, store_db):
    session, client, _owner, other_owner, _admin, store, product = store_db
    with session.begin():
        order = create_order_transaction(
            session, client, store.id, None,
            [OrderItemIn(product_id=product.id, qty=1)],
        )
    with session.begin():
        with pytest.raises(OrderServiceError) as error:
            update_order_status_transaction(
                session, order.id, other_owner, "confirmed"
            )
    assert error.value.status_code == 403


def test_global_admin_cannot_update_others_order(enabled, monkeypatch, store_db):
    monkeypatch.setenv("NOVA_PLATFORM_OWNER_EMAIL", "owner@example.com")
    session, client, _owner, _other, admin, store, product = store_db
    with session.begin():
        order = create_order_transaction(
            session, client, store.id, None,
            [OrderItemIn(product_id=product.id, qty=1)],
        )
    with session.begin():
        with pytest.raises(OrderServiceError) as error:
            update_order_status_transaction(session, order.id, admin, "confirmed")
    assert error.value.status_code == 403


def test_non_client_cannot_place_order(enabled, store_db):
    session, _client, owner, _other, _admin, store, product = store_db
    with session.begin():
        with pytest.raises(OrderServiceError) as error:
            create_order_transaction(
                session, owner, store.id, None,
                [OrderItemIn(product_id=product.id, qty=1)],
            )
    assert error.value.status_code == 403


# --- route level (requires main.py wiring) -----------------------------------

@pytest.fixture
def route_client(store_db):
    from app.main import app

    session, _c, _o, _oo, _a, store, _p = store_db
    engine = session.get_bind()

    def override_get_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, store.id
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_routes_404_when_disabled(disabled, route_client):
    client, store_id = route_client
    assert client.get("/stores").status_code == 404
    assert client.get(f"/stores/{store_id}").status_code == 404
    assert client.get("/products").status_code == 404
    assert client.get(f"/stores/{store_id}/products").status_code == 404
    assert client.get("/admin/stores").status_code == 404
    assert client.patch(f"/admin/stores/{store_id}/approve").status_code == 404
    assert client.get("/orders").status_code == 404


def test_public_listing_has_no_phone_when_enabled(enabled, route_client):
    client, store_id = route_client
    listing = client.get("/stores")
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    for store in (listing.json()[0], client.get(f"/stores/{store_id}").json()):
        assert "phone" not in store
        assert "email" not in store
        assert "+971500000009" not in str(store.values())
