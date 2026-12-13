"""PostgreSQL integration tests for concurrent biometric event ingestion.

These tests use an isolated schema in the disposable CI PostgreSQL database.
They exercise the real FastAPI endpoint and PostgreSQL advisory transaction lock;
SQLite tests alone cannot validate this concurrency guarantee.
"""
import hashlib
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.db import Base, get_db
from app.models import User
from app.procurement.developer_extensions import (
    CompanyBiometricDeviceToken,
    CompanyBiometricEvent,
    CompanyCustomModule,
    CompanyCustomRecord,
    router as developer_extensions_router,
)
from app.procurement.developer_models import CompanyDevelopmentRequest
from app.procurement.models import Company


POSTGRES_BIOMETRIC_TABLES = [
    User.__table__,
    Company.__table__,
    CompanyDevelopmentRequest.__table__,
    CompanyCustomModule.__table__,
    CompanyCustomRecord.__table__,
    CompanyBiometricDeviceToken.__table__,
    CompanyBiometricEvent.__table__,
]


@pytest.fixture
def postgres_biometric_app():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        pytest.skip("PostgreSQL biometric concurrency tests require explicit opt-in")
    url = os.environ.get("TEST_POSTGRES_URL", "")
    if not url.startswith(("postgresql://", "postgresql+psycopg://")):
        pytest.skip("TEST_POSTGRES_URL must point to the disposable PostgreSQL CI database")

    engine = create_engine(url, pool_size=8, max_overflow=4, pool_pre_ping=True)
    schema = "nova_biometric_" + uuid.uuid4().hex[:12]
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_engine = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(bind=scoped_engine, tables=POSTGRES_BIOMETRIC_TABLES)

    app = FastAPI()
    app.include_router(developer_extensions_router)
    observed_tenant_contexts = []

    def override_get_db():
        with Session(scoped_engine) as db:
            try:
                yield db
            finally:
                observed_tenant_contexts.append(
                    db.info.get("nova.tenant_company_id")
                )

    app.dependency_overrides[get_db] = override_get_db

    raw_device_token = "test-device-token-" + uuid.uuid4().hex
    with Session(scoped_engine) as db:
        user = User(
            email=f"biometric-{uuid.uuid4().hex[:8]}@example.test",
            email_verified=True,
            full_name="Biometric Test Owner",
            hashed_password="unused",
            role="client",
        )
        company = Company(name="Biometric Concurrency Test")
        foreign_company = Company(name="Biometric Foreign Tenant Test")
        db.add_all([user, company, foreign_company])
        db.flush()

        employee_module = CompanyCustomModule(
            company_id=company.id,
            created_by=user.id,
            name="Employees and Leave",
            fields=[
                {"key": "employee_name", "label": "Employee", "type": "text", "required": True, "options": []},
                {"key": "employee_code", "label": "Employee code", "type": "text", "required": True, "options": []},
                {"key": "employment_status", "label": "Status", "type": "select", "required": True, "options": ["Active", "On leave"]},
            ],
            is_active=True,
            is_published=True,
        )
        attendance_module = CompanyCustomModule(
            company_id=company.id,
            created_by=user.id,
            name="Attendance",
            fields=[
                {"key": "employee_code", "label": "Employee code", "type": "text", "required": True, "options": []},
                {"key": "employee_name", "label": "Employee", "type": "text", "required": True, "options": []},
                {"key": "date", "label": "Date", "type": "date", "required": True, "options": []},
                {"key": "check_in", "label": "Check in", "type": "text", "required": False, "options": []},
                {"key": "check_out", "label": "Check out", "type": "text", "required": False, "options": []},
                {"key": "status", "label": "Status", "type": "select", "required": True, "options": ["Present", "Late", "Absent", "Remote"]},
                {"key": "source", "label": "Source", "type": "select", "required": False, "options": ["Manual", "Biometric device", "Import"]},
                {"key": "device_id", "label": "Device", "type": "text", "required": False, "options": []},
                {"key": "biometric_event_id", "label": "Event", "type": "text", "required": False, "options": []},
                {"key": "biometric_event_ids", "label": "Events", "type": "text", "required": False, "options": []},
            ],
            is_active=True,
            is_published=True,
        )
        db.add_all([employee_module, attendance_module])
        db.flush()
        request = CompanyDevelopmentRequest(
            company_id=company.id,
            created_by=user.id,
            request_text="HR employees and attendance",
            language="en",
            status="approved_for_sandbox",
            proposed_plan={
                "sandbox_module_id": employee_module.id,
                "related_module_ids": [attendance_module.id],
            },
            approved_by=user.id,
            approved_at=datetime.now(timezone.utc),
        )
        employee = CompanyCustomRecord(
            company_id=company.id,
            module_id=employee_module.id,
            created_by=user.id,
            data={
                "employee_name": "Test Employee",
                "employee_code": "E-POSTGRES-1",
                "employment_status": "Active",
            },
        )
        device = CompanyBiometricDeviceToken(
            company_id=company.id,
            module_id=attendance_module.id,
            created_by=user.id,
            device_name="GATE-PG-01",
            token_hash=hashlib.sha256(raw_device_token.encode("utf-8")).hexdigest(),
            is_active=True,
        )
        same_company_other_module = CompanyCustomModule(
            company_id=company.id,
            created_by=user.id,
            name="Other Attendance",
            fields=[],
            is_active=True,
            is_published=True,
        )
        foreign_attendance_module = CompanyCustomModule(
            company_id=foreign_company.id,
            created_by=user.id,
            name="Foreign Attendance",
            fields=[],
            is_active=True,
            is_published=True,
        )
        db.add_all([same_company_other_module, foreign_attendance_module])
        db.flush()
        same_company_other_raw_token = "other-module-device-token-" + uuid.uuid4().hex
        same_company_other_device = CompanyBiometricDeviceToken(
            company_id=company.id,
            module_id=same_company_other_module.id,
            created_by=user.id,
            device_name="OTHER-MODULE-GATE",
            token_hash=hashlib.sha256(same_company_other_raw_token.encode("utf-8")).hexdigest(),
            is_active=True,
        )
        foreign_raw_device_token = "foreign-device-token-" + uuid.uuid4().hex
        foreign_device = CompanyBiometricDeviceToken(
            company_id=foreign_company.id,
            module_id=foreign_attendance_module.id,
            created_by=user.id,
            device_name="FOREIGN-GATE-01",
            token_hash=hashlib.sha256(foreign_raw_device_token.encode("utf-8")).hexdigest(),
            is_active=True,
        )
        db.add_all([request, employee, device, same_company_other_device, foreign_device])
        db.commit()
        ids = {
            "company_id": company.id,
            "attendance_module_id": attendance_module.id,
        }
        foreign_token = foreign_raw_device_token
        other_module_token = same_company_other_raw_token

    try:
        yield {
            "app": app,
            "engine": scoped_engine,
            "ids": ids,
            "token": raw_device_token,
            "foreign_token": foreign_token,
            "other_module_token": other_module_token,
            "observed_tenant_contexts": observed_tenant_contexts,
        }
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=scoped_engine, tables=POSTGRES_BIOMETRIC_TABLES)
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()



def test_biometric_event_model_matches_migration_managed_foreign_keys():
    # The Alembic migration intentionally manages only the company FK until
    # Developer extension parent tables have migration-backed lifecycles.
    foreign_key_columns = {
        foreign_key.parent.name
        for foreign_key in CompanyBiometricEvent.__table__.foreign_keys
    }
    assert foreign_key_columns == {"company_id"}


def _post_concurrently(app, url, token, payloads):
    start_together = Barrier(len(payloads))

    def send(payload):
        with TestClient(app) as client:
            start_together.wait(timeout=10)
            return client.post(
                url,
                json=payload,
                headers={"X-Company-Device-Token": token},
            )

    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        return list(pool.map(send, payloads))


def _endpoint_url(ids):
    return (
        f"/procurement/companies/{ids['company_id']}/developer/modules/"
        f"{ids['attendance_module_id']}/attendance/biometric-events"
    )



def test_postgres_biometric_ingestion_sets_verified_tenant_context(postgres_biometric_app):
    context = postgres_biometric_app
    payload = {
        "employee_code": "E-POSTGRES-1",
        "device_id": "GATE-PG-01",
        "event_id": "pg-event-tenant-context-001",
        "timestamp": "2026-12-12T08:01:00+04:00",
        "event_type": "check_in",
    }
    with TestClient(context["app"]) as client:
        response = client.post(
            _endpoint_url(context["ids"]),
            json=payload,
            headers={"X-Company-Device-Token": context["token"]},
        )
    assert response.status_code == 201, response.text
    assert context["observed_tenant_contexts"] == [
        context["ids"]["company_id"]
    ]

def test_postgres_concurrent_replay_creates_one_event_and_one_attendance_row(postgres_biometric_app):
    context = postgres_biometric_app
    payload = {
        "employee_code": "E-POSTGRES-1",
        "device_id": "GATE-PG-01",
        "event_id": "pg-event-replay-001",
        "timestamp": "2026-12-10T08:01:00+04:00",
        "event_type": "check_in",
    }
    responses = _post_concurrently(
        context["app"], _endpoint_url(context["ids"]), context["token"], [payload, payload]
    )
    assert [response.status_code for response in responses] == [201, 201], [
        response.text for response in responses
    ]
    bodies = [response.json() for response in responses]
    assert sorted(body["duplicate"] for body in bodies) == [False, True]
    assert bodies[0]["record"]["id"] == bodies[1]["record"]["id"]

    with Session(context["engine"]) as db:
        assert db.scalar(select(func.count()).select_from(CompanyBiometricEvent)) == 1
        attendance_rows = db.scalars(select(CompanyCustomRecord).where(
            CompanyCustomRecord.company_id == context["ids"]["company_id"],
            CompanyCustomRecord.module_id == context["ids"]["attendance_module_id"],
        )).all()
        assert len(attendance_rows) == 1
        assert attendance_rows[0].data["check_in"] == "08:01:00"


def test_postgres_concurrent_checkin_checkout_preserves_one_daily_row(postgres_biometric_app):
    context = postgres_biometric_app
    url = _endpoint_url(context["ids"])
    base = {
        "employee_code": "E-POSTGRES-1",
        "device_id": "GATE-PG-01",
    }
    check_in = {
        **base,
        "event_id": "pg-event-checkin-002",
        "timestamp": "2026-12-11T08:00:00+04:00",
        "event_type": "check_in",
    }
    check_out = {
        **base,
        "event_id": "pg-event-checkout-002",
        "timestamp": "2026-12-11T17:00:00+04:00",
        "event_type": "check_out",
    }
    responses = _post_concurrently(
        context["app"], url, context["token"], [check_in, check_out]
    )
    assert responses[0].status_code == 201, responses[0].text
    if responses[1].status_code == 409:
        # The checkout acquired the employee/day lock first. It must not create
        # a partial row; retry after the successful check-in is then valid.
        with TestClient(context["app"]) as client:
            retry = client.post(
                url, json=check_out,
                headers={"X-Company-Device-Token": context["token"]},
            )
        assert retry.status_code == 201, retry.text
    else:
        assert responses[1].status_code == 201, responses[1].text

    with Session(context["engine"]) as db:
        attendance_rows = db.scalars(select(CompanyCustomRecord).where(
            CompanyCustomRecord.company_id == context["ids"]["company_id"],
            CompanyCustomRecord.module_id == context["ids"]["attendance_module_id"],
        )).all()
        assert len(attendance_rows) == 1
        assert attendance_rows[0].data["check_in"] == "08:00:00"
        assert attendance_rows[0].data["check_out"] == "17:00:00"
        assert db.scalar(select(func.count()).select_from(CompanyBiometricEvent)) == 2



def test_postgres_biometric_token_cannot_cross_company_boundary(postgres_biometric_app):
    context = postgres_biometric_app
    payload = {
        "employee_code": "E-POSTGRES-1",
        "device_id": "FOREIGN-GATE-01",
        "event_id": "pg-event-cross-company-token-001",
        "timestamp": "2026-12-12T08:01:00+04:00",
        "event_type": "check_in",
    }
    with TestClient(context["app"]) as client:
        response = client.post(
            _endpoint_url(context["ids"]),
            json=payload,
            headers={"X-Company-Device-Token": context["foreign_token"]},
        )
    assert response.status_code == 401, response.text
    # A token rejected before exact company/module verification must not bind
    # any tenant context to this request Session.
    assert context["observed_tenant_contexts"] == [None]



def test_postgres_biometric_token_cannot_cross_module_boundary(postgres_biometric_app):
    context = postgres_biometric_app
    payload = {
        "employee_code": "E-POSTGRES-1",
        "device_id": "OTHER-MODULE-GATE",
        "event_id": "pg-event-cross-module-token-001",
        "timestamp": "2026-12-12T08:01:00+04:00",
        "event_type": "check_in",
    }
    with TestClient(context["app"]) as client:
        response = client.post(
            _endpoint_url(context["ids"]),
            json=payload,
            headers={"X-Company-Device-Token": context["other_module_token"]},
        )
    assert response.status_code == 401, response.text
    assert context["observed_tenant_contexts"] == [None]
