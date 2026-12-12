"""H2: per-module ACL for sensitive (HR/payroll) custom modules.

Procurement roles must not read/write/delete HR or payroll register records
(salary/IBAN data), accounts_manager gets payroll read-only, non-sensitive
modules keep the previous roles, and approved payroll records are locked.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.models import User
from app.procurement.developer_extensions import router as developer_extensions_router
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token

ROLES = {
    "admin": "company_admin",
    "hr": "hr_manager",
    "procurement_user": "procurement_user",
    "procurement_manager": "procurement_manager",
    "accounts": "accounts_manager",
}


@pytest.fixture
def acl_client():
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
    application.include_router(developer_extensions_router)
    application.dependency_overrides[get_db] = override_get_db

    with Session(engine) as db:
        company = Company(name="Company A")
        db.add(company)
        db.flush()
        tokens = {}
        for label, role in ROLES.items():
            user = User(
                email=f"{label}@example.com", email_verified=True,
                full_name=label, hashed_password="<redacted>", role="client",
            )
            db.add(user)
            db.flush()
            db.add(CompanyMembership(
                company_id=company.id, user_id=user.id, role=role, is_active=True,
            ))
            tokens[label] = create_access_token(str(user.id), mfa_verified=True)
        db.commit()
        company_id = company.id

    with TestClient(application) as client:
        yield client, company_id, tokens

    application.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def auth(client, tokens, label):
    client.headers.update({"Authorization": "Bearer " + tokens[label]})


def create_module(client, company_id, name, fields):
    response = client.post(
        f"/procurement/companies/{company_id}/developer/modules",
        json={"name": name, "fields": fields},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


HR_FIELDS = [
    {"key": "employee_name", "label": "Employee name", "type": "text", "required": True},
    {"key": "basic_salary", "label": "Basic salary", "type": "number"},
    {"key": "allowance_total", "label": "Total allowances", "type": "number"},
    {"key": "bank_name", "label": "Bank name", "type": "text"},
    {"key": "iban", "label": "IBAN", "type": "text"},
    {"key": "phone", "label": "Phone", "type": "text"},
    {"key": "email", "label": "Email", "type": "text"},
]
HR_RECORD = {
    "employee_name": "Test Employee", "basic_salary": 5000,
    "allowance_total": 500, "bank_name": "Test Bank",
    "iban": "AE000000000000000000000", "phone": "+971500000000",
    "email": "employee@example.com",
}
PAYROLL_FIELDS = [
    {"key": "employee_code", "label": "Employee ID", "type": "text", "required": True},
    {"key": "employee_name", "label": "Employee", "type": "text", "required": True},
    {"key": "pay_period", "label": "Period", "type": "text", "required": True},
    {"key": "basic_salary", "label": "Basic", "type": "number", "required": True},
    {"key": "allowances", "label": "Allowances", "type": "number"},
    {"key": "deductions", "label": "Deductions", "type": "number"},
    {"key": "gross_pay", "label": "Gross", "type": "number"},
    {"key": "net_pay", "label": "Net", "type": "number"},
    {"key": "status", "label": "Status", "type": "select",
     "options": ["Draft", "Approved", "Paid"]},
    {"key": "approval_note", "label": "Approval note", "type": "text"},
]
PAYROLL_RECORD = {
    "employee_code": "E-001", "employee_name": "Test Employee",
    "pay_period": "2026-12", "basic_salary": 5000,
    "allowances": 500, "deductions": 200,
}


def records_url(company_id, module_id):
    return f"/procurement/companies/{company_id}/developer/modules/{module_id}/records"


def test_procurement_roles_cannot_access_hr_register_records(acl_client):
    client, company_id, tokens = acl_client
    auth(client, tokens, "admin")
    module_id = create_module(client, company_id, "Employees and Leave", HR_FIELDS)
    created = client.post(records_url(company_id, module_id), json={"data": HR_RECORD})
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]

    for label in ("procurement_user", "procurement_manager"):
        auth(client, tokens, label)
        assert client.get(records_url(company_id, module_id)).status_code == 403
        assert client.post(
            records_url(company_id, module_id), json={"data": HR_RECORD}
        ).status_code == 403
        assert client.put(
            f"{records_url(company_id, module_id)}/{record_id}",
            json={"data": {**HR_RECORD, "basic_salary": 1}},
        ).status_code == 403
        assert client.delete(
            f"{records_url(company_id, module_id)}/{record_id}"
        ).status_code == 403
        # The sensitive module schema is not disclosed either.
        listed = client.get(f"/procurement/companies/{company_id}/developer/modules")
        assert listed.status_code == 200
        assert all(row["id"] != module_id for row in listed.json())

    # Record is untouched and HR/admin retain full access.
    auth(client, tokens, "hr")
    rows = client.get(records_url(company_id, module_id))
    assert rows.status_code == 200, rows.text
    assert rows.json()[0]["data"]["basic_salary"] == 5000
    updated = client.put(
        f"{records_url(company_id, module_id)}/{record_id}",
        json={"data": {**HR_RECORD, "basic_salary": 5500}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["basic_salary"] == 5500
    hr_created = client.post(records_url(company_id, module_id), json={"data": HR_RECORD})
    assert hr_created.status_code == 201, hr_created.text
    assert client.delete(
        f"{records_url(company_id, module_id)}/{hr_created.json()['id']}"
    ).status_code == 204

    auth(client, tokens, "admin")
    assert client.get(records_url(company_id, module_id)).status_code == 200


def test_payroll_register_acl_and_accounts_manager_read_only(acl_client):
    client, company_id, tokens = acl_client
    auth(client, tokens, "admin")
    payroll_id = create_module(client, company_id, "Payroll and Payslips", PAYROLL_FIELDS)
    hr_id = create_module(client, company_id, "Employees and Leave", HR_FIELDS)
    created = client.post(records_url(company_id, payroll_id), json={"data": PAYROLL_RECORD})
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]

    auth(client, tokens, "procurement_user")
    assert client.get(records_url(company_id, payroll_id)).status_code == 403
    assert client.post(
        records_url(company_id, payroll_id), json={"data": PAYROLL_RECORD}
    ).status_code == 403
    assert client.put(
        f"{records_url(company_id, payroll_id)}/{record_id}",
        json={"data": {**PAYROLL_RECORD, "basic_salary": 1}},
    ).status_code == 403
    assert client.delete(
        f"{records_url(company_id, payroll_id)}/{record_id}"
    ).status_code == 403

    # accounts_manager: payroll read-only, no HR register, no writes.
    auth(client, tokens, "accounts")
    rows = client.get(records_url(company_id, payroll_id))
    assert rows.status_code == 200, rows.text
    assert rows.json()[0]["data"]["net_pay"] == 5300
    assert client.get(records_url(company_id, hr_id)).status_code == 403
    assert client.post(
        records_url(company_id, payroll_id), json={"data": PAYROLL_RECORD}
    ).status_code == 403
    assert client.put(
        f"{records_url(company_id, payroll_id)}/{record_id}",
        json={"data": PAYROLL_RECORD},
    ).status_code == 403
    assert client.delete(
        f"{records_url(company_id, payroll_id)}/{record_id}"
    ).status_code == 403

    # HR can still write draft payroll records.
    auth(client, tokens, "hr")
    assert client.get(records_url(company_id, payroll_id)).status_code == 200
    updated = client.put(
        f"{records_url(company_id, payroll_id)}/{record_id}",
        json={"data": {**PAYROLL_RECORD, "basic_salary": 5200}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["status"] == "Draft"


def test_approved_payroll_record_is_locked_for_everyone(acl_client):
    client, company_id, tokens = acl_client
    auth(client, tokens, "admin")
    payroll_id = create_module(client, company_id, "Payroll and Payslips", PAYROLL_FIELDS)
    created = client.post(records_url(company_id, payroll_id), json={"data": PAYROLL_RECORD})
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]
    approved = client.post(
        f"{records_url(company_id, payroll_id)}/{record_id}/payroll-decision",
        json={"decision": "Approved", "note": "Checked"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "Approved"

    for label in ("hr", "admin"):
        auth(client, tokens, label)
        assert client.put(
            f"{records_url(company_id, payroll_id)}/{record_id}",
            json={"data": {**PAYROLL_RECORD, "basic_salary": 9999}},
        ).status_code == 409
        assert client.delete(
            f"{records_url(company_id, payroll_id)}/{record_id}"
        ).status_code == 409

    auth(client, tokens, "hr")
    rows = client.get(records_url(company_id, payroll_id))
    assert rows.status_code == 200
    assert rows.json()[0]["data"]["basic_salary"] == 5000
    assert rows.json()[0]["data"]["status"] == "Approved"


def test_non_sensitive_module_keeps_existing_roles(acl_client):
    client, company_id, tokens = acl_client
    auth(client, tokens, "admin")
    module_id = create_module(client, company_id, "Company Assets", [
        {"key": "asset_name", "label": "Asset name", "type": "text", "required": True},
        {"key": "quantity", "label": "Quantity", "type": "number"},
    ])

    auth(client, tokens, "procurement_user")
    created = client.post(
        records_url(company_id, module_id),
        json={"data": {"asset_name": "Laptop", "quantity": 2}},
    )
    assert created.status_code == 201, created.text
    record_id = created.json()["id"]
    assert client.get(records_url(company_id, module_id)).status_code == 200
    updated = client.put(
        f"{records_url(company_id, module_id)}/{record_id}",
        json={"data": {"asset_name": "Laptop", "quantity": 3}},
    )
    assert updated.status_code == 200, updated.text
    assert client.delete(
        f"{records_url(company_id, module_id)}/{record_id}"
    ).status_code == 204

    # accounts_manager does not gain access to ordinary custom modules.
    auth(client, tokens, "accounts")
    assert client.get(records_url(company_id, module_id)).status_code == 403
