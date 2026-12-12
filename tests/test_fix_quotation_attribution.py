"""Batch-6: quotation quantity integrity + procurement attribution."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.models import (
    CompanyMembership,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQ,
    ProcurementSupplier,
    SupplierCategory,
    SupplierContact,
)
from app.security import get_current_user


@pytest.fixture(autouse=True)
def mock_rfq_delivery(monkeypatch):
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_whatsapp_rfq",
        lambda recipient, rfq_number, title, closing_date: "test-whatsapp",
    )
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_rfq_email",
        lambda *args, **kwargs: "test-email",
    )


@pytest.fixture
def client_ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    with TestingSession() as db:
        admin = User(
            phone="+971522000001", full_name="Admin",
            hashed_password="x", role="client",
        )
        clerk = User(
            phone="+971522000002", full_name="Procurement User",
            hashed_password="x", role="client",
        )
        db.add_all([admin, clerk])
        db.commit()
        active = {"user": admin, "session_factory": TestingSession}

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: active["user"]
    client = TestClient(app)
    try:
        yield client, active, admin, clerk
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def prepare_issued_rfq(client, supplier_count=2):
    company = client.post(
        "/procurement/companies",
        json={"name": "Attr Co", "country": "AE", "currency": "AED"},
    ).json()
    company_id = company["id"]
    suppliers = []
    for i in range(supplier_count):
        suppliers.append(client.post(
            f"/procurement/companies/{company_id}/suppliers",
            json={
                "supplier_code": f"SUP-{i}",
                "name": f"Supplier {i}",
                "email": f"s{i}@example.com",
            },
        ).json())
    pr_resp = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "department": "Procurement",
            "description": "Steel",
            "priority": "normal",
            "items": [{
                "item_description": "Steel bar",
                "quantity": 10,
                "unit": "pcs",
                "estimated_unit_price": 25,
                "currency": "AED",
            }],
        },
    )
    assert pr_resp.status_code == 201, pr_resp.text
    pr = pr_resp.json()
    client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{pr['id']}/approve",
        json={},
    )
    rfq = client.post(
        f"/procurement/companies/{company_id}/rfqs",
        json={
            "purchase_request_id": pr["id"],
            "title": "Steel RFQ",
            "currency": "AED",
            "supplier_ids": [s["id"] for s in suppliers],
        },
    ).json()
    issue = client.post(
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}/issue"
    )
    assert issue.status_code == 200, issue.text
    return company_id, suppliers, pr, rfq


def quotation_payload(rfq, quantity=10, unit="pcs", unit_price=30):
    return {
        "quotation_number": "Q-1",
        "currency": "AED",
        "tax_amount": 0,
        "discount_amount": 0,
        "delivery_days": 7,
        "items": [{
            "rfq_item_id": rfq["items"][0]["id"],
            "quantity": quantity,
            "unit": unit,
            "unit_price": unit_price,
        }],
    }


def quotation_url(company_id, rfq, invitation):
    return (
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}"
        f"/suppliers/{invitation['id']}/quotation"
    )


def test_mismatched_quantity_and_unit_rejected(client_ctx):
    client, active, admin, clerk = client_ctx
    company_id, suppliers, pr, rfq = prepare_issued_rfq(client)
    invitation = rfq["suppliers"][0]

    half = client.post(
        quotation_url(company_id, rfq, invitation),
        json=quotation_payload(rfq, quantity=5, unit_price=50),
    )
    assert half.status_code == 422
    assert "must match the RFQ quantity" in half.json()["detail"]

    wrong_unit = client.post(
        quotation_url(company_id, rfq, invitation),
        json=quotation_payload(rfq, quantity=10, unit="dozen"),
    )
    assert wrong_unit.status_code == 422
    assert "must match the RFQ unit" in wrong_unit.json()["detail"]

    ok = client.post(
        quotation_url(company_id, rfq, invitation),
        json=quotation_payload(rfq, quantity=10, unit="PCS"),
    )
    assert ok.status_code == 201, ok.text


def test_comparison_normalizes_legacy_mismatched_quotation(client_ctx):
    client, active, admin, clerk = client_ctx
    company_id, suppliers, pr, rfq = prepare_issued_rfq(client)
    inv_a, inv_b = rfq["suppliers"][0], rfq["suppliers"][1]

    # A: honest quote, 10 x 30 = 300.
    created = client.post(
        quotation_url(company_id, rfq, inv_a),
        json=quotation_payload(rfq, quantity=10, unit_price=30),
    )
    assert created.status_code == 201, created.text

    # B: legacy row inserted directly (pre-fix data): 5 x 50 = 250 total
    # looks cheaper, but normalized to RFQ qty it is 10 x 50 = 500.
    SessionFactory = active["session_factory"]
    with SessionFactory() as db:
        legacy = ProcurementQuotation(
            rfq_supplier_id=inv_b["id"],
            rfq_id=rfq["id"],
            quotation_number="LEGACY",
            status="submitted",
            currency="AED",
            subtotal=Decimal("250"),
            tax_amount=Decimal("0"),
            discount_amount=Decimal("0"),
            total_amount=Decimal("250"),
            delivery_days=7,
        )
        db.add(legacy)
        db.flush()
        db.add(ProcurementQuotationItem(
            quotation_id=legacy.id,
            rfq_item_id=rfq["items"][0]["id"],
            rfq_id=rfq["id"],
            quantity=Decimal("5"),
            unit="pcs",
            unit_price=Decimal("50"),
            line_total=Decimal("250"),
            currency="AED",
        ))
        db.commit()

    compared = client.post(
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}/quotations/compare",
        json={
            "weights": {
                "price": 100, "delivery": 0, "payment_terms": 0,
                "delivery_terms": 0, "validity": 0, "completeness": 0,
            }
        },
    )
    assert compared.status_code == 200, compared.text
    results = compared.json()["results"]
    by_number = {r["quotation_number"]: r for r in results}
    assert Decimal(str(by_number["LEGACY"]["normalized_total_amount"])) == Decimal("500")
    assert by_number["LEGACY"]["quantity_mismatch"] is True
    assert by_number["Q-1"]["quantity_mismatch"] is False
    assert by_number["Q-1"]["rank"] == 1
    assert Decimal(str(by_number["Q-1"]["criteria_scores"]["price"])) == Decimal("100")
    assert Decimal(str(by_number["LEGACY"]["criteria_scores"]["price"])) == Decimal("60")


def test_attribution_recorded(client_ctx):
    client, active, admin, clerk = client_ctx
    company_id, suppliers, pr, rfq = prepare_issued_rfq(client)
    SessionFactory = active["session_factory"]

    # Clerk joins as procurement_user and makes changes.
    with SessionFactory() as db:
        db.add(CompanyMembership(
            company_id=company_id, user_id=clerk.id,
            role="procurement_user", is_active=True,
        ))
        db.commit()
    active["user"] = clerk

    supplier_id = suppliers[0]["id"]
    updated = client.patch(
        f"/procurement/companies/{company_id}/suppliers/{supplier_id}",
        json={"phone": "+971500000099"},
    )
    assert updated.status_code == 200, updated.text
    contact = client.post(
        f"/procurement/companies/{company_id}/suppliers/{supplier_id}/contacts",
        json={"name": "Sales Rep", "email": "rep@example.com"},
    )
    assert contact.status_code == 201, contact.text
    category = client.post(
        f"/procurement/companies/{company_id}/supplier-categories",
        json={"name": "Steel"},
    )
    assert category.status_code == 201, category.text
    quotation = client.post(
        quotation_url(company_id, rfq, rfq["suppliers"][0]),
        json=quotation_payload(rfq),
    )
    assert quotation.status_code == 201, quotation.text
    closed = client.post(
        f"/procurement/companies/{company_id}/rfqs/{rfq['id']}/close"
    )
    assert closed.status_code == 200, closed.text

    with SessionFactory() as db:
        supplier = db.get(ProcurementSupplier, supplier_id)
        assert supplier.created_by == admin.id
        assert supplier.updated_by == clerk.id
        contact_row = db.scalar(select(SupplierContact))
        assert contact_row.created_by == clerk.id
        assert contact_row.updated_by == clerk.id
        category_row = db.scalar(select(SupplierCategory))
        assert category_row.created_by == clerk.id
        quotation_row = db.scalar(select(ProcurementQuotation))
        assert quotation_row.entered_by == clerk.id
        rfq_row = db.get(ProcurementRFQ, rfq["id"])
        assert rfq_row.created_by == admin.id
        assert rfq_row.updated_by == clerk.id
