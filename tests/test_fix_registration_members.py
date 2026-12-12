"""Batch-4: company registration + member administration hardening.

Registration: per-IP/per-email rate limit, anti-enumeration generic
responses, stale/rejected pending requests no longer squat the email,
approval token in URL fragment, POST-only approve/reject.
Members: role allowlist, consistent privilege guards, audit trail for
add/role-change/deactivate/reactivate, reactivation path.
"""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.company_registration as registration
from app.company_registration import router as registration_router
from app.config import settings
from app.db import Base, get_db
from app.models import AuthActionToken, User
from app.procurement.award_models import MembershipPermissionAudit
from app.procurement.members import router as members_router
from app.procurement.models import Company, CompanyMembership
from app.security import _login_attempts, create_access_token

PASSWORD = "Str0ngPassw0rd"


@pytest.fixture
def ctx(monkeypatch):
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
    application.include_router(registration_router)
    application.include_router(members_router)
    application.dependency_overrides[get_db] = override_get_db

    sent = []
    monkeypatch.setattr(
        registration, "send_email",
        lambda **kwargs: sent.append(kwargs),
    )
    monkeypatch.setattr(
        settings, "nova_platform_owner_email", "owner@example.com"
    )
    _login_attempts.clear()

    with TestClient(application) as client:
        yield client, engine, sent

    _login_attempts.clear()
    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def register(client, email="founder@example.com", company="Acme LLC", **extra):
    payload = {
        "company_name": company,
        "full_name": "Founder One",
        "email": email,
        "password": PASSWORD,
    }
    payload.update(extra)
    return client.post("/auth/company-registration-requests", json=payload)


def approval_token(sent):
    match = re.search(
        r"#company_approval_token=([A-Za-z0-9_\-]+)", sent[-1]["text_body"]
    )
    assert match, sent[-1]["text_body"]
    return match.group(1)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def test_registration_sends_fragment_approval_link(ctx):
    client, engine, sent = ctx
    response = register(client)
    assert response.status_code == 202
    assert len(sent) == 1
    # Token rides in the fragment: never sent to a server or access log.
    assert "#company_approval_token=" in sent[0]["text_body"]
    assert "?company_approval_token=" not in sent[0]["text_body"]


def test_duplicate_pending_is_generic_and_creates_nothing(ctx):
    client, engine, sent = ctx
    first = register(client)
    second = register(client, company="Hijack LLC")
    assert second.status_code == first.status_code == 202
    assert second.json() == first.json()
    assert len(sent) == 1  # no second approval email, no takeover
    with Session(engine) as db:
        companies = db.scalars(select(Company)).all()
        assert [c.name for c in companies] == ["Acme LLC"]


def test_existing_verified_account_is_not_enumerated(ctx):
    client, engine, sent = ctx
    with Session(engine) as db:
        db.add(User(
            email="taken@example.com", full_name="Taken",
            hashed_password="x", role="client", email_verified=True,
        ))
        db.commit()
    fresh = register(client, email="fresh@example.com")
    duplicate = register(client, email="taken@example.com")
    assert duplicate.status_code == fresh.status_code == 202
    assert duplicate.json() == fresh.json()


def test_registration_rate_limited_per_email(ctx):
    client, engine, sent = ctx
    for _ in range(settings.login_rate_limit_attempts):
        assert register(client).status_code == 202
    limited = register(client)
    assert limited.status_code == 429


def test_expired_pending_registration_can_reregister(ctx):
    client, engine, sent = ctx
    assert register(client).status_code == 202
    # Owner ignored it; the approval token lapses.
    with Session(engine) as db:
        token = db.scalar(select(AuthActionToken))
        token.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    _login_attempts.clear()
    again = register(client, company="Acme Reborn LLC")
    assert again.status_code == 202
    assert len(sent) == 2  # a fresh approval request went out
    with Session(engine) as db:
        companies = db.scalars(select(Company)).all()
        assert [c.name for c in companies] == ["Acme Reborn LLC"]
        users = db.scalars(select(User)).all()
        assert len(users) == 1


def test_owner_rejection_frees_email_immediately(ctx):
    client, engine, sent = ctx
    assert register(client).status_code == 202
    token = approval_token(sent)
    rejected = client.post(
        "/auth/company-registration-rejection", json={"token": token}
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    with Session(engine) as db:
        assert db.scalars(select(Company)).all() == []
        assert db.scalars(select(User)).all() == []
    # Token is single-use even for rejection.
    replay = client.post(
        "/auth/company-registration-rejection", json={"token": token}
    )
    assert replay.status_code == 400
    _login_attempts.clear()
    assert register(client).status_code == 202
    assert len(sent) == 2


def test_approval_is_post_only_and_single_use(ctx):
    client, engine, sent = ctx
    assert register(client).status_code == 202
    token = approval_token(sent)
    assert client.get(
        "/auth/company-registration-approval",
        params={"token": token},
    ).status_code == 405
    approved = client.post(
        "/auth/company-registration-approval", json={"token": token}
    )
    assert approved.status_code == 200
    replay = client.post(
        "/auth/company-registration-approval", json={"token": token}
    )
    assert replay.status_code == 400
    with Session(engine) as db:
        company = db.scalar(select(Company))
        assert company.is_active is True


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------

@pytest.fixture
def members(ctx):
    client, engine, sent = ctx
    with Session(engine) as db:
        company = Company(name="Member Co", is_active=True)
        db.add(company)
        db.flush()
        people = {}
        for label, role in (
            ("admin", "company_admin"),
            ("admin2", "company_admin"),
            ("limited", "company_admin_limited"),
            ("pm", "procurement_manager"),
            ("hr", "hr_manager"),
            ("worker", "procurement_user"),
        ):
            user = User(
                email=f"{label}@example.com", full_name=label,
                hashed_password="x", role="client", email_verified=True,
            )
            db.add(user)
            db.flush()
            membership = CompanyMembership(
                company_id=company.id, user_id=user.id,
                role=role, is_active=True,
            )
            db.add(membership)
            db.flush()
            people[label] = {
                "user_id": user.id,
                "membership_id": membership.id,
                "token": create_access_token(str(user.id), mfa_verified=True),
            }
        outsider = User(
            email="outsider@example.com", full_name="Outsider",
            hashed_password="x", role="client", email_verified=True,
        )
        db.add(outsider)
        db.commit()
        ids = {"company": company.id, "people": people}
    return client, engine, ids


def auth(client, members_ids, label):
    client.headers.update({
        "Authorization": "Bearer " + members_ids["people"][label]["token"]
    })


def members_url(ids, suffix=""):
    return f"/procurement/companies/{ids['company']}/members{suffix}"


def audit_actions(engine):
    with Session(engine) as db:
        return [
            row.action for row in db.scalars(
                select(MembershipPermissionAudit).order_by(
                    MembershipPermissionAudit.created_at
                )
            ).all()
        ]


def test_unknown_role_rejected_422(members):
    client, engine, ids = members
    auth(client, ids, "admin")
    invite = client.post(members_url(ids, "/invite"), json={
        "email": "outsider@example.com", "role": "superuser",
    })
    assert invite.status_code == 422
    worker = ids["people"]["worker"]["membership_id"]
    update = client.patch(
        members_url(ids, f"/{worker}/role"), json={"role": "root"}
    )
    assert update.status_code == 422


def test_invite_cannot_grant_company_admin(members):
    client, engine, ids = members
    auth(client, ids, "admin")
    invite = client.post(members_url(ids, "/invite"), json={
        "email": "outsider@example.com", "role": "company_admin",
    })
    assert invite.status_code == 422


def test_privileged_roles_require_full_admin(members):
    client, engine, ids = members
    for actor in ("limited", "pm"):
        auth(client, ids, actor)
        for role in ("company_admin_limited", "hr_manager",
                     "accounts_manager", "procurement_manager"):
            invite = client.post(members_url(ids, "/invite"), json={
                "email": "outsider@example.com", "role": role,
            })
            assert invite.status_code == 403, (actor, role)
    auth(client, ids, "admin")
    invite = client.post(members_url(ids, "/invite"), json={
        "email": "outsider@example.com", "role": "hr_manager",
    })
    assert invite.status_code == 201
    assert "member_invited" in audit_actions(engine)


def test_pm_and_limited_cannot_modify_privileged_members(members):
    client, engine, ids = members
    hr = ids["people"]["hr"]["membership_id"]
    pm = ids["people"]["pm"]["membership_id"]
    for actor in ("limited", "pm"):
        auth(client, ids, actor)
        assert client.patch(
            members_url(ids, f"/{hr}/role"), json={"role": "viewer"}
        ).status_code == 403
    # Limited admin could previously deactivate HR/PM members.
    auth(client, ids, "limited")
    assert client.patch(
        members_url(ids, f"/{hr}/deactivate")
    ).status_code == 403
    assert client.patch(
        members_url(ids, f"/{pm}/deactivate")
    ).status_code == 403
    # PM cannot demote a fellow procurement manager either.
    auth(client, ids, "pm")
    assert client.patch(
        members_url(ids, f"/{pm}/role"), json={"role": "viewer"}
    ).status_code in (403,)  # self-change and/or privileged target


def test_role_change_deactivate_reactivate_audited(members):
    client, engine, ids = members
    worker = ids["people"]["worker"]["membership_id"]
    auth(client, ids, "admin")
    changed = client.patch(
        members_url(ids, f"/{worker}/role"), json={"role": "viewer"}
    )
    assert changed.status_code == 200
    assert changed.json()["role"] == "viewer"
    deactivated = client.patch(members_url(ids, f"/{worker}/deactivate"))
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    reactivated = client.patch(members_url(ids, f"/{worker}/reactivate"))
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True
    actions = audit_actions(engine)
    assert "role_changed" in actions
    assert "member_deactivated" in actions
    assert "member_reactivated" in actions


def test_reinvite_requires_consent_again(members):
    client, engine, ids = members
    worker = ids["people"]["worker"]["membership_id"]
    auth(client, ids, "admin")
    assert client.patch(
        members_url(ids, f"/{worker}/deactivate")
    ).status_code == 200
    reinvite = client.post(members_url(ids, "/invite"), json={
        "email": "worker@example.com", "role": "requester",
    })
    assert reinvite.status_code == 201
    # Batch-6: re-invite is pending until the member accepts again.
    assert reinvite.json()["membership"]["is_active"] is False
    assert reinvite.json()["membership"]["invite_status"] == "pending"
    assert reinvite.json()["membership"]["role"] == "requester"
    # Pending member still conflicts.
    again = client.post(members_url(ids, "/invite"), json={
        "email": "worker@example.com", "role": "requester",
    })
    assert again.status_code == 409


def test_only_full_admin_promotes_to_company_admin(members):
    client, engine, ids = members
    worker = ids["people"]["worker"]["membership_id"]
    for actor in ("limited", "pm"):
        auth(client, ids, actor)
        assert client.patch(
            members_url(ids, f"/{worker}/role"),
            json={"role": "company_admin"},
        ).status_code == 403
    auth(client, ids, "admin")
    promoted = client.patch(
        members_url(ids, f"/{worker}/role"), json={"role": "company_admin"}
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "company_admin"
