"""H3: cross-company email-sender impersonation via shared Brevo account."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement import email_senders
from app.procurement.models import Company, CompanyMembership, EmailSenderProfile
from app.security import get_current_user


@pytest.fixture
def sender_client(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with TestingSession() as db:
        admin_a = User(email="admin-a@example.com", full_name="Admin A",
                       hashed_password="x", role="client")
        member_a = User(email="member-a@example.com", full_name="Member A",
                        hashed_password="x", role="client")
        admin_b = User(email="admin-b@example.com", full_name="Admin B",
                       hashed_password="x", role="client")
        company_a = Company(name="Company A")
        company_b = Company(name="Company B")
        db.add_all([admin_a, member_a, admin_b, company_a, company_b])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company_a.id, user_id=admin_a.id,
                              role="company_admin", is_active=True),
            CompanyMembership(company_id=company_a.id, user_id=member_a.id,
                              role="procurement_user", is_active=True),
            CompanyMembership(company_id=company_b.id, user_id=admin_b.id,
                              role="company_admin", is_active=True),
        ])
        db.commit()
        ids = {"a": company_a.id, "b": company_b.id}

    active = {"user": admin_a, "session_factory": TestingSession, "ids": ids,
              "users": {"admin_a": admin_a, "member_a": member_a, "admin_b": admin_b}}

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: active["user"]

    # Provider already knows the address and reports it active, as if
    # another tenant (or the platform) verified it earlier.
    calls = []

    def fake_brevo(method, payload=None):
        calls.append((method, payload))
        if method == "GET":
            return {"senders": [{"id": 7, "email": "shared@example.com", "active": True}]}
        return {"id": 8}

    monkeypatch.setattr(email_senders, "_brevo", fake_brevo)
    active["brevo_calls"] = calls

    client = TestClient(app)
    try:
        yield client, active
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def _create(client, company_id, email="shared@example.com"):
    return client.post(
        f"/procurement/companies/{company_id}/email-senders",
        json={"email": email, "sender_name": "Shared Sender"},
    )


def _add_profile(active, company_key, email="shared@example.com",
                 status="verified", is_active=False):
    with active["session_factory"]() as db:
        profile = EmailSenderProfile(
            company_id=active["ids"][company_key], email=email,
            sender_name="Existing", verification_status=status,
            is_active=is_active, is_default=False,
        )
        db.add(profile)
        db.commit()
        return profile.id


def test_provider_active_sender_is_created_pending_not_verified(sender_client):
    client, active = sender_client
    response = _create(client, active["ids"]["a"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["verification_status"] == "pending"
    assert body["is_active"] is False

    # First company to claim can still complete the per-company verify flow.
    verify = client.post(
        f"/procurement/companies/{active['ids']['a']}/email-senders/{body['id']}/verify"
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()["verification_status"] == "verified"


def test_create_rejected_when_other_company_already_verified(sender_client):
    client, active = sender_client
    _add_profile(active, "b", status="verified", is_active=True)
    active["user"] = active["users"]["admin_a"]

    response = _create(client, active["ids"]["a"])
    assert response.status_code == 409, response.text
    # Rejected before touching the provider or creating a profile.
    assert active["brevo_calls"] == []
    with active["session_factory"]() as db:
        rows = db.scalars(select(EmailSenderProfile).where(
            EmailSenderProfile.company_id == active["ids"]["a"])).all()
    assert rows == []


def test_verify_rejected_when_other_company_won_the_claim(sender_client):
    client, active = sender_client
    _add_profile(active, "b", status="verified", is_active=False)
    pending_id = _add_profile(active, "a", status="pending")

    response = client.post(
        f"/procurement/companies/{active['ids']['a']}/email-senders/{pending_id}/verify"
    )
    assert response.status_code == 409, response.text
    with active["session_factory"]() as db:
        profile = db.get(EmailSenderProfile, pending_id)
        assert profile.verification_status == "pending"
        assert profile.is_active is False


def test_activate_rejected_for_legacy_duplicate_claim(sender_client):
    client, active = sender_client
    _add_profile(active, "b", status="verified", is_active=True)
    mine = _add_profile(active, "a", status="verified", is_active=False)

    response = client.patch(
        f"/procurement/companies/{active['ids']['a']}/email-senders/{mine}",
        json={"is_active": True},
    )
    assert response.status_code == 409, response.text


def test_ordinary_member_cannot_list_or_read_audit(sender_client):
    client, active = sender_client
    active["user"] = active["users"]["member_a"]
    company_id = active["ids"]["a"]

    assert client.get(f"/procurement/companies/{company_id}/email-senders").status_code == 403
    assert client.get(f"/procurement/companies/{company_id}/email-sender-audit").status_code == 403


def test_list_does_not_auto_create_platform_sender(sender_client, monkeypatch):
    client, active = sender_client
    monkeypatch.setattr(email_senders.settings, "smtp_from_email", "platform@example.com")
    monkeypatch.setattr(email_senders.settings, "smtp_from_name", "Platform")

    response = client.get(f"/procurement/companies/{active['ids']['a']}/email-senders")
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    with active["session_factory"]() as db:
        assert db.scalars(select(EmailSenderProfile)).all() == []
