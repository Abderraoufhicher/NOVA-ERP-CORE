
import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import auth_router
from app.auth_2fa import router as auth_2fa_router
from app.auth_router import router
from app.db import Base, get_db
from app.security import create_access_token


TEST_PASSWORD = "StrongPass123"
NEW_PASSWORD = "NewStrongPass456"


@pytest.fixture
def client(monkeypatch):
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
    application.state.test_engine = engine
    application.include_router(router)
    application.include_router(auth_2fa_router)
    application.dependency_overrides[get_db] = override_get_db

    monkeypatch.setattr(
        auth_router,
        "check_login_rate_limit",
        lambda keys: None,
    )
    monkeypatch.setattr(
        auth_router,
        "check_login_attempts",
        lambda keys: None,
    )
    monkeypatch.setattr(
        auth_router,
        "record_login_failure",
        lambda keys: None,
    )
    monkeypatch.setattr(
        auth_router,
        "clear_login_failures",
        lambda key: None,
    )

    with TestClient(application) as test_client:
        yield test_client

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def register_user(client, email="test@example.com"):
    return client.post(
        "/auth/register",
        json={
            "email": email,
            "full_name": "Test User",
            "password": TEST_PASSWORD,
            "role": "client",
        },
    )


def verify_registered_user(client, monkeypatch):
    tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: tokens.append(token),
    )

    response = register_user(client)
    assert response.status_code == 201
    assert len(tokens) == 1

    verification = client.post(
        "/auth/verify-email",
        json={"token": tokens[0]},
    )

    assert verification.status_code == 200
    return response.json()



def test_logout_revokes_the_current_access_token(client, monkeypatch):
    verify_registered_user(client, monkeypatch)
    login = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert login.status_code == 200
    access_token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}

    logout = client.post("/auth/logout", headers=headers)
    assert logout.status_code == 200

    protected = client.get("/auth/me", headers=headers)
    assert protected.status_code == 401


def test_mfa_challenge_token_cannot_authenticate_regular_api_routes(client, monkeypatch):
    registration = verify_registered_user(client, monkeypatch)
    challenge_token = create_access_token(
        str(registration["id"]), expires_minutes=5, token_type="mfa_challenge",
    )
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {challenge_token}"})
    assert response.status_code == 401


def test_registration_creates_unverified_account(client, monkeypatch):
    sent_emails = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: sent_emails.append(token),
    )

    response = register_user(client)

    assert response.status_code == 201
    assert response.json()["email"] == "test@example.com"
    assert response.json()["email_verified"] is False
    assert len(sent_emails) == 1


def test_login_is_blocked_before_email_verification(client, monkeypatch):
    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: None,
    )

    register_user(client)

    response = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 403
    assert "verify your email" in response.json()["detail"].lower()


def test_email_verification_allows_login(client, monkeypatch):
    verify_registered_user(client, monkeypatch)

    response = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


def test_successful_login_does_not_record_failure(client, monkeypatch):
    verify_registered_user(client, monkeypatch)

    recorded_failures = []
    cleared_keys = []

    monkeypatch.setattr(
        auth_router,
        "record_login_failure",
        lambda keys: recorded_failures.append(keys),
    )
    monkeypatch.setattr(
        auth_router,
        "clear_login_failures",
        lambda key: cleared_keys.append(key),
    )

    response = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 200
    assert recorded_failures == []
    assert cleared_keys == ["email:test@example.com"]


def test_failed_login_records_failure(client, monkeypatch):
    verify_registered_user(client, monkeypatch)

    recorded_failures = []

    monkeypatch.setattr(
        auth_router,
        "record_login_failure",
        lambda keys: recorded_failures.append(keys),
    )

    response = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": "WrongPassword123",
        },
    )

    assert response.status_code == 401
    assert len(recorded_failures) == 1
    assert recorded_failures[0][0] == "email:test@example.com"
    assert recorded_failures[0][1].startswith("ip:")


def test_unknown_email_records_failure(client, monkeypatch):
    recorded_failures = []

    monkeypatch.setattr(
        auth_router,
        "record_login_failure",
        lambda keys: recorded_failures.append(keys),
    )

    response = client.post(
        "/auth/login",
        data={
            "username": "unknown@example.com",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 401
    assert len(recorded_failures) == 1
    assert recorded_failures[0][0] == "email:unknown@example.com"


def test_verification_token_cannot_be_reused(client, monkeypatch):
    sent_emails = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: sent_emails.append(token),
    )

    response = register_user(client)
    assert response.status_code == 201

    first_response = client.post(
        "/auth/verify-email",
        json={"token": sent_emails[0]},
    )

    second_response = client.post(
        "/auth/verify-email",
        json={"token": sent_emails[0]},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 400


def test_duplicate_email_is_rejected(client, monkeypatch):
    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: None,
    )

    assert register_user(client).status_code == 201
    assert register_user(client).status_code == 409


def test_resend_verification_keeps_old_token_valid(client, monkeypatch):
    sent_emails = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: sent_emails.append(token),
    )

    register_user(client)

    old_token = sent_emails[0]

    resend_response = client.post(
        "/auth/resend-verification",
        json={"email": "test@example.com"},
    )

    assert resend_response.status_code == 202
    assert len(sent_emails) == 2

    new_token = sent_emails[1]

    old_response = client.post(
        "/auth/verify-email",
        json={"token": old_token},
    )

    new_response = client.post(
        "/auth/verify-email",
        json={"token": new_token},
    )

    assert old_response.status_code == 200
    assert new_response.status_code == 200

    assert client.post(
        "/auth/verify-email",
        json={"token": old_token},
    ).status_code == 400

    assert client.post(
        "/auth/verify-email",
        json={"token": new_token},
    ).status_code == 400


def test_forgot_password_returns_generic_response(client, monkeypatch):
    sent_emails = []

    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda user, token: sent_emails.append(token),
    )

    response = client.post(
        "/auth/forgot-password",
        json={"email": "unknown@example.com"},
    )

    assert response.status_code == 202
    assert len(sent_emails) == 0


def test_password_reset_changes_password(client, monkeypatch):
    verification_tokens = []
    reset_tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: verification_tokens.append(token),
    )
    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda user, token: reset_tokens.append(token),
    )

    register_response = register_user(client)
    assert register_response.status_code == 201

    verify_response = client.post(
        "/auth/verify-email",
        json={"token": verification_tokens[0]},
    )
    assert verify_response.status_code == 200

    login_before_reset = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert login_before_reset.status_code == 200
    old_access_token = login_before_reset.json()["access_token"]

    forgot_response = client.post(
        "/auth/forgot-password",
        json={"email": "test@example.com"},
    )

    assert forgot_response.status_code == 202
    assert len(reset_tokens) == 1

    reset_response = client.post(
        "/auth/reset-password",
        json={
            "token": reset_tokens[0],
            "new_password": NEW_PASSWORD,
        },
    )

    assert reset_response.status_code == 200

    old_session = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {old_access_token}"},
    )
    assert old_session.status_code == 401

    old_login = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )

    new_login = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": NEW_PASSWORD,
        },
    )

    assert old_login.status_code == 401
    assert new_login.status_code == 200
    new_session = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {new_login.json()['access_token']}"},
    )
    assert new_session.status_code == 200


def test_invalid_verification_token_is_rejected(client):
    response = client.post(
        "/auth/verify-email",
        json={"token": "invalid-token-12345678901234567890"},
    )

    assert response.status_code == 400


def test_resend_verification_does_not_send_for_verified_account(
    client,
    monkeypatch,
):
    sent_tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: sent_tokens.append(token),
    )

    response = register_user(client)
    assert response.status_code == 201
    assert len(sent_tokens) == 1

    verified = client.post(
        "/auth/verify-email",
        json={"token": sent_tokens[0]},
    )
    assert verified.status_code == 200

    resend = client.post(
        "/auth/resend-verification",
        json={"email": "test@example.com"},
    )

    assert resend.status_code == 202
    assert len(sent_tokens) == 1


def test_forgot_password_does_not_send_for_unverified_account(
    client,
    monkeypatch,
):
    sent_tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda user, token: sent_tokens.append(token),
    )
    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: None,
    )

    response = register_user(client)
    assert response.status_code == 201

    forgot = client.post(
        "/auth/forgot-password",
        json={"email": "test@example.com"},
    )

    assert forgot.status_code == 202
    assert sent_tokens == []


def test_password_reset_token_cannot_be_reused(
    client,
    monkeypatch,
):
    verification_tokens = []
    reset_tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: verification_tokens.append(token),
    )
    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda user, token: reset_tokens.append(token),
    )

    assert register_user(client).status_code == 201

    verified = client.post(
        "/auth/verify-email",
        json={"token": verification_tokens[0]},
    )
    assert verified.status_code == 200

    forgot = client.post(
        "/auth/forgot-password",
        json={"email": "test@example.com"},
    )
    assert forgot.status_code == 202
    assert len(reset_tokens) == 1

    first_reset = client.post(
        "/auth/reset-password",
        json={
            "token": reset_tokens[0],
            "new_password": NEW_PASSWORD,
        },
    )
    assert first_reset.status_code == 200

    reused_reset = client.post(
        "/auth/reset-password",
        json={
            "token": reset_tokens[0],
            "new_password": "AnotherStrongPassword456",
        },
    )
    assert reused_reset.status_code == 400


def test_new_password_reset_request_invalidates_previous_token(
    client,
    monkeypatch,
):
    verification_tokens = []
    reset_tokens = []

    monkeypatch.setattr(
        auth_router,
        "send_verification_email",
        lambda user, token: verification_tokens.append(token),
    )
    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda user, token: reset_tokens.append(token),
    )

    assert register_user(client).status_code == 201

    verified = client.post(
        "/auth/verify-email",
        json={"token": verification_tokens[0]},
    )
    assert verified.status_code == 200

    for _ in range(2):
        response = client.post(
            "/auth/forgot-password",
            json={"email": "test@example.com"},
        )
        assert response.status_code == 202

    assert len(reset_tokens) == 2

    old_token_response = client.post(
        "/auth/reset-password",
        json={
            "token": reset_tokens[0],
            "new_password": NEW_PASSWORD,
        },
    )
    assert old_token_response.status_code == 400

    latest_token_response = client.post(
        "/auth/reset-password",
        json={
            "token": reset_tokens[1],
            "new_password": NEW_PASSWORD,
        },
    )
    assert latest_token_response.status_code == 200



def test_platform_owner_can_sign_in_without_mfa_enrollment(client, monkeypatch):
    verify_registered_user(client, monkeypatch)
    monkeypatch.setattr(
        auth_router.settings,
        "nova_platform_owner_email",
        "test@example.com",
    )

    response = client.post(
        "/auth/login",
        data={
            "username": "test@example.com",
            "password": TEST_PASSWORD,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert "access_token" in payload
    assert payload.get("mfa_required") is not True
    assert "challenge_token" not in payload



def test_user_can_opt_out_of_mfa_with_password_and_recovery_code(client, monkeypatch):
    verify_registered_user(client, monkeypatch)
    login = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    setup = client.post(
        "/auth/2fa/self-setup",
        json={"password": TEST_PASSWORD},
        headers=headers,
    )
    assert setup.status_code == 200
    import pyotp
    code = pyotp.TOTP(setup.json()["secret"]).now()
    verified = client.post(
        "/auth/2fa/self-setup/verify",
        json={"code": code},
        headers=headers,
    )
    assert verified.status_code == 200
    mfa_headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}
    recovery_code = verified.json()["backup_codes"][0]

    disabled = client.post(
        "/auth/2fa/disable",
        json={"password": TEST_PASSWORD, "code": recovery_code},
        headers=mfa_headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert disabled.json()["required"] is False

    next_login = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert next_login.status_code == 200
    assert "access_token" in next_login.json()
    assert "challenge_token" not in next_login.json()


def test_platform_owner_can_sign_in_with_only_inactive_company_memberships(client, monkeypatch):
    from sqlalchemy.orm import Session
    from app.procurement.models import Company, CompanyMembership

    registration = verify_registered_user(client, monkeypatch)
    monkeypatch.setattr(
        auth_router.settings,
        "nova_platform_owner_email",
        "test@example.com",
    )

    with Session(client.app.state.test_engine) as db:
        company = Company(name="Inactive membership test")
        db.add(company)
        db.flush()
        db.add(
            CompanyMembership(
                company_id=company.id,
                user_id=registration["id"],
                is_active=False,
            )
        )
        db.commit()

    response = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()
    assert "challenge_token" not in response.json()


def test_non_owner_with_only_inactive_company_memberships_cannot_sign_in(client, monkeypatch):
    from sqlalchemy.orm import Session
    from app.procurement.models import Company, CompanyMembership

    registration = verify_registered_user(client, monkeypatch)
    monkeypatch.setattr(
        auth_router.settings,
        "nova_platform_owner_email",
        "different-owner@example.com",
    )

    with Session(client.app.state.test_engine) as db:
        company = Company(name="Inactive membership test")
        db.add(company)
        db.flush()
        db.add(
            CompanyMembership(
                company_id=company.id,
                user_id=registration["id"],
                is_active=False,
            )
        )
        db.commit()

    response = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Your company registration is awaiting NOVA platform approval."
    )


def test_mfa_disable_rate_limits_incorrect_password(client, monkeypatch):
    import app.auth_2fa as auth_2fa_module
    import pyotp

    verify_registered_user(client, monkeypatch)
    login = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    setup = client.post(
        "/auth/2fa/self-setup",
        json={"password": TEST_PASSWORD},
        headers=headers,
    )
    assert setup.status_code == 200
    code = pyotp.TOTP(setup.json()["secret"]).now()
    verified = client.post(
        "/auth/2fa/self-setup/verify",
        json={"code": code},
        headers=headers,
    )
    assert verified.status_code == 200
    mfa_headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}

    checked = []
    failures = []
    monkeypatch.setattr(
        auth_2fa_module, "check_login_attempts",
        lambda keys: checked.append(keys),
    )
    monkeypatch.setattr(
        auth_2fa_module, "record_login_failure",
        lambda keys: failures.append(keys),
    )

    response = client.post(
        "/auth/2fa/disable",
        json={"password": "WrongPassword123", "code": pyotp.TOTP(setup.json()["secret"]).now()},
        headers=mfa_headers,
    )

    assert response.status_code == 401
    assert checked == [["mfa-disable:1"]]
    assert failures == [["mfa-disable:1"]]



def test_mfa_self_setup_rate_limits_incorrect_password(client, monkeypatch):
    import app.auth_2fa as auth_2fa_module

    verify_registered_user(client, monkeypatch)
    login = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    checked = []
    failures = []
    monkeypatch.setattr(
        auth_2fa_module, "check_login_attempts",
        lambda keys: checked.append(keys),
    )
    monkeypatch.setattr(
        auth_2fa_module, "record_login_failure",
        lambda keys: failures.append(keys),
    )

    response = client.post(
        "/auth/2fa/self-setup",
        json={"password": "WrongPassword123"},
        headers=headers,
    )

    assert response.status_code == 401
    assert checked == [["mfa-self-setup:1"]]
    assert failures == [["mfa-self-setup:1"]]


def test_mfa_backup_regeneration_rate_limits_incorrect_password(client, monkeypatch):
    import app.auth_2fa as auth_2fa_module
    import pyotp

    verify_registered_user(client, monkeypatch)
    login = client.post(
        "/auth/login",
        data={"username": "test@example.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    setup = client.post(
        "/auth/2fa/self-setup",
        json={"password": TEST_PASSWORD},
        headers=headers,
    )
    assert setup.status_code == 200
    code = pyotp.TOTP(setup.json()["secret"]).now()
    verified = client.post(
        "/auth/2fa/self-setup/verify",
        json={"code": code},
        headers=headers,
    )
    assert verified.status_code == 200
    mfa_headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}

    checked = []
    failures = []
    monkeypatch.setattr(
        auth_2fa_module, "check_login_attempts",
        lambda keys: checked.append(keys),
    )
    monkeypatch.setattr(
        auth_2fa_module, "record_login_failure",
        lambda keys: failures.append(keys),
    )

    response = client.post(
        "/auth/2fa/backup-codes/regenerate",
        json={
            "password": "WrongPassword123",
            "code": pyotp.TOTP(setup.json()["secret"]).now(),
        },
        headers=mfa_headers,
    )

    assert response.status_code == 401
    assert checked == [["mfa-backup-regenerate:1"]]
    assert failures == [["mfa-backup-regenerate:1"]]


def test_non_owner_with_only_inactive_company_memberships_cannot_sign_in(client, monkeypatch):
    from sqlalchemy.orm import Session
    from app.procurement.models import Company, CompanyMembership

    registration = verify_registered_user(client, monkeypatch)
    monkeypatch.setattr(auth_router.settings, "nova_platform_owner_email", "different-owner@example.com")
    with Session(client.app.state.test_engine) as db:
        company = Company(name="Inactive membership non-owner test")
        db.add(company)
        db.flush()
        db.add(CompanyMembership(company_id=company.id, user_id=registration["id"], is_active=False))
        db.commit()

    response = client.post("/auth/login", data={"username": "test@example.com", "password": TEST_PASSWORD})
    assert response.status_code == 403
    assert response.json()["detail"] == "Your company registration is awaiting NOVA platform approval."
