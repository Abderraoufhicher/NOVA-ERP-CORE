"""Project Management Batch 5 gap closure: project member-picker
endpoint (permission-safe, tenant-scoped, minimal fields) and
approval-policy max_amount clearing via explicit null. Dummy only.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False,
                           expire_on_commit=False)
    people = {
        "admin": ("a", "company_admin", True),
        "gm": ("a", "general_manager", True),
        "ops": ("a", "operations_manager", True),
        "pm": ("a", "project_manager", True),
        "finance": ("a", "finance_manager", True),
        "accounts": ("a", "accounts_manager", True),
        "proc_mgr": ("a", "procurement_manager", True),
        "engineer": ("a", "project_engineer", True),
        "employee": ("a", "employee", True),
        "warehouse": ("a", "warehouse_manager", True),
        "auditor": ("a", "internal_auditor", True),
        "hr": ("a", "hr_manager", True),
        "inactive": ("a", "project_engineer", False),
        "admin_b": ("b", "company_admin", True),
        "pm_b": ("b", "project_manager", True),
    }
    with factory() as db:
        companies = {"a": Company(name="Alpha", country="AE",
                                  currency="AED"),
                     "b": Company(name="Beta", country="AE",
                                  currency="AED")}
        db.add_all(companies.values())
        db.flush()
        members, tokens = {}, {}
        for name, (key, role, active) in people.items():
            user = User(email=f"{name}@example.com",
                        email_verified=True, full_name=name.title(),
                        hashed_password="x", role="client")
            db.add(user)
            db.flush()
            member = CompanyMembership(
                company_id=companies[key].id, user_id=user.id,
                role=role, is_active=active)
            db.add(member)
            db.flush()
            members[name] = member.id
            tokens[name] = create_access_token(
                str(user.id), mfa_verified=True)
        db.commit()
        data = {"company_a": companies["a"].id,
                "company_b": companies["b"].id,
                "members": members, "tokens": tokens}

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def _picker(ctx, key="a", **params):
    return ctx["client"].get(
        f"/procurement/companies/{ctx['company_' + key]}"
        "/projects/member-picker", params=params)


def test_member_picker_roles_tenant_scope_and_minimal_fields(ctx):
    for who in ("admin", "gm", "ops", "pm", "finance", "accounts",
                "proc_mgr"):
        _auth(ctx, who)
        resp = _picker(ctx)
        assert resp.status_code == 200, (who, resp.text)
        rows = resp.json()
        ids = {row["membership_id"] for row in rows}
        # Active company-A members only: no inactive, no company B.
        assert ctx["members"]["engineer"] in ids
        assert ctx["members"]["inactive"] not in ids
        assert ctx["members"]["pm_b"] not in ids
        assert ctx["members"]["admin_b"] not in ids
        for row in rows:
            assert set(row) == {"membership_id", "user_id", "name",
                                "company_role", "department"}, row
            assert "email" not in row
    # Scoped / quantity-only / read-only / no-projects-read roles
    # cannot enumerate the directory.
    for who in ("engineer", "employee", "warehouse", "auditor", "hr"):
        _auth(ctx, who)
        assert _picker(ctx).status_code == 403, who
    # Cross-tenant: company B admin sees only company B members;
    # company A pm asking for company B is denied.
    _auth(ctx, "admin_b")
    rows = _picker(ctx, "b").json()
    assert {r["membership_id"] for r in rows} == {
        ctx["members"]["admin_b"], ctx["members"]["pm_b"]}
    _auth(ctx, "pm")
    assert _picker(ctx, "b").status_code in (403, 404)
    # Search + limit are honoured.
    _auth(ctx, "pm")
    rows = _picker(ctx, q="engineer").json()
    assert [r["membership_id"] for r in rows] == [
        ctx["members"]["engineer"]]
    assert len(_picker(ctx, limit=2).json()) == 2
    assert _picker(ctx, limit=501).status_code == 422


def test_policy_max_amount_clearing_explicit_null(ctx):
    _auth(ctx, "admin")
    base = (f"/procurement/companies/{ctx['company_a']}"
            "/project-material-approval-policies")
    created = ctx["client"].post(base, json={
        "name": "Capped", "min_amount": "1000",
        "max_amount": "5000", "department": "Construction",
        "currency": "AED",
        "levels": [{"approver_role": "finance_manager"}]})
    assert created.status_code == 201, created.text
    policy = created.json()
    assert policy["max_amount"] == "5000.0000"
    # Omitted max_amount keeps the cap.
    kept = ctx["client"].patch(
        f"{base}/{policy['id']}", json={"priority": 3})
    assert kept.status_code == 200, kept.text
    assert kept.json()["max_amount"] == "5000.0000"
    # Explicit null clears cap (and department/currency).
    cleared = ctx["client"].patch(f"{base}/{policy['id']}", json={
        "max_amount": None, "department": None, "currency": None})
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["max_amount"] is None
    assert body["department"] is None
    assert body["currency"] is None
    assert body["min_amount"] == "1000.0000"
    # A new cap can be set again; invalid cap still refused.
    reset = ctx["client"].patch(
        f"{base}/{policy['id']}", json={"max_amount": "9000"})
    assert reset.json()["max_amount"] == "9000.0000"
    assert ctx["client"].patch(
        f"{base}/{policy['id']}",
        json={"max_amount": "500"}).status_code == 422
