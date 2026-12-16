import pytest
from pydantic import ValidationError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement import members
from app.procurement.member_schemas import MembershipRoleUpdate
from app.procurement.award_models import MembershipPermissionAudit
from app.procurement.models import Company, CompanyMembership


def _client_for_role(actor_role):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    actor = User(
        id=81001,
        email="owner@tenant.example",
        full_name="Company Owner",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    employee = User(
        id=81002,
        email="delegate@tenant.example",
        full_name="Delegated Employee",
        hashed_password="unused",
        role="client",
        email_verified=True,
    )
    company = Company(name="Delegation Test Company")
    with Session(engine, expire_on_commit=False) as db:
        db.add_all([actor, employee, company])
        db.flush()
        db.add(CompanyMembership(
            company_id=company.id,
            user_id=actor.id,
            role=actor_role,
            is_active=True,
        ))
        db.commit()
        company_id = company.id

    application = FastAPI()
    application.include_router(members.router)

    def override_get_db():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[members.get_current_user] = lambda: actor
    return TestClient(application), engine, company_id, employee.id


def test_company_admin_can_delegate_all_company_module_visibility():
    client, engine, company_id, employee_id = _client_for_role("company_admin")
    try:
        response = client.post(
            f"/procurement/companies/{company_id}/members/invite",
            json={
                "email": "delegate@tenant.example",
                "role": "company_full_viewer",
            },
        )
        assert response.status_code == 201
        assert response.json()["membership"]["role"] == "company_full_viewer"

        with Session(engine) as db:
            membership = db.scalar(select(CompanyMembership).where(
                CompanyMembership.company_id == company_id,
                CompanyMembership.user_id == employee_id,
            ))
            assert membership is not None
            assert membership.role == "company_full_viewer"
    finally:
        client.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_procurement_manager_cannot_delegate_all_company_module_visibility():
    client, engine, company_id, _ = _client_for_role("procurement_manager")
    try:
        response = client.post(
            f"/procurement/companies/{company_id}/members/invite",
            json={
                "email": "delegate@tenant.example",
                "role": "company_full_viewer",
            },
        )
        assert response.status_code == 403
    finally:
        client.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_company_admin_role_change_records_full_view_delegation_audit():
    client, engine, company_id, employee_id = _client_for_role("company_admin")
    try:
        with Session(engine) as db:
            employee_membership = CompanyMembership(
                company_id=company_id,
                user_id=employee_id,
                role="viewer",
                is_active=True,
            )
            db.add(employee_membership)
            db.commit()
            membership_id = employee_membership.id

        response = client.patch(
            f"/procurement/companies/{company_id}/members/{membership_id}/role",
            json={"role": "company_full_viewer"},
        )
        assert response.status_code == 200
        assert response.json()["role"] == "company_full_viewer"

        with Session(engine) as db:
            audit = db.scalar(select(MembershipPermissionAudit).where(
                MembershipPermissionAudit.company_id == company_id,
                MembershipPermissionAudit.membership_id == membership_id,
                MembershipPermissionAudit.action == "company_full_view_granted",
            ))
            assert audit is not None
            assert audit.before_state["role"] == "viewer"
            assert audit.after_state["role"] == "company_full_viewer"
    finally:
        client.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_company_owner_role_cannot_be_granted_through_membership_updates():
    with pytest.raises(ValidationError):
        MembershipRoleUpdate(role="company_admin")


def test_full_viewer_cannot_manage_company_members():
    client, engine, company_id, _ = _client_for_role("company_full_viewer")
    try:
        response = client.get(f"/procurement/companies/{company_id}/members")
        assert response.status_code == 403
    finally:
        client.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
