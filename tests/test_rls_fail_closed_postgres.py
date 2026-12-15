"""Fail-closed tenant_isolation policies on real PostgreSQL.

Gated like the other PostgreSQL integration tests: skipped unless
NOVA_ENABLE_POSTGRES_TESTS=1 with an allowlisted TEST_POSTGRES_URL
pointing at a disposable test database. The test runs
`alembic upgrade head` against that database (fresh or already
upgraded), seeds two companies as the migration role, then asserts
as a NOSUPERUSER NOBYPASSRLS application role that missing/empty/
invalid tenant context exposes nothing.
"""
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError


def _validated_postgres_test_url():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        return None
    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.fail("PostgreSQL tests enabled but TEST_POSTGRES_URL missing")
    url = make_url(raw_url)
    expected = (
        os.environ.get("NOVA_TEST_POSTGRES_HOST"),
        os.environ.get("NOVA_TEST_POSTGRES_DB"),
        os.environ.get("NOVA_TEST_POSTGRES_USER"),
    )
    if not all(expected):
        pytest.fail("PostgreSQL tests require host/db/user allowlist env")
    if not url.drivername.startswith("postgresql"):
        pytest.fail("TEST_POSTGRES_URL must use PostgreSQL")
    if (url.host, url.database, url.username) != expected:
        pytest.fail("PostgreSQL target does not match the test allowlist")
    if "test" not in (url.database or "").lower():
        pytest.fail("PostgreSQL database name must identify a test database")
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


@pytest.fixture(scope="module")
def rls_db():
    url = _validated_postgres_test_url()
    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")
    env = dict(os.environ, DATABASE_URL=url.render_as_string(hide_password=False),
               SECRET_KEY=os.environ.get(
                   "SECRET_KEY", "test-only-secret-0123456789-abcdefghij"))
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr

    a, b = str(uuid4()), str(uuid4())
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO companies (id,name,country,currency,is_active,created_at) "
            "VALUES (:a,'RLS Alpha','AE','AED',true,now()),"
            "(:b,'RLS Beta','AE','AED',true,now())"), {"a": a, "b": b})
        c.execute(text(
            "INSERT INTO procurement_suppliers "
            "(id,company_id,name,is_active,created_at,updated_at) VALUES "
            "(:i,:a,'SupplierA',true,now(),now()),"
            "(:j,:b,'SupplierB',true,now(),now())"),
            {"i": str(uuid4()), "j": str(uuid4()), "a": a, "b": b})
        c.execute(text(
            "INSERT INTO email_sender_profiles (id,company_id,email,"
            "sender_name,verification_status,is_active,is_default,"
            "created_at,updated_at) VALUES (:i,:b,'claimed@example.com',"
            "'Beta','verified',true,false,now(),now())"),
            {"i": str(uuid4()), "b": b})
        c.execute(text(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
            "WHERE rolname='nova_app') THEN "
            "CREATE ROLE nova_app LOGIN NOSUPERUSER NOBYPASSRLS; "
            "END IF; END $$"))
        c.execute(text("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES "
                       "IN SCHEMA public TO nova_app"))
        c.execute(text("GRANT USAGE,SELECT ON ALL SEQUENCES "
                       "IN SCHEMA public TO nova_app"))
    app_url = url.set(username="nova_app", password=None)
    return {"admin": admin, "app": create_engine(app_url), "a": a, "b": b}


def _count(engine, ctx=None, platform=None, table="procurement_suppliers"):
    with engine.connect() as c:
        with c.begin():
            if ctx is not None:
                c.execute(text("SELECT set_config('app.company_id',:v,true)"),
                          {"v": ctx})
            if platform is not None:
                c.execute(text(
                    "SELECT set_config('app.platform_access',:v,true)"),
                    {"v": platform})
            return c.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def test_missing_empty_invalid_context_exposes_nothing(rls_db):
    app = rls_db["app"]
    assert _count(app) == 0
    assert _count(app, ctx="") == 0
    assert _count(app, ctx="not-a-uuid") == 0
    assert _count(app, table="companies") == 0


def test_tenant_context_scopes_and_platform_access_is_explicit(rls_db):
    app, a = rls_db["app"], rls_db["a"]
    assert _count(app, ctx=a) == 1
    assert _count(app, platform="off") == 0
    assert _count(app, platform="on") >= 2


def test_cross_company_insert_blocked(rls_db):
    app, a, b = rls_db["app"], rls_db["a"], rls_db["b"]
    with pytest.raises(DBAPIError):
        with app.connect() as c:
            with c.begin():
                c.execute(text("SELECT set_config('app.company_id',:v,true)"),
                          {"v": a})
                c.execute(text(
                    "INSERT INTO procurement_suppliers "
                    "(id,company_id,name,is_active,created_at,updated_at) "
                    "VALUES (:i,:b,'Evil',true,now(),now())"),
                    {"i": str(uuid4()), "b": b})


def test_email_sender_claim_function(rls_db):
    app, a = rls_db["app"], rls_db["a"]
    with app.connect() as c:
        with c.begin():
            c.execute(text("SELECT set_config('app.company_id',:v,true)"),
                      {"v": a})
            claimed = c.execute(text(
                "SELECT nova_email_sender_claimed_by_other(:e,:a)"),
                {"e": "claimed@example.com", "a": a}).scalar()
            leaked = c.execute(text(
                "SELECT current_setting('app.platform_access', true)")
            ).scalar()
    assert claimed is True
    assert leaked in ("", None)


def test_app_role_has_no_bypass(rls_db):
    with rls_db["admin"].connect() as c:
        role = c.execute(text(
            "SELECT rolsuper, rolbypassrls FROM pg_roles "
            "WHERE rolname='nova_app'")).one()
        forced = c.execute(text(
            "SELECT count(*) FROM pg_class "
            "WHERE relrowsecurity AND relforcerowsecurity")).scalar()
    assert role == (False, False)
    # 98 pre-enterprise + 42 enterprise (ent20261213a-h) + 25
    # manufacturing (mfg20261213a/b/c) + 12 customer service
    # (cs20261213a) + 8 project management (pm20261215a) + 5
    # project material (pm20261215b) tenant tables, all forced.
    assert forced == 195
