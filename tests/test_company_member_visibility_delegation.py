import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.config import settings
from app.models import User
from app.procurement.members import router as members_router
from app.procurement.models import Company, CompanyMembership
from app.procurement.router import require_company_module_access, require_membership, list_companies
from app.security import get_current_user


module_probe_router = APIRouter(
    prefix="/probe/companies/{company_id}/accounts",
    dependencies=[Depends(require_company_module_access("accounts"))],
)


@module_probe_router.get("")
def read_module_probe(company_id, db=Depends(get_db), user=Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin",))
    return {"read": True}


@module_probe_router.post("")
def write_module_probe(company_id, db=Depends(get_db), user=Depends(get_current_user)):
    require_membership(company_id, db, user, allowed_roles=("company_admin",))
    return {"write": True}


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
        company = Company(name="Delegation Test Company", owner_user_id=actor.id, is_active=True)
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
    application.add_api_route("/procurement/companies", list_companies, methods=["GET"])
    application.include_router(members_router)
    module_test_router = APIRouter()

    @module_test_router.get("/module-test/{company_id}", dependencies=[Depends(require_company_module_access("inventory"))])
    def module_test_read(company_id: str):
        return {"ok": True, "mode": "read"}

    @module_test_router.post("/module-test/{company_id}", dependencies=[Depends(require_company_module_access("inventory"))])
    def module_test_write(company_id: str):
        return {"ok": True, "mode": "write"}

    application.include_router(module_test_router)
    application.include_router(module_probe_router)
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
    assert response.json()["visible_modules"] == []
    assert response.json()["editable_modules"] == []
    assert response.json()["can_manage_member_modules"] is False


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
    directory = client.get(f"/procurement/companies/{company_id}/members")
    assert directory.status_code == 200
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

    read_only_assignment = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/module-access",
        json={"visible_modules": ["banking"], "editable_modules": []},
    )
    assert read_only_assignment.status_code == 403


def test_limited_admin_without_delegation_cannot_access_employee_management(member_client):
    client, engine, actor_state, company_id, delegated_id, _employee_id = member_client
    actor_state["user"] = load_user(engine, delegated_id)

    response = client.get(f"/procurement/companies/{company_id}/members")
    assert response.status_code == 403


def test_limited_admin_cannot_grant_module_assignment_delegation(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    delegated_membership_id = next_membership_id(engine, company_id, delegated_id)
    actor_state["user"] = load_user(engine, delegated_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-admin-delegation",
        json={"can_manage_member_modules": True},
    )

    assert response.status_code == 403


def set_member_module_access(engine, company_id, user_id, visible, editable):
    with Session(engine) as db:
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == user_id,
            )
        )
        membership.visible_modules = visible
        membership.editable_modules = editable
        db.commit()


def test_module_api_enforces_read_only_and_editable_access(member_client):
    client, engine, actor_state, company_id, _delegated_id, employee_id = member_client
    set_member_module_access(engine, company_id, employee_id, ["accounts"], [])
    actor_state["user"] = load_user(engine, employee_id)

    read_response = client.get(f"/probe/companies/{company_id}/accounts")
    write_response = client.post(f"/probe/companies/{company_id}/accounts")
    assert read_response.status_code == 200
    assert write_response.status_code == 403

    set_member_module_access(engine, company_id, employee_id, ["accounts"], ["accounts"])
    editable_response = client.post(f"/probe/companies/{company_id}/accounts")
    assert editable_response.status_code == 200


def test_unassigned_module_is_denied_and_limited_admin_is_read_only_by_default(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    set_member_module_access(engine, company_id, employee_id, [], [])
    actor_state["user"] = load_user(engine, employee_id)
    hidden_response = client.get(f"/probe/companies/{company_id}/accounts")
    assert hidden_response.status_code == 403

    actor_state["user"] = load_user(engine, delegated_id)
    delegated_read = client.get(f"/probe/companies/{company_id}/accounts")
    delegated_write = client.post(f"/probe/companies/{company_id}/accounts")
    assert delegated_read.status_code == 403
    assert delegated_write.status_code == 403

    # Legacy NULL scopes must not silently grant delegated admins broad access.
    set_member_module_access(engine, company_id, delegated_id, None, None)
    legacy_null_read = client.get(f"/probe/companies/{company_id}/accounts")
    assert legacy_null_read.status_code == 403


def test_module_guard_enforces_read_only_and_multi_module_access(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    employee_membership_id = next_membership_id(engine, company_id, employee_id)
    with Session(engine) as db:
        membership = db.get(CompanyMembership, employee_membership_id)
        membership.visible_modules = ["accounts", "inventory"]
        membership.editable_modules = ["inventory"]
        db.commit()

    actor_state["user"] = load_user(engine, employee_id)
    readable = client.get(f"/module-test/{company_id}")
    assert readable.status_code == 200

    inventory_write = client.post(f"/module-test/{company_id}")
    assert inventory_write.status_code == 200


def test_limited_admin_visibility_is_limited_to_explicitly_assigned_modules(member_client):
    client, engine, actor_state, company_id, delegated_id, _employee_id = member_client
    with Session(engine) as db:
        membership = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == delegated_id,
        ))
        membership.visible_modules = ["inventory"]
        membership.editable_modules = []
        db.commit()

    actor_state["user"] = load_user(engine, delegated_id)
    inventory_read = client.get(f"/module-test/{company_id}")
    accounts_read = client.get(f"/probe/companies/{company_id}/accounts")
    accounts_write = client.post(f"/probe/companies/{company_id}/accounts")
    assert inventory_read.status_code == 200
    assert accounts_read.status_code == 403
    assert accounts_write.status_code == 403


def test_downgrading_limited_admin_revokes_delegated_module_scope(member_client):
    client, engine, _actor_state, company_id, delegated_id, _employee_id = member_client
    delegated_membership_id = next_membership_id(engine, company_id, delegated_id)

    delegation = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-admin-delegation",
        json={"can_manage_member_modules": True},
    )
    assert delegation.status_code == 200

    scope = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-access",
        json={"visible_modules": ["inventory", "accounts"], "editable_modules": ["inventory"]},
    )
    assert scope.status_code == 200

    downgraded = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/role",
        json={"role": "viewer"},
    )
    assert downgraded.status_code == 200
    assert downgraded.json()["visible_modules"] == []
    assert downgraded.json()["editable_modules"] == []
    assert downgraded.json()["can_manage_member_modules"] is False


def test_only_company_creator_can_act_as_primary_company_admin(member_client):
    client, engine, actor_state, company_id, _delegated_id, _employee_id = member_client
    secondary = User(
        id=7004,
        email="secondary-admin@example.test",
        full_name="Secondary Admin",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    with Session(engine) as db:
        db.add(secondary)
        db.add(CompanyMembership(
            company_id=company_id,
            user_id=secondary.id,
            role="company_admin",
            is_active=True,
        ))
        db.commit()

    actor_state["user"] = load_user(engine, 7004)
    response = client.get(f"/procurement/companies/{company_id}/members")
    assert response.status_code == 403


def test_platform_owner_cannot_access_tenant_even_with_membership(member_client, monkeypatch):
    client, engine, actor_state, company_id, _delegated_id, _employee_id = member_client
    owner = load_user(engine, 7001)
    monkeypatch.setattr(settings, "nova_platform_owner_email", owner.email)
    actor_state["user"] = owner

    company_list = list_companies(db=None, user=owner)
    tenant_read = client.get(f"/probe/companies/{company_id}/accounts")

    assert company_list == []
    assert tenant_read.status_code == 403


def test_limited_admin_without_delegation_cannot_deactivate_employee(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    employee_membership_id = next_membership_id(engine, company_id, employee_id)
    actor_state["user"] = load_user(engine, delegated_id)

    response = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/deactivate"
    )

    assert response.status_code == 403


def test_limited_admin_with_department_delegation_cannot_deactivate_staff(member_client):
    client, engine, actor_state, company_id, delegated_id, employee_id = member_client
    delegated_membership_id = next_membership_id(engine, company_id, delegated_id)
    employee_membership_id = next_membership_id(engine, company_id, employee_id)

    delegated = client.patch(
        f"/procurement/companies/{company_id}/members/{delegated_membership_id}/module-admin-delegation",
        json={"can_manage_member_modules": True},
    )
    assert delegated.status_code == 200

    actor_state["user"] = load_user(engine, delegated_id)
    response = client.patch(
        f"/procurement/companies/{company_id}/members/{employee_membership_id}/deactivate"
    )
    assert response.status_code == 403
