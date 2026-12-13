"""Startup guard for PostgreSQL roles that can bypass tenant RLS."""

from contextlib import contextmanager
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.db import assert_runtime_role_is_not_privileged


class _Result:
    def __init__(self, row):
        self._row = row

    def one_or_none(self):
        return self._row


class _Connection:
    def __init__(self, row):
        self.row = row

    def execute(self, _query):
        return _Result(self.row)


class _Engine:
    class _Dialect:
        name = "postgresql"

    dialect = _Dialect()

    def __init__(self, row):
        self.row = row

    @contextmanager
    def connect(self):
        yield _Connection(self.row)


def test_runtime_role_guard_allows_least_privilege_postgres_role():
    assert_runtime_role_is_not_privileged(_Engine(("nova_runtime", "nova_runtime", False)))


@pytest.mark.parametrize(
    "row",
    [
        ("postgres", "postgres", True),
        ("nova_admin_login", "nova_runtime", True),
        ("nova_runtime", "nova_runtime", True),
    ],
)
def test_runtime_role_guard_rejects_unverifiable_or_privileged_role(row):
    with pytest.raises(RuntimeError):
        assert_runtime_role_is_not_privileged(_Engine(row))


def test_runtime_role_guard_rejects_missing_role_metadata():
    with pytest.raises(RuntimeError):
        assert_runtime_role_is_not_privileged(_Engine(None))


def test_runtime_role_guard_is_noop_for_non_postgres_backends():
    class SQLiteEngine:
        class _Dialect:
            name = "sqlite"

        dialect = _Dialect()

    assert_runtime_role_is_not_privileged(SQLiteEngine())


def test_runtime_role_guard_accepts_real_least_privilege_postgres_role():
    if os.getenv("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        pytest.skip("PostgreSQL role guard integration test requires explicit opt-in")
    url = os.getenv("TEST_POSTGRES_URL", "")
    if not url.startswith(("postgresql://", "postgresql+psycopg://")):
        pytest.skip("TEST_POSTGRES_URL must point to the disposable CI PostgreSQL database")

    admin_engine = create_engine(url, pool_pre_ping=True)
    role_name = "nova_guard_" + uuid4().hex[:12]
    role_password = uuid4().hex
    database_name = make_url(url).database
    quoted_database = '"' + database_name.replace('"', '""') + '"'
    quoted_role = '"' + role_name.replace('"', '""') + '"'
    runtime_engine = None
    try:
        with admin_engine.begin() as connection:
            connection.execute(text(
                f"CREATE ROLE {quoted_role} LOGIN PASSWORD '{role_password}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"
            ))
            connection.execute(text(
                f"GRANT CONNECT ON DATABASE {quoted_database} TO {quoted_role}"
            ))

        runtime_url = make_url(url).set(
            username=role_name,
            password=role_password,
        ).render_as_string(hide_password=False)
        runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
        assert_runtime_role_is_not_privileged(runtime_engine)
    finally:
        if runtime_engine is not None:
            runtime_engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f"REVOKE ALL PRIVILEGES ON DATABASE {quoted_database} FROM {quoted_role}"))
            connection.execute(text(f"DROP OWNED BY {quoted_role}"))
            connection.execute(text(f"DROP ROLE IF EXISTS {quoted_role}"))
        admin_engine.dispose()
