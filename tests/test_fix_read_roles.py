"""Batch-3: granular read roles for procurement commercial data.

hr_manager / viewer / requester / unknown roles must not read suppliers,
contacts, RFQs, quotations, communications, inventory valuation/costs, or
the material catalog. Procurement and finance roles keep read access.
Requesters still list only their own purchase requests.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.inventory import router as inventory_router
from app.procurement.materials import router as materials_router
from app.procurement.models import (
    Company,
    CompanyMembership,
    ProcurementRFQ,
    ProcurementSupplier,
    PurchaseRequest,
    SupplierContact,
)
from app.procurement.quotations import router as quotations_router
from app.procurement.rfq_router import router as rfq_router
from app.procurement.router import router as procurement_router
from app.security import create_access_token

ROLES = {
    "admin": "company_admin",
    "limited": "company_admin_limited",
    "procurement_user": "procurement_user",
    "accounts_clerk": "accounts_clerk",
    "hr": "hr_manager",
    "viewer": "viewer",
    "requester": "requester",
    # DB role CHECK now rejects unknown roles; employee is a known role
    # outside READ_ROLES and must still be denied commercial reads.
    "unknown": "employee",
}
DENIED = ["hr", "viewer", "requester", "unknown"]
ALLOWED = ["admin", "limited", "procurement_user", "accounts_clerk"]


@pytest.fixture
def read_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    for router in (
        procurement_router, quotations_router, rfq_router,
        inventory_router, materials_router,
    ):
        application.include_router(router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        company = Company(name="Company A")
        db.add(company)
        db.flush()
        tokens, user_ids = {}, {}
        for label, role in ROLES.items():
            user = User(
                email=f"{label}@example.com", email_verified=True,
                full_name=label, hashed_password="x", role="client",
            )
            db.add(user)
            db.flush()
            db.add(CompanyMembership(
                company_id=company.id, user_id=user.id, role=role, is_active=True,
            ))
            tokens[label] = create_access_token(str(user.id), mfa_verified=True)
            user_ids[label] = user.id
        supplier = ProcurementSupplier(
            company_id=company.id, name="Supplier A",
            email="sales@supplier.example", phone="+971500000000",
            whatsapp="+971500000000", is_active=True,
        )
        db.add(supplier)
        db.flush()
        db.add(SupplierContact(
            supplier_id=supplier.id, name="Contact A",
            email="contact@supplier.example", is_primary=True,
        ))
        own_pr = PurchaseRequest(
            company_id=company.id, request_number="PR-OWN",
            requested_by=user_ids["requester"], status="submitted",
        )
        other_pr = PurchaseRequest(
            company_id=company.id, request_number="PR-OTHER",
            requested_by=user_ids["procurement_user"], status="submitted",
        )
        db.add_all([own_pr, other_pr])
        db.flush()
        rfq = ProcurementRFQ(
            company_id=company.id, purchase_request_id=other_pr.id,
            rfq_number="RFQ-1", title="RFQ", status="issued",
            created_by=user_ids["procurement_user"],
        )
        db.add(rfq)
        db.commit()
        ids = {
            "company": company.id, "supplier": supplier.id, "rfq": rfq.id,
        }

    with TestClient(application) as client:
        yield client, ids, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, tokens, label):
    client.headers.update({"Authorization": "Bearer " + tokens[label]})


def read_paths(ids):
    c = ids["company"]
    return [
        f"/procurement/companies/{c}/suppliers",
        f"/procurement/companies/{c}/suppliers/{ids['supplier']}/contacts",
        f"/procurement/companies/{c}/supplier-categories",
        f"/procurement/companies/{c}/rfqs",
        f"/procurement/companies/{c}/rfqs/{ids['rfq']}",
        f"/procurement/companies/{c}/rfqs/{ids['rfq']}/communications",
        f"/procurement/companies/{c}/rfqs/{ids['rfq']}/quotations",
        f"/procurement/companies/{c}/inventory/warehouses",
        f"/procurement/companies/{c}/inventory/items",
        f"/procurement/companies/{c}/inventory/balances",
        f"/procurement/companies/{c}/inventory/movements",
        f"/procurement/companies/{c}/inventory/receipts",
        f"/procurement/companies/{c}/inventory/valuation",
        f"/procurement/companies/{c}/inventory/reconciliation",
        f"/procurement/companies/{c}/material-catalog",
        f"/procurement/companies/{c}/material-catalog/payment-terms",
    ]


@pytest.mark.parametrize("label", DENIED)
def test_denied_roles_cannot_read_procurement_data(read_client, label):
    client, ids, tokens = read_client
    auth(client, tokens, label)
    for path in read_paths(ids):
        response = client.get(path)
        assert response.status_code == 403, (label, path, response.text)


@pytest.mark.parametrize("label", ALLOWED)
def test_allowed_roles_keep_read_access(read_client, label):
    client, ids, tokens = read_client
    auth(client, tokens, label)
    for path in read_paths(ids):
        response = client.get(path)
        assert response.status_code == 200, (label, path, response.text)


def test_requester_lists_only_own_purchase_requests(read_client):
    client, ids, tokens = read_client
    auth(client, tokens, "requester")
    response = client.get(
        f"/procurement/companies/{ids['company']}/purchase-requests"
    )
    assert response.status_code == 200, response.text
    assert [row["request_number"] for row in response.json()] == ["PR-OWN"]


@pytest.mark.parametrize("label", ["hr", "viewer", "unknown"])
def test_non_read_roles_cannot_list_purchase_requests(read_client, label):
    client, ids, tokens = read_client
    auth(client, tokens, label)
    response = client.get(
        f"/procurement/companies/{ids['company']}/purchase-requests"
    )
    assert response.status_code == 403, response.text


def test_procurement_user_lists_all_purchase_requests(read_client):
    client, ids, tokens = read_client
    auth(client, tokens, "procurement_user")
    response = client.get(
        f"/procurement/companies/{ids['company']}/purchase-requests"
    )
    assert response.status_code == 200, response.text
    assert {row["request_number"] for row in response.json()} == {
        "PR-OWN", "PR-OTHER",
    }
