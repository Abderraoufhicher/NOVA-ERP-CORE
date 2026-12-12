import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.infrastructure import CompanyInfrastructureProfile
from app.procurement.infrastructure_planning import router as planning_router
from app.procurement.infrastructure_execution import router as execution_router
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token


@pytest.fixture
def execution_client():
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
    application.include_router(planning_router)
    application.include_router(execution_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        requester = User(email="infra-requester@example.com", email_verified=True, full_name="Requester", hashed_password="unused", role="client")
        approver = User(email="infra-approver@example.com", email_verified=True, full_name="Approver", hashed_password="unused", role="client")
        employee = User(email="infra-employee@example.com", email_verified=True, full_name="Employee", hashed_password="unused", role="client")
        company = Company(name="Execution Company")
        db.add_all([requester, approver, employee, company])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company.id, user_id=requester.id, role="company_admin", is_active=True),
            CompanyMembership(company_id=company.id, user_id=approver.id, role="company_admin", is_active=True),
            CompanyMembership(company_id=company.id, user_id=employee.id, role="employee", is_active=True),
        ])
        db.add(CompanyInfrastructureProfile(
            company_id=company.id,
            created_by=requester.id,
            updated_by=requester.id,
            deployment_mode="customer_hosted",
            data_region="United Arab Emirates",
            data_classes=["business_records"],
            backup_mode="encrypted_daily",
            encryption_mode="customer_managed_key",
            status="planning",
        ))
        db.commit()
        ids = {"company": company.id}
        tokens = {
            "requester": create_access_token(str(requester.id), mfa_verified=True),
            "approver": create_access_token(str(approver.id), mfa_verified=True),
            "employee": create_access_token(str(employee.id), mfa_verified=True),
        }

    with TestClient(application) as client:
        yield client, ids, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _create_plan(client, company_id, token):
    response = client.post(
        f"/procurement/companies/{company_id}/infrastructure/plans",
        headers={"Authorization": "Bearer " + token},
        json={"environment_name": "production"},
    )
    assert response.status_code == 200
    return response.json()


def test_execution_requires_digest_and_zero_spend_acknowledgement(execution_client):
    client, ids, tokens = execution_client
    plan = _create_plan(client, ids["company"], tokens["requester"])
    url = f"/procurement/companies/{ids['company']}/infrastructure/plans/{plan['id']}/executions"
    mismatch = client.post(url, headers={"Authorization": "Bearer " + tokens["requester"]},
                           json={"plan_digest": "0" * 64, "acknowledge_zero_spend": True})
    assert mismatch.status_code == 409
    no_ack = client.post(url, headers={"Authorization": "Bearer " + tokens["requester"]},
                         json={"plan_digest": plan["plan_digest"], "acknowledge_zero_spend": False})
    assert no_ack.status_code == 422


def test_execution_requires_separate_admin_approval_and_prepares_only_checklist(execution_client):
    client, ids, tokens = execution_client
    plan = _create_plan(client, ids["company"], tokens["requester"])
    base = f"/procurement/companies/{ids['company']}/infrastructure"
    headers = {"Authorization": "Bearer " + tokens["requester"]}
    created = client.post(
        f"{base}/plans/{plan['id']}/executions",
        headers=headers,
        json={"plan_digest": plan["plan_digest"], "acknowledge_zero_spend": True},
    )
    assert created.status_code == 200
    execution = created.json()
    assert execution["status"] == "awaiting_approval"

    self_approval = client.post(f"{base}/executions/{execution['id']}/approve", headers=headers)
    assert self_approval.status_code == 409
    premature_run = client.post(f"{base}/executions/{execution['id']}/run", headers=headers)
    assert premature_run.status_code == 409

    approver_headers = {"Authorization": "Bearer " + tokens["approver"]}
    approved = client.post(f"{base}/executions/{execution['id']}/approve", headers=approver_headers)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by"] is not None

    prepared = client.post(f"{base}/executions/{execution['id']}/run", headers=headers)
    assert prepared.status_code == 200
    result = prepared.json()
    assert result["status"] == "prepared"
    assert result["result"]["provider_api_called"] is False
    assert result["result"]["remote_host_contacted"] is False
    assert result["result"]["shell_or_sql_executed"] is False
    assert result["result"]["resources_created_or_changed"] is False
    assert result["result"]["spend"] == 0
    assert len(result["result"]["checklist"]) == len(plan["plan"]["resources"])

    repeated = client.post(f"{base}/executions/{execution['id']}/run", headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["id"] == execution["id"]


def test_non_admin_cannot_request_approve_or_run_execution(execution_client):
    client, ids, tokens = execution_client
    plan = _create_plan(client, ids["company"], tokens["requester"])
    base = f"/procurement/companies/{ids['company']}/infrastructure"
    employee_headers = {"Authorization": "Bearer " + tokens["employee"]}
    denied = client.post(
        f"{base}/plans/{plan['id']}/executions",
        headers=employee_headers,
        json={"plan_digest": plan["plan_digest"], "acknowledge_zero_spend": True},
    )
    assert denied.status_code == 403
    # Batch-5: infrastructure reads restricted to privileged roles.
    assert client.get(f"{base}/executions", headers=employee_headers).status_code == 403
