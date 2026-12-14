"""PostgreSQL RLS contract tests using a non-owner, non-BYPASSRLS role.

These tests validate PostgreSQL's RLS enforcement mechanics in an isolated CI
schema. They do not claim that NOVA application tables have RLS policies yet.
"""
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import set_actor_context, set_tenant_context


@pytest.fixture(scope="module")
def rls_harness():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        pytest.skip("PostgreSQL RLS tests require explicit opt-in")
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url or not url.startswith(("postgresql://", "postgresql+psycopg://")):
        pytest.skip("TEST_POSTGRES_URL must point to the disposable PostgreSQL CI database")

    engine = create_engine(url, pool_size=1, max_overflow=0, pool_pre_ping=True)
    suffix = uuid.uuid4().hex[:10]
    schema = f"nova_rls_{suffix}"
    owner_role = f"nova_rls_owner_{suffix}"
    runtime_role = f"nova_rls_runtime_{suffix}"

    with engine.begin() as conn:
        conn.execute(text(f'CREATE ROLE "{owner_role}" NOLOGIN NOSUPERUSER NOBYPASSRLS'))
        conn.execute(text(f'CREATE ROLE "{runtime_role}" NOLOGIN NOSUPERUSER NOBYPASSRLS'))
        conn.execute(text(f'CREATE SCHEMA "{schema}" AUTHORIZATION "{owner_role}"'))
        conn.execute(text(f'''
            CREATE TABLE "{schema}".tenant_records (
                id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                company_id text NOT NULL,
                payload text NOT NULL
            )
        '''))
        conn.execute(text(f'''
            CREATE TABLE "{schema}".membership_records (
                id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                company_id text NOT NULL,
                user_id integer NOT NULL,
                role text NOT NULL,
                is_active boolean NOT NULL DEFAULT true
            )
        '''))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records OWNER TO "{owner_role}"'))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records ENABLE ROW LEVEL SECURITY'))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records FORCE ROW LEVEL SECURITY'))
        conn.execute(text(f'''
            CREATE POLICY actor_or_tenant_membership_visibility
            ON "{schema}".membership_records
            USING (
                user_id = NULLIF(current_setting('app.user_id', true), '')::integer
                OR company_id = NULLIF(current_setting('app.company_id', true), '')
            )
            WITH CHECK (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
        '''))
        conn.execute(text(f'''
            INSERT INTO "{schema}".membership_records (company_id, user_id, role)
            VALUES
                ('company-a', 101, 'company_admin'),
                ('company-a', 202, 'procurement_user'),
                ('company-b', 101, 'company_admin'),
                ('company-b', 303, 'procurement_user')
        '''))

        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records OWNER TO "{owner_role}"'))
        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records ENABLE ROW LEVEL SECURITY'))
        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records FORCE ROW LEVEL SECURITY'))
        conn.execute(text(f'''
            CREATE POLICY tenant_isolation ON "{schema}".tenant_records
            USING (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
            WITH CHECK (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
        '''))
        conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{runtime_role}"'))
        conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{schema}".tenant_records TO "{runtime_role}"'))
        conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{schema}".membership_records TO "{runtime_role}"'))
        conn.execute(text(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO "{runtime_role}"'))
        conn.execute(text(f'''
            INSERT INTO "{schema}".tenant_records (company_id, payload)
            VALUES ('company-a', 'A secret'), ('company-b', 'B secret')
        '''))

    try:
        yield {
            "engine": engine,
            "schema": schema,
            "owner_role": owner_role,
            "runtime_role": runtime_role,
            "table": f'"{schema}".tenant_records',
            "membership_table": f'"{schema}".membership_records',
        }
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{runtime_role}"'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{owner_role}"'))
        engine.dispose()


@pytest.fixture
def runtime_connection(rls_harness):
    conn = rls_harness["engine"].connect()
    conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
    conn.commit()
    try:
        yield conn
    finally:
        if conn.in_transaction():
            conn.rollback()
        conn.execute(text("RESET ROLE"))
        conn.commit()
        conn.close()


def _begin_for_company(conn, company_id=None):
    tx = conn.begin()
    if company_id is not None:
        conn.execute(
            text("SELECT set_config('app.company_id', :company_id, true)"),
            {"company_id": company_id},
        )
    return tx


def test_runtime_role_is_not_owner_superuser_or_bypassrls(rls_harness):
    with rls_harness["engine"].connect() as conn:
        role = conn.execute(
            text("""
                SELECT rolsuper, rolbypassrls
                FROM pg_roles WHERE rolname = :role
            """),
            {"role": rls_harness["runtime_role"]},
        ).one()
        owner = conn.execute(
            text("""
                SELECT pg_get_userbyid(c.relowner)
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema AND c.relname = 'tenant_records'
            """),
            {"schema": rls_harness["schema"]},
        ).scalar_one()
    assert role.rolsuper is False
    assert role.rolbypassrls is False
    assert owner == rls_harness["owner_role"]


def test_force_rls_also_applies_to_table_owner(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["owner_role"]}"'))
        conn.commit()
        tx = conn.begin()
        assert conn.execute(
            text(f'SELECT count(*) FROM {rls_harness["table"]}')
        ).scalar_one() == 0
        tx.rollback()
        conn.execute(text("RESET ROLE"))
        conn.commit()


def test_malformed_context_fails_closed(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "not-a-real-company-id")
    assert runtime_connection.execute(
        text(f'SELECT count(*) FROM {rls_harness["table"]}')
    ).scalar_one() == 0
    tx.rollback()


def test_missing_context_fails_closed_for_reads_and_writes(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection)
    table = rls_harness["table"]
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    assert runtime_connection.execute(
        text(f"UPDATE {table} SET payload = 'tampered' WHERE company_id = 'company-a'")
    ).rowcount == 0
    assert runtime_connection.execute(
        text(f"DELETE FROM {table} WHERE company_id = 'company-a'")
    ).rowcount == 0
    with pytest.raises(DBAPIError):
        runtime_connection.execute(
            text(f"INSERT INTO {table} (company_id, payload) VALUES ('company-a', 'blocked')")
        )
    tx.rollback()


def test_company_a_cannot_read_update_or_delete_company_b(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "company-a")
    table = rls_harness["table"]
    rows = runtime_connection.execute(
        text(f"SELECT company_id, payload FROM {table} ORDER BY company_id")
    ).all()
    assert rows == [("company-a", "A secret")]
    assert runtime_connection.execute(
        text(f"UPDATE {table} SET payload = 'tampered' WHERE company_id = 'company-b'")
    ).rowcount == 0
    assert runtime_connection.execute(
        text(f"DELETE FROM {table} WHERE company_id = 'company-b'")
    ).rowcount == 0
    tx.rollback()


def test_with_check_rejects_insert_for_another_company(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "company-a")
    table = rls_harness["table"]
    with pytest.raises(DBAPIError):
        runtime_connection.execute(
            text(f"INSERT INTO {table} (company_id, payload) VALUES ('company-b', 'forged')")
        )
    tx.rollback()


def test_transaction_local_context_does_not_survive_commit_on_reused_connection(runtime_connection, rls_harness):
    table = rls_harness["table"]
    first = _begin_for_company(runtime_connection, "company-a")
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 1
    first.commit()

    second = runtime_connection.begin()
    assert runtime_connection.execute(text("SELECT current_setting('app.company_id', true)")).scalar_one() in (None, "")
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    second.rollback()



def test_session_tenant_context_is_reapplied_after_commit_and_requires_new_session_for_switch(rls_harness):
    table = rls_harness["table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_tenant_context(session, "company-a") is True
            assert session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-a"]

            # The same verified tenant is restored after every commit.
            session.commit()
            assert session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-a"]
            session.commit()

            # A Session is tenant-bound for its entire lifetime, even after commit.
            with pytest.raises(RuntimeError, match="Cannot change tenant context within one Session"):
                set_tenant_context(session, "company-b")
        finally:
            session.close()

        # A new Session on the same connection can establish another verified tenant.
        second_session = Session(bind=conn)
        try:
            assert set_tenant_context(second_session, "company-b") is True
            assert second_session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-b"]
            second_session.commit()
        finally:
            second_session.close()

        # A further fresh Session receives no old transaction-local context.
        fresh_session = Session(bind=conn)
        try:
            assert fresh_session.execute(
                text(f"SELECT count(*) FROM {table}")
            ).scalar_one() == 0
        finally:
            fresh_session.close()

        conn.execute(text("RESET ROLE"))
        conn.commit()

def test_session_tenant_context_cannot_switch_inside_active_transaction(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            set_tenant_context(session, "company-a")
            with pytest.raises(RuntimeError, match="active transaction"):
                set_tenant_context(session, "company-b")
            session.rollback()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()



def test_actor_context_is_transaction_local_and_reapplied_after_commit(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_actor_context(session, 101) is True
            assert session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one() == "101"

            session.commit()
            assert session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one() == "101"
            session.commit()

            with pytest.raises(RuntimeError, match="Cannot change authenticated actor"):
                set_actor_context(session, 202)
            session.rollback()
        finally:
            session.close()

        fresh_session = Session(bind=conn)
        try:
            actor = fresh_session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one_or_none()
            assert actor in (None, "")
        finally:
            fresh_session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()


def test_actor_context_rejects_invalid_user_ids(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            for invalid in (0, -1, True, "101", None):
                with pytest.raises(ValueError, match="authenticated user_id"):
                    set_actor_context(session, invalid)
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()



def test_actor_context_limits_membership_resolution_to_own_rows(rls_harness):
    table = rls_harness["membership_table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_actor_context(session, 101) is True
            rows = session.execute(
                text(f"SELECT company_id, user_id FROM {table} ORDER BY company_id, user_id")
            ).all()
            assert rows == [("company-a", 101), ("company-b", 101)]
            session.commit()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()


def test_actor_plus_tenant_context_allows_company_members_and_own_other_memberships(rls_harness):
    table = rls_harness["membership_table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            set_actor_context(session, 101)
            set_tenant_context(session, "company-a")
            rows = session.execute(
                text(f"SELECT company_id, user_id FROM {table} ORDER BY company_id, user_id")
            ).all()
            assert rows == [
                ("company-a", 101),
                ("company-a", 202),
                ("company-b", 101),
            ]
            session.commit()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()
"""PostgreSQL RLS contract tests using a non-owner, non-BYPASSRLS role.

These tests validate PostgreSQL's RLS enforcement mechanics in an isolated CI
schema. They do not claim that NOVA application tables have RLS policies yet.
"""
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import set_actor_context, set_tenant_context


@pytest.fixture(scope="module")
def rls_harness():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        pytest.skip("PostgreSQL RLS tests require explicit opt-in")
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url or not url.startswith(("postgresql://", "postgresql+psycopg://")):
        pytest.skip("TEST_POSTGRES_URL must point to the disposable PostgreSQL CI database")

    engine = create_engine(url, pool_size=1, max_overflow=0, pool_pre_ping=True)
    suffix = uuid.uuid4().hex[:10]
    schema = f"nova_rls_{suffix}"
    owner_role = f"nova_rls_owner_{suffix}"
    runtime_role = f"nova_rls_runtime_{suffix}"

    with engine.begin() as conn:
        conn.execute(text(f'CREATE ROLE "{owner_role}" NOLOGIN NOSUPERUSER NOBYPASSRLS'))
        conn.execute(text(f'CREATE ROLE "{runtime_role}" NOLOGIN NOSUPERUSER NOBYPASSRLS'))
        conn.execute(text(f'CREATE SCHEMA "{schema}" AUTHORIZATION "{owner_role}"'))
        conn.execute(text(f'''
            CREATE TABLE "{schema}".tenant_records (
                id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                company_id text NOT NULL,
                payload text NOT NULL
            )
        '''))
        conn.execute(text(f'''
            CREATE TABLE "{schema}".membership_records (
                id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                company_id text NOT NULL,
                user_id integer NOT NULL,
                role text NOT NULL,
                is_active boolean NOT NULL DEFAULT true
            )
        '''))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records OWNER TO "{owner_role}"'))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records ENABLE ROW LEVEL SECURITY'))
        conn.execute(text(f'ALTER TABLE "{schema}".membership_records FORCE ROW LEVEL SECURITY'))
        conn.execute(text(f'''
            CREATE POLICY actor_or_tenant_membership_visibility
            ON "{schema}".membership_records
            USING (
                user_id = NULLIF(current_setting('app.user_id', true), '')::integer
                OR company_id = NULLIF(current_setting('app.company_id', true), '')
            )
            WITH CHECK (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
        '''))
        conn.execute(text(f'''
            INSERT INTO "{schema}".membership_records (company_id, user_id, role)
            VALUES
                ('company-a', 101, 'company_admin'),
                ('company-a', 202, 'procurement_user'),
                ('company-b', 101, 'company_admin'),
                ('company-b', 303, 'procurement_user')
        '''))

        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records OWNER TO "{owner_role}"'))
        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records ENABLE ROW LEVEL SECURITY'))
        conn.execute(text(f'ALTER TABLE "{schema}".tenant_records FORCE ROW LEVEL SECURITY'))
        conn.execute(text(f'''
            CREATE POLICY tenant_isolation ON "{schema}".tenant_records
            USING (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
            WITH CHECK (
                company_id = NULLIF(current_setting('app.company_id', true), '')
            )
        '''))
        conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{runtime_role}"'))
        conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{schema}".tenant_records TO "{runtime_role}"'))
        conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{schema}".membership_records TO "{runtime_role}"'))
        conn.execute(text(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO "{runtime_role}"'))
        conn.execute(text(f'''
            INSERT INTO "{schema}".tenant_records (company_id, payload)
            VALUES ('company-a', 'A secret'), ('company-b', 'B secret')
        '''))

    try:
        yield {
            "engine": engine,
            "schema": schema,
            "owner_role": owner_role,
            "runtime_role": runtime_role,
            "table": f'"{schema}".tenant_records',
            "membership_table": f'"{schema}".membership_records',
        }
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{runtime_role}"'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{owner_role}"'))
        engine.dispose()


@pytest.fixture
def runtime_connection(rls_harness):
    conn = rls_harness["engine"].connect()
    conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
    conn.commit()
    try:
        yield conn
    finally:
        if conn.in_transaction():
            conn.rollback()
        conn.execute(text("RESET ROLE"))
        conn.commit()
        conn.close()


def _begin_for_company(conn, company_id=None):
    tx = conn.begin()
    if company_id is not None:
        conn.execute(
            text("SELECT set_config('app.company_id', :company_id, true)"),
            {"company_id": company_id},
        )
    return tx


def test_runtime_role_is_not_owner_superuser_or_bypassrls(rls_harness):
    with rls_harness["engine"].connect() as conn:
        role = conn.execute(
            text("""
                SELECT rolsuper, rolbypassrls
                FROM pg_roles WHERE rolname = :role
            """),
            {"role": rls_harness["runtime_role"]},
        ).one()
        owner = conn.execute(
            text("""
                SELECT pg_get_userbyid(c.relowner)
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema AND c.relname = 'tenant_records'
            """),
            {"schema": rls_harness["schema"]},
        ).scalar_one()
    assert role.rolsuper is False
    assert role.rolbypassrls is False
    assert owner == rls_harness["owner_role"]


def test_force_rls_also_applies_to_table_owner(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["owner_role"]}"'))
        conn.commit()
        tx = conn.begin()
        assert conn.execute(
            text(f'SELECT count(*) FROM {rls_harness["table"]}')
        ).scalar_one() == 0
        tx.rollback()
        conn.execute(text("RESET ROLE"))
        conn.commit()


def test_malformed_context_fails_closed(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "not-a-real-company-id")
    assert runtime_connection.execute(
        text(f'SELECT count(*) FROM {rls_harness["table"]}')
    ).scalar_one() == 0
    tx.rollback()


def test_missing_context_fails_closed_for_reads_and_writes(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection)
    table = rls_harness["table"]
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    assert runtime_connection.execute(
        text(f"UPDATE {table} SET payload = 'tampered' WHERE company_id = 'company-a'")
    ).rowcount == 0
    assert runtime_connection.execute(
        text(f"DELETE FROM {table} WHERE company_id = 'company-a'")
    ).rowcount == 0
    with pytest.raises(DBAPIError):
        runtime_connection.execute(
            text(f"INSERT INTO {table} (company_id, payload) VALUES ('company-a', 'blocked')")
        )
    tx.rollback()


def test_company_a_cannot_read_update_or_delete_company_b(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "company-a")
    table = rls_harness["table"]
    rows = runtime_connection.execute(
        text(f"SELECT company_id, payload FROM {table} ORDER BY company_id")
    ).all()
    assert rows == [("company-a", "A secret")]
    assert runtime_connection.execute(
        text(f"UPDATE {table} SET payload = 'tampered' WHERE company_id = 'company-b'")
    ).rowcount == 0
    assert runtime_connection.execute(
        text(f"DELETE FROM {table} WHERE company_id = 'company-b'")
    ).rowcount == 0
    tx.rollback()


def test_with_check_rejects_insert_for_another_company(runtime_connection, rls_harness):
    tx = _begin_for_company(runtime_connection, "company-a")
    table = rls_harness["table"]
    with pytest.raises(DBAPIError):
        runtime_connection.execute(
            text(f"INSERT INTO {table} (company_id, payload) VALUES ('company-b', 'forged')")
        )
    tx.rollback()


def test_transaction_local_context_does_not_survive_commit_on_reused_connection(runtime_connection, rls_harness):
    table = rls_harness["table"]
    first = _begin_for_company(runtime_connection, "company-a")
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 1
    first.commit()

    second = runtime_connection.begin()
    assert runtime_connection.execute(text("SELECT current_setting('app.company_id', true)")).scalar_one() in (None, "")
    assert runtime_connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    second.rollback()



def test_session_tenant_context_is_reapplied_after_commit_and_cannot_switch(rls_harness):
    table = rls_harness["table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_tenant_context(session, "company-a") is True
            assert session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-a"]

            # The original tenant remains bound after each transaction boundary.
            session.commit()
            assert session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-a"]
            session.commit()

            # A Session must never be rebound to another tenant, even after commit.
            with pytest.raises(RuntimeError, match="Cannot change tenant context"):
                set_tenant_context(session, "company-b")
            assert session.execute(
                text(f"SELECT company_id FROM {table} ORDER BY company_id")
            ).scalars().all() == ["company-a"]
            session.rollback()
        finally:
            session.close()

        # A new Session on the same pooled connection receives no old context.
        fresh_session = Session(bind=conn)
        try:
            assert fresh_session.execute(
                text(f"SELECT count(*) FROM {table}")
            ).scalar_one() == 0
        finally:
            fresh_session.close()

        conn.execute(text("RESET ROLE"))
        conn.commit()


def test_session_tenant_context_cannot_switch_inside_active_transaction(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            set_tenant_context(session, "company-a")
            with pytest.raises(RuntimeError, match="Cannot change tenant context"):
                set_tenant_context(session, "company-b")
            session.rollback()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()



def test_actor_context_is_transaction_local_and_reapplied_after_commit(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_actor_context(session, 101) is True
            assert session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one() == "101"

            session.commit()
            assert session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one() == "101"
            session.commit()

            with pytest.raises(RuntimeError, match="Cannot change authenticated actor"):
                set_actor_context(session, 202)
            session.rollback()
        finally:
            session.close()

        fresh_session = Session(bind=conn)
        try:
            actor = fresh_session.execute(
                text("SELECT current_setting('app.user_id', true)")
            ).scalar_one_or_none()
            assert actor in (None, "")
        finally:
            fresh_session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()


def test_actor_context_rejects_invalid_user_ids(rls_harness):
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            for invalid in (0, -1, True, "101", None):
                with pytest.raises(ValueError, match="authenticated user_id"):
                    set_actor_context(session, invalid)
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()



def test_actor_context_limits_membership_resolution_to_own_rows(rls_harness):
    table = rls_harness["membership_table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            assert set_actor_context(session, 101) is True
            rows = session.execute(
                text(f"SELECT company_id, user_id FROM {table} ORDER BY company_id, user_id")
            ).all()
            assert rows == [("company-a", 101), ("company-b", 101)]
            session.commit()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()


def test_actor_plus_tenant_context_allows_company_members_and_own_other_memberships(rls_harness):
    table = rls_harness["membership_table"]
    with rls_harness["engine"].connect() as conn:
        conn.execute(text(f'SET ROLE "{rls_harness["runtime_role"]}"'))
        conn.commit()
        session = Session(bind=conn)
        try:
            set_actor_context(session, 101)
            set_tenant_context(session, "company-a")
            rows = session.execute(
                text(f"SELECT company_id, user_id FROM {table} ORDER BY company_id, user_id")
            ).all()
            assert rows == [
                ("company-a", 101),
                ("company-a", 202),
                ("company-b", 101),
            ]
            session.commit()
        finally:
            session.close()
            conn.execute(text("RESET ROLE"))
            conn.commit()
