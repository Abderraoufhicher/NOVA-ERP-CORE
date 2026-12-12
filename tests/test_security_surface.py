from app.security import _service_path_allowed
import pytest
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import Product, Store, User


@pytest.fixture
def catalog_client():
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
        owner = User(
            email="catalog-owner@example.com",
            phone="+971500000001",
            full_name="Catalog Owner",
            hashed_password="test-only-hash",
            role="store_owner",
        )
        db.add(owner)
        db.flush()
        store = Store(
            owner_id=owner.id,
            name="Approved Shop",
            description="Public catalogue fixture",
            city="Sharjah",
            phone="+971500000002",
            is_approved=True,
        )
        db.add(store)
        db.flush()
        product = Product(
            store_id=store.id,
            name="Public Item",
            description="Catalogue description",
            category="General",
            unit="piece",
            price=Decimal("19.95"),
            stock_qty=37,
        )
        db.add(product)
        unapproved_store = Store(
            owner_id=owner.id,
            name="Pending Shop",
            description="Must not appear in the public catalogue",
            city="Dubai",
            phone="+971500000003",
            is_approved=False,
        )
        db.add(unapproved_store)
        db.flush()
        db.add(Product(
            store_id=unapproved_store.id,
            name="Pending Item",
            description="Must not appear publicly",
            category="General",
            unit="piece",
            price=Decimal("29.95"),
            stock_qty=12,
        ))
        db.commit()
        store_id = store.id
        unapproved_store_id = unapproved_store.id

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, store_id, unapproved_store_id
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_public_store_catalogue_uses_an_allowlist(catalog_client):
    client, store_id, unapproved_store_id = catalog_client

    listing = client.get("/stores")
    detail = client.get(f"/stores/{store_id}")

    assert listing.status_code == 200
    assert detail.status_code == 200
    assert len(listing.json()) == 1
    assert client.get(f"/stores/{unapproved_store_id}").status_code == 404

    for store in [listing.json()[0], detail.json()]:
        assert set(store) == {"id", "name", "description", "city", "phone"}
        assert "owner_id" not in store
        assert "is_approved" not in store


def test_public_product_catalogue_does_not_disclose_exact_stock(catalog_client):
    client, store_id, unapproved_store_id = catalog_client

    listing = client.get("/products")
    nested = client.get(f"/stores/{store_id}/products")

    assert listing.status_code == 200
    assert nested.status_code == 200
    assert len(listing.json()) == 1
    assert client.get(f"/stores/{unapproved_store_id}/products").status_code == 404
    assert all(item["name"] != "Pending Item" for item in listing.json())

    for product in [listing.json()[0], nested.json()[0]]:
        assert set(product) == {
            "id", "store_id", "name", "description", "category", "unit", "price"
        }
        assert "stock_qty" not in product
        assert "owner_id" not in product


def test_api_documentation_is_disabled_by_default(catalog_client):
    client, _, _ = catalog_client

    for path in ("/docs", "/redoc", "/openapi.json"):
        response = client.get(path)
        assert response.status_code == 404


def test_frontend_origin_cors_preflight_is_allowed(catalog_client):
    client, _, _ = catalog_client

    response = client.options(
        "/auth/login",
        headers={
            "Origin": "https://nova-erp-core.pages.dev",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "accept,authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "https://nova-erp-core.pages.dev"
    )


def test_service_principal_allows_only_explicit_tenant_routes():
    assert _service_path_allowed("/agent-service/companies", "GET")
    assert _service_path_allowed("/agent-service/companies/company-123/historical-prices", "GET")
    assert _service_path_allowed("/agent-service/events", "POST")
    assert not _service_path_allowed("/agent-service/companies/company-123/private-data", "GET")
    assert not _service_path_allowed("/agent-service/companies/company-123/historical-prices/export", "GET")
    assert not _service_path_allowed("/agent-service/companies/company-123/historical-prices", "POST")
