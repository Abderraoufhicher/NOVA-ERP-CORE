"""Regression tests: mandatory MFA for privileged roles (batch 2).

Policy: with REQUIRE_MFA_FOR_PRIVILEGED_ROLES on (production default),
platform owner / delegated platform admins / company_admin(+limited) /
hr_manager / accounts_manager must enroll in TOTP at login and cannot
disable it. Ordinary members keep opt-in MFA.
"""

import pyotp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import Base, get_db
from app.models import User, UserSecurity
from app.security import create_access_token, hash_password

PASSWORD = "Password123"
OWNER_EMAIL = "owner@example.com"


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.setattr(settings, "require_mfa_for_privileged_roles", True)
    monkeypatch.setattr(settings, "nova_platform_owner_email", OWNER_EMAIL)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import routers/models first so all tables register on Base.metadata.
    from app.auth_2fa import _encrypt, router as auth_2fa_router
    from app.auth_router import router as auth_router
    from app.platform_admin_models import PlatformAdminGrant
    from app.procurement.models import Company, CompanyMembership

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(auth_router)
    application.include_router(auth_2fa_router)
    application.dependency_overrides[get_db] = override_get_db

    ids = {}
    with Session(engine) as db:
        company = Company(name="Acme")
        db.add(company)
        db.flush()

        def make_user(email, role="client", membership_role=None):
            user = User(
                email=email,
                email_verified=True,
                full_name=email,
                hashed_password=hash_password(PASSWORD),
                role=role,
            )
            db.add(user)
            db.flush()
            if membership_role:
                db.add(CompanyMembership(
                    company_id=company.id, user_id=user.id,
                    role=membership_role, is_active=True,
                ))
            return user.id

        ids["admin"] = make_user("admin@example.com", membership_role="company_admin")
        ids["hr"] = make_user("hr@example.com", membership_role="hr_manager")
        ids["member"] = make_user("member@example.com", membership_role="procurement_user")
        ids["owner"] = make_user(OWNER_EMAIL)
        ids["delegate"] = make_user("delegate@example.com")
        db.add(PlatformAdminGrant(
            user_id=ids["delegate"], scopes=["users_read"], is_active=True,
            granted_by_user_id=ids["owner"],
        ))
        # HR manager already enrolled in TOTP (for the disable test).
        ids["hr_secret"] = pyotp.random_base32()
        db.add(UserSecurity(
            user_id=ids["hr"],
            totp_secret_enc=_encrypt(ids["hr_secret"]),
            totp_enabled=True,
            backup_code_hashes=[],
            last_totp_counter=0,
        ))
        db.commit()

    yield TestClient(application), engine, ids

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _login(client, email):
    return client.post(
        "/auth/login", data={"username": email, "password": PASSWORD}
    )


def _mfa_jwt(user_id):
    return {"Authorization": f"Bearer {create_access_token(str(user_id), mfa_verified=True)}"}


def test_company_admin_without_totp_must_enroll(ctx):
    client, _engine, _ids = ctx
    response = _login(client, "admin@example.com")
    assert response.status_code == 200
    body = response.json()
    assert body["mfa_required"] is True
    assert body["enrollment_required"] is True
    assert "access_token" not in body
    assert body["challenge_token"]

    # Enrollment flow with the mfa_enroll challenge issues an MFA token.
    challenge = {"Authorization": f"Bearer {body['challenge_token']}"}
    setup = client.post("/auth/2fa/setup", headers=challenge)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    verify = client.post(
        "/auth/2fa/setup/verify",
        json={"code": pyotp.TOTP(secret).now()},
        headers=challenge,
    )
    assert verify.status_code == 200
    assert verify.json()["access_token"]
    assert verify.json()["backup_codes"]

    status = client.get(
        "/auth/2fa/status",
        headers={"Authorization": f"Bearer {verify.json()['access_token']}"},
    )
    assert status.status_code == 200
    assert status.json() == {
        "enabled": True, "required": True, "backup_codes_remaining": 10,
    }


def test_ordinary_member_gets_plain_token(ctx):
    client, _engine, _ids = ctx
    response = _login(client, "member@example.com")
    assert response.status_code == 200
    body = response.json()
    assert body["access_token"]
    assert not body.get("mfa_required")


def test_platform_owner_must_enroll(ctx):
    client, _engine, _ids = ctx
    body = _login(client, OWNER_EMAIL).json()
    assert body["mfa_required"] is True
    assert body["enrollment_required"] is True
    assert "access_token" not in body


def test_delegated_platform_admin_must_enroll(ctx):
    client, _engine, _ids = ctx
    body = _login(client, "delegate@example.com").json()
    assert body["enrollment_required"] is True
    assert "access_token" not in body


def test_required_user_cannot_disable_mfa(ctx):
    client, engine, ids = ctx
    response = client.post(
        "/auth/2fa/disable",
        json={"password": PASSWORD, "code": pyotp.TOTP(ids["hr_secret"]).now()},
        headers=_mfa_jwt(ids["hr"]),
    )
    assert response.status_code == 403
    with Session(engine) as db:
        assert db.get(UserSecurity, ids["hr"]).totp_enabled is True


def test_status_reports_required(ctx):
    client, _engine, ids = ctx
    admin = client.get("/auth/2fa/status", headers=_mfa_jwt(ids["admin"]))
    assert admin.status_code == 200
    assert admin.json()["required"] is True
    member = client.get("/auth/2fa/status", headers=_mfa_jwt(ids["member"]))
    assert member.json()["required"] is False


def test_policy_setting_off_restores_opt_in(ctx, monkeypatch):
    client, _engine, _ids = ctx
    monkeypatch.setattr(settings, "require_mfa_for_privileged_roles", False)
    body = _login(client, "admin@example.com").json()
    assert body["access_token"]
    assert not body.get("mfa_required")
