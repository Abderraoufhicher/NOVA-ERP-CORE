"""Batch-5: biometric + infrastructure connector token hardening."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.developer_extensions import (
    CompanyBiometricDeviceToken,
    CompanyCustomModule,
    CompanyCustomRecord,
    router as developer_extensions_router,
)
from app.procurement.infrastructure import (
    CompanyInfrastructureConnector,
    CompanyInfrastructureProfile,
    router as infrastructure_router,
)
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token

ATTENDANCE_FIELDS = [
    {"key": key, "label": key, "type": "text", "required": False, "options": []}
    for key in (
        "employee_code", "employee_name", "date", "check_in", "check_out",
        "status", "source", "device_id", "biometric_event_id",
        "biometric_event_ids",
    )
]


def _field(key):
    return {"key": key, "label": key, "type": "text", "required": False, "options": []}


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session(engine) as db:
            yield db

    application = FastAPI()
    application.include_router(developer_extensions_router)
    application.include_router(infrastructure_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        users = {}
        for name in ("admin", "viewer", "hr", "pm", "accounts"):
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="x", role="client",
            )
            db.add(user)
            users[name] = user
        company = Company(name="Company A")
        db.add(company)
        db.flush()
        roles = {
            "admin": "company_admin", "viewer": "viewer", "hr": "hr_manager",
            "pm": "procurement_manager", "accounts": "accounts_manager",
        }
        for name, role in roles.items():
            db.add(CompanyMembership(
                company_id=company.id, user_id=users[name].id,
                role=role, is_active=True,
            ))
        attendance = CompanyCustomModule(
            company_id=company.id, created_by=users["admin"].id,
            name="Attendance", fields=ATTENDANCE_FIELDS,
        )
        employees = CompanyCustomModule(
            company_id=company.id, created_by=users["admin"].id,
            name="Employees",
            fields=[_field("employee_code"), _field("employee_name"),
                    _field("employment_status")],
        )
        db.add_all([attendance, employees])
        db.flush()
        db.add(CompanyCustomRecord(
            company_id=company.id, module_id=employees.id,
            created_by=users["admin"].id,
            data={"employee_code": "E-001", "employee_name": "Emp One",
                  "employment_status": "Active"},
        ))
        db.add(CompanyInfrastructureProfile(
            company_id=company.id, created_by=users["admin"].id,
            updated_by=users["admin"].id, deployment_mode="customer_hosted",
        ))
        db.commit()
        ids = {"company": company.id, "attendance": attendance.id,
               "admin_id": users["admin"].id}
        tokens = {
            name: create_access_token(str(user.id), mfa_verified=True)
            for name, user in users.items()
        }

    with TestClient(application) as client:
        yield client, engine, ids, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, token):
    client.headers.update({"Authorization": "Bearer " + token})


def devices_url(ids):
    return (
        f"/procurement/companies/{ids['company']}/developer/modules/"
        f"{ids['attendance']}/attendance/devices"
    )


def punch_url(ids):
    return devices_url(ids).rsplit("/devices", 1)[0] + "/biometric-events"


def make_device(client, ids, tokens, name="GATE-01"):
    auth(client, tokens["admin"])
    response = client.post(devices_url(ids), json={"device_name": name})
    assert response.status_code == 201, response.text
    return response.json()


def punch(client, ids, token, *, event_id, when, device_id="GATE-01"):
    return client.post(
        punch_url(ids),
        headers={"X-Company-Device-Token": token},
        json={
            "employee_code": "E-001", "device_id": device_id,
            "event_id": event_id, "timestamp": when.isoformat(),
            "event_type": "check_in",
        },
    )


def test_biometric_token_has_expiry_and_list_shows_it(ctx):
    client, engine, ids, tokens = ctx
    device = make_device(client, ids, tokens)
    assert device["expires_at"] is not None
    expires = datetime.fromisoformat(device["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    assert timedelta(days=179) < expires - datetime.now(timezone.utc) <= timedelta(days=180)

    auth(client, tokens["admin"])
    listed = client.get(devices_url(ids))
    assert listed.status_code == 200, listed.text
    row = listed.json()[0]
    assert row["expires_at"] is not None
    assert row["is_expired"] is False


def test_fresh_punch_accepted_and_duplicate_idempotent(ctx):
    client, engine, ids, tokens = ctx
    device = make_device(client, ids, tokens)
    when = datetime.now(timezone.utc) - timedelta(hours=1)
    first = punch(client, ids, device["token"], event_id="evt-1", when=when)
    assert first.status_code == 201, first.text
    assert first.json()["duplicate"] is False
    again = punch(client, ids, device["token"], event_id="evt-1", when=when)
    assert again.status_code == 201, again.text
    assert again.json()["duplicate"] is True


def test_stale_and_future_punches_rejected(ctx):
    client, engine, ids, tokens = ctx
    device = make_device(client, ids, tokens)
    stale = punch(
        client, ids, device["token"], event_id="evt-old",
        when=datetime.now(timezone.utc) - timedelta(days=30),
    )
    assert stale.status_code == 422, stale.text
    future = punch(
        client, ids, device["token"], event_id="evt-future",
        when=datetime.now(timezone.utc) + timedelta(days=3),
    )
    assert future.status_code == 422, future.text


def test_expired_biometric_token_rejected(ctx):
    client, engine, ids, tokens = ctx
    device = make_device(client, ids, tokens)
    with Session(engine) as db:
        row = db.get(CompanyBiometricDeviceToken, device["id"])
        row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    response = punch(
        client, ids, device["token"], event_id="evt-x",
        when=datetime.now(timezone.utc),
    )
    assert response.status_code == 401, response.text


def test_legacy_biometric_token_without_expiry_ages_out(ctx):
    client, engine, ids, tokens = ctx
    device = make_device(client, ids, tokens)
    with Session(engine) as db:
        row = db.get(CompanyBiometricDeviceToken, device["id"])
        row.expires_at = None
        row.created_at = datetime.now(timezone.utc) - timedelta(days=181)
        db.commit()
    response = punch(
        client, ids, device["token"], event_id="evt-legacy",
        when=datetime.now(timezone.utc),
    )
    assert response.status_code == 401, response.text


def enroll(client, ids, tokens):
    auth(client, tokens["admin"])
    response = client.post(
        f"/procurement/companies/{ids['company']}/infrastructure/connector/enroll"
    )
    assert response.status_code == 200, response.text
    return response.json()


def heartbeat(client, token):
    return client.post(
        "/procurement/infrastructure/connector/heartbeat",
        headers={"Authorization": "Bearer " + token},
        json={
            "connector_version": "1.0.0", "health_status": "healthy",
            "backup_status": "current", "capabilities": ["api_health"],
        },
    )


def test_connector_enroll_sets_expiry_and_heartbeat_works(ctx):
    client, engine, ids, tokens = ctx
    enrolled = enroll(client, ids, tokens)
    assert enrolled["connector"]["expires_at"] is not None
    assert enrolled["connector"]["is_expired"] is False
    assert heartbeat(client, enrolled["token"]).status_code == 200


def test_expired_connector_token_rejected(ctx):
    client, engine, ids, tokens = ctx
    enrolled = enroll(client, ids, tokens)
    with Session(engine) as db:
        row = db.scalar(select(CompanyInfrastructureConnector))
        row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    assert heartbeat(client, enrolled["token"]).status_code == 401


def test_legacy_connector_without_expiry_ages_out(ctx):
    client, engine, ids, tokens = ctx
    enrolled = enroll(client, ids, tokens)
    with Session(engine) as db:
        row = db.scalar(select(CompanyInfrastructureConnector))
        row.expires_at = None
        row.created_at = datetime.now(timezone.utc) - timedelta(days=366)
        db.commit()
    assert heartbeat(client, enrolled["token"]).status_code == 401


def test_heartbeat_rejected_for_inactive_company(ctx):
    client, engine, ids, tokens = ctx
    enrolled = enroll(client, ids, tokens)
    with Session(engine) as db:
        company = db.get(Company, ids["company"])
        company.is_active = False
        db.commit()
    assert heartbeat(client, enrolled["token"]).status_code == 404


def test_infrastructure_read_roles_restricted(ctx):
    client, engine, ids, tokens = ctx
    enroll(client, ids, tokens)
    for name in ("viewer", "hr"):
        auth(client, tokens[name])
        for suffix in ("infrastructure/profile", "infrastructure/connector"):
            response = client.get(
                f"/procurement/companies/{ids['company']}/{suffix}"
            )
            assert response.status_code == 403, (name, suffix, response.text)
    for name in ("admin", "pm", "accounts"):
        auth(client, tokens[name])
        for suffix in ("infrastructure/profile", "infrastructure/connector"):
            response = client.get(
                f"/procurement/companies/{ids['company']}/{suffix}"
            )
            assert response.status_code == 200, (name, suffix, response.text)
