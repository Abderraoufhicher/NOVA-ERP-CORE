import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.members import router as members_router
from app.procurement.models import Company, CompanyMembership
from app.security import get_current_user


@pytest.fixture
def member_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    actor = User(
        id=7001,
        email="company-admin@example.test",
        full_name="Company Admin",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    delegated = User(
        id=7002,
        email="delegated@example.test",
        full_name="Delegated Admin",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    employee = User(
        id=7003,
        email="employee@example.test",
        full_name="Employee",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    with Session(engine) as db:
        db.add_all([actor, delegated, employee])
        company = Company(name="Delegation Test Company", is_active=True)
        db.add(company)
        db.flush()
        db.add_all([
            CompanyMembership(
                company_id=company.id,
                user_id=actor.id,
                role="company_admin",
                is_active=True,
            ),
            CompanyMembership(
                company_id=company.id,
                user_id=delegated.id,
                role="company_admin_limited",
                is_active=True,
            ),
            CompanyMembership(
                company_id=company.id,
                user_id=employee.id,
                role="viewer",
                is_active=True,
            ),
        ])
        db.commit()
        company_id = company.id

    actor_state = {"user": load_user(engine, 7001)}
    application = FastAPI()
    application.include_router(members_router)
    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_current_user] = lambda: actor_state["user"]

    delegated_id = 7002
    employee_id = 7003
    with TestClient(application) as client:
        yield client, engine, actor_state, company_id, delegated_id, employee_id

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_company_admin_can_delegate_full_company_module_visibility(member_client):
    client, engine, _actor_state, company_id, _delegated_id, employee_id = member_client

    response = client.patch(
        f"/procurement/companies/{company_id}/members/"
        f"{next_membership_id(engine, company_id, employee_id)}/role",
        json={"role": "company_admin_limited"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "company_admin_limited"


def test_delegated_admin_cannot_grant_full_visibility_or_promote_company_admin(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    actor_state["user"] = load_user(engine, delegated_id)
    employee_membership_id = next_membership_id(engine, company_id, employee_id)

    delegated_grant = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/role",
        json={"role": "company_admin_limited"},
    )
    assert delegated_grant.status_code == 403

    promotion = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/role",
        json={"role": "company_admin"},
    )
    assert promotion.status_code == 403


def test_company_admin_cannot_promote_another_member_to_original_admin_role(member_client):
    client, engine, _actor_state, company_id, _delegated_id, employee_id = member_client
    employee_membership_id = next_membership_id(engine, company_id, employee_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/role",
        json={"role": "company_admin"},
    )

    assert response.status_code == 403


def next_membership_id(engine, company_id, user_id):
    with Session(engine) as db:
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == user_id,
            )
        )
        return membership.id


def load_user(engine, user_id):
    with Session(engine) as db:
        return db.get(User, user_id)


def test_company_admin_can_assign_employee_multiple_modules_and_read_only_scope(member_client):
    client, engine, _actor_state, company_id, _delegated_id, employee_id = member_client
    membership_id = next_membership_id(engine, company_id, employee_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{membership_id}/module-access",
        json={
            "visible_modules": ["accounts", "inventory", "procurement"],
            "editable_modules": ["procurement"],
        },
    )

    assert response.status_code == 200
    assert response.json()["visible_modules"] == ["accounts", "inventory", "procurement"]
    assert response.json()["editable_modules"] == ["procurement"]


def test_module_access_rejects_edit_permission_without_visibility(member_client):
    client, engine, _actor_state, company_id, _delegated_id, employee_id = member_client
    membership_id = next_membership_id(engine, company_id, employee_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{membership_id}/module-access",
        json={
            "visible_modules": ["inventory"],
            "editable_modules": ["accounts"],
        },
    )

    assert response.status_code == 422


def test_limited_admin_can_assign_only_modules_delegated_by_primary_admin(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    delegated_membership_id = next_membership_id(engine, company_id, delegated_id)
    employee_membership_id = next_membership_id(engine, company_id, employee_id)

    actor_state["user"] = load_user(engine, delegated_id)
    denied = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/module-access",
        json={"visible_modules": ["inventory"], "editable_modules": []},
    )
    assert denied.status_code == 403

    actor_state["user"] = load_user(engine, 7001)
    granted = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-admin-delegation",
        json={"can_manage_member_modules": True},
    )
    assert granted.status_code == 200
    scope = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-access",
        json={"visible_modules": ["inventory", "accounts"], "editable_modules": ["inventory", "accounts"]},
    )
    assert scope.status_code == 200

    actor_state["user"] = load_user(engine, delegated_id)
    assigned = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/module-access",
        json={"visible_modules": ["inventory", "accounts"], "editable_modules": ["inventory"]},
    )
    assert assigned.status_code == 200
    assert assigned.json()["visible_modules"] == ["inventory", "accounts"]
    assert assigned.json()["editable_modules"] == ["inventory"]

    escalation = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/module-access",
        json={"visible_modules": ["banking"], "editable_modules": ["banking"]},
    )
    assert escalation.status_code == 403


def test_limited_admin_cannot_grant_module_assignment_delegation(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    delegated_membership_id = next_membership_id(engine, company_id, delegated_id)
    actor_state["user"] = load_user(engine, delegated_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-admin-delegation",
        json={"can_manage_member_modules": True},
    )

    assert response.status_code == 403
