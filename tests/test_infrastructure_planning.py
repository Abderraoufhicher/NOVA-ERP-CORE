import hashlib
import json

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
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token


@pytest.fixture
def planning_client():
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
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        admin = User(email="infra-admin@example.com", email_verified=True, full_name="Infra Admin", hashed_password="unused", role="client")
        member = User(email="infra-member@example.com", email_verified=True, full_name="Infra Member", hashed_password="unused", role="client")
        company = Company(name="Planning Company")
        db.add_all([admin, member, company])
        db.flush()
        db.add_all([
            CompanyMembership(company_id=company.id, user_id=admin.id, role="company_admin", is_active=True),
            CompanyMembership(company_id=company.id, user_id=member.id, role="procurement_manager", is_active=True),
        ])
        db.add(CompanyInfrastructureProfile(
            company_id=company.id,
            created_by=admin.id,
            updated_by=admin.id,
            deployment_mode="customer_hosted",
            data_region="United Arab Emirates",
            data_classes=["business_records", "financial_records"],
            backup_mode="encrypted_daily",
            encryption_mode="customer_managed_key",
            status="planning",
        ))
        db.commit()
        ids = {"company": company.id}
        tokens = {
            "admin": create_access_token(str(admin.id), mfa_verified=True),
            "member": create_access_token(str(member.id), mfa_verified=True),
        }

    with TestClient(application) as client:
        yield client, ids, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_company_admin_can_create_immutable_read_only_plan(planning_client):
    client, ids, tokens = planning_client
    response = client.post(
        f"/procurement/companies/{ids['company']}/infrastructure/plans",
        headers={"Authorization": "Bearer " + tokens["admin"]},
        json={"environment_name": "production"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "planned"
    assert result["provider_key"] == "manual_private_cloud"
    assert len(result["plan_digest"]) == 64
    assert result["plan"]["adapter_mode"] == "read_only_plan"
    assert result["plan"]["cost_estimate"]["status"] == "not_available"
    assert result["plan"]["policy_checks"]["human_approval_required_before_any_apply"] is True
    assert result["plan"]["policy_checks"]["hybrid_sync_enabled"] is False
    canonical = json.dumps(result["plan"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert hashlib.sha256(canonical).hexdigest() == result["plan_digest"]


def test_non_admin_cannot_create_plan_but_can_read_company_plans(planning_client):
    client, ids, tokens = planning_client
    headers = {"Authorization": "Bearer " + tokens["member"]}
    denied = client.post(
        f"/procurement/companies/{ids['company']}/infrastructure/plans",
        headers=headers,
        json={"environment_name": "production"},
    )
    assert denied.status_code == 403
    listed = client.get(
        f"/procurement/companies/{ids['company']}/infrastructure/plans",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json() == []


def test_plan_environment_name_is_validated(planning_client):
    client, ids, tokens = planning_client
    response = client.post(
        f"/procurement/companies/{ids['company']}/infrastructure/plans",
        headers={"Authorization": "Bearer " + tokens["admin"]},
        json={"environment_name": "../production;rm -rf"},
    )
    assert response.status_code == 422
