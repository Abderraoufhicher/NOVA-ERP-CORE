"""Enterprise expansion batch 1: permission matrix, audit, notifications."""

import importlib.util
import pathlib

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import (
    AuditEvent,
    Notification,
    log_audit,
    notify,
)
from app.main import app
from app.models import User
from app.permissions import (
    ACTIONS,
    MODULES,
    PERMISSION_MATRIX,
    allowed_actions,
    require_module_access,
    role_has_access,
)
from app.procurement.member_schemas import KNOWN_ROLES
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token

ENTERPRISE_ROLES = (
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
    "sales_manager",
    "sales_user",
    "quality_manager",
    "quality_user",
    "project_manager",
)


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    people = {
        # name -> (company key, role)
        "admin_a": ("a", "company_admin"),
        "auditor_a": ("a", "internal_auditor"),
        "gm_a": ("a", "general_manager"),
        "viewer_a": ("a", "viewer"),
        "sales_a": ("a", "sales_user"),
        "admin_b": ("b", "company_admin"),
        "auditor_b": ("b", "internal_auditor"),
        "outsider": (None, None),
    }
    with TestingSession() as db:
        companies = {"a": Company(name="Alpha"), "b": Company(name="Beta")}
        db.add_all(companies.values())
        db.flush()
        users, tokens = {}, {}
        for name, (company_key, role) in people.items():
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="x", role="client",
            )
            db.add(user)
            db.flush()
            users[name] = user.id
            if company_key:
                db.add(CompanyMembership(
                    company_id=companies[company_key].id, user_id=user.id,
                    role=role, is_active=True,
                ))
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        db.commit()
        data = {
            "company_a": companies["a"].id,
            "company_b": companies["b"].id,
            "users": users,
            "tokens": tokens,
            "session_factory": TestingSession,
        }

    def override_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]}
    )


# ---------------------------------------------------------------- matrix

def test_enterprise_roles_are_known_and_in_matrix():
    for role in ENTERPRISE_ROLES:
        assert role in KNOWN_ROLES
        assert role in PERMISSION_MATRIX
    # Every matrix role/module/action is a declared value.
    for role, modules in PERMISSION_MATRIX.items():
        for module, actions in modules.items():
            assert module in MODULES, (role, module)
            assert actions <= set(ACTIONS), (role, module, actions)


def test_matrix_spot_checks():
    assert role_has_access("general_manager", "finance", "approve")
    assert not role_has_access("general_manager", "finance", "create")
    assert not role_has_access("general_manager", "administration", "admin")
    assert role_has_access("finance_manager", "finance", "approve")
    assert role_has_access("finance_manager", "fixed_assets", "update")
    assert not role_has_access("finance_manager", "quality", "read")
    assert not role_has_access("finance_manager", "hr", "read")
    assert role_has_access("sales_manager", "sales", "approve")
    assert not role_has_access("sales_user", "sales", "approve")
    assert role_has_access("quality_user", "quality", "create")
    assert not role_has_access("quality_user", "finance", "read")
    assert role_has_access("project_manager", "projects", "approve")
    assert role_has_access("company_admin", "administration", "admin")
    # Audit module is read-only for everyone, including company admin.
    for role in PERMISSION_MATRIX:
        assert allowed_actions(role, "audit") <= {"read"}


def test_matrix_fails_closed_on_unknowns():
    assert not role_has_access("super_admin", "finance", "read")
    assert not role_has_access("company_admin", "payroll", "read")
    assert not role_has_access("company_admin", "finance", "execute")
    assert allowed_actions("nobody", "finance") == frozenset()


def test_auditor_and_board_are_read_only_everywhere():
    for role in ("internal_auditor", "board_member"):
        for module in MODULES:
            assert role_has_access(role, module, "read"), (role, module)
            for action in ACTIONS:
                if action != "read":
                    assert not role_has_access(role, module, action), (
                        role, module, action,
                    )


def test_require_module_access_enforces_membership_and_role(ctx):
    with ctx["session_factory"]() as db:
        auditor = db.get(User, ctx["users"]["auditor_a"])
        member = require_module_access(
            db, ctx["company_a"], auditor, "finance", "read"
        )
        assert member.role == "internal_auditor"
        # Auditor write is denied by the helper, not just the matrix.
        with pytest.raises(HTTPException) as exc:
            require_module_access(
                db, ctx["company_a"], auditor, "finance", "update"
            )
        assert exc.value.status_code == 403
        # Cross-company: auditor of A has no access in B at all.
        with pytest.raises(HTTPException) as exc:
            require_module_access(
                db, ctx["company_b"], auditor, "finance", "read"
            )
        assert exc.value.status_code == 403
        # Non-member (platform-owner-like: authenticated, no membership).
        outsider = db.get(User, ctx["users"]["outsider"])
        with pytest.raises(HTTPException) as exc:
            require_module_access(
                db, ctx["company_a"], outsider, "audit", "read"
            )
        assert exc.value.status_code == 403
        # Sales user cannot approve sales.
        sales = db.get(User, ctx["users"]["sales_a"])
        with pytest.raises(HTTPException) as exc:
            require_module_access(
                db, ctx["company_a"], sales, "sales", "approve"
            )
        assert exc.value.status_code == 403


# ------------------------------------------------------------------ audit

def _seed_audit(ctx):
    with ctx["session_factory"]() as db:
        log_audit(
            db, company_id=ctx["company_a"],
            actor_user_id=ctx["users"]["admin_a"],
            actor_role="company_admin", module="finance",
            action="journal.posted", record_type="journal_entry",
            record_id="je-1", before_state={"status": "draft"},
            after_state={"status": "posted"}, reason="month end",
        )
        log_audit(
            db, company_id=ctx["company_b"],
            actor_user_id=ctx["users"]["admin_b"],
            actor_role="company_admin", module="finance",
            action="journal.posted", record_type="journal_entry",
            record_id="je-9",
        )
        db.commit()


def test_audit_trail_admin_and_auditor_only(ctx):
    _seed_audit(ctx)
    url = f"/procurement/companies/{ctx['company_a']}/audit-events"
    for who in ("admin_a", "auditor_a"):
        _auth(ctx, who)
        resp = ctx["client"].get(url)
        assert resp.status_code == 200, (who, resp.text)
        rows = resp.json()
        assert len(rows) == 1
        assert rows[0]["company_id"] == ctx["company_a"]
        assert rows[0]["record_id"] == "je-1"
        assert rows[0]["before_state"] == {"status": "draft"}
        assert rows[0]["after_state"] == {"status": "posted"}
        assert rows[0]["actor_role"] == "company_admin"
    # GM has matrix audit-read but the raw trail is admin/auditor only.
    for who in ("gm_a", "viewer_a", "sales_a", "outsider"):
        _auth(ctx, who)
        assert ctx["client"].get(url).status_code == 403, who


def test_audit_trail_cross_company_denied(ctx):
    _seed_audit(ctx)
    # Admin/auditor of B cannot read A's trail, and vice versa.
    _auth(ctx, "admin_b")
    resp = ctx["client"].get(
        f"/procurement/companies/{ctx['company_a']}/audit-events"
    )
    assert resp.status_code == 403
    _auth(ctx, "auditor_b")
    resp = ctx["client"].get(
        f"/procurement/companies/{ctx['company_b']}/audit-events"
    )
    assert resp.status_code == 200
    assert [r["record_id"] for r in resp.json()] == ["je-9"]


def test_audit_filters(ctx):
    _seed_audit(ctx)
    _auth(ctx, "auditor_a")
    base = f"/procurement/companies/{ctx['company_a']}/audit-events"
    assert len(ctx["client"].get(base + "?module=finance").json()) == 1
    assert ctx["client"].get(base + "?module=sales").json() == []
    assert len(ctx["client"].get(base + "?record_id=je-1").json()) == 1


# ------------------------------------------------------------ notifications

def test_notify_dedupe_is_idempotent_and_scoped(ctx):
    with ctx["session_factory"]() as db:
        first = notify(
            db, company_id=ctx["company_a"], user_id=ctx["users"]["sales_a"],
            type="sales.order_approved", title="Order approved",
            dedupe_key="order-1-approved",
        )
        again = notify(
            db, company_id=ctx["company_a"], user_id=ctx["users"]["sales_a"],
            type="sales.order_approved", title="Order approved (retry)",
            dedupe_key="order-1-approved",
        )
        assert again.id == first.id
        # Same key, different recipient: a distinct notification.
        other = notify(
            db, company_id=ctx["company_a"], user_id=ctx["users"]["viewer_a"],
            type="sales.order_approved", title="Order approved",
            dedupe_key="order-1-approved",
        )
        assert other.id != first.id
        # No dedupe key: always a new row.
        n1 = notify(db, company_id=ctx["company_a"],
                    user_id=ctx["users"]["sales_a"], type="t", title="x")
        n2 = notify(db, company_id=ctx["company_a"],
                    user_id=ctx["users"]["sales_a"], type="t", title="x")
        assert n1.id != n2.id
        db.commit()
        rows = db.scalars(select(Notification)).all()
        assert len(rows) == 4


def test_notify_rejects_non_member_recipient(ctx):
    with ctx["session_factory"]() as db:
        # admin_b is not a member of company A: rejected in app code
        # (and by composite FK on PostgreSQL).
        with pytest.raises(ValueError):
            notify(
                db, company_id=ctx["company_a"],
                user_id=ctx["users"]["admin_b"],
                type="t", title="cross-tenant",
            )
            db.commit()
        db.rollback()


def test_notifications_own_only_and_mark_read(ctx):
    with ctx["session_factory"]() as db:
        mine = notify(
            db, company_id=ctx["company_a"], user_id=ctx["users"]["sales_a"],
            type="t", title="mine", dedupe_key="k1",
        )
        theirs = notify(
            db, company_id=ctx["company_a"], user_id=ctx["users"]["viewer_a"],
            type="t", title="theirs", dedupe_key="k2",
        )
        db.commit()
        mine_id, theirs_id = mine.id, theirs.id
    base = f"/procurement/companies/{ctx['company_a']}/notifications"
    _auth(ctx, "sales_a")
    rows = ctx["client"].get(base).json()
    assert [r["id"] for r in rows] == [mine_id]
    assert rows[0]["is_read"] is False
    # Marking another user's notification: 404, existence not disclosed.
    resp = ctx["client"].post(f"{base}/{theirs_id}/read")
    assert resp.status_code == 404
    # Own mark-read works and is idempotent.
    resp = ctx["client"].post(f"{base}/{mine_id}/read")
    assert resp.status_code == 200
    assert resp.json()["is_read"] is True
    assert resp.json()["read_at"] is not None
    assert ctx["client"].post(f"{base}/{mine_id}/read").status_code == 200
    assert ctx["client"].get(base + "?unread_only=true").json() == []
    # The other user's notification is untouched.
    _auth(ctx, "viewer_a")
    rows = ctx["client"].get(base + "?unread_only=true").json()
    assert [r["id"] for r in rows] == [theirs_id]


def test_notifications_cross_company_denied(ctx):
    with ctx["session_factory"]() as db:
        row = notify(
            db, company_id=ctx["company_b"], user_id=ctx["users"]["admin_b"],
            type="t", title="beta only", dedupe_key="kb",
        )
        db.commit()
        row_id = row.id
    # Member of A only: listing B's notifications is forbidden...
    _auth(ctx, "sales_a")
    assert ctx["client"].get(
        f"/procurement/companies/{ctx['company_b']}/notifications"
    ).status_code == 403
    # ...and B's notification id under A's path is a 404.
    assert ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/notifications/{row_id}/read"
    ).status_code == 404
    # Non-member gets nothing anywhere.
    _auth(ctx, "outsider")
    assert ctx["client"].get(
        f"/procurement/companies/{ctx['company_a']}/notifications"
    ).status_code == 403


# --------------------------------------------------------------- migration

def test_migration_shape_and_role_coverage():
    path = (
        pathlib.Path(__file__).parents[1] / "migrations" / "versions"
        / "ent20261213a_enterprise_foundation.py"
    )
    spec = importlib.util.spec_from_file_location("ent_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213a"
    assert module.down_revision == "fnpriv20261213a"
    # Manufacturing batch M1 (mfg20261213a) later widened the CHECK
    # again for the production roles; ent20261213a covers every
    # other assignable role.
    production_roles = {"production_manager", "production_planner",
                        "production_supervisor", "production_operator"}
    # Customer Service M4 (cs20261213a) widened the CHECK again.
    cs_roles = {"customer_service_manager", "customer_service_agent"}
    # Project Management Batch 1 (pm20261215a) widened it again.
    pm_roles = {"project_engineer"}
    assert set(KNOWN_ROLES) - production_roles - cs_roles - pm_roles \
        <= set(module.ALLOWED_ROLES)
    mfg_path = path.parent / "mfg20261213a_manufacturing_core.py"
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
    for role in ENTERPRISE_ROLES:
        assert role in module.ALLOWED_ROLES
        assert role not in module.PREVIOUS_ROLES
    # Model CHECK carries the same allowlist as the migration.
    checks = [
        str(c.sqltext) for c in CompanyMembership.__table__.constraints
        if getattr(c, "name", None) == "ck_company_membership_role"
    ]
    assert len(checks) == 1
    for role in module.ALLOWED_ROLES:
        assert f"'{role}'" in checks[0]
    # RLS installation is part of the migration, fail-closed predicate.
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "nullif(current_setting('app.company_id', true), '')" in source


def test_enterprise_role_membership_accepted_by_db(ctx):
    with ctx["session_factory"]() as db:
        user = User(
            email="gm2@example.com", email_verified=True, full_name="GM",
            hashed_password="x", role="client",
        )
        db.add(user)
        db.flush()
        db.add(CompanyMembership(
            company_id=ctx["company_a"], user_id=user.id,
            role="internal_auditor", is_active=True,
        ))
        db.commit()  # CHECK constraint accepts the enterprise role
        with pytest.raises(IntegrityError):
            db.add(CompanyMembership(
                company_id=ctx["company_b"], user_id=user.id,
                role="super_admin", is_active=True,
            ))
            db.commit()
        db.rollback()
