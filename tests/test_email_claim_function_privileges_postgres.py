"""EXECUTE privilege restriction on nova_email_sender_claimed_by_other.

Gated like the other PostgreSQL integration tests. Creates an app
role and an unrelated role, runs the migration chain with
NOVA_APP_DB_ROLE=<app role> (downgrade to rlsfc + upgrade so the
privilege migration re-applies even on an already-upgraded DB), then
asserts: PUBLIC has no EXECUTE, the app role can execute with
correct true/false results, an unrelated role is denied, and the
function is SECURITY DEFINER with pinned search_path returning only
boolean.
"""
import os
import re
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

APP_ROLE = "nova_claim_app_test"
OTHER_ROLE = "nova_claim_other_test"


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


def _alembic(url, *args):
    env = dict(
        os.environ,
        DATABASE_URL=url.render_as_string(hide_password=False),
        SECRET_KEY=os.environ.get(
            "SECRET_KEY", "test-only-secret-0123456789-abcdefghij"),
        NOVA_APP_DB_ROLE=APP_ROLE,
    )
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture(scope="module")
def claim_db():
    url = _validated_postgres_test_url()
    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")
    admin = create_engine(url)
    with admin.begin() as c:
        for role in (APP_ROLE, OTHER_ROLE):
            c.execute(text(
                f'DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles '
                f'WHERE rolname = \'{role}\') THEN '
                f'CREATE ROLE "{role}" NOSUPERUSER NOBYPASSRLS; '
                f'END IF; END $$'))
    _alembic(url, "upgrade", "head")
    # Re-apply the privilege migration deterministically.
    _alembic(url, "downgrade", "rlsfc20261213a")
    _alembic(url, "upgrade", "head")
    a, b = str(uuid4()), str(uuid4())
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO companies (id,name,country,currency,is_active,"
            "created_at) VALUES (:a,'Claim Alpha','AE','AED',true,now()),"
            "(:b,'Claim Beta','AE','AED',true,now())"), {"a": a, "b": b})
        c.execute(text(
            "INSERT INTO email_sender_profiles (id,company_id,email,"
            "sender_name,verification_status,is_active,is_default,"
            "created_at,updated_at) VALUES (:i,:b,'claimed@example.com',"
            "'Beta','verified',true,false,now(),now())"),
            {"i": str(uuid4()), "b": b})
    return admin, a, b


def test_public_has_no_execute_and_app_role_granted(claim_db):
    admin, _, _ = claim_db
    with admin.connect() as c:
        proacl = c.execute(text(
            "SELECT proacl::text FROM pg_proc WHERE proname = "
            "'nova_email_sender_claimed_by_other'")).scalar()
        assert proacl is not None
        # PUBLIC grant renders as '=X/owner' or ',=X/owner'.
        assert not re.search(r"[,{]=X/", proacl), proacl
        assert f"{APP_ROLE}=X/" in proacl, proacl


def test_security_definer_pinned_search_path_boolean(claim_db):
    admin, _, _ = claim_db
    with admin.connect() as c:
        row = c.execute(text(
            "SELECT p.prosecdef, p.proconfig::text, "
            "pg_get_function_result(p.oid), r.rolname "
            "FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
            "WHERE p.proname = 'nova_email_sender_claimed_by_other'"
        )).one()
    assert row[0] is True
    assert "search_path=pg_catalog, public" in row[1]
    assert row[2] == "boolean"


def test_app_role_executes_correctly(claim_db):
    admin, a, b = claim_db
    with admin.begin() as c:
        c.execute(text(f'SET LOCAL ROLE "{APP_ROLE}"'))
        claimed = c.execute(text(
            "SELECT nova_email_sender_claimed_by_other("
            "'claimed@example.com', :a)"), {"a": a}).scalar()
        own = c.execute(text(
            "SELECT nova_email_sender_claimed_by_other("
            "'claimed@example.com', :b)"), {"b": b}).scalar()
        free = c.execute(text(
            "SELECT nova_email_sender_claimed_by_other("
            "'free@example.com', :a)"), {"a": a}).scalar()
    assert claimed is True and own is False and free is False


def test_unrelated_role_denied(claim_db):
    admin, a, _ = claim_db
    with pytest.raises(DBAPIError):
        with admin.begin() as c:
            c.execute(text(f'SET LOCAL ROLE "{OTHER_ROLE}"'))
            c.execute(text(
                "SELECT nova_email_sender_claimed_by_other("
                "'claimed@example.com', :a)"), {"a": a}).scalar()
