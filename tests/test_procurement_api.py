
"""Tests for NOVA company-scoped procurement API."""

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
    ProcurementSupplierDocument,
    SupplierContact,
    SupplierCategoryLink,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    PurchaseRequestItem,
    EmailSenderProfile,
    EmailSenderAudit,
    ProcurementQuotation,
    ProcurementQuotationItem,
    RFQCommunicationLog,
)
from app.procurement.hr_workflow import EmployeeProfile, LeaveWorkflowRequest
from app.security import get_current_user


@pytest.fixture
def procurement_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with TestingSession() as db:
        user_one = User(
            phone="+971500000001",
            full_name="NOVA User One",
            hashed_password="test-hash",
            role="client",
        )
        user_two = User(
            phone="+971500000002",
            full_name="NOVA User Two",
            hashed_password="test-hash",
            role="client",
        )
        db.add_all([user_one, user_two])
        db.commit()

        active_user = {"user": user_one}

    active_user["session_factory"] = TestingSession

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    def override_get_current_user():
        return active_user["user"]

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = (
        override_get_current_user
    )

    client = TestClient(app)

    try:
        yield client, active_user, user_one, user_two
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_company(client):
    response = client.post(
        "/procurement/companies",
        json={
            "name": "NOVA Test Company",
            "legal_name": "NOVA Test Company LLC",
            "country": "AE",
            "currency": "AED",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_supplier(client, company_id, code="SUP-001"):
    return client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={
            "supplier_code": code,
            "name": "Test Supplier",
            "country": "AE",
            "email": "supplier@example.com",
            "phone": "+971500000003",
        },
    )


def create_contact(
    client,
    company_id,
    supplier_id,
    name="Supplier Contact",
    is_primary=False,
):
    return client.post(
        (
            f"/procurement/companies/{company_id}"
            f"/suppliers/{supplier_id}/contacts"
        ),
        json={
            "name": name,
            "job_title": "Sales Manager",
            "email": "contact@example.com",
            "phone": "+971500000004",
            "is_primary": is_primary,
        },
    )


def contacts_url(company_id, supplier_id):
    return (
        f"/procurement/companies/{company_id}"
        f"/suppliers/{supplier_id}/contacts"
    )


def supplier_url(company_id, supplier_id):
    return (
        f"/procurement/companies/{company_id}"
        f"/suppliers/{supplier_id}"
    )


def purchase_request_payload(description="Test purchase"):
    return {
        "department": "Procurement",
        "description": description,
        "priority": "normal",
        "items": [
            {
                "item_description": "Steel round bar",
                "specification": "ASTM A36",
                "quantity": 10,
                "unit": "pcs",
                "estimated_unit_price": 25,
                "currency": "AED",
            }
        ],
    }


def add_membership(active_user, company_id, user_id, role):
    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        membership = CompanyMembership(
            company_id=company_id,
            user_id=user_id,
            role=role,
            is_active=True,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership.id


def set_membership_role(active_user, company_id, user_id, role):
    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == user_id,
            )
        )
        assert membership is not None
        membership.role = role
        db.commit()


def test_company_supplier_purchase_request_and_tenant_isolation(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    supplier_response = create_supplier(client, company_id)
    assert supplier_response.status_code == 201

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload(),
    )
    assert request_response.status_code == 201
    assert len(request_response.json()["items"]) == 1

    active_user["user"] = user_two

    denied = create_supplier(client, company_id, "SUP-002")
    assert denied.status_code == 403

    denied_request = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload(),
    )
    assert denied_request.status_code == 403


def test_non_member_cannot_create_supplier(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    active_user["user"] = user_two

    response = create_supplier(client, company["id"])
    assert response.status_code == 403


def test_procurement_rejects_blank_text_fields(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company_response = client.post(
        "/procurement/companies",
        json={"name": "  "},
    )
    assert company_response.status_code == 422

    company = create_company(client)
    company_id = company["id"]

    supplier_response = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={"name": "  "},
    )
    assert supplier_response.status_code == 422

    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            "items": [
                {
                    "item_description": "  ",
                    "quantity": 1,
                    "unit": "pcs",
                }
            ]
        },
    )
    assert request_response.status_code == 422


def test_viewer_can_read_but_cannot_create(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    create_supplier(client, company_id)
    client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload(),
    )

    add_membership(
        active_user,
        company_id,
        user_two.id,
        "viewer",
    )
    active_user["user"] = user_two

    suppliers = client.get(
        f"/procurement/companies/{company_id}/suppliers"
    )
    assert suppliers.status_code == 200
    assert len(suppliers.json()) == 1

    requests = client.get(
        f"/procurement/companies/{company_id}/purchase-requests"
    )
    assert requests.status_code == 200
    assert len(requests.json()) == 1

    supplier_create = create_supplier(
        client,
        company_id,
        "SUP-VIEWER",
    )
    assert supplier_create.status_code == 403

    request_create = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload(),
    )
    assert request_create.status_code == 403


def test_requester_only_sees_own_purchase_requests(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    first = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("Admin request"),
    )
    assert first.status_code == 201

    add_membership(
        active_user,
        company_id,
        user_two.id,
        "requester",
    )
    active_user["user"] = user_two

    own = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("Requester own request"),
    )
    assert own.status_code == 201

    requests = client.get(
        f"/procurement/companies/{company_id}/purchase-requests"
    )
    assert requests.status_code == 200
    assert len(requests.json()) == 1
    assert requests.json()[0]["requested_by"] == user_two.id


@pytest.mark.parametrize(
    "role",
    [
        "company_admin",
        "procurement_manager",
        "procurement_user",
        "requester",
    ],
)
def test_authorized_roles_can_create_purchase_requests(
    procurement_client,
    role,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    set_membership_role(
        active_user,
        company_id,
        user_one.id,
        role,
    )

    response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload(),
    )
    assert response.status_code == 201


def test_only_company_admin_can_manage_members(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    membership_id = add_membership(
        active_user,
        company_id,
        user_two.id,
        "requester",
    )

    members_url = (
        f"/procurement/companies/{company_id}/members"
    )

    response = client.get(members_url)
    assert response.status_code == 200
    assert len(response.json()) == 2

    active_user["user"] = user_two

    denied = client.get(members_url)
    assert denied.status_code == 403

    denied_update = client.patch(
        f"{members_url}/{membership_id}/role",
        json={"role": "viewer"},
    )
    assert denied_update.status_code == 403


def test_company_admin_cannot_change_own_role_or_deactivate(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == user_one.id,
            )
        )
        assert membership is not None
        membership_id = membership.id

    members_url = (
        f"/procurement/companies/{company_id}/members"
    )

    demote = client.patch(
        f"{members_url}/{membership_id}/role",
        json={"role": "procurement_user"},
    )
    assert demote.status_code == 403

    deactivate = client.patch(
        f"{members_url}/{membership_id}/deactivate"
    )
    assert deactivate.status_code == 403


def test_non_member_cannot_access_member_management(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    active_user["user"] = user_two

    response = client.get(
        f"/procurement/companies/{company_id}/members"
    )
    assert response.status_code == 403


def test_supplier_contacts_can_be_created_and_listed(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    supplier_id = supplier["id"]

    created = create_contact(
        client,
        company_id,
        supplier_id,
        name="Ahmed Sales",
        is_primary=True,
    )
    assert created.status_code == 201
    assert created.json()["name"] == "Ahmed Sales"
    assert created.json()["is_primary"] is True

    listed = client.get(contacts_url(company_id, supplier_id))
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == created.json()["id"]


def test_only_one_primary_contact_per_supplier(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    supplier_id = supplier["id"]

    first = create_contact(
        client,
        company_id,
        supplier_id,
        name="First Contact",
        is_primary=True,
    )
    assert first.status_code == 201

    second = create_contact(
        client,
        company_id,
        supplier_id,
        name="Second Contact",
        is_primary=True,
    )
    assert second.status_code == 201

    listed = client.get(contacts_url(company_id, supplier_id))
    assert listed.status_code == 200

    primary_contacts = [
        item for item in listed.json() if item["is_primary"]
    ]
    assert len(primary_contacts) == 1
    assert primary_contacts[0]["id"] == second.json()["id"]


def test_supplier_contact_can_be_updated(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    supplier_id = supplier["id"]

    contact = create_contact(
        client,
        company_id,
        supplier_id,
        name="Original Contact",
    )
    assert contact.status_code == 201

    response = client.patch(
        f"{contacts_url(company_id, supplier_id)}/{contact.json()['id']}",
        json={
            "name": "Updated Contact",
            "phone": "+971500000099",
            "is_primary": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated Contact"
    assert response.json()["phone"] == "+971500000099"
    assert response.json()["is_primary"] is True


def test_viewer_can_read_contacts_but_cannot_create_or_update(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    supplier_id = supplier["id"]

    contact = create_contact(
        client,
        company_id,
        supplier_id,
        name="Read Only Contact",
    )
    assert contact.status_code == 201

    add_membership(
        active_user,
        company_id,
        user_two.id,
        "viewer",
    )
    active_user["user"] = user_two

    listed = client.get(contacts_url(company_id, supplier_id))
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    denied_create = create_contact(
        client,
        company_id,
        supplier_id,
        name="Unauthorized Contact",
    )
    assert denied_create.status_code == 403

    denied_update = client.patch(
        f"{contacts_url(company_id, supplier_id)}/{contact.json()['id']}",
        json={"name": "Unauthorized Update"},
    )
    assert denied_update.status_code == 403


def test_non_member_cannot_read_supplier_contacts(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()

    active_user["user"] = user_two

    response = client.get(
        contacts_url(company_id, supplier["id"])
    )
    assert response.status_code == 403


def test_supplier_contacts_are_isolated_between_companies(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    first_company = create_company(client)
    first_supplier = create_supplier(
        client,
        first_company["id"],
        "SUP-FIRST",
    ).json()

    contact = create_contact(
        client,
        first_company["id"],
        first_supplier["id"],
        name="Private Supplier Contact",
    )
    assert contact.status_code == 201

    second_company_response = client.post(
        "/procurement/companies",
        json={"name": "Second NOVA Company"},
    )
    assert second_company_response.status_code == 201
    second_company = second_company_response.json()

    response = client.get(
        contacts_url(
            second_company["id"],
            first_supplier["id"],
        )
    )
    assert response.status_code == 404


def test_supplier_contact_cannot_be_accessed_through_another_supplier(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    first_supplier = create_supplier(
        client,
        company_id,
        "SUP-FIRST",
    ).json()
    second_supplier = create_supplier(
        client,
        company_id,
        "SUP-SECOND",
    ).json()

    contact = create_contact(
        client,
        company_id,
        first_supplier["id"],
        name="First Supplier Contact",
    )
    assert contact.status_code == 201

    response = client.patch(
        (
            f"{contacts_url(company_id, second_supplier['id'])}"
            f"/{contact.json()['id']}"
        ),
        json={"name": "Unauthorized Cross Supplier Update"},
    )
    assert response.status_code == 404


def test_supplier_contact_rejects_blank_name(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()

    response = client.post(
        contacts_url(company_id, supplier["id"]),
        json={"name": "   "},
    )
    assert response.status_code == 422


def test_requester_can_read_supplier_contacts_but_cannot_create(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    supplier_id = supplier["id"]

    contact = create_contact(
        client,
        company_id,
        supplier_id,
        name="Requester Visible Contact",
    )
    assert contact.status_code == 201

    add_membership(
        active_user,
        company_id,
        user_two.id,
        "requester",
    )
    active_user["user"] = user_two

    listed = client.get(contacts_url(company_id, supplier_id))
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    denied = create_contact(
        client,
        company_id,
        supplier_id,
        name="Requester Unauthorized Contact",
    )
    assert denied.status_code == 403


def test_supplier_can_be_updated_by_procurement_user(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()

    response = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={
            "name": "Updated Steel Supplier",
            "email": "updated@example.com",
            "country": "sa",
        },
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated Steel Supplier"
    assert response.json()["email"] == "updated@example.com"
    assert response.json()["country"] == "SA"
    assert response.json()["phone"] == "+971500000003"


def test_supplier_update_rejects_empty_payload_and_null_name(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()
    url = supplier_url(company["id"], supplier["id"])

    empty = client.patch(url, json={})
    assert empty.status_code == 422

    null_name = client.patch(url, json={"name": None})
    assert null_name.status_code == 422

    blank_name = client.patch(url, json={"name": "   "})
    assert blank_name.status_code == 422


def test_viewer_cannot_update_or_deactivate_supplier(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()

    add_membership(
        active_user,
        company["id"],
        user_two.id,
        "viewer",
    )
    active_user["user"] = user_two

    update = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={"name": "Unauthorized"},
    )
    assert update.status_code == 403

    deactivate = client.patch(
        supplier_url(company["id"], supplier["id"]) + "/deactivate"
    )
    assert deactivate.status_code == 403


def test_requester_cannot_update_or_deactivate_supplier(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()

    add_membership(
        active_user,
        company["id"],
        user_two.id,
        "requester",
    )
    active_user["user"] = user_two

    update = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={"name": "Unauthorized"},
    )
    assert update.status_code == 403

    deactivate = client.patch(
        supplier_url(company["id"], supplier["id"]) + "/deactivate"
    )
    assert deactivate.status_code == 403


def test_supplier_cannot_be_updated_from_another_company(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    first_company = create_company(client)
    supplier = create_supplier(
        client,
        first_company["id"],
    ).json()

    second_company_response = client.post(
        "/procurement/companies",
        json={"name": "Second NOVA Company"},
    )
    assert second_company_response.status_code == 201
    second_company = second_company_response.json()

    response = client.patch(
        supplier_url(second_company["id"], supplier["id"]),
        json={"name": "Cross Company Update"},
    )
    assert response.status_code == 404


def test_supplier_deactivation_is_soft_and_excludes_supplier_from_list(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()

    contact = create_contact(
        client,
        company_id,
        supplier["id"],
        name="Preserved Contact",
    )
    assert contact.status_code == 201

    deactivate = client.patch(
        supplier_url(company_id, supplier["id"]) + "/deactivate"
    )
    assert deactivate.status_code == 200
    assert deactivate.json()["is_active"] is False

    listed = client.get(
        f"/procurement/companies/{company_id}/suppliers"
    )
    assert listed.status_code == 200
    assert all(
        item["id"] != supplier["id"]
        for item in listed.json()
    )

    listed_with_inactive = client.get(
        f"/procurement/companies/{company_id}/suppliers?include_inactive=true"
    )
    assert listed_with_inactive.status_code == 200
    inactive_supplier = next(
        item for item in listed_with_inactive.json()
        if item["id"] == supplier["id"]
    )
    assert inactive_supplier["is_active"] is False

    contacts = client.get(
        contacts_url(company_id, supplier["id"])
    )
    assert contacts.status_code == 200
    assert len(contacts.json()) == 1
    assert contacts.json()[0]["name"] == "Preserved Contact"


def test_inactive_supplier_can_be_reactivated(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()
    url = supplier_url(company_id, supplier["id"])

    deactivate = client.patch(url + "/deactivate")
    assert deactivate.status_code == 200
    assert deactivate.json()["is_active"] is False

    reactivate = client.patch(url + "/reactivate")
    assert reactivate.status_code == 200
    assert reactivate.json()["is_active"] is True

    listed = client.get(
        f"/procurement/companies/{company_id}/suppliers"
    )
    assert listed.status_code == 200
    assert any(
        item["id"] == supplier["id"]
        for item in listed.json()
    )




def test_supplier_contact_whatsapp_can_be_updated(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()
    contact = create_contact(client, company["id"], supplier["id"]).json()

    response = client.patch(
        contacts_url(company["id"], supplier["id"]) + "/" + contact["id"],
        json={"whatsapp": "+971501234567"},
    )

    assert response.status_code == 200
    assert response.json()["whatsapp"] == "+971501234567"


def test_supplier_categories_are_unlimited_and_assignable(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()

    steel = client.post(
        f"/procurement/companies/{company_id}/supplier-categories",
        json={"name": "Steel", "description": "Steel and metal products"},
    )
    timber = client.post(
        f"/procurement/companies/{company_id}/supplier-categories",
        json={"name": "Timber"},
    )
    assert steel.status_code == 201
    assert timber.status_code == 201

    assigned = client.put(
        f"/procurement/companies/{company_id}/suppliers/{supplier['id']}/categories",
        json={"category_ids": [steel.json()["id"], timber.json()["id"]]},
    )
    assert assigned.status_code == 200
    assert set(assigned.json()["category_ids"]) == {
        steel.json()["id"], timber.json()["id"]
    }

    listed = client.get(
        f"/procurement/companies/{company_id}/supplier-categories/{steel.json()['id']}/suppliers"
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [supplier["id"]]




def test_supplier_category_links_are_tenant_bound(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_a = create_company(client)
    company_b = create_company(client)
    company_a_id, company_b_id = company_a["id"], company_b["id"]

    supplier_a = create_supplier(client, company_a_id, "TENANT-CATEGORY-A").json()
    category_a = client.post(
        f"/procurement/companies/{company_a_id}/supplier-categories",
        json={"name": "Company A category"},
    )
    category_b = client.post(
        f"/procurement/companies/{company_b_id}/supplier-categories",
        json={"name": "Company B category"},
    )
    assert category_a.status_code == 201
    assert category_b.status_code == 201

    accepted = client.put(
        f"/procurement/companies/{company_a_id}/suppliers/{supplier_a['id']}/categories",
        json={"category_ids": [category_a.json()["id"]]},
    )
    assert accepted.status_code == 200

    cross_company = client.put(
        f"/procurement/companies/{company_a_id}/suppliers/{supplier_a['id']}/categories",
        json={"category_ids": [category_b.json()["id"]]},
    )
    assert cross_company.status_code == 422

    duplicate_category = client.put(
        f"/procurement/companies/{company_a_id}/suppliers/{supplier_a['id']}/categories",
        json={"category_ids": [category_a.json()["id"], category_a.json()["id"]]},
    )
    assert duplicate_category.status_code == 422

    listed = client.get(
        f"/procurement/companies/{company_a_id}/suppliers/{supplier_a['id']}/categories"
    )
    assert listed.status_code == 200
    assert listed.json() == [category_a.json()["id"]]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        links = db.scalars(
            select(SupplierCategoryLink).where(
                SupplierCategoryLink.supplier_id == supplier_a["id"]
            )
        ).all()
        assert len(links) == 1
        assert links[0].company_id == company_a_id
        assert links[0].category_id == category_a.json()["id"]

    constraints = {
        fk.name: tuple(fk.column_keys)
        for fk in SupplierCategoryLink.__table__.foreign_key_constraints
    }
    assert constraints["fk_supplier_category_link_company_supplier"] == (
        "company_id", "supplier_id"
    )
    assert constraints["fk_supplier_category_link_company_category"] == (
        "company_id", "category_id"
    )


def test_rfq_expands_all_active_suppliers_from_category_without_supplier_id_list(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    first = create_supplier(client, company_id, "SUP-CAT-001").json()
    second = create_supplier(client, company_id, "SUP-CAT-002").json()

    category = client.post(
        f"/procurement/companies/{company_id}/supplier-categories",
        json={"name": "Bulk Steel Suppliers"},
    )
    assert category.status_code == 201
    category_id = category.json()["id"]

    for supplier in (first, second):
        assigned = client.put(
            f"/procurement/companies/{company_id}/suppliers/{supplier['id']}/categories",
            json={"category_ids": [category_id]},
        )
        assert assigned.status_code == 200

    request = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("RFQ category expansion"),
    )
    assert request.status_code == 201
    purchase_request = request.json()
    approved = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{purchase_request['id']}/approve",
        json={},
    )
    assert approved.status_code == 200

    rfq = client.post(
        f"/procurement/companies/{company_id}/rfqs",
        json={
            "purchase_request_id": purchase_request["id"],
            "title": "All Steel Category RFQ",
            "supplier_category_id": category_id,
            "currency": "AED",
        },
    )
    assert rfq.status_code == 201, rfq.text
    invited_supplier_ids = {item["supplier_id"] for item in rfq.json()["suppliers"]}
    assert invited_supplier_ids == {first["id"], second["id"]}


def test_purchase_request_requires_manager_approval_and_rejection_reason(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    add_membership(active_user, company_id, user_two.id, "requester")

    active_user["user"] = user_two
    created = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("Needs approval"),
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    assert created.json()["status"] == "submitted"

    # Requesters cannot approve their own request.
    denied = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/approve",
        json={},
    )
    assert denied.status_code == 403

    active_user["user"] = user_one
    rejected = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/reject",
        json={"reason": "Budget details are missing"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["rejection_reason"] == "Budget details are missing"


def test_inactive_supplier_rejects_new_contacts(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id).json()

    deactivate = client.patch(
        supplier_url(company_id, supplier["id"]) + "/deactivate"
    )
    assert deactivate.status_code == 200

    response = create_contact(
        client,
        company_id,
        supplier["id"],
        name="New Contact",
    )
    assert response.status_code == 409


def test_supplier_code_conflict_is_reported_on_update(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client

    company = create_company(client)
    company_id = company["id"]

    first = create_supplier(
        client,
        company_id,
        "SUP-FIRST",
    ).json()
    second = create_supplier(
        client,
        company_id,
        "SUP-SECOND",
    ).json()

    response = client.patch(
        supplier_url(company_id, second["id"]),
        json={"supplier_code": first["supplier_code"]},
    )
    assert response.status_code == 409


def test_supplier_account_numbers_are_generated_and_organization_number_is_saved(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]

    first = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={
            "name": "First Numbered Supplier",
            "organization_number": "TRN-123456",
        },
    )
    second = client.post(
        f"/procurement/companies/{company_id}/suppliers",
        json={"name": "Second Numbered Supplier"},
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["supplier_code"] == "10000"
    assert second.json()["supplier_code"] == "10001"
    assert first.json()["organization_number"] == "TRN-123456"

    updated = client.patch(
        supplier_url(company_id, first.json()["id"]),
        json={"organization_number": "TRN-654321"},
    )
    assert updated.status_code == 200
    assert updated.json()["organization_number"] == "TRN-654321"


def test_inventory_item_can_be_updated_and_is_company_scoped(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    created = client.post(
        f"/procurement/companies/{company_id}/inventory/items",
        json={
            "sku": "STEEL-001",
            "name": "Steel Round Bar",
            "description": "Original description",
            "specification": "ASTM A36",
            "category": "Steel",
            "unit": "pcs",
            "minimum_stock": 10,
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    updated = client.put(
        f"/procurement/companies/{company_id}/inventory/items/{item_id}",
        json={
            "sku": "STEEL-001",
            "name": "Steel Round Bar 20mm",
            "description": "Updated description",
            "specification": "ASTM A36 - 20mm",
            "category": "Steel",
            "unit": "pcs",
            "minimum_stock": 25,
            "is_active": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Steel Round Bar 20mm"
    assert str(updated.json()["minimum_stock"]) == "25.0000"

    active_user["user"] = user_two
    denied = client.put(
        f"/procurement/companies/{company_id}/inventory/items/{item_id}",
        json={
            "sku": "STEEL-001",
            "name": "Unauthorized update",
            "unit": "pcs",
            "minimum_stock": 0,
            "is_active": True,
        },
    )
    assert denied.status_code == 403


def test_inventory_item_update_rejects_duplicate_sku_and_cross_company_item(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    first = client.post(
        f"/procurement/companies/{company_id}/inventory/items",
        json={"sku": "ITEM-1", "name": "First item", "unit": "pcs"},
    )
    second = client.post(
        f"/procurement/companies/{company_id}/inventory/items",
        json={"sku": "ITEM-2", "name": "Second item", "unit": "pcs"},
    )
    assert first.status_code == 201
    assert second.status_code == 201

    duplicate = client.put(
        f"/procurement/companies/{company_id}/inventory/items/{second.json()['id']}",
        json={"sku": "ITEM-1", "name": "Second item", "unit": "pcs"},
    )
    assert duplicate.status_code == 409

    other_company = client.post(
        "/procurement/companies",
        json={"name": "Another company"},
    )
    assert other_company.status_code == 201
    foreign = client.put(
        f"/procurement/companies/{other_company.json()['id']}/inventory/items/{first.json()['id']}",
        json={"sku": "ITEM-1", "name": "Cross-tenant attempt", "unit": "pcs"},
    )
    assert foreign.status_code == 404

def test_rfq_response_hides_cross_company_source_items_and_supplier_links(procurement_client):
    client, active_user, user_one, user_two = procurement_client

    company_a = create_company(client)
    company_b = create_company(client)
    company_a_id = company_a["id"]
    company_b_id = company_b["id"]

    supplier_a = create_supplier(client, company_a_id, "RFQ-A-001").json()
    supplier_b = create_supplier(client, company_b_id, "RFQ-B-001").json()

    request_a = client.post(
        f"/procurement/companies/{company_a_id}/purchase-requests",
        json=purchase_request_payload("Company A RFQ request"),
    )
    request_b = client.post(
        f"/procurement/companies/{company_b_id}/purchase-requests",
        json=purchase_request_payload("Company B private request"),
    )
    assert request_a.status_code == 201, request_a.text
    assert request_b.status_code == 201, request_b.text

    for company_id, request in ((company_a_id, request_a), (company_b_id, request_b)):
        approved = client.post(
            f"/procurement/companies/{company_id}/purchase-requests/{request.json()['id']}/approve",
            json={},
        )
        assert approved.status_code == 200, approved.text

    created = client.post(
        f"/procurement/companies/{company_a_id}/rfqs",
        json={
            "purchase_request_id": request_a.json()["id"],
            "title": "Company A RFQ",
            "supplier_ids": [supplier_a["id"]],
            "currency": "AED",
        },
    )
    assert created.status_code == 201, created.text
    rfq_id = created.json()["id"]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        foreign_item = db.scalar(
            select(PurchaseRequestItem).where(
                PurchaseRequestItem.purchase_request_id == request_b.json()["id"]
            )
        )
        rfq_item = db.scalar(
            select(ProcurementRFQItem).where(ProcurementRFQItem.rfq_id == rfq_id)
        )
        rfq_supplier = db.scalar(
            select(ProcurementRFQSupplier).where(ProcurementRFQSupplier.rfq_id == rfq_id)
        )
        assert foreign_item is not None
        assert rfq_item is not None
        assert rfq_supplier is not None
        # Simulate inconsistent legacy links that must never cross tenant boundaries.
        rfq_item.source_purchase_request_item_id = foreign_item.id
        rfq_supplier.supplier_id = supplier_b["id"]
        db.commit()

    response = client.get(
        f"/procurement/companies/{company_a_id}/rfqs/{rfq_id}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    assert response.json()["suppliers"] == []

def test_email_sender_audit_never_exposes_cross_company_rfq_or_profile(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_a = create_company(client)
    company_b = create_company(client)
    company_a_id, company_b_id = company_a["id"], company_b["id"]

    rfq_ids = {}
    for company_id, code in ((company_a_id, "AUDIT-A"), (company_b_id, "AUDIT-B")):
        supplier = create_supplier(client, company_id, f"{code}-SUP").json()
        request = client.post(
            f"/procurement/companies/{company_id}/purchase-requests",
            json=purchase_request_payload(f"{code} request"),
        )
        assert request.status_code == 201, request.text
        approved = client.post(
            f"/procurement/companies/{company_id}/purchase-requests/{request.json()['id']}/approve",
            json={},
        )
        assert approved.status_code == 200, approved.text
        rfq = client.post(
            f"/procurement/companies/{company_id}/rfqs",
            json={
                "purchase_request_id": request.json()["id"],
                "title": f"{code} RFQ",
                "supplier_ids": [supplier["id"]],
                "currency": "AED",
            },
        )
        assert rfq.status_code == 201, rfq.text
        rfq_ids[company_id] = rfq.json()["id"]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        foreign_profile = EmailSenderProfile(
            company_id=company_b_id,
            email="private-b@example.com",
            sender_name="Private B",
            verification_status="verified",
            is_active=True,
            is_default=False,
        )
        db.add(foreign_profile)
        db.flush()
        db.add_all([
            EmailSenderAudit(
                company_id=company_a_id,
                rfq_id=rfq_ids[company_b_id],
                sender_profile_id=None,
                sender_email="audit-a@example.com",
                recipient_email="recipient1@example.com",
                status="sent",
            ),
            EmailSenderAudit(
                company_id=company_a_id,
                rfq_id=rfq_ids[company_a_id],
                sender_profile_id=foreign_profile.id,
                sender_email="audit-a@example.com",
                recipient_email="recipient2@example.com",
                status="sent",
            ),
        ])
        db.commit()

    response = client.get(
        f"/procurement/companies/{company_a_id}/email-sender-audit"
    )
    assert response.status_code == 200, response.text
    assert response.json() == []

def test_quotation_reads_exclude_foreign_supplier_links(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_a = create_company(client)
    company_b = create_company(client)
    company_a_id, company_b_id = company_a["id"], company_b["id"]
    supplier_a = create_supplier(client, company_a_id, "QUOTE-A").json()
    supplier_b = create_supplier(client, company_b_id, "QUOTE-B").json()

    request = client.post(
        f"/procurement/companies/{company_a_id}/purchase-requests",
        json=purchase_request_payload("Quotation isolation request"),
    )
    assert request.status_code == 201, request.text
    approved = client.post(
        f"/procurement/companies/{company_a_id}/purchase-requests/{request.json()['id']}/approve",
        json={},
    )
    assert approved.status_code == 200, approved.text
    rfq = client.post(
        f"/procurement/companies/{company_a_id}/rfqs",
        json={
            "purchase_request_id": request.json()["id"],
            "title": "Quotation isolation RFQ",
            "supplier_ids": [supplier_a["id"]],
            "currency": "AED",
        },
    )
    assert rfq.status_code == 201, rfq.text

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        invitation = db.scalar(
            select(ProcurementRFQSupplier).where(
                ProcurementRFQSupplier.rfq_id == rfq.json()["id"]
            )
        )
        assert invitation is not None
        invitation.supplier_id = supplier_b["id"]
        quotation = ProcurementQuotation(
            rfq_supplier_id=invitation.id,
            rfq_id=rfq.json()["id"],
            quotation_number="FOREIGN-SUPPLIER-QUOTE",
            status="submitted",
            currency="AED",
            subtotal=100,
            tax_amount=0,
            discount_amount=0,
            total_amount=100,
        )
        db.add(quotation)
        db.commit()
        quotation_id = quotation.id

    listing = client.get(
        f"/procurement/companies/{company_a_id}/rfqs/{rfq.json()['id']}/quotations"
    )
    detail = client.get(
        f"/procurement/companies/{company_a_id}/rfqs/{rfq.json()['id']}/quotations/{quotation_id}"
    )
    assert listing.status_code == 200, listing.text
    assert listing.json() == []
    assert detail.status_code == 404

    comparison = client.post(
        f"/procurement/companies/{company_a_id}/rfqs/{rfq.json()['id']}/quotations/compare",
        json={},
    )
    assert comparison.status_code == 409

def test_quotation_response_hides_items_from_another_rfq(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id, "RFQ-ITEM-SCOPE").json()

    request = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("RFQ item response isolation"),
    )
    assert request.status_code == 201, request.text
    approved = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request.json()['id']}/approve",
        json={},
    )
    assert approved.status_code == 200, approved.text

    rfq_ids = []
    for title in ("Owning RFQ", "Unrelated RFQ"):
        response = client.post(
            f"/procurement/companies/{company_id}/rfqs",
            json={
                "purchase_request_id": request.json()["id"],
                "title": title,
                "supplier_ids": [supplier["id"]],
                "currency": "AED",
            },
        )
        assert response.status_code == 201, response.text
        rfq_ids.append(response.json()["id"])

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        invitation = db.scalar(
            select(ProcurementRFQSupplier).where(
                ProcurementRFQSupplier.rfq_id == rfq_ids[0]
            )
        )
        foreign_item = db.scalar(
            select(ProcurementRFQItem).where(
                ProcurementRFQItem.rfq_id == rfq_ids[1]
            )
        )
        assert invitation is not None
        assert foreign_item is not None

        quotation = ProcurementQuotation(
            rfq_supplier_id=invitation.id,
            rfq_id=rfq_ids[0],
            quotation_number="CROSS-RFQ-ITEM",
            status="submitted",
            currency="AED",
            subtotal=100,
            tax_amount=0,
            discount_amount=0,
            total_amount=100,
        )
        db.add(quotation)
        db.flush()
        db.add(
            ProcurementQuotationItem(
                quotation_id=quotation.id,
                rfq_item_id=foreign_item.id,
                rfq_id=rfq_ids[0],
                quantity=1,
                unit="pcs",
                unit_price=100,
                line_total=100,
                currency="AED",
            )
        )
        db.commit()
        quotation_id = quotation.id

    detail = client.get(
        f"/procurement/companies/{company_id}/rfqs/{rfq_ids[0]}/quotations/{quotation_id}"
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["items"] == []


def test_rfq_communications_require_matching_invitation_rfq(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    supplier = create_supplier(client, company_id, "COMM-RFQ-SCOPE").json()

    request = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("RFQ communication relation isolation"),
    )
    assert request.status_code == 201, request.text
    approved = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request.json()['id']}/approve",
        json={},
    )
    assert approved.status_code == 200, approved.text

    rfq_ids = []
    for title in ("Communication owner RFQ", "Invitation owner RFQ"):
        response = client.post(
            f"/procurement/companies/{company_id}/rfqs",
            json={
                "purchase_request_id": request.json()["id"],
                "title": title,
                "supplier_ids": [supplier["id"]],
                "currency": "AED",
            },
        )
        assert response.status_code == 201, response.text
        rfq_ids.append(response.json()["id"])

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        foreign_invitation = db.scalar(
            select(ProcurementRFQSupplier).where(
                ProcurementRFQSupplier.rfq_id == rfq_ids[1]
            )
        )
        assert foreign_invitation is not None
        db.add(
            RFQCommunicationLog(
                rfq_id=rfq_ids[0],
                rfq_supplier_id=foreign_invitation.id,
                channel="email",
                recipient="private@example.com",
                status="sent",
                idempotency_key="mismatched-rfq-invitation",
            )
        )
        db.commit()

    response = client.get(
        f"/procurement/companies/{company_id}/rfqs/{rfq_ids[0]}/communications"
    )
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_hr_directory_and_leave_responses_hide_foreign_company_memberships(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_a = create_company(client)
    company_b = create_company(client)
    company_a_id, company_b_id = company_a["id"], company_b["id"]

    SessionFactory = active_user["session_factory"]
    with SessionFactory() as db:
        employee_membership = CompanyMembership(
            company_id=company_a_id, user_id=user_two.id,
            role="procurement_user", is_active=True,
        )
        foreign_membership = CompanyMembership(
            company_id=company_b_id, user_id=user_two.id,
            role="company_admin", is_active=True,
        )
        db.add_all([employee_membership, foreign_membership])
        db.flush()
        db.add(EmployeeProfile(
            company_id=company_a_id,
            membership_id=employee_membership.id,
            direct_manager_membership_id=foreign_membership.id,
            department="Operations",
        ))
        db.add(LeaveWorkflowRequest(
            company_id=company_a_id,
            requester_membership_id=foreign_membership.id,
            manager_membership_id=foreign_membership.id,
            leave_type="Annual",
            start_date=__import__("datetime").date(2026, 12, 20),
            end_date=__import__("datetime").date(2026, 12, 21),
            days=2,
            status="pending_manager",
        ))
        db.commit()

    directory = client.get(
        f"/procurement/companies/{company_a_id}/hr/employees"
    )
    assert directory.status_code == 200, directory.text
    employee = next(row for row in directory.json() if row["user_id"] == user_two.id)
    assert employee["direct_manager_name"] is None

    leave = client.get(
        f"/procurement/companies/{company_a_id}/hr/leave-requests"
    )
    assert leave.status_code == 200, leave.text
    assert len(leave.json()) == 1
    assert leave.json()[0]["requester_name"] is None
    assert leave.json()[0]["manager_name"] is None

def test_rfq_model_enforces_same_company_purchase_request_reference():
    from app.procurement.models import ProcurementRFQ, PurchaseRequest

    purchase_request = PurchaseRequest.__table__
    rfq = ProcurementRFQ.__table__
    assert ("company_id", "id") in {
        tuple(constraint.columns.keys())
        for constraint in purchase_request.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    scoped_fk = next(
        constraint for constraint in rfq.foreign_key_constraints
        if constraint.name == "fk_procurement_rfq_company_purchase_request"
    )
    assert tuple(element.parent.name for element in scoped_fk.elements) == (
        "company_id", "purchase_request_id",
    )
    assert tuple(element.column.name for element in scoped_fk.elements) == (
        "company_id", "id",
    )

def test_purchase_order_model_binds_every_source_field_to_award_decision():
    from app.procurement.award_models import ProcurementAwardDecision
    from app.procurement.purchase_orders import PurchaseOrder

    award = ProcurementAwardDecision.__table__
    order = PurchaseOrder.__table__
    assert (
        "company_id", "id", "rfq_id", "quotation_id", "supplier_id",
    ) in {
        tuple(constraint.columns.keys())
        for constraint in award.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    source_fk = next(
        constraint for constraint in order.foreign_key_constraints
        if constraint.name == "fk_po_company_award_source_chain"
    )
    assert tuple(element.parent.name for element in source_fk.elements) == (
        "company_id", "award_decision_id", "rfq_id", "quotation_id", "supplier_id",
    )
    assert tuple(element.column.name for element in source_fk.elements) == (
        "company_id", "id", "rfq_id", "quotation_id", "supplier_id",
    )

def test_read_only_member_cannot_submit_external_agent_task(
    procurement_client, monkeypatch,
):
    from fastapi import HTTPException
    from app.procurement import agent_control

    client, active_user, user_one, _ = procurement_client
    company = create_company(client)
    set_membership_role(
        active_user, company["id"], user_one.id, "procurement_user",
    )
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.invalid")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "x" * 48)

    with active_user["session_factory"]() as db:
        with pytest.raises(HTTPException) as denied:
            agent_control.submit_agent_task(
                company["id"],
                "rfq_team_start",
                agent_control.AgentTaskRequest(
                    payload={"request_id": "READ-ONLY-AGENT-TASK"},
                ),
                db,
                user_one,
            )
    assert denied.value.status_code == 403

def test_rfq_item_source_is_bound_to_the_same_purchase_request():
    from app.procurement.models import ProcurementRFQItem

    table = ProcurementRFQItem.__table__
    fk_targets = {
        constraint.name: (
            tuple(element.parent.name for element in constraint.elements),
            tuple(element.column.name for element in constraint.elements),
        )
        for constraint in table.foreign_key_constraints
    }
    assert fk_targets["fk_rfq_item_source_request_matches_rfq"] == (
        ("rfq_id", "source_purchase_request_id"),
        ("id", "purchase_request_id"),
    )
    assert fk_targets["fk_rfq_item_source_item_matches_request"] == (
        ("source_purchase_request_item_id", "source_purchase_request_id"),
        ("id", "purchase_request_id"),
    )
    assert any(
        constraint.name == "ck_rfq_item_source_request_required"
        for constraint in table.constraints
    )




def test_supplier_master_profile_is_persisted_and_masked(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    response = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={
            "name": "Profile Supplier",
            "legal_name": "Profile Supplier LLC",
            "tax_registration_number": "TRN-12345",
            "default_currency": "aed",
            "payment_terms_days": 30,
            "bank_name": "Example Bank",
            "bank_account_holder": "Profile Supplier LLC",
            "bank_iban_last4": "4321",
            "bank_swift_bic": "EXAMPLED",
            "certification_reference": "ISO-9001-2026",
        },
    )
    assert response.status_code == 201
    created = response.json()
    assert created["legal_name"] == "Profile Supplier LLC"
    assert created["tax_registration_number"] == "TRN-12345"
    assert created["default_currency"] == "AED"
    assert created["payment_terms_days"] == 30
    assert created["bank_iban_last4"] == "4321"
    assert created["bank_verification_status"] == "unverified"
    assert "iban" not in created or created.get("iban") is None

    updated = client.patch(
        supplier_url(company["id"], created["id"]),
        json={"payment_terms_days": 45, "certification_reference": "ISO-9001-2027"},
    )
    assert updated.status_code == 200
    assert updated.json()["payment_terms_days"] == 45
    assert updated.json()["certification_reference"] == "ISO-9001-2027"


def test_supplier_master_profile_rejects_invalid_masked_iban_suffix(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    response = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={"name": "Invalid Bank Supplier", "bank_iban_last4": "12AB"},
    )
    assert response.status_code == 422


def test_supplier_swift_bic_is_normalized_and_validated(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    accepted = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={"name": "Lowercase BIC Supplier", "bank_swift_bic": "exampLed"},
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["bank_swift_bic"] == "EXAMPLED"

    rejected = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={"name": "Invalid BIC Supplier", "bank_swift_bic": "NOT-A-BIC"},
    )
    assert rejected.status_code == 422

def test_quotation_scoring_profiles_are_company_scoped_and_manageable(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    weights = {
        "price": 40,
        "delivery": 20,
        "payment_terms": 10,
        "delivery_terms": 10,
        "validity": 10,
        "completeness": 10,
    }
    created = client.post(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles",
        json={"name": "Construction Standard", "weights": weights, "is_default": True},
    )
    assert created.status_code == 201, created.text
    profile = created.json()
    assert profile["is_default"] is True
    assert profile["weights"]["price"] == "40"

    listed = client.get(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles"
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == profile["id"]

    duplicate = client.post(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles",
        json={"name": "Construction Standard", "weights": weights},
    )
    assert duplicate.status_code == 409

    invalid_weights = client.post(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles",
        json={
            "name": "Invalid Weights",
            "weights": {**weights, "price": 39},
        },
    )
    assert invalid_weights.status_code == 422

    second = client.post(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles",
        json={
            "name": "Fast Delivery",
            "weights": {**weights, "price": 30, "delivery": 30},
        },
    )
    assert second.status_code == 201, second.text
    second_id = second.json()["id"]

    selected = client.post(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles/{second_id}/set-default",
        json={},
    )
    assert selected.status_code == 200
    rows = client.get(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles"
    ).json()
    assert sum(1 for row in rows if row["is_default"]) == 1
    assert next(row for row in rows if row["is_default"])["id"] == second_id

    updated = client.put(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles/{second_id}",
        json={
            "name": "Fast Delivery Revised",
            "weights": {**weights, "price": 35, "delivery": 25},
        },
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Fast Delivery Revised"
    assert updated.json()["weights"]["price"] == "35"

    null_name = client.put(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles/{second_id}",
        json={"name": None},
    )
    assert null_name.status_code == 422

    other_company = create_company(client)
    other_rows = client.get(
        f"/procurement/companies/{other_company['id']}/quotation-scoring-profiles"
    )
    assert other_rows.status_code == 200
    assert other_rows.json() == []

    deleted = client.delete(
        f"/procurement/companies/{company['id']}/quotation-scoring-profiles/{profile['id']}"
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True



def test_supplier_bank_verification_requires_authorized_review_and_resets_on_change(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    created = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={
            "name": "Bank Review Supplier",
            "bank_name": "Example Bank",
            "bank_account_holder": "Bank Review Supplier LLC",
            "bank_iban_last4": "4321",
            "bank_swift_bic": "EXAMPLED",
        },
    )
    assert created.status_code == 201, created.text
    supplier = created.json()
    assert supplier["bank_details_updated_by"] == user_one.id
    assert supplier["bank_details_updated_at"] is not None
    endpoint = (
        f"/procurement/companies/{company['id']}/suppliers/"
        f"{supplier['id']}/bank-verification"
    )

    no_bank_data = client.post(
        f"/procurement/companies/{company['id']}/suppliers",
        json={"name": "Supplier Without Bank Details"},
    )
    assert no_bank_data.status_code == 201
    no_data_endpoint = (
        f"/procurement/companies/{company['id']}/suppliers/"
        f"{no_bank_data.json()['id']}/bank-verification"
    )
    missing_details = client.post(no_data_endpoint, json={"status": "verified"})
    assert missing_details.status_code == 422

    add_membership(active_user, company["id"], user_two.id, "procurement_manager")
    self_review = client.post(endpoint, json={"status": "verified"})
    assert self_review.status_code == 403

    active_user["user"] = user_two
    verified_response = client.post(endpoint, json={"status": "verified"})
    assert verified_response.status_code == 200, verified_response.text

    verified = verified_response.json()
    assert verified["bank_verification_status"] == "verified"
    assert verified["bank_reviewed_at"] is not None
    assert verified["bank_reviewed_by"] == user_two.id

    active_user["user"] = user_one
    changed = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={"bank_iban_last4": "9876"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["bank_verification_status"] == "unverified"
    assert changed.json()["bank_reviewed_at"] is None
    assert changed.json()["bank_reviewed_by"] is None
    assert changed.json()["bank_details_updated_by"] == user_one.id
    assert changed.json()["bank_details_updated_at"] is not None

    active_user["user"] = user_two
    missing_reason = client.post(endpoint, json={"status": "rejected"})
    assert missing_reason.status_code == 422

    rejected = client.post(
        endpoint,
        json={"status": "rejected", "note": "Bank letter does not match supplier legal name"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["bank_verification_status"] == "rejected"
    assert rejected.json()["bank_verification_note"] == "Bank letter does not match supplier legal name"
    assert rejected.json()["bank_reviewed_by"] == user_two.id

    with active_user["session_factory"]() as db:
        membership = db.query(CompanyMembership).filter_by(company_id=company["id"], user_id=user_two.id).one()
        membership.role = "procurement_user"
        db.commit()
    forbidden = client.post(endpoint, json={"status": "verified"})
    assert forbidden.status_code == 403


def test_supplier_bank_verification_is_audited_and_reset_when_details_change(
    procurement_client,
):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    supplier_response = create_supplier(client, company["id"])
    assert supplier_response.status_code == 201, supplier_response.text
    supplier = supplier_response.json()

    bank_details = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={
            "bank_name": "Example Bank",
            "bank_account_holder": "Test Supplier LLC",
            "bank_iban_last4": "4821",
            "bank_swift_bic": "EXAMPRA1",
        },
    )
    assert bank_details.status_code == 200, bank_details.text
    assert bank_details.json()["bank_verification_status"] == "unverified"

    add_membership(active_user, company["id"], user_two.id, "procurement_manager")
    active_user["user"] = user_one
    self_review = client.post(
        f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/bank-verification",
        json={"status": "verified"},
    )
    assert self_review.status_code == 403

    active_user["user"] = user_two
    verified = client.post(
        f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/bank-verification",
        json={"status": "verified"},
    )
    assert verified.status_code == 200, verified.text
    verified_data = verified.json()
    assert verified_data["bank_verification_status"] == "verified"
    assert verified_data["bank_reviewed_by"] == user_two.id
    assert verified_data["bank_reviewed_at"] is not None

    active_user["user"] = user_one
    changed = client.patch(
        supplier_url(company["id"], supplier["id"]),
        json={"bank_name": "Replacement Bank"},
    )
    assert changed.status_code == 200, changed.text
    changed_data = changed.json()
    assert changed_data["bank_verification_status"] == "unverified"
    assert changed_data["bank_reviewed_by"] is None
    assert changed_data["bank_reviewed_at"] is None
    assert changed_data["bank_verification_note"] is None

    active_user["user"] = user_one
    self_reject = client.post(
        f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/bank-verification",
        json={"status": "rejected", "note": "Bank details were updated by this user"},
    )
    assert self_reject.status_code == 403

    active_user["user"] = user_two
    missing_reason = client.post(
        f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/bank-verification",
        json={"status": "rejected", "note": "   "},
    )
    assert missing_reason.status_code == 422

    rejected = client.post(
        f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/bank-verification",
        json={"status": "rejected", "note": "Bank evidence does not match"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["bank_verification_status"] == "rejected"
    assert rejected.json()["bank_verification_note"] == "Bank evidence does not match"


def test_supplier_evidence_documents_are_tenant_scoped_integrity_checked_and_archivable(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    supplier_response = create_supplier(client, company["id"])
    assert supplier_response.status_code == 201, supplier_response.text
    supplier = supplier_response.json()
    endpoint = f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/documents"

    invalid_file = client.post(endpoint, data={"document_type": "certificate"}, files={"file": ("spoofed.pdf", b"not-a-pdf", "application/pdf")})
    assert invalid_file.status_code == 415

    payload = b"%PDF-1.7\\nNOVA TEST"
    uploaded = client.post(endpoint, data={"document_type": "CERTIFICATE", "expires_on": "2027-12-31", "notes": "Supplier quality certificate"}, files={"file": ("quality-certificate.pdf", payload, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    assert document["document_type"] == "certificate"
    assert document["file_size"] == len(payload)
    assert len(document["sha256"]) == 64
    assert document["expires_on"] == "2027-12-31"
    assert document["is_active"] is True

    listed = client.get(endpoint)
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [document["id"]]
    download_url = endpoint + f"/{document['id']}/file"
    downloaded = client.get(download_url)
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["cache-control"] == "private, no-store"

    other_company = create_company(client)
    cross_tenant = client.get(f"/procurement/companies/{other_company['id']}/suppliers/{supplier['id']}/documents")
    assert cross_tenant.status_code == 404

    add_membership(active_user, company["id"], user_two.id, "accounts_manager")
    active_user["user"] = user_two
    forbidden_archive = client.post(download_url.replace("/file", "/deactivate"), json={})
    assert forbidden_archive.status_code == 403
    with active_user["session_factory"]() as db:
        membership = db.query(CompanyMembership).filter_by(company_id=company["id"], user_id=user_two.id).one()
        membership.role = "procurement_manager"
        db.commit()
    archived = client.post(download_url.replace("/file", "/deactivate"), json={})
    assert archived.status_code == 200, archived.text
    assert archived.json()["is_active"] is False
    assert archived.json()["deactivated_by"] == user_two.id
    assert archived.json()["deactivated_at"] is not None
    assert client.get(endpoint).json() == []
    assert client.get(download_url).status_code == 404


def test_supplier_evidence_document_download_detects_corrupted_file(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    supplier = create_supplier(client, company["id"]).json()
    endpoint = f"/procurement/companies/{company['id']}/suppliers/{supplier['id']}/documents"
    payload = b"%PDF-1.7\\nORIGINAL"
    uploaded = client.post(endpoint, data={"document_type": "bank_evidence"}, files={"file": ("bank-proof.pdf", payload, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    with active_user["session_factory"]() as db:
        stored = db.query(ProcurementSupplierDocument).filter_by(id=document["id"]).one()
        stored.file_data = b"%PDF-1.7\\nALTERED"
        db.commit()
    response = client.get(endpoint + f"/{document['id']}/file")
    assert response.status_code == 409

def test_purchase_request_approval_matrix_routes_sequentially_by_department_project_and_amount(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]

    user_three = User(
        phone="+971500000099",
        full_name="NOVA Requester",
        hashed_password="test-hash",
        role="client",
    )
    with active_user["session_factory"]() as db:
        db.add(user_three)
        db.commit()
        db.refresh(user_three)

    add_membership(active_user, company_id, user_two.id, "procurement_manager")
    add_membership(active_user, company_id, user_three.id, "procurement_manager")

    policy = client.post(
        f"/procurement/companies/{company_id}/purchase-approval-policies",
        json={
            "name": "Construction high-value approvals",
            "department": "Construction",
            "project_name": "Site Alpha",
            "currency": "AED",
            "min_amount": 1000,
            "max_amount": 10000,
            "approval_roles": ["procurement_manager", "company_admin"],
            "priority": 10,
        },
    )
    assert policy.status_code == 201, policy.text

    payload = purchase_request_payload("High-value project materials")
    payload["department"] = "Construction"
    payload["project_name"] = "Site Alpha"
    payload["items"][0]["quantity"] = 100

    active_user["user"] = user_three
    created = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=payload,
    )
    assert created.status_code == 201, created.text
    request_data = created.json()
    request_id = request_data["id"]
    assert request_data["status"] == "pending_approval"
    assert request_data["project_name"] == "Site Alpha"
    assert [step["status"] for step in request_data["approval_steps"]] == ["pending", "queued"]

    # The request creator cannot approve their own request.
    self_approval = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/approve",
        json={},
    )
    assert self_approval.status_code == 403

    # Stage one belongs to the procurement manager.
    active_user["user"] = user_two
    first_approval = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/approve",
        json={},
    )
    assert first_approval.status_code == 200, first_approval.text
    first_data = first_approval.json()
    assert first_data["status"] == "pending_approval"
    assert [step["status"] for step in first_data["approval_steps"]] == ["approved", "pending"]

    # The same role cannot skip the next company-administrator stage.
    wrong_stage = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/approve",
        json={},
    )
    assert wrong_stage.status_code == 403

    active_user["user"] = user_one
    final_approval = client.post(
        f"/procurement/companies/{company_id}/purchase-requests/{request_id}/approve",
        json={},
    )
    assert final_approval.status_code == 200, final_approval.text
    assert final_approval.json()["status"] == "approved"
    assert [step["status"] for step in final_approval.json()["approval_steps"]] == ["approved", "approved"]


def test_purchase_approval_policy_rejects_non_admin_configuration_and_unmatched_requests(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]
    add_membership(active_user, company_id, user_two.id, "procurement_manager")

    active_user["user"] = user_two
    forbidden = client.post(
        f"/procurement/companies/{company_id}/purchase-approval-policies",
        json={
            "name": "Unauthorized policy",
            "currency": "AED",
            "min_amount": 0,
            "approval_roles": ["company_admin"],
        },
    )
    assert forbidden.status_code == 403

    active_user["user"] = user_one
    created_policy = client.post(
        f"/procurement/companies/{company_id}/purchase-approval-policies",
        json={
            "name": "Only civil works",
            "department": "Civil",
            "currency": "AED",
            "min_amount": 0,
            "approval_roles": ["procurement_manager"],
        },
    )
    assert created_policy.status_code == 201, created_policy.text

    unmatched_payload = purchase_request_payload("Unmatched department")
    unmatched_payload["department"] = "Electrical"
    unmatched = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=unmatched_payload,
    )
    assert unmatched.status_code == 422

    no_independent_approver = client.post(
        f"/procurement/companies/{company_id}/purchase-approval-policies",
        json={
            "name": "Admin-only approval",
            "currency": "AED",
            "min_amount": 0,
            "approval_roles": ["company_admin"],
            "priority": 20,
        },
    )
    assert no_independent_approver.status_code == 201, no_independent_approver.text

    blocked_self_route = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json=purchase_request_payload("No independent administrator"),
    )
    assert blocked_self_route.status_code == 422


def test_supplier_evidence_documents_are_company_scoped_validated_and_archivable(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    supplier_response = create_supplier(client, company["id"])
    assert supplier_response.status_code == 201, supplier_response.text
    supplier_id = supplier_response.json()["id"]
    base = f"/procurement/companies/{company['id']}/suppliers/{supplier_id}/documents"

    payload = b"%PDF-1.7\nNOVA supplier evidence\n%%EOF"
    uploaded = client.post(
        base,
        data={
            "document_type": "bank_evidence",
            "expires_on": "2027-12-31",
            "notes": "Bank confirmation letter",
        },
        files={"file": ("../bank-confirmation.pdf", payload, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    assert document["original_filename"] == "bank-confirmation.pdf"
    assert document["document_type"] == "bank_evidence"
    assert document["file_size"] == len(payload)
    assert document["sha256"] == __import__("hashlib").sha256(payload).hexdigest()
    assert document["expires_on"] == "2027-12-31"
    assert "file_data" not in document

    listed = client.get(base)
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [document["id"]]

    downloaded = client.get(f"{base}/{document['id']}/file")
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    assert downloaded.headers["content-type"].startswith("application/pdf")

    wrong_signature = client.post(
        base,
        data={"document_type": "certificate"},
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
    )
    assert wrong_signature.status_code == 415

    invalid_type = client.post(
        base,
        data={"document_type": "other"},
        files={"file": ("file.txt", b"text", "text/plain")},
    )
    assert invalid_type.status_code == 415

    unsupported_document_type = client.post(
        base,
        data={"document_type": "unknown"},
        files={"file": ("unknown.pdf", payload, "application/pdf")},
    )
    assert unsupported_document_type.status_code == 422

    other_company = create_company(client)
    other_supplier = create_supplier(client, other_company["id"])
    other_docs = client.get(
        f"/procurement/companies/{other_company['id']}/suppliers/{other_supplier.json()['id']}/documents"
    )
    assert other_docs.status_code == 200
    assert other_docs.json() == []

    archived = client.post(f"{base}/{document['id']}/deactivate")
    assert archived.status_code == 200, archived.text
    assert archived.json()["is_active"] is False
    assert archived.json()["deactivated_by"] == user_one.id
    assert client.get(base).json() == []
    assert client.get(f"{base}/{document['id']}/file").status_code == 404



def test_procurement_user_can_list_active_projects_for_manual_purchase_orders(procurement_client):
    client, active_user, user_one, _ = procurement_client
    company = create_company(client)
    company_id = company["id"]

    project_response = client.post(
        f"/procurement/companies/{company_id}/projects",
        json={"name": "Purchasing Access Project", "status": "active"},
    )
    assert project_response.status_code == 201, project_response.text
    project = project_response.json()

    with active_user["session_factory"]() as db:
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == user_one.id,
            )
        )
        assert membership is not None
        membership.role = "procurement_user"
        db.commit()

    options_response = client.get(
        f"/procurement/companies/{company_id}/projects/purchase-order-options"
    )
    assert options_response.status_code == 200, options_response.text
    assert options_response.json() == [{
        "id": project["id"],
        "code": project["code"],
        "name": "Purchasing Access Project",
        "status": "active",
    }]

    regular_projects_response = client.get(
        f"/procurement/companies/{company_id}/projects"
    )
    assert regular_projects_response.status_code == 200
    assert regular_projects_response.json() == []


def test_project_team_member_can_submit_material_purchase_request(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company = create_company(client)
    company_id = company["id"]

    project_response = client.post(
        f"/procurement/companies/{company_id}/projects",
        json={"code": "SITE-001", "name": "Sharjah Warehouse", "status": "active"},
    )
    assert project_response.status_code == 201, project_response.text
    project = project_response.json()

    employee_membership_id = add_membership(
        active_user, company_id, user_two.id, "requester"
    )
    assignment_response = client.post(
        f"/procurement/companies/{company_id}/projects/{project['id']}/members",
        json={
            "membership_id": employee_membership_id,
            "project_role": "project_engineer",
        },
    )
    assert assignment_response.status_code == 201, assignment_response.text

    active_user["user"] = user_two
    request_response = client.post(
        f"/procurement/companies/{company_id}/purchase-requests",
        json={
            **purchase_request_payload("Materials for Sharjah Warehouse"),
            "project_id": project["id"],
        },
    )
    assert request_response.status_code == 201, request_response.text
    assert request_response.json()["project_id"] == project["id"]
    assert request_response.json()["project_name"] == "Sharjah Warehouse"

    cost_response = client.get(
        f"/procurement/companies/{company_id}/projects/{project['id']}/cost-summary"
    )
    assert cost_response.status_code == 200, cost_response.text
    assert cost_response.json()["committed_purchase_orders"] == []
    assert cost_response.json()["received_merchandise_value"] == []


def test_project_membership_rejects_cross_company_employee(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_one = create_company(client)
    company_two = create_company(client)

    project_response = client.post(
        f"/procurement/companies/{company_one['id']}/projects",
        json={"name": "Company One Project", "status": "planned"},
    )
    assert project_response.status_code == 201, project_response.text

    foreign_membership_id = add_membership(
        active_user, company_two["id"], user_two.id, "requester"
    )
    response = client.post(
        f"/procurement/companies/{company_one['id']}/projects/{project_response.json()['id']}/members",
        json={"membership_id": foreign_membership_id, "project_role": "project_engineer"},
    )
    assert response.status_code == 404


def test_purchase_request_cannot_reference_another_company_project(procurement_client):
    client, active_user, user_one, user_two = procurement_client
    company_one = create_company(client)
    company_two = create_company(client)

    project_response = client.post(
        f"/procurement/companies/{company_one['id']}/projects",
        json={"name": "Private Project", "status": "active"},
    )
    assert project_response.status_code == 201, project_response.text

    response = client.post(
        f"/procurement/companies/{company_two['id']}/purchase-requests",
        json={
            **purchase_request_payload("Cross-company attempt"),
            "project_id": project_response.json()["id"],
        },
    )
    assert response.status_code == 404
