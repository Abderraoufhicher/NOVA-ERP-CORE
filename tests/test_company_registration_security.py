import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import company_registration, platform_admin
from app.company_registration import router
from app.config import settings
from app.db import Base, get_db
from app.models import AuthActionToken, User
from app.procurement.models import (
    AgentInstructionProfile,
    Company,
    CompanyMembership,
)


@pytest.fixture
def registration_client(monkeypatch):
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
    application.include_router(router)
    application.include_router(platform_admin.router)
    owner_user = User(id=999, email="platform-owner@example.com", full_name="NOVA Owner", hashed_password="unused", role="owner")
    application.dependency_overrides[platform_admin.get_current_user] = lambda: owner_user
    application.dependency_overrides[get_db] = override_get_db

    sent_emails = []
    monkeypatch.setattr(company_registration, "send_email", lambda **kwargs: sent_emails.append(kwargs))
    monkeypatch.setattr(settings, "nova_platform_owner_email", "platform-owner@example.com")
    monkeypatch.setattr(settings, "frontend_base_url", "https://nova.example.com")

    with TestClient(application) as client:
        yield client, engine, sent_emails

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_pending_registration_defers_tenant_profiles_until_owner_approval(
    registration_client,
):
    client, engine, sent_emails = registration_client

    submitted = client.post(
        "/auth/company-registration-requests",
        json={
            "company_name": "Pending Tenant Ltd",
            "legal_name": "Pending Tenant Legal Ltd",
            "country": "AE",
            "currency": "AED",
            "full_name": "Pending Applicant",
            "email": "pending-applicant@example.com",
            "phone": "+971500000123",
            "password": "StrongPass123!",
        },
    )
    assert submitted.status_code == 202
    assert len(sent_emails) == 1

    approval_link = re.search(
        r"company_approval_token=([^\s]+)",
        sent_emails[0]["text_body"],
    )
    assert approval_link is not None
    raw_token = approval_link.group(1)

    with Session(engine) as db:
        company = db.scalar(select(Company).where(Company.name == "Pending Tenant Ltd"))
        applicant = db.scalar(select(User).where(User.email == "pending-applicant@example.com"))
        assert company is not None and company.is_active is False
        assert applicant is not None
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company.id,
                CompanyMembership.user_id == applicant.id,
            )
        )
        assert membership is not None and membership.is_active is False
        assert db.scalars(
            select(AgentInstructionProfile).where(
                AgentInstructionProfile.company_id == company.id
            )
        ).all() == []

    approved = client.post(
        "/auth/company-registration-approval",
        json={"token": raw_token},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert len(sent_emails) == 2

    with Session(engine) as db:
        company = db.scalar(select(Company).where(Company.name == "Pending Tenant Ltd"))
        membership = db.scalar(
            select(CompanyMembership).where(
                CompanyMembership.company_id == company.id,
            )
        )
        profiles = db.scalars(
            select(AgentInstructionProfile).where(
                AgentInstructionProfile.company_id == company.id
            )
        ).all()
        tokens = db.scalars(
            select(AuthActionToken).where(AuthActionToken.user_id == membership.user_id)
        ).all()

        assert company.is_active is True
        assert membership.is_active is True
        assert len(profiles) == 6
        assert {profile.agent_key for profile in profiles} == {
            "procurement_manager",
            "quotation_analysis",
            "negotiation",
            "purchase_orders",
            "supplier_follow_up",
            "inventory_demand_forecasting",
        }
        assert any(token.purpose == "email_verification" for token in tokens)

    replay = client.post(
        "/auth/company-registration-approval",
        json={"token": raw_token},
    )
    assert replay.status_code == 400


def test_company_approval_tokens_are_bound_to_their_company_and_isolated(
    registration_client,
):
    client, engine, sent_emails = registration_client

    with Session(engine) as db:
        applicant = User(
            email="multi-company-applicant@example.com",
            full_name="Multi Company Applicant",
            hashed_password="unused",
            role="client",
            email_verified=False,
        )
        company_a = Company(name="Bound Company A", is_active=False)
        company_b = Company(name="Bound Company B", is_active=False)
        db.add_all([applicant, company_a, company_b])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company_a.id, user_id=applicant.id, role="company_admin", is_active=False),
            CompanyMembership(company_id=company_b.id, user_id=applicant.id, role="company_admin", is_active=False),
        ])
        from app.auth_tokens import create_action_token
        token_a = create_action_token(
            db, applicant.id, "company_approval", 7 * 24 * 60, company_id=company_a.id
        )
        token_b = create_action_token(
            db, applicant.id, "company_approval", 7 * 24 * 60, company_id=company_b.id
        )
        db.commit()
        company_a_id, company_b_id = company_a.id, company_b.id

    approved_a = client.post("/auth/company-registration-approval", json={"token": token_a})
    assert approved_a.status_code == 200
    assert approved_a.json()["status"] == "approved"

    with Session(engine) as db:
        company_a = db.get(Company, company_a_id)
        company_b = db.get(Company, company_b_id)
        membership_b = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_b_id
        ))
        tokens = db.scalars(select(AuthActionToken).where(
            AuthActionToken.purpose == "company_approval"
        )).all()
        assert company_a.is_active is True
        assert company_b.is_active is False
        assert membership_b.is_active is False
        assert next(token for token in tokens if token.company_id == company_b_id).used_at is None

    approved_b = client.post("/auth/company-registration-approval", json={"token": token_b})
    assert approved_b.status_code == 200
    assert approved_b.json()["status"] == "approved"

    with Session(engine) as db:
        assert db.get(Company, company_b_id).is_active is True


def test_owner_decision_invalidates_only_the_selected_company_token(
    registration_client,
):
    client, engine, sent_emails = registration_client

    with Session(engine) as db:
        applicant = User(
            email="owner-decision-applicant@example.com",
            full_name="Owner Decision Applicant",
            hashed_password="unused",
            role="client",
            email_verified=False,
        )
        company_a = Company(name="Owner Decision A", is_active=False)
        company_b = Company(name="Owner Decision B", is_active=False)
        db.add_all([applicant, company_a, company_b])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company_a.id, user_id=applicant.id, role="company_admin", is_active=False),
            CompanyMembership(company_id=company_b.id, user_id=applicant.id, role="company_admin", is_active=False),
        ])
        from app.auth_tokens import create_action_token
        token_a = create_action_token(
            db, applicant.id, "company_approval", 7 * 24 * 60, company_id=company_a.id
        )
        token_b = create_action_token(
            db, applicant.id, "company_approval", 7 * 24 * 60, company_id=company_b.id
        )
        db.commit()
        company_a_id, company_b_id = company_a.id, company_b.id

    decision = client.post(
        f"/platform-admin/company-registration-requests/{company_a_id}/decision",
        json={"decision": "reject", "reason": "Not eligible"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "rejected"

    from app.auth_tokens import hash_action_token
    with Session(engine) as db:
        token_a_row = db.scalar(select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_action_token(token_a)
        ))
        token_b_row = db.scalar(select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_action_token(token_b)
        ))
        assert token_a_row.used_at is not None
        assert token_b_row.used_at is None
        assert db.get(Company, company_a_id).is_active is False
        assert db.get(Company, company_b_id).is_active is False

    approved_b = client.post("/auth/company-registration-approval", json={"token": token_b})
    assert approved_b.status_code == 200
    assert approved_b.json()["status"] == "approved"


def test_owner_queue_keeps_pending_requests_visible_after_approval_token_expires(
    registration_client,
):
    client, engine, sent_emails = registration_client

    with Session(engine) as db:
        applicant = User(
            email="expired-link-applicant@example.com",
            full_name="Expired Link Applicant",
            hashed_password="unused",
            role="client",
            email_verified=False,
        )
        company = Company(name="Expired Link Pending Company", is_active=False)
        db.add_all([applicant, company])
        db.flush()
        db.add(CompanyMembership(
            company_id=company.id,
            user_id=applicant.id,
            role="company_admin",
            is_active=False,
        ))
        from app.auth_tokens import create_action_token
        create_action_token(
            db,
            applicant.id,
            "company_approval",
            7 * 24 * 60,
            company_id=company.id,
        )
        token_row = db.scalar(select(AuthActionToken).where(
            AuthActionToken.user_id == applicant.id,
            AuthActionToken.purpose == "company_approval",
        ))
        from datetime import datetime, timedelta, timezone
        token_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        company_id = company.id

    response = client.get("/platform-admin/company-registration-requests")
    assert response.status_code == 200
    assert any(item["company_id"] == company_id for item in response.json())
