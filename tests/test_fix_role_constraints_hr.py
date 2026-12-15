"""Batch-6: membership role CHECK/defaults + HR leave day computation."""

import importlib.util
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.hr_workflow import EmployeeProfile, computed_leave_days
from app.procurement.member_schemas import KNOWN_ROLES
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token


@pytest.fixture
def hr_ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with TestingSession() as db:
        users = {}
        for name in ("employee", "manager", "hr"):
            users[name] = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name.title(), hashed_password="<redacted>", role="client",
            )
        company = Company(name="HR Co")
        db.add_all([*users.values(), company])
        db.flush()
        members = {
            "employee": CompanyMembership(
                company_id=company.id, user_id=users["employee"].id,
                role="viewer", is_active=True),
            "manager": CompanyMembership(
                company_id=company.id, user_id=users["manager"].id,
                role="procurement_manager", is_active=True),
            "hr": CompanyMembership(
                company_id=company.id, user_id=users["hr"].id,
                role="hr_manager", is_active=True),
        }
        db.add_all(members.values())
        db.flush()
        db.add(EmployeeProfile(
            company_id=company.id, membership_id=members["employee"].id,
            direct_manager_membership_id=members["manager"].id,
            annual_leave_balance=10.0,
        ))
        db.commit()
        ctx = {
            "company_id": company.id,
            "employee_membership_id": members["employee"].id,
            "tokens": {
                name: create_access_token(str(user.id), mfa_verified=True)
                for name, user in users.items()
            },
            "session_factory": TestingSession,
        }

    def override_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        ctx["client"] = client
        yield ctx
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def _leave_url(ctx):
    return f"/procurement/companies/{ctx['company_id']}/hr/leave-requests"


def test_unknown_role_rejected_by_db_constraint(hr_ctx):
    with hr_ctx["session_factory"]() as db:
        user = User(email="rogue@example.com", full_name="Rogue",
                    hashed_password="<redacted>", role="client")
        db.add(user)
        db.flush()
        db.add(CompanyMembership(
            company_id=hr_ctx["company_id"], user_id=user.id,
            role="super_admin", is_active=True))
        with pytest.raises(IntegrityError):
            db.commit()


def test_membership_defaults_are_least_privilege(hr_ctx):
    with hr_ctx["session_factory"]() as db:
        user = User(email="plain@example.com", full_name="Plain",
                    hashed_password="<redacted>", role="client")
        db.add(user)
        db.flush()
        member = CompanyMembership(
            company_id=hr_ctx["company_id"], user_id=user.id)
        db.add(member)
        db.commit()
        db.refresh(member)
        assert member.role == "viewer"
        assert member.is_active is False


def test_migration_role_list_covers_known_roles():
    path = (pathlib.Path(__file__).parents[1] / "migrations" / "versions"
            / "role20261213a_membership_role_check.py")
    spec = importlib.util.spec_from_file_location("role_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "dev20261212a"
    # role20261213a is applied and frozen; enterprise roles extend the
    # CHECK in ent20261213a, whose PREVIOUS_ROLES must be exactly the
    # original allowlist and whose ALLOWED_ROLES must cover every
    # assignable role.
    ent_path = (pathlib.Path(__file__).parents[1] / "migrations" / "versions"
                / "ent20261213a_enterprise_foundation.py")
    ent_spec = importlib.util.spec_from_file_location("ent_migration", ent_path)
    ent = importlib.util.module_from_spec(ent_spec)
    ent_spec.loader.exec_module(ent)
    assert ent.down_revision == "fnpriv20261213a"
    assert tuple(ent.PREVIOUS_ROLES) == tuple(module.ALLOWED_ROLES)
    # Manufacturing batch M1 (mfg20261213a) widened the CHECK again
    # for the production roles, on top of ent20261213a.
    production_roles = {"production_manager", "production_planner",
                        "production_supervisor", "production_operator"}
    # Customer Service M4 (cs20261213a) widened the CHECK again.
    cs_roles = {"customer_service_manager", "customer_service_agent"}
    # Project Management Batch 1 (pm20261215a) widened it again.
    pm_roles = {"project_engineer"}
    assert set(KNOWN_ROLES) - production_roles - cs_roles - pm_roles \
        <= set(ent.ALLOWED_ROLES)
    mfg_path = (pathlib.Path(__file__).parents[1] / "migrations" / "versions"
                / "mfg20261213a_manufacturing_core.py")
    mfg_spec = importlib.util.spec_from_file_location("mfg_migration", mfg_path)
    mfg = importlib.util.module_from_spec(mfg_spec)
    mfg_spec.loader.exec_module(mfg)
    assert mfg.down_revision == "ent20261213h"
    for role in KNOWN_ROLES:
        if role in cs_roles or role in pm_roles:
            continue
        assert f"'{role}'" in mfg._NEW_ROLES
    cs_path = mfg_path.parent / "cs20261213a_customer_service.py"
    cs_spec = importlib.util.spec_from_file_location("cs_migration", cs_path)
    cs = importlib.util.module_from_spec(cs_spec)
    cs_spec.loader.exec_module(cs)
    assert cs.down_revision == "mfg20261213c"
    for role in KNOWN_ROLES:
        if role in pm_roles:
            continue
        assert f"'{role}'" in cs._NEW_ROLES
    assert set(module.ALLOWED_ROLES) <= set(ent.ALLOWED_ROLES)
    # Model constraint carries the current (extended) allowlist.
    checks = [
        str(c.sqltext) for c in CompanyMembership.__table__.constraints
        if getattr(c, "name", None) == "ck_company_membership_role"
    ]
    assert len(checks) == 1
    for role in ent.ALLOWED_ROLES:
        assert f"'{role}'" in checks[0]


def test_computed_leave_days_inclusive():
    assert computed_leave_days(date(2026, 12, 10), date(2026, 12, 10)) == 1
    assert computed_leave_days(date(2026, 12, 10), date(2026, 12, 12)) == 3


def test_leave_days_computed_server_side_and_deducted(hr_ctx):
    client = hr_ctx["client"]
    _auth(hr_ctx, "employee")
    # Client claims 1 day for a 3-calendar-day range; server must store 3.
    created = client.post(_leave_url(hr_ctx), json={
        "leave_type": "Annual", "start_date": "2026-12-10",
        "end_date": "2026-12-12", "days": 1, "reason": "trip",
    })
    assert created.status_code == 201, created.text
    assert created.json()["days"] == 3
    leave_id = created.json()["id"]

    _auth(hr_ctx, "manager")
    approved = client.post(
        f"{_leave_url(hr_ctx)}/{leave_id}/manager-decision",
        json={"decision": "approve"})
    assert approved.status_code == 200, approved.text

    _auth(hr_ctx, "hr")
    final = client.post(
        f"{_leave_url(hr_ctx)}/{leave_id}/hr-decision",
        json={"decision": "approve"})
    assert final.status_code == 200, final.text
    assert final.json()["days"] == 3

    with hr_ctx["session_factory"]() as db:
        profile = db.query(EmployeeProfile).filter_by(
            membership_id=hr_ctx["employee_membership_id"]).one()
        assert profile.annual_leave_balance == 7.0


def test_leave_single_day_and_end_before_start(hr_ctx):
    client = hr_ctx["client"]
    _auth(hr_ctx, "employee")
    single = client.post(_leave_url(hr_ctx), json={
        "leave_type": "Sick", "start_date": "2026-12-10",
        "end_date": "2026-12-10",
    })
    assert single.status_code == 201, single.text
    assert single.json()["days"] == 1

    backwards = client.post(_leave_url(hr_ctx), json={
        "leave_type": "Annual", "start_date": "2026-12-12",
        "end_date": "2026-12-10", "days": 3,
    })
    assert backwards.status_code == 422
