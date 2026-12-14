import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import company_registration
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
