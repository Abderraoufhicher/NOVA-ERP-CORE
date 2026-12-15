import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement import developer as developer_module
from app.procurement import developer_extensions as developer_extensions_module
from app.procurement.developer import router as developer_router
from app.procurement.developer_extensions import router as developer_extensions_router
from app.procurement.hr_workflow import router as hr_workflow_router
from app.procurement.infrastructure import (
    router as infrastructure_router,
)
from app.procurement import developer_runner as developer_runner_module
from app.procurement.developer_runner import router as developer_runner_router
from app.procurement.developer_models import CompanyDevelopmentAudit, CompanyDevelopmentRequest
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token


@pytest.fixture
def developer_client():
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
    application.include_router(developer_router)
    application.include_router(developer_extensions_router)
    application.include_router(hr_workflow_router)
    application.include_router(infrastructure_router)
    application.include_router(developer_runner_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        owner = User(email="owner-a@example.com", email_verified=True, full_name="Owner A", hashed_password="unused", role="client")
        other_owner = User(email="owner-b@example.com", email_verified=True, full_name="Owner B", hashed_password="unused", role="client")
        manager = User(email="manager-a@example.com", email_verified=True, full_name="Manager A", hashed_password="unused", role="client")
        hr_manager = User(email="hr-a@example.com", email_verified=True, full_name="HR Manager A", hashed_password="unused", role="client")
        company_a = Company(name="Company A")
        company_b = Company(name="Company B")
        db.add_all([owner, other_owner, manager, hr_manager, company_a, company_b])
        db.flush()
        owner_membership = CompanyMembership(company_id=company_a.id, user_id=owner.id, role="company_admin", is_active=True)
        other_membership = CompanyMembership(company_id=company_b.id, user_id=other_owner.id, role="company_admin", is_active=True)
        manager_membership = CompanyMembership(company_id=company_a.id, user_id=manager.id, role="procurement_manager", is_active=True)
        hr_membership = CompanyMembership(company_id=company_a.id, user_id=hr_manager.id, role="hr_manager", is_active=True)
        db.add_all([owner_membership, other_membership, manager_membership, hr_membership])
        db.flush()
        db.commit()
        tokens = {
            "owner": create_access_token(str(owner.id), mfa_verified=True),
            "other_owner": create_access_token(str(other_owner.id), mfa_verified=True),
            "manager": create_access_token(str(manager.id), mfa_verified=True),
            "hr": create_access_token(str(hr_manager.id), mfa_verified=True),
        }
        ids = {"a": company_a.id, "b": company_b.id, "owner_membership": owner_membership.id,
               "manager_membership": manager_membership.id, "hr_membership": hr_membership.id}

    with TestClient(application) as client:
        yield client, ids, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, token):
    client.headers.update({"Authorization": "Bearer " + token})



def test_asi1_developer_plan_is_schema_validated_and_sends_only_module_metadata(monkeypatch):
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.example.test")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)
    payload_plan = {
        "summary": "Create a company-only asset register.",
        "domain": "asset_management",
        "modules": [{
            "name": "Company Assets",
            "description": "Track company equipment.",
            "fields": [{
                "key": "asset_name", "label": "Asset name", "type": "text",
                "required": True, "options": []
            }]
        }],
        "implementation_steps": ["Review the draft", "Run isolation tests"],
        "security_controls": ["company_id scoping", "owner approval"],
        "risks": ["Duplicate records"],
        "requires_owner_approval": True,
    }

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"provider": "ASI:One", "model": "asi1", "status": "completed",
                    "answer": json.dumps(payload_plan)}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.request = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            self.request = {"url": url, **kwargs}
            captured["request"] = self.request
            return FakeResponse()

    captured = {}
    monkeypatch.setattr(developer_module.httpx, "Client", FakeClient)
    result = developer_module._asi1_development_plan(
        "Add an asset register", "en", ["HR Requests"], "company_admin"
    )
    assert result["modules"][0]["name"] == "Company Assets"
    assert captured["request"]["json"]["task_type"] == "developer_plan"
    evidence = captured["request"]["json"]["evidence"]
    assert "HR Requests" in evidence
    assert "salary" not in evidence.lower()
    assert captured["request"]["headers"]["Authorization"] == "Bearer " + "T" * 48


def test_asi1_developer_plan_rejects_executable_or_unapproved_schema(monkeypatch):
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.example.test")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            invalid = {
                "summary": "Run custom code.",
                "domain": "custom",
                "modules": [{
                    "name": "Unsafe",
                    "description": "Executable module",
                    "fields": [{
                        "key": "payload", "label": "Payload", "type": "python",
                        "required": False, "options": []
                    }]
                }],
                "implementation_steps": ["Run generated Python"],
                "security_controls": ["Owner approval"],
                "risks": [],
                "requires_owner_approval": True,
            }
            return {"provider": "ASI:One", "model": "asi1", "status": "completed",
                    "answer": json.dumps(invalid)}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(developer_module.httpx, "Client", FakeClient)
    result = developer_module._asi1_development_plan(
        "Create a custom module", "en", [], "company_admin"
    )
    assert result is None



def test_infrastructure_preferences_are_company_scoped_and_audited(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    saved = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "customer_hosted",
            "data_region": "UAE",
            "data_classes": ["business_records", "employee_records", "documents"],
            "backup_mode": "customer_managed",
            "encryption_mode": "customer_managed_key",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["deployment_mode"] == "customer_hosted"
    assert saved.json()["status"] == "planning"
    assert "No customer server has been connected" in saved.json()["notice"]

    profile = client.get(f"/procurement/companies/{ids['a']}/infrastructure/profile")
    assert profile.status_code == 200
    assert profile.json()["configured"] is True

    auth(client, tokens["other_owner"])
    foreign = client.get(f"/procurement/companies/{ids['a']}/infrastructure/profile")
    assert foreign.status_code == 403
    own = client.get(f"/procurement/companies/{ids['b']}/infrastructure/profile")
    assert own.status_code == 200 and own.json()["configured"] is False


def test_only_company_admin_can_change_infrastructure_and_secrets_are_rejected(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["manager"])
    denied = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "hybrid",
            "data_classes": ["business_records"],
            "backup_mode": "hybrid",
            "encryption_mode": "hybrid",
        },
    )
    assert denied.status_code == 403

    auth(client, tokens["owner"])
    secret_attempt = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "customer_hosted",
            "data_classes": ["business_records"],
            "backup_mode": "customer_managed",
            "encryption_mode": "customer_managed_key",
            "database_password": "must-never-be-accepted",
        },
    )
    assert secret_attempt.status_code == 422

    invalid_class = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "customer_hosted",
            "data_classes": ["api_credentials"],
            "backup_mode": "customer_managed",
            "encryption_mode": "customer_managed_key",
        },
    )
    assert invalid_class.status_code == 422


def test_company_owner_can_submit_and_approve_company_scoped_request(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Add a dedicated HR module to our company workspace", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    assert created.json()["status"] == "submitted"

    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Proceed to isolated tests"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved_for_sandbox"

    rows = client.get(f"/procurement/companies/{ids['a']}/developer/requests")
    assert rows.status_code == 200
    assert [row["id"] for row in rows.json()] == [request_id]


def test_company_data_is_not_visible_across_company_boundaries(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Add an internal project tracking section", "language": "en"},
    )
    assert created.status_code == 201

    auth(client, tokens["other_owner"])
    foreign_list = client.get(f"/procurement/companies/{ids['a']}/developer/requests")
    foreign_create = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Try to modify another company's account", "language": "en"},
    )
    assert foreign_list.status_code == 403
    assert foreign_create.status_code == 403

    own_list = client.get(f"/procurement/companies/{ids['b']}/developer/requests")
    assert own_list.status_code == 200
    assert own_list.json() == []


def test_procurement_manager_can_submit_but_cannot_approve(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["manager"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Add a material request dashboard for procurement", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    decision = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": ""},
    )
    assert decision.status_code == 403


def test_development_request_requires_authenticated_company_member(developer_client):
    client, ids, _ = developer_client
    response = client.get(f"/procurement/companies/{ids['a']}/developer/requests")
    assert response.status_code == 401



def test_owner_can_create_company_module_and_records_are_company_isolated(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={
            "name": "HR Requests",
            "description": "Company-only HR register",
            "fields": [
                {"key": "employee_name", "label": "Employee", "type": "text", "required": True},
                {"key": "days", "label": "Days", "type": "number", "required": True},
                {"key": "status", "label": "Status", "type": "select", "options": ["Pending", "Approved"]},
            ],
        },
    )
    assert created.status_code == 201, created.text
    module_id = created.json()["id"]

    record = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        json={"data": {"employee_name": "Test User", "days": 3, "status": "Pending"}},
    )
    assert record.status_code == 201, record.text
    assert record.json()["data"]["days"] == 3

    auth(client, tokens["other_owner"])
    foreign = client.get(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records"
    )
    assert foreign.status_code == 403


def test_custom_module_rejects_unknown_fields_and_non_admin_creation(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["manager"])
    denied = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Private", "fields": [{"key": "title", "label": "Title", "type": "text"}]},
    )
    assert denied.status_code == 403

    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Assets", "fields": [{"key": "asset", "label": "Asset", "type": "text", "required": True}]},
    )
    assert created.status_code == 201
    invalid = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{created.json()['id']}/records",
        json={"data": {"unexpected": "value"}},
    )
    assert invalid.status_code == 422



def test_company_module_validates_dates_finite_numbers_and_select_options(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    invalid_options = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Bad options", "fields": [
            {"key": "state", "label": "State", "type": "select", "options": ["Open", "Open"]}
        ]},
    )
    assert invalid_options.status_code == 422

    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Validation", "fields": [
            {"key": "due_date", "label": "Due date", "type": "date"},
            {"key": "amount", "label": "Amount", "type": "number"},
        ]},
    )
    assert created.status_code == 201, created.text
    module_id = created.json()["id"]

    bad_date = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        json={"data": {"due_date": "tomorrow", "amount": 5}},
    )
    assert bad_date.status_code == 422

    bad_number = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        content='{"data":{"due_date":"2026-12-05","amount":Infinity}}',
        headers={"Content-Type": "application/json"},
    )
    assert bad_number.status_code == 422


def test_company_admin_can_archive_only_own_module(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Temporary", "fields": [{"key": "title", "label": "Title", "type": "text"}]},
    )
    assert created.status_code == 201, created.text
    module_id = created.json()["id"]

    auth(client, tokens["other_owner"])
    foreign_archive = client.delete(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}"
    )
    assert foreign_archive.status_code == 403

    auth(client, tokens["owner"])
    archived = client.delete(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}"
    )
    assert archived.status_code == 204
    listed = client.get(f"/procurement/companies/{ids['a']}/developer/modules")
    assert all(row["id"] != module_id for row in listed.json())



def test_approved_request_builds_idempotent_company_only_sandbox_module(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Add HR employee records and leave management", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    not_approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module",
        json={},
    )
    assert not_approved.status_code == 409

    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Approved for isolated sandbox"},
    )
    assert approved.status_code == 200

    built = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module",
        json={},
    )
    assert built.status_code == 201, built.text
    assert built.json()["module"]["name"] == "Employees and Leave"
    assert built.json()["request"]["test_report"] is None
    workspace = built.json()["workspace"]
    assert workspace["status"] == "ready"
    assert workspace["source_execution"] is False
    assert workspace["preview"]["source_files_changed"] == 0
    assert workspace["preview"]["module_count"] == 6
    assert len(workspace["snapshot_digest"]) == 64
    assert len(built.json()["modules"]) == 6

    sandbox_tests = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/test-sandbox"
    )
    assert sandbox_tests.status_code == 200, sandbox_tests.text
    assert sandbox_tests.json()["test_report"]["passed"] is True
    assert any(check["name"] == "workspace_integrity" and check["passed"] for check in sandbox_tests.json()["test_report"]["checks"])
    published = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/publish-sandbox"
    )
    assert published.status_code == 200, published.text
    reopened = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module"
    )
    assert reopened.status_code == 201, reopened.text
    assert reopened.json()["workspace"]["status"] == "published"
    module_id = built.json()["module"]["id"]
    employee = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        json={"data": {
            "employee_name": "Test Employee", "employee_code": "E-001", "email": "owner-a@example.com",
            "annual_leave_balance": 10, "employment_status": "Active",
        }},
    )
    assert employee.status_code == 201, employee.text
    leave_module = next(row for row in built.json()["modules"] if row["name"] == "Leave Requests")
    # The old generic leave register is intentionally closed to prevent bypassing
    # the mandatory employee -> direct manager -> HR approval chain.
    legacy_leave = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{leave_module['id']}/records",
        json={"data": {
            "employee_code": "E-001", "employee_name": "Test Employee",
            "leave_type": "Annual", "start_date": "2026-12-10",
            "end_date": "2026-12-12", "days": 3,
        }},
    )
    assert legacy_leave.status_code == 409, legacy_leave.text

    employee_profiles = client.get(f"/procurement/companies/{ids['a']}/hr/employees")
    assert employee_profiles.status_code == 200, employee_profiles.text
    owner_profile = next(row for row in employee_profiles.json() if row["membership_id"] == ids["owner_membership"])
    configured = client.put(
        f"/procurement/companies/{ids['a']}/hr/employees/{ids['owner_membership']}",
        json={"department": "Procurement", "direct_manager_membership_id": ids["manager_membership"],
              "annual_leave_balance": 10},
    )
    assert configured.status_code == 200, configured.text

    leave = client.post(
        f"/procurement/companies/{ids['a']}/hr/leave-requests",
        json={"leave_type": "Annual", "start_date": "2026-12-10",
              "end_date": "2026-12-12", "days": 3, "reason": "Annual leave"},
    )
    assert leave.status_code == 201, leave.text
    leave_id = leave.json()["id"]
    assert leave.json()["status"] == "pending_manager"

    auth(client, tokens["manager"])
    manager_inbox = client.get(f"/procurement/companies/{ids['a']}/hr/leave-requests")
    assert manager_inbox.status_code == 200
    assert any(row["id"] == leave_id for row in manager_inbox.json())
    manager_notifications = client.get(f"/procurement/companies/{ids['a']}/hr/notifications")
    assert manager_notifications.status_code == 200
    notification = next(row for row in manager_notifications.json() if row["request_id"] == leave_id)
    marked = client.post(f"/procurement/companies/{ids['a']}/hr/notifications/{notification['id']}/read")
    assert marked.status_code == 200 and marked.json()["read"] is True

    auth(client, tokens["hr"])
    premature_hr = client.post(
        f"/procurement/companies/{ids['a']}/hr/leave-requests/{leave_id}/hr-decision",
        json={"decision": "approve"},
    )
    assert premature_hr.status_code == 409

    auth(client, tokens["manager"])
    manager_approved = client.post(
        f"/procurement/companies/{ids['a']}/hr/leave-requests/{leave_id}/manager-decision",
        json={"decision": "approve", "note": "Approved by direct manager"},
    )
    assert manager_approved.status_code == 200, manager_approved.text
    assert manager_approved.json()["status"] == "pending_hr"

    auth(client, tokens["hr"])
    hr_inbox = client.get(f"/procurement/companies/{ids['a']}/hr/leave-requests")
    assert hr_inbox.status_code == 200
    assert any(row["id"] == leave_id for row in hr_inbox.json())
    # An unrelated module deliberately repeats the employee email and balance
    # field; leave approval must not synchronize into this module.
    auth(client, tokens["owner"])
    unrelated_hr = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={"name": "Unrelated Payroll Notes", "fields": [
            {"key": "email", "label": "Email", "type": "text"},
            {"key": "annual_leave_balance", "label": "Balance", "type": "number"},
        ]},
    )
    assert unrelated_hr.status_code == 201
    unrelated_hr_record = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{unrelated_hr.json()['id']}/records",
        json={"data": {"email": "owner-a@example.com", "annual_leave_balance": 99}},
    )
    assert unrelated_hr_record.status_code == 201
    auth(client, tokens["hr"])
    final_approved = client.post(
        f"/procurement/companies/{ids['a']}/hr/leave-requests/{leave_id}/hr-decision",
        json={"decision": "approve", "note": "Final HR approval"},
    )
    assert final_approved.status_code == 200, final_approved.text
    assert final_approved.json()["status"] == "approved"

    final_balance = client.get(f"/procurement/companies/{ids['a']}/hr/employees")
    assert final_balance.status_code == 200
    owner_after = next(row for row in final_balance.json() if row["membership_id"] == ids["owner_membership"])
    assert owner_after["annual_leave_balance"] == 7
    history = client.get(f"/procurement/companies/{ids['a']}/hr/leave-requests/{leave_id}/history")
    assert history.status_code == 200
    assert [event["action"] for event in history.json()] == ["submitted", "manager_approved", "hr_approved"]
    owner_notifications = client.get(f"/procurement/companies/{ids['a']}/hr/notifications")
    assert owner_notifications.status_code == 200
    assert any(row["request_id"] == leave_id for row in owner_notifications.json())

    unrelated_after = client.get(
        f"/procurement/companies/{ids['a']}/developer/modules/{unrelated_hr.json()['id']}/records"
    )
    assert unrelated_after.status_code == 200
    assert unrelated_after.json()[0]["data"]["annual_leave_balance"] == 99

    employee_rows = client.get(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records"
    )
    assert employee_rows.status_code == 200
    assert employee_rows.json()[0]["data"]["annual_leave_balance"] == 7

    auth(client, tokens["owner"])


    auth(client, tokens["owner"])
    attendance_module = next(row for row in built.json()["modules"] if row["name"] == "Attendance")
    attendance_base = f"/procurement/companies/{ids['a']}/developer/modules/{attendance_module['id']}/attendance"
    device = client.post(attendance_base + "/devices", json={"device_name": "GATE-01"})
    assert device.status_code == 201, device.text
    device_token = device.json()["token"]
    punch_url = attendance_base + "/biometric-events"
    check_in_payload = {
        "employee_code": "E-001", "device_id": "GATE-01",
        "event_id": "evt-checkin-001", "timestamp": "2026-12-10T08:01:00+04:00",
        "event_type": "check_in",
    }
    check_in = client.post(punch_url, json=check_in_payload, headers={"X-Company-Device-Token": device_token})
    assert check_in.status_code == 201, check_in.text
    assert check_in.json()["record"]["data"]["check_in"] == "08:01:00"
    duplicate_punch = client.post(punch_url, json=check_in_payload, headers={"X-Company-Device-Token": device_token})
    assert duplicate_punch.status_code == 201
    assert duplicate_punch.json()["duplicate"] is True
    reused_event_id = client.post(punch_url, headers={"X-Company-Device-Token": device_token}, json={
        **check_in_payload, "employee_code": "NOT-THE-ORIGINAL-EMPLOYEE",
    })
    assert reused_event_id.status_code == 409
    check_out = client.post(punch_url, headers={"X-Company-Device-Token": device_token}, json={
        **check_in_payload, "event_id": "evt-checkout-001",
        "timestamp": "2026-12-10T17:05:00+04:00", "event_type": "check_out",
    })
    assert check_out.status_code == 201, check_out.text
    assert check_out.json()["record"]["data"]["check_out"] == "17:05:00"
    duplicate_employee = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        json={"data": {
            "employee_name": "Duplicate Employee", "employee_code": "E-001",
            "email": "duplicate@example.com", "annual_leave_balance": 5,
            "employment_status": "Active",
        }},
    )
    assert duplicate_employee.status_code == 201
    ambiguous_employee = client.post(punch_url, headers={"X-Company-Device-Token": device_token}, json={
        **check_in_payload, "employee_code": "E-001", "event_id": "evt-ambiguous-employee",
        "timestamp": "2026-12-10T09:00:00+04:00",
    })
    assert ambiguous_employee.status_code == 409
    auth(client, tokens["owner"])

    repeated = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module",
        json={},
    )
    assert repeated.status_code == 201
    assert repeated.json()["reused"] is True
    assert repeated.json()["module"]["id"] == module_id

    auth(client, tokens["other_owner"])
    foreign = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module",
        json={},
    )
    assert foreign.status_code == 403


def test_payroll_calculates_totals_and_enforces_approval_transitions(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules",
        json={
            "name": "Payroll",
            "fields": [
                {"key": "employee_code", "label": "Employee ID", "type": "text", "required": True},
                {"key": "employee_name", "label": "Employee", "type": "text", "required": True},
                {"key": "pay_period", "label": "Period", "type": "text", "required": True},
                {"key": "basic_salary", "label": "Basic", "type": "number", "required": True},
                {"key": "allowances", "label": "Allowances", "type": "number"},
                {"key": "overtime", "label": "Overtime", "type": "number"},
                {"key": "deductions", "label": "Deductions", "type": "number"},
                {"key": "gross_pay", "label": "Gross", "type": "number"},
                {"key": "net_pay", "label": "Net", "type": "number"},
                {"key": "status", "label": "Status", "type": "select", "options": ["Draft", "Approved", "Paid"]},
                {"key": "approval_note", "label": "Approval note", "type": "text"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    module_id = created.json()["id"]
    record = client.post(
        f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records",
        json={"data": {
            "employee_code": "E-002", "employee_name": "Payroll Test",
            "pay_period": "2026-12", "basic_salary": 5000,
            "allowances": 500, "overtime": 100, "deductions": 200,
        }},
    )
    assert record.status_code == 201, record.text
    assert record.json()["data"]["gross_pay"] == 5600
    assert record.json()["data"]["net_pay"] == 5400
    assert record.json()["data"]["status"] == "Draft"
    record_id = record.json()["id"]
    decision_url = f"/procurement/companies/{ids['a']}/developer/modules/{module_id}/records/{record_id}/payroll-decision"
    auth(client, tokens["manager"])
    forbidden = client.post(decision_url, json={"decision": "Approved"})
    assert forbidden.status_code == 403
    auth(client, tokens["owner"])
    approved = client.post(decision_url, json={"decision": "Approved", "note": "Checked"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "Approved"
    paid = client.post(decision_url, json={"decision": "Paid"})
    assert paid.status_code == 409, paid.text
    assert "settlement is not implemented" in paid.json()["detail"].lower()



def test_free_developer_analysis_is_company_scoped_and_does_not_deploy(developer_client, monkeypatch):
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_TOKEN", raising=False)
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a project management system with budgets, costs, tasks and weekly reports", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    analysis = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/analyze"
    )
    assert analysis.status_code == 200, analysis.text
    plan = analysis.json()
    assert plan["engine"] == "nova_offline_planner_v1"
    assert plan["mode"] == "deterministic_free_planner"
    assert plan["model_used"] is None
    assert plan["domain"] == "project_management"
    assert "Project Cost Entries" in plan["suggested_modules"]
    assert plan["scope"] == "company_only"
    assert plan["requires_owner_approval_before_deploy"] is True
    assert plan["production_changed"] is False

    auth(client, tokens["other_owner"])
    foreign = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/analyze"
    )
    assert foreign.status_code == 403

    auth(client, tokens["manager"])
    wrong_company = client.post(
        f"/procurement/companies/{ids['b']}/developer/requests/{request_id}/analyze"
    )
    assert wrong_company.status_code == 403




def test_asi1_developer_plan_rejects_empty_modules_and_invalid_select_options(monkeypatch):
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_URL", "https://bridge.example.test")
    monkeypatch.setenv("NOVA_AGENT_BRIDGE_TOKEN", "T" * 48)

    class FakeResponse:
        def __init__(self, plan):
            self.plan = plan

        def raise_for_status(self):
            return None

        def json(self):
            return {"provider": "ASI:One", "model": "asi1", "status": "completed",
                    "answer": json.dumps(self.plan)}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return FakeResponse(current_plan["value"])

    monkeypatch.setattr(developer_module.httpx, "Client", FakeClient)
    empty_modules = {
        "summary": "No modules supplied.",
        "domain": "custom",
        "modules": [],
        "implementation_steps": ["Review"],
        "security_controls": ["Owner approval"],
        "risks": [],
        "requires_owner_approval": True,
    }
    current_plan = {"value": empty_modules}
    assert developer_module._asi1_development_plan("Create a module", "en", [], "company_admin") is None

    missing_options = {
        "summary": "Create a status register.",
        "domain": "custom",
        "modules": [{
            "name": "Status Register",
            "description": "Track statuses.",
            "fields": [{
                "key": "status", "label": "Status", "type": "select",
                "required": True, "options": []
            }]
        }],
        "implementation_steps": ["Review"],
        "security_controls": ["Owner approval"],
        "risks": [],
        "requires_owner_approval": True,
    }
    current_plan["value"] = missing_options
    assert developer_module._asi1_development_plan("Create a module", "en", [], "company_admin") is None


def test_approved_asi_plan_builds_only_typed_company_sandbox_modules(developer_client, monkeypatch):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    monkeypatch.setattr(
        developer_module,
        "_asi1_development_review",
        lambda *args, **kwargs: {
            "review_status": "pass",
            "summary": "The proposal is company-scoped and testable.",
            "acceptance_criteria": ["Every read and write is scoped to the company."],
            "test_cases": ["A foreign company cannot access the workspace."],
            "security_findings": ["No generated source code is executed."],
            "blocking_findings": [],
            "requires_owner_approval": True,
            "provider": "ASI:One",
            "model": "asi1",
            "role": "independent_ecc_engineering_review",
            "methodology": "nova-ecc-engineering-v1",
            "status": "reviewed_not_executed",
            "production_changed": False,
        },
    )
    monkeypatch.setattr(
        developer_module,
        "_asi1_development_plan",
        lambda *args, **kwargs: {
            "summary": "Build a company-only equipment register.",
            "domain": "asset_management",
            "modules": [
                {
                    "name": "Company Equipment",
                    "description": "Track equipment owned by this company.",
                    "fields": [
                        {"key": "asset_name", "label": "Asset name", "type": "text",
                         "required": True, "options": []},
                        {"key": "purchase_date", "label": "Purchase date", "type": "date",
                         "required": False, "options": []},
                    ],
                },
                {
                    "name": "Equipment Inspections",
                    "description": "Record equipment inspections.",
                    "fields": [
                        {"key": "inspection_date", "label": "Inspection date", "type": "date",
                         "required": True, "options": []},
                        {"key": "result", "label": "Result", "type": "select",
                         "required": True, "options": ["Pass", "Fail"]},
                    ],
                },
            ],
            "implementation_steps": ["Review", "Test"],
            "security_controls": ["company_id isolation", "owner approval"],
            "risks": [],
            "requires_owner_approval": True,
        },
    )
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a company equipment register with inspections", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    analysis = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/analyze"
    )
    assert analysis.status_code == 200, analysis.text
    assert analysis.json()["provider"] == "ASI:One"
    assert analysis.json()["ai_plan"]["requires_owner_approval"] is True
    assert analysis.json()["engineering_review"]["role"] == "independent_ecc_engineering_review"
    assert analysis.json()["engineering_review_status"] == "pass"
    assert analysis.json()["engineering_review"]["production_changed"] is False

    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Approved for isolated sandbox"},
    )
    assert approved.status_code == 200

    built = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module",
        json={},
    )
    assert built.status_code == 201, built.text
    assert built.json()["module"]["name"] == "Company Equipment"
    assert built.json()["module"]["fields"][0]["key"] == "asset_name"
    assert built.json()["modules"][1]["name"] == "Equipment Inspections"
    assert "validated ASI:One declarative plan" in built.json()["request"]["implementation_summary"]
    assert built.json()["request"]["test_report"] is None

    tested = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/test-sandbox"
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["test_report"]["passed"] is True


def test_approved_sandbox_can_be_built_and_validated_without_executing_code(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a human resources module for employees, leave, payroll and attendance", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    preview = client.post(f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/analyze")
    assert preview.status_code == 200, preview.text
    assert preview.json()["blueprint_preview"]["generator"] == "safe_template_v1"
    assert preview.json()["blueprint_preview"]["related_modules"]

    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Build isolated sandbox"},
    )
    assert approved.status_code == 200, approved.text

    built = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module"
    )
    assert built.status_code == 201, built.text
    assert built.json()["module"]["company_id"] == ids["a"]
    assert len(built.json()["modules"]) >= 2

    tested = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/test-sandbox"
    )
    assert tested.status_code == 200, tested.text
    report = tested.json()["test_report"]
    assert report["passed"] is True
    assert report["production_changed"] is False
    assert report["core_changed"] is False
    assert all(check["passed"] for check in report["checks"])

    auth(client, tokens["other_owner"])
    foreign_test = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/test-sandbox"
    )
    assert foreign_test.status_code == 403


def test_sandbox_draft_is_hidden_until_tested_and_published(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a project management module with project tasks and budgets", "language": "en"},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Sandbox only"},
    )
    assert approved.status_code == 200, approved.text
    built = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module"
    )
    assert built.status_code == 201, built.text
    assert built.json()["module"]["is_published"] is False

    visible_before = client.get(f"/procurement/companies/{ids['a']}/developer/modules")
    assert visible_before.status_code == 200
    assert built.json()["module"]["id"] not in [row["id"] for row in visible_before.json()]
    draft_records = client.get(
        f"/procurement/companies/{ids['a']}/developer/modules/{built.json()['module']['id']}/records"
    )
    assert draft_records.status_code == 404

    tested = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/test-sandbox"
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["test_report"]["passed"] is True

    published = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/publish-sandbox"
    )
    assert published.status_code == 200, published.text
    assert published.json()["published"] is True
    published_again = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/publish-sandbox"
    )
    assert published_again.status_code == 200, published_again.text
    assert published_again.json()["already_published"] is True
    assert all(row["is_published"] is True for row in published.json()["modules"])

    visible_after = client.get(f"/procurement/companies/{ids['a']}/developer/modules")
    visible_ids = [row["id"] for row in visible_after.json()]
    assert built.json()["module"]["id"] in visible_ids
    published_records = client.get(
        f"/procurement/companies/{ids['a']}/developer/modules/{built.json()['module']['id']}/records"
    )
    assert published_records.status_code == 200


def test_sandbox_cannot_be_published_before_tests_pass(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    created = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a project management module", "language": "en"},
    )
    request_id = created.json()["id"]
    client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": ""},
    )
    client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/build-sandbox-module"
    )
    response = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/publish-sandbox"
    )
    assert response.status_code == 409


def test_infrastructure_connector_is_company_scoped_and_heartbeat_only(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    saved = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "customer_hosted",
            "data_region": "UAE",
            "data_classes": ["business_records"],
            "backup_mode": "encrypted_daily",
            "encryption_mode": "customer_managed_key",
        },
    )
    assert saved.status_code == 200

    enrolled = client.post(
        f"/procurement/companies/{ids['a']}/infrastructure/connector/enroll"
    )
    assert enrolled.status_code == 200, enrolled.text
    token = enrolled.json()["token"]
    assert len(token) >= 48
    assert "shown once" in enrolled.json()["notice"]

    # The status endpoint never returns the bearer credential or its hash.
    status = client.get(
        f"/procurement/companies/{ids['a']}/infrastructure/connector"
    )
    assert status.status_code == 200
    assert status.json()["configured"] is True
    assert "token" not in status.json()
    assert "token_hash" not in status.json()

    # The connector can report only a fixed set of read-only status values.
    heartbeat = client.post(
        "/procurement/infrastructure/connector/heartbeat",
        headers={"Authorization": "Bearer " + token},
        json={
            "connector_version": "1.0.0",
            "health_status": "healthy",
            "backup_status": "current",
            "capabilities": ["api_health", "encrypted_backup_status"],
        },
    )
    assert heartbeat.status_code == 200, heartbeat.text
    assert heartbeat.json() == {
        "accepted": True,
        "health_status": "healthy",
        "backup_status": "current",
    }

    refreshed = client.get(
        f"/procurement/companies/{ids['a']}/infrastructure/connector"
    )
    assert refreshed.json()["health_status"] == "healthy"
    assert refreshed.json()["backup_status"] == "current"
    assert refreshed.json()["last_heartbeat_at"] is not None

    # Another tenant cannot read the connector record or reuse its enrollment.
    auth(client, tokens["other_owner"])
    foreign = client.get(
        f"/procurement/companies/{ids['a']}/infrastructure/connector"
    )
    assert foreign.status_code == 403


def test_infrastructure_connector_requires_admin_and_can_be_revoked(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    saved = client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "hybrid",
            "data_classes": ["business_records"],
            "backup_mode": "hybrid",
            "encryption_mode": "hybrid",
        },
    )
    assert saved.status_code == 200

    auth(client, tokens["manager"])
    denied = client.post(
        f"/procurement/companies/{ids['a']}/infrastructure/connector/enroll"
    )
    assert denied.status_code == 403

    auth(client, tokens["owner"])
    enrolled = client.post(
        f"/procurement/companies/{ids['a']}/infrastructure/connector/enroll"
    )
    assert enrolled.status_code == 200
    token = enrolled.json()["token"]

    revoked = client.delete(
        f"/procurement/companies/{ids['a']}/infrastructure/connector"
    )
    assert revoked.status_code == 200
    assert revoked.json()["revoked"] is True

    replay = client.post(
        "/procurement/infrastructure/connector/heartbeat",
        headers={"Authorization": "Bearer " + token},
        json={
            "connector_version": "1.0.0",
            "health_status": "healthy",
            "backup_status": "current",
            "capabilities": ["api_health"],
        },
    )
    assert replay.status_code == 401

    # Re-enrollment rotates the credential and does not reactivate the old token.
    rotated = client.post(
        f"/procurement/companies/{ids['a']}/infrastructure/connector/enroll"
    )
    assert rotated.status_code == 200
    assert rotated.json()["token"] != token


def test_infrastructure_connector_rejects_unapproved_capabilities(developer_client):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    client.put(
        f"/procurement/companies/{ids['a']}/infrastructure/profile",
        json={
            "deployment_mode": "customer_hosted",
            "data_classes": ["business_records"],
            "backup_mode": "customer_managed",
            "encryption_mode": "customer_managed_key",
        },
    )
    enrolled = client.post(
        f"/procurement/companies/{ids['a']}/infrastructure/connector/enroll"
    )
    token = enrolled.json()["token"]
    invalid = client.post(
        "/procurement/infrastructure/connector/heartbeat",
        headers={"Authorization": "Bearer " + token},
        json={
            "connector_version": "1.0.0",
            "health_status": "healthy",
            "backup_status": "current",
            "capabilities": ["shell", "sql"],
        },
    )
    assert invalid.status_code == 422



def test_isolated_source_tests_require_owner_approval_and_company_scope(developer_client, monkeypatch):
    client, ids, tokens = developer_client
    auth(client, tokens["owner"])
    request = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests",
        json={"request_text": "Create a small Python feature test", "language": "en"},
    )
    assert request.status_code == 201, request.text
    request_id = request.json()["id"]

    unapproved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/run-source-tests",
        json={"files": {"src/main.py": "answer = 42"}},
    )
    assert unapproved.status_code == 409

    approved = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/approve",
        json={"note": "Approved for isolated test only"},
    )
    assert approved.status_code == 200, approved.text

    captured = {}
    def fake_enqueue(company_id, submitted_request_id, user_id, files):
        captured.update({
            "company_id": company_id, "request_id": submitted_request_id,
            "user_id": user_id, "files": files,
        })
        return "a" * 32

    monkeypatch.setattr(developer_runner_module, "enqueue_source_test", fake_enqueue)
    queued = client.post(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/run-source-tests",
        json={"files": {"src/main.py": "answer = 42"}},
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "queued"
    assert queued.json()["production_changed"] is False
    assert captured["company_id"] == ids["a"]
    assert captured["request_id"] == request_id
    assert captured["files"] == {"src/main.py": "answer = 42"}

    monkeypatch.setattr(developer_runner_module, "read_source_test_result", lambda job_id: {
        "job_id": job_id, "status": "passed", "phase": "tests", "exit_code": 0,
        "stdout": "Ran 1 test", "stderr": "", "duration_ms": 23,
        "completed_at": "2026-12-06T00:00:00+00:00",
    })
    result = client.get(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/source-test-result"
    )
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "passed"
    assert result.json()["production_changed"] is False

    auth(client, tokens["other_owner"])
    foreign = client.get(
        f"/procurement/companies/{ids['a']}/developer/requests/{request_id}/source-test-result"
    )
    assert foreign.status_code == 403


@pytest.mark.parametrize(
    ("request_text", "expected_domain", "expected_module"),
    [
        ("Build a manufacturing production order and work-center workflow", "production", "Production Orders"),
        ("Create quality inspections and nonconformance CAPA tracking", "quality", "Quality Inspections"),
        ("Create customer support tickets and service level tracking", "customer_service", "Customer Service Tickets"),
        ("Create a sales pipeline and opportunity follow-up workflow", "sales", "Sales Pipeline"),
    ],
)
def test_offline_developer_planner_recognizes_enterprise_workspaces(request_text, expected_domain, expected_module):
    plan = developer_module._offline_development_plan(request_text, "en", [])
    assert plan["domain"] == expected_domain
    assert expected_module in plan["suggested_modules"]
    assert plan["scope"] == "company_only"
    assert plan["requires_owner_approval_before_deploy"] is True


@pytest.mark.parametrize(
    ("request_text", "language", "expected_name", "expected_related"),
    [
        ("Build production manufacturing orders and material consumption", "en", "Production Orders", {"Production Operations", "Production Material Consumption"}),
        ("Create quality inspections and CAPA corrective actions", "en", "Quality Inspections", {"Nonconformance Register", "Corrective and Preventive Actions"}),
        ("Create customer service tickets and customer interactions", "en", "Customer Service Tickets", {"Customer Interactions", "Service Level Tracking"}),
        ("Create a sales pipeline and sales activities", "en", "Sales Pipeline", {"Sales Activities"}),
        ("أنشئ أوامر الإنتاج ومراحل التصنيع", "ar", "أوامر الإنتاج", {"عمليات ومراحل الإنتاج", "استهلاك مواد الإنتاج"}),
    ],
)
def test_backend_blueprints_generate_domain_workflows(request_text, language, expected_name, expected_related):
    from types import SimpleNamespace

    blueprint = developer_extensions_module._request_module_blueprint(
        SimpleNamespace(request_text=request_text, language=language)
    )
    assert blueprint["module_name"] == expected_name
    assert blueprint["scope"] == "company_only"
    assert blueprint["arbitrary_code_execution"] is False
    assert expected_related.issubset({module["name"] for module in blueprint["related_modules"]})
    assert blueprint["fields"]
    assert all(field["key"] and field["label"] for field in blueprint["fields"])
