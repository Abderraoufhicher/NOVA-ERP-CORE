"""Operator diagnostics pack (docs/staging-operator-diagnostics.sql).

Gated like the other PostgreSQL integration tests: skipped unless
NOVA_ENABLE_POSTGRES_TESTS=1 with an allowlisted TEST_POSTGRES_URL
pointing at a disposable test database. The pack is a psql script, so
it is executed with the psql binary (DIAG_PSQL env, PATH, or the
pgserver-bundled psql) in unaligned tuples-only mode for parsing.

Adversarial policy/journal scenarios run in scratch databases with a
minimal schema (the pack must report BLOCKED/missing for absent
objects and still complete); healthy and role scenarios run against
the migrated test database. Nothing here touches production.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

REPO = Path(__file__).resolve().parent.parent
PACK = REPO / "docs" / "staging-operator-diagnostics.sql"
FAIL_CLOSED = ("(({col})::text = nullif(current_setting('app.company_id', true), '')) "
               "OR (current_setting('app.platform_access', true) = 'on')")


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


def _psql_bin():
    cand = os.environ.get("DIAG_PSQL") or shutil.which("psql")
    if cand:
        return cand
    try:
        import pgserver
        bundled = Path(pgserver.__file__).parent / "pginstall" / "bin" / "psql"
        if bundled.exists():
            return str(bundled)
    except ImportError:
        pass
    return None


@pytest.fixture(scope="module")
def diag_db():
    url = _validated_postgres_test_url()
    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")
    psql = _psql_bin()
    if not psql:
        pytest.skip("psql binary not available (set DIAG_PSQL)")
    env = dict(os.environ,
               DATABASE_URL=url.render_as_string(hide_password=False),
               SECRET_KEY=os.environ.get(
                   "SECRET_KEY", "test-only-secret-0123456789-abcdefghij"))
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr
    return url, psql


def run_pack(diag_db, database=None, app_role="diag_app"):
    url, psql = diag_db
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password
    cmd = [psql, "-h", url.host, "-p", str(url.port or 5432),
           "-U", url.username, "-d", database or url.database,
           "-v", "ON_ERROR_STOP=1", "-At", "-F", "|"]
    if app_role is not None:
        cmd += ["-v", f"app_role={app_role}"]
    cmd += ["-f", str(PACK)]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          env=env, timeout=300)
    return proc.returncode, proc.stdout + proc.stderr


def admin_engine(diag_db, database=None):
    url, _ = diag_db
    if database:
        url = url.set(database=database)
    return create_engine(url, isolation_level="AUTOCOMMIT")


@pytest.fixture()
def scratch(diag_db):
    """Empty scratch database; pack sections for absent objects must
    report BLOCKED/missing, never abort."""
    name = f"diag_scratch_{uuid4().hex[:12]}_test"
    eng = admin_engine(diag_db)
    with eng.connect() as c:
        c.execute(text(f"CREATE DATABASE \"{name}\" ENCODING 'UTF8' TEMPLATE template0"))
    yield name
    with eng.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def exec_sql(diag_db, database, *statements):
    eng = admin_engine(diag_db, database)
    with eng.connect() as c:
        for stmt in statements:
            c.execute(text(stmt))


def policy_verdict(output, table, policy):
    for line in output.splitlines():
        parts = line.split("|")
        if len(parts) >= 6 and parts[0] == table and parts[1] == policy:
            return parts[5]
    raise AssertionError(f"no policy row for {table}/{policy} in:\n{output}")


def check_row(output, check_name):
    for line in output.splitlines():
        parts = line.split("|")
        if parts and parts[0] == check_name:
            return parts
    raise AssertionError(f"no row for {check_name} in:\n{output}")


def notice_value(output, label):
    m = re.search(rf"{re.escape(label)} \| ([^|]+) \|", output)
    assert m, f"no NOTICE for {label} in:\n{output}"
    return m.group(1).strip()


# ---------------------------------------------------------------- issue 1
def test_policy_tenant_column_strictness(diag_db, scratch):
    fc_id = FAIL_CLOSED.format(col="id")
    fc_co = FAIL_CLOSED.format(col="company_id")
    exec_sql(
        diag_db, scratch,
        "CREATE TABLE companies (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "CREATE TABLE procurement_suppliers (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "CREATE TABLE ar_customers (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "CREATE TABLE bank_accounts (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "CREATE TABLE inventory_items (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "CREATE TABLE purchase_requests (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "ALTER TABLE companies ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE procurement_suppliers ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE ar_customers ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE inventory_items ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE purchase_requests ENABLE ROW LEVEL SECURITY",
        # 1. correct companies.id / 2. correct company_id
        f"CREATE POLICY tenant_isolation ON companies USING ({fc_id}) WITH CHECK ({fc_id})",
        f"CREATE POLICY tenant_isolation ON procurement_suppliers USING ({fc_co}) WITH CHECK ({fc_co})",
        # 3. wrong id on ordinary tenant table
        f"CREATE POLICY tenant_isolation ON ar_customers USING ({fc_id}) WITH CHECK ({fc_id})",
        # 5. correct column embedded in weakened expression (extra OR true-ish branch)
        f"CREATE POLICY tenant_isolation ON bank_accounts USING (({fc_co}) OR company_id IS NOT NULL) WITH CHECK ({fc_co})",
        # 6. missing tenant-column reference (platform branch only)
        "CREATE POLICY tenant_isolation ON inventory_items "
        "USING (current_setting('app.platform_access', true) = 'on') "
        "WITH CHECK (current_setting('app.platform_access', true) = 'on')",
        # 7. additional permissive condition broadening access
        f"CREATE POLICY tenant_isolation ON purchase_requests USING ({fc_co}) WITH CHECK ({fc_co})",
        f"CREATE POLICY extra_broad ON purchase_requests FOR SELECT USING (({fc_co}) OR true)",
    )
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert policy_verdict(out, "companies", "tenant_isolation") == "OK"
    assert policy_verdict(out, "procurement_suppliers", "tenant_isolation") == "OK"
    assert policy_verdict(out, "ar_customers", "tenant_isolation") == "WRONG_TENANT_COLUMN"
    assert policy_verdict(out, "bank_accounts", "tenant_isolation") == "PREDICATE_NOT_EXACT"
    assert policy_verdict(out, "inventory_items", "tenant_isolation") == "PREDICATE_NOT_EXACT"
    assert policy_verdict(out, "purchase_requests", "tenant_isolation") == "OK"
    assert policy_verdict(out, "purchase_requests", "extra_broad") == "PREDICATE_NOT_EXACT"
    assert "wrong_tenant_column" not in out  # counts row is numeric, see guide
    # 3b row: tables_missing|dup|broad|broad_u|broad_c|bypass|unexp_roles|
    # missing_role|public|unexp_perm|unexp_restr|wrong_col|not_exact|non_ok|ok
    rows = [ln.split("|") for ln in out.splitlines()
            if re.fullmatch(r"(\d+\|){14}\d+", ln.strip())]
    assert rows, out
    vals = [int(x) for x in rows[-1]]
    assert vals[11] == 1 and vals[12] == 3 and vals[14] == 3, vals


def test_policy_wrong_company_id_on_companies(diag_db, scratch):
    fc_co = FAIL_CLOSED.format(col="company_id")
    exec_sql(
        diag_db, scratch,
        "CREATE TABLE companies (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "ALTER TABLE companies ENABLE ROW LEVEL SECURITY",
        # 4. wrong company_id expression on companies
        f"CREATE POLICY tenant_isolation ON companies USING ({fc_co}) WITH CHECK ({fc_co})",
    )
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert policy_verdict(out, "companies", "tenant_isolation") == "WRONG_TENANT_COLUMN"


def test_policy_broad_and_safe_per_command(diag_db, scratch):
    fc = FAIL_CLOSED.format(col="company_id")
    exec_sql(
        diag_db, scratch,
        "CREATE TABLE procurement_suppliers (id varchar(36) PRIMARY KEY, company_id varchar(36))",
        "ALTER TABLE procurement_suppliers ENABLE ROW LEVEL SECURITY",
        f"CREATE POLICY tenant_isolation ON procurement_suppliers USING ({fc}) WITH CHECK ({fc})",
        f"CREATE POLICY safe_select ON procurement_suppliers FOR SELECT USING ({fc})",
        f"CREATE POLICY safe_insert ON procurement_suppliers FOR INSERT WITH CHECK ({fc})",
        "CREATE POLICY broad_using ON procurement_suppliers FOR SELECT USING (true)",
        "CREATE POLICY broad_check ON procurement_suppliers FOR INSERT WITH CHECK (true)",
    )
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert policy_verdict(out, "procurement_suppliers", "safe_select") == "OK"
    assert policy_verdict(out, "procurement_suppliers", "safe_insert") == "OK"
    assert policy_verdict(out, "procurement_suppliers", "broad_using") == "BROAD_TRUE"
    assert policy_verdict(out, "procurement_suppliers", "broad_check") == "BROAD_TRUE"


# ---------------------------------------------------------------- issue 2
def test_app_role_empty_and_nonexistent_blocked_not_zero(diag_db):
    for role in ("", "diag_role_that_does_not_exist"):
        rc, out = run_pack(diag_db, app_role=role)
        assert rc == 0, out
        for check in ("role_status", "role_attributes",
                      "privileged_memberships", "table_privileges",
                      "sequence_privileges"):
            row = check_row(out, check)
            assert row[1] == "BLOCKED", (role, row)
            assert row[2], (role, row)  # reason present
        # counts are NULL (empty field), never a misleading 0
        priv = check_row(out, "privileged_memberships")
        assert priv[3] == "", priv
        tbl = check_row(out, "table_privileges")
        assert tbl[5:10] == ["", "", "", "", ""], tbl
        seq = check_row(out, "sequence_privileges")
        assert seq[3] == "", seq
        # unrelated sections still complete
        assert "ENABLED_FORCED|190" in out


def test_app_role_valid_missing_privileges_and_membership(diag_db):
    eng = admin_engine(diag_db)
    with eng.connect() as c:
        c.execute(text("DROP ROLE IF EXISTS diag_nogrant"))
        c.execute(text("DROP ROLE IF EXISTS diag_priv"))
        c.execute(text("CREATE ROLE diag_nogrant LOGIN"))
        c.execute(text("CREATE ROLE diag_priv NOLOGIN BYPASSRLS"))
    try:
        rc, out = run_pack(diag_db, app_role="diag_nogrant")
        assert rc == 0, out
        assert check_row(out, "role_status")[1] == "OK"
        tbl = check_row(out, "table_privileges")
        assert tbl[1] == "ANOMALY" and int(tbl[5]) > 0, tbl
        seq = check_row(out, "sequence_privileges")
        assert seq[1] in ("ANOMALY", "OK"), seq
        if int(seq[3] or 0) > 0:
            assert seq[1] == "ANOMALY", seq
        assert check_row(out, "privileged_memberships")[1] == "OK"
        # unexpected privileged membership
        with eng.connect() as c:
            c.execute(text("GRANT diag_priv TO diag_nogrant"))
        rc, out = run_pack(diag_db, app_role="diag_nogrant")
        assert rc == 0, out
        mem = check_row(out, "privileged_memberships")
        assert mem[1] == "ANOMALY" and mem[3] == "1", mem
        assert "diag_priv" in mem[2], mem
    finally:
        with eng.connect() as c:
            c.execute(text("REVOKE diag_priv FROM diag_nogrant"))
            c.execute(text("DROP ROLE IF EXISTS diag_nogrant"))
            c.execute(text("DROP ROLE IF EXISTS diag_priv"))


# ---------------------------------------------------------------- issue 3
JOURNAL_DDL = (
    # deliberately constraint-free legacy shape: no PK, nullable amounts
    "CREATE TABLE ledger_journal_entries (id varchar(36), company_id varchar(36), status varchar(12))",
    "CREATE TABLE ledger_journal_lines (id varchar(36), company_id varchar(36), "
    "entry_id varchar(36), base_debit numeric(18,4), base_credit numeric(18,4))",
)


def test_journal_balanced_unbalanced_null_and_empty(diag_db, scratch):
    exec_sql(diag_db, scratch, *JOURNAL_DDL)
    rc, out = run_pack(diag_db, scratch)  # empty dataset
    assert rc == 0, out
    assert notice_value(out, "posted_journals_unbalanced") == "0"
    assert notice_value(out, "posted_journal_lines_null_base_amounts") == "0"
    exec_sql(
        diag_db, scratch,
        "INSERT INTO ledger_journal_entries VALUES ('e1','c1','posted'),('e2','c1','posted'),"
        "('e3','c1','posted'),('e4','c1','posted'),('e5','c1','draft')",
        # e1 balanced; e2 unbalanced; e3 NULL base_debit; e4 NULL base_credit;
        # e5 draft unbalanced (ignored)
        "INSERT INTO ledger_journal_lines VALUES "
        "('l1','c1','e1',100,0),('l2','c1','e1',0,100),"
        "('l3','c1','e2',100,0),('l4','c1','e2',0,90),"
        "('l5','c1','e3',NULL,0),('l6','c1','e3',0,100),"
        "('l7','c1','e4',100,0),('l8','c1','e4',0,NULL),"
        "('l9','c1','e5',100,0)",
    )
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert notice_value(out, "posted_journals_unbalanced") == "3"  # e2,e3,e4
    assert notice_value(out, "posted_journal_lines_null_base_amounts") == "2"
    assert notice_value(out, "posted_journals_without_lines") == "0"


def test_journal_same_entry_id_two_companies(diag_db, scratch):
    exec_sql(
        diag_db, scratch, *JOURNAL_DDL,
        "INSERT INTO ledger_journal_entries VALUES ('e1','c1','posted'),('e1','c2','posted')",
        # each company balanced alone; merged by id alone also balanced,
        # so make c2 unbalanced: grouping by id only would still flag 1,
        # but per-company grouping must flag exactly the c2 entry while
        # c1 stays clean -- verified via a second balanced-only state.
        "INSERT INTO ledger_journal_lines VALUES "
        "('l1','c1','e1',100,0),('l2','c1','e1',0,100),"
        "('l3','c2','e1',50,0),('l4','c2','e1',0,50)",
    )
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert notice_value(out, "posted_journals_unbalanced") == "0"
    # now unbalance only c2 by an amount c1 could mask if merged wrongly
    exec_sql(diag_db, scratch,
             "UPDATE ledger_journal_lines SET base_credit=40 WHERE id='l4'")
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert notice_value(out, "posted_journals_unbalanced") == "1"


def test_journal_missing_column_blocked(diag_db, scratch):
    exec_sql(diag_db, scratch, *JOURNAL_DDL,
             "ALTER TABLE ledger_journal_lines DROP COLUMN base_credit")
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert notice_value(out, "posted_journals_unbalanced").startswith(
        "BLOCKED: missing column ledger_journal_lines.base_credit")
    # unrelated section still ran
    assert "=== 2. RLS inventory" in out


# ------------------------------------------------------- healthy / safety
def test_healthy_pack_and_read_only(diag_db):
    eng = admin_engine(diag_db)
    with eng.connect() as c:
        c.execute(text("DROP ROLE IF EXISTS diag_app"))
        c.execute(text("CREATE ROLE diag_app LOGIN NOSUPERUSER NOBYPASSRLS"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE "
                       "ON ALL TABLES IN SCHEMA public TO diag_app"))
        c.execute(text("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO diag_app"))
        before = c.execute(text(
            "SELECT (SELECT count(*) FROM pg_policies WHERE schemaname='public'),"
            " (SELECT count(*) FROM companies),"
            " (SELECT count(*) FROM pg_db_role_setting)")).one()
    try:
        rc, out = run_pack(diag_db, app_role="diag_app")
        assert rc == 0, out
        assert "ENABLED_FORCED|190" in out
        ok_rows = [ln for ln in out.splitlines()
                   if ln.split("|")[1:2] == ["tenant_isolation"]
                   and ln.split("|")[5:6] == ["OK"]]
        assert len(ok_rows) == 190, len(ok_rows)
        assert check_row(out, "table_privileges")[1] == "OK"
        assert check_row(out, "sequence_privileges")[1] == "OK"
        assert check_row(out, "privileged_memberships")[1] == "OK"
        assert check_row(out, "role_attributes")[1] == "OK"
        with eng.connect() as c:
            after = c.execute(text(
                "SELECT (SELECT count(*) FROM pg_policies WHERE schemaname='public'),"
                " (SELECT count(*) FROM companies),"
                " (SELECT count(*) FROM pg_db_role_setting)")).one()
        assert before == after
    finally:
        with eng.connect() as c:
            c.execute(text("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM diag_app"))
            c.execute(text("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM diag_app"))
            c.execute(text("DROP ROLE IF EXISTS diag_app"))


def test_missing_alembic_and_table_blocked(diag_db, scratch):
    rc, out = run_pack(diag_db, scratch)
    assert rc == 0, out
    assert "BLOCKED: alembic_version missing" in out
    assert "MISSING|190" in out


def test_pipefail_propagates_psql_failure(diag_db, tmp_path):
    url, psql = diag_db
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password
    script = (
        "set -o pipefail\n"
        f'"{psql}" -h {url.host} -p {url.port or 5432} -U {url.username} '
        f'-d {url.database} -v ON_ERROR_STOP=1 '
        f'-c "SELECT * FROM table_that_does_not_exist_diag" '
        f'2>&1 | tee "{tmp_path}/out.txt"\n'
        'echo "psql exit status: ${PIPESTATUS[0]}"\n'
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True,
                          text=True, env=env, timeout=120)
    assert "psql exit status: 0" not in proc.stdout, proc.stdout
    assert re.search(r"psql exit status: [1-9]", proc.stdout), proc.stdout
