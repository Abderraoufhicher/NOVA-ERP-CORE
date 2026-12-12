"""Pre-production closure: login gate exemptions.

Owner / valid pending invitee / delegated platform admin must be able
to sign in even without an active company membership, without gaining
any company-data access before invite acceptance. Applicants to
unapproved companies, deactivated-only members, and expired invitees
stay blocked.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pyotp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.models import User
from app.security import hash_password

PASSWORD = "correct-horse-battery"
OWNER_EMAIL = "owner@example.com"
INVITE_TOKEN = "invite-token-for-tests-0123456789"
EXPIRED_TOKEN = "expired-token-for-tests-0123456789"


def _hash(token):
    return sha256(token.encode("utf-8")).hexdigest()


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(settings, "require_mfa_for_privileged_roles", True)
    monkeypatch.setattr(settings, "nova_platform_owner_email", OWNER_EMAIL)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app.auth_2fa import router as auth_2fa_router
    from app.auth_router import router as auth_router
    from app.platform_admin import router as platform_admin_router
    from app.platform_admin_models import PlatformAdminGrant
    from app.procurement.members import router as members_router
    from app.procurement.models import Company, CompanyMembership
    from app.procurement.router import router as procurement_router

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(auth_router)
    application.include_router(auth_2fa_router)
    application.include_router(platform_admin_router)
    application.include_router(members_router)
    application.include_router(procurement_router)
    application.dependency_overrides[get_db] = override_get_db

    ids = {}
    with Session(engine) as db:
        company_a = Company(name="Company A", is_active=True)
        company_b = Company(name="Company B", is_active=True)
        company_pending = Company(name="Pending Co", is_active=False)
        db.add_all([company_a, company_b, company_pending])
        db.flush()
        ids["a"] = company_a.id
        ids["b"] = company_b.id
        ids["pending_company"] = company_pending.id

        def make_user(email):
            user = User(
                email=email, email_verified=True, full_name=email,
                hashed_password=hash_password(PASSWORD), role="client",
            )
            db.add(user)
            db.flush()
            ids[email.split("@")[0]] = user.id
            return user

        def membership(user, company, role="requester", is_active=False,
                       invite_status="accepted", token=None, expires=None):
            db.add(CompanyMembership(
                company_id=company.id, user_id=user.id, role=role,
                is_active=is_active, invite_status=invite_status,
                invite_token_hash=_hash(token) if token else None,
                invite_expires_at=expires,
            ))

        owner = make_user(OWNER_EMAIL)  # no membership at all
        admin = make_user("admin@example.com")
        membership(admin, company_a, role="company_admin", is_active=True)

        invitee = make_user("invitee@example.com")
        membership(
            invitee, company_a, invite_status="pending", token=INVITE_TOKEN,
            expires=datetime.now(timezone.utc) + timedelta(days=7),
        )

        expired = make_user("expired@example.com")
        membership(
            expired, company_a, invite_status="pending", token=EXPIRED_TOKEN,
            expires=datetime.now(timezone.utc) - timedelta(days=1),
        )

        applicant = make_user("applicant@example.com")
        membership(applicant, company_pending, role="company_admin",
                   is_active=True)

        deactivated = make_user("deactivated@example.com")
        membership(deactivated, company_a, is_active=False)

        delegate = make_user("delegate@example.com")
        membership(delegate, company_a, is_active=False)
        db.add(PlatformAdminGrant(
            user_id=delegate.id, scopes=["users_read"], is_active=True,
            granted_by_user_id=owner.id,
        ))

        other = make_user("other@example.com")
        membership(other, company_b, is_active=True)
        db.commit()

    with TestClient(application) as client:
        yield client, engine, ids

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def login(client, email, password=PASSWORD):
    return client.post(
        "/auth/login", data={"username": email, "password": password}
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def enroll_owner(client):
    """Login as owner and complete forced MFA enrollment; return headers."""
    body = login(client, OWNER_EMAIL).json()
    assert body["mfa_required"] is True
    assert body["enrollment_required"] is True
    assert "access_token" not in body
    challenge = bearer(body["challenge_token"])
    setup = client.post("/auth/2fa/setup", headers=challenge)
    assert setup.status_code == 200, setup.text
    verify = client.post(
        "/auth/2fa/setup/verify",
        json={"code": pyotp.TOTP(setup.json()["secret"]).now()},
        headers=challenge,
    )
    assert verify.status_code == 200, verify.text
    return bearer(verify.json()["access_token"])


def test_owner_without_membership_logs_in_with_mfa_enrollment(ctx):
    client, _engine, _ids = ctx
    response = login(client, OWNER_EMAIL)
    assert response.status_code == 200
    assert response.json()["enrollment_required"] is True
    # No password bypass for the owner exemption.
    assert login(client, OWNER_EMAIL, "wrong-password").status_code == 401


def test_owner_with_only_pending_membership_logs_in_and_keeps_platform(ctx):
    client, engine, ids = ctx
    from app.procurement.models import CompanyMembership

    with Session(engine) as db:
        db.add(CompanyMembership(
            company_id=ids["a"], user_id=ids["owner"], role="viewer",
            is_active=False, invite_status="pending",
            invite_token_hash=_hash("owner-invite-token"),
            invite_expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        ))
        db.commit()

    headers = enroll_owner(client)
    # Platform authority intact despite pending company membership...
    assert client.get("/platform-admin/companies", headers=headers).status_code == 200
    # ...owner still cannot disable self...
    assert client.patch(
        f"/platform-admin/users/{ids['owner']}/active",
        json={"is_active": False}, headers=headers,
    ).status_code == 400
    # ...and pending membership grants no company-data access.
    assert client.get(
        f"/procurement/companies/{ids['a']}/suppliers", headers=headers
    ).status_code == 403


def test_invitee_logs_in_no_company_access_then_accepts(ctx):
    client, _engine, ids = ctx
    response = login(client, "invitee@example.com")
    assert response.status_code == 200, response.text
    headers = bearer(response.json()["access_token"])

    # Before acceptance: no company data, either company.
    for company_id in (ids["a"], ids["b"]):
        assert client.get(
            f"/procurement/companies/{company_id}/suppliers", headers=headers
        ).status_code == 403
        assert client.get(
            f"/procurement/companies/{company_id}/members", headers=headers
        ).status_code == 403

    # Forged token rejected; token for company A cannot accept into B.
    assert client.post(
        f"/procurement/companies/{ids['a']}/members/invite/accept",
        json={"token": "forged-token"}, headers=headers,
    ).status_code == 403
    assert client.post(
        f"/procurement/companies/{ids['b']}/members/invite/accept",
        json={"token": INVITE_TOKEN}, headers=headers,
    ).status_code == 403

    accepted = client.post(
        f"/procurement/companies/{ids['a']}/members/invite/accept",
        json={"token": INVITE_TOKEN}, headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["is_active"] is True

    # Token is single-use.
    assert client.post(
        f"/procurement/companies/{ids['a']}/members/invite/accept",
        json={"token": INVITE_TOKEN}, headers=headers,
    ).status_code == 403

    # After acceptance company A data is reachable (requester: own PRs),
    # company B still fully denied by ID change.
    assert client.get(
        f"/procurement/companies/{ids['a']}/purchase-requests", headers=headers
    ).status_code == 200
    assert client.get(
        f"/procurement/companies/{ids['b']}/suppliers", headers=headers
    ).status_code == 403
    assert client.get(
        f"/procurement/companies/{ids['b']}/purchase-requests", headers=headers
    ).status_code == 403


def test_other_user_cannot_use_invitee_token(ctx):
    client, _engine, ids = ctx
    response = login(client, "other@example.com")
    assert response.status_code == 200
    headers = bearer(response.json()["access_token"])
    assert client.post(
        f"/procurement/companies/{ids['a']}/members/invite/accept",
        json={"token": INVITE_TOKEN}, headers=headers,
    ).status_code == 403


def test_expired_invite_only_login_blocked(ctx):
    client, _engine, _ids = ctx
    assert login(client, "expired@example.com").status_code == 403


def test_applicant_to_unapproved_company_blocked(ctx):
    client, _engine, _ids = ctx
    assert login(client, "applicant@example.com").status_code == 403


def test_deactivated_only_member_blocked(ctx):
    client, _engine, _ids = ctx
    assert login(client, "deactivated@example.com").status_code == 403


def test_delegated_platform_admin_not_locked_out(ctx):
    client, _engine, _ids = ctx
    response = login(client, "delegate@example.com")
    assert response.status_code == 200, response.text
    # MFA still forced for the delegate.
    assert response.json()["enrollment_required"] is True
    assert "access_token" not in response.json()
