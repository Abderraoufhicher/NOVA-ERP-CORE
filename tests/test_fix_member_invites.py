"""Batch-6: member invite consent (pending until invitee accepts)."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.procurement.members as members_module
from app.db import Base, get_db
from app.models import User
from app.procurement.award_models import MembershipPermissionAudit
from app.procurement.members import router as members_router
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token

PASSWORD = "test-password-123"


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
    application.include_router(members_router)
    application.dependency_overrides[get_db] = override_get_db

    sent = []
    monkeypatch.setattr(
        members_module, "send_email",
        lambda **kwargs: sent.append(kwargs),
    )

    with Session(engine) as db:
        company = Company(name="Invite Co", is_active=True)
        db.add(company)
        db.flush()
        people = {}
        for label, role in (("admin", "company_admin"),):
            user = User(
                email=f"{label}@example.com", full_name=label,
                hashed_password="x", email_verified=True, is_active=True,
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
        for label in ("invitee", "other"):
            user = User(
                email=f"{label}@example.com", full_name=label,
                hashed_password="x", email_verified=True, is_active=True,
            )
            db.add(user)
            db.flush()
            people[label] = {
                "user_id": user.id,
                "token": create_access_token(str(user.id), mfa_verified=True),
            }
        db.commit()
        ids = {"company": company.id, "people": people}

    with TestClient(application) as client:
        yield client, engine, ids, sent

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, ids, label):
    client.headers.update(
        {"Authorization": "Bearer " + ids["people"][label]["token"]}
    )


def url(ids, suffix=""):
    return f"/procurement/companies/{ids['company']}/members{suffix}"


def invite(client, ids, email="invitee@example.com", role="requester"):
    auth(client, ids, "admin")
    return client.post(url(ids, "/invite"), json={"email": email, "role": role})


def emailed_token(sent):
    match = re.search(r"#company_invite_token=([A-Za-z0-9_\-]+)", sent[-1]["text_body"])
    assert match, sent[-1]["text_body"]
    return match.group(1)


def membership_row(engine, ids, label="invitee"):
    with Session(engine) as db:
        return db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == ids["company"],
            CompanyMembership.user_id == ids["people"][label]["user_id"],
        ))


def audit_actions(engine):
    with Session(engine) as db:
        return [r.action for r in db.scalars(
            select(MembershipPermissionAudit).order_by(
                MembershipPermissionAudit.created_at
            )
        ).all()]


def test_invite_pending_no_access_then_accept(ctx):
    client, engine, ids, sent = ctx
    response = invite(client, ids)
    assert response.status_code == 201
    body = response.json()
    assert body["invitation_sent"] is True
    assert body["membership"]["is_active"] is False
    assert body["membership"]["invite_status"] == "pending"
    assert body["membership"]["invite_expires_at"] is not None
    token = emailed_token(sent)
    assert token not in response.text  # never returned to inviter
    row = membership_row(engine, ids)
    assert row.invite_token_hash and row.invite_token_hash != token

    # Pending member has no company access.
    auth(client, ids, "invitee")
    assert client.get(url(ids)).status_code == 403

    # Admin list shows pending status.
    auth(client, ids, "admin")
    listed = client.get(url(ids)).json()
    pending = [m for m in listed if m["email"] == "invitee@example.com"]
    assert pending[0]["invite_status"] == "pending"

    auth(client, ids, "invitee")
    accepted = client.post(url(ids, "/invite/accept"), json={"token": token})
    assert accepted.status_code == 200
    assert accepted.json()["is_active"] is True
    assert accepted.json()["invite_status"] == "accepted"
    # Token is single-use.
    again = client.post(url(ids, "/invite/accept"), json={"token": token})
    assert again.status_code == 403
    actions = audit_actions(engine)
    assert "member_invited" in actions and "invite_accepted" in actions


def test_wrong_user_and_wrong_token_rejected(ctx):
    client, engine, ids, sent = ctx
    assert invite(client, ids).status_code == 201
    token = emailed_token(sent)
    auth(client, ids, "other")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": token}
    ).status_code == 403
    auth(client, ids, "invitee")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": "wrong-token-value"}
    ).status_code == 403
    assert membership_row(engine, ids).is_active is False


def test_expired_invite_rejected(ctx):
    client, engine, ids, sent = ctx
    assert invite(client, ids).status_code == 201
    token = emailed_token(sent)
    with Session(engine) as db:
        row = db.scalar(select(CompanyMembership).where(
            CompanyMembership.user_id == ids["people"]["invitee"]["user_id"]
        ))
        row.invite_expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    auth(client, ids, "invitee")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": token}
    ).status_code == 410


def test_decline_then_reinvite(ctx):
    client, engine, ids, sent = ctx
    assert invite(client, ids).status_code == 201
    token = emailed_token(sent)
    auth(client, ids, "invitee")
    declined = client.post(url(ids, "/invite/decline"), json={"token": token})
    assert declined.status_code == 200
    assert declined.json()["invite_status"] == "declined"
    assert declined.json()["is_active"] is False
    assert "invite_declined" in audit_actions(engine)

    # Re-invite after decline: pending again with a fresh token.
    assert invite(client, ids).status_code == 201
    new_token = emailed_token(sent)
    assert new_token != token
    auth(client, ids, "invitee")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": token}
    ).status_code == 403
    assert client.post(
        url(ids, "/invite/accept"), json={"token": new_token}
    ).status_code == 200


def test_resend_rotates_token_and_revoke(ctx):
    client, engine, ids, sent = ctx
    response = invite(client, ids)
    membership_id = response.json()["membership"]["id"]
    old_token = emailed_token(sent)

    # Duplicate invite while pending conflicts; resend instead.
    assert invite(client, ids).status_code == 409

    auth(client, ids, "admin")
    resent = client.post(url(ids, f"/{membership_id}/invite/resend"))
    assert resent.status_code == 200
    assert resent.json()["invitation_sent"] is True
    new_token = emailed_token(sent)
    assert new_token != old_token
    auth(client, ids, "invitee")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": old_token}
    ).status_code == 403

    auth(client, ids, "admin")
    revoked = client.post(url(ids, f"/{membership_id}/invite/revoke"))
    assert revoked.status_code == 200
    assert revoked.json()["invite_status"] == "revoked"
    auth(client, ids, "invitee")
    assert client.post(
        url(ids, "/invite/accept"), json={"token": new_token}
    ).status_code == 403
    actions = audit_actions(engine)
    assert "invite_resent" in actions and "invite_revoked" in actions


def test_reactivate_cannot_bypass_consent(ctx):
    client, engine, ids, sent = ctx
    response = invite(client, ids)
    membership_id = response.json()["membership"]["id"]
    auth(client, ids, "admin")
    assert client.patch(
        url(ids, f"/{membership_id}/reactivate")
    ).status_code == 409
    assert client.patch(
        url(ids, f"/{membership_id}/role"), json={"role": "viewer"}
    ).status_code == 409
    assert membership_row(engine, ids).is_active is False
