"""Two-company accounting-audit cron sweep under fail-closed RLS (PG).

Gated like the other PostgreSQL integration tests: skipped unless
NOVA_ENABLE_POSTGRES_TESTS=1 with an allowlisted TEST_POSTGRES_URL
pointing at a disposable test database. Runs `alembic upgrade head`,
seeds two active companies (out-of-balance posted journals) plus one
inactive company as the migration role, then exercises the cron path
as a NOSUPERUSER NOBYPASSRLS application role: platform access is
confined to the company-id listing, each company is audited under its
own tenant context, findings never cross companies, and one company's
failure does not skip the other.
"""
import importlib.util
import os
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker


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
def cron_db():
    url = _validated_postgres_test_url()
    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=url.render_as_string(hide_password=False),
               SECRET_KEY=os.environ.get(
                   "SECRET_KEY", "test-only-secret-0123456789-abcdefghij"))
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root, env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr

    import app.main  # noqa: F401  register all models
    from app.models import User
    from app.procurement.general_ledger_models import (
        FiscalPeriod, JournalEntry, JournalLine, LedgerAccount)
    from app.procurement.models import Company

    admin = create_engine(url)
    suffix = uuid4().hex[:8]
    ids = {}
    with Session(admin) as db:
        user = User(email=f"cron-{suffix}@example.com", email_verified=True,
                    full_name="Cron PG", hashed_password="x", role="client")
        db.add(user)
        db.flush()
        for name, active, debit, credit in (
                ("Alpha", True, 100, 90), ("Beta", True, 200, 150),
                ("Inactive", False, 300, 10)):
            company = Company(name=f"Cron{name}-{suffix}", country="AE",
                              currency="AED", is_active=active)
            db.add(company)
            db.flush()
            ids[name] = company.id
            period = FiscalPeriod(
                company_id=company.id, name="FY",
                start_date=date.today() - timedelta(days=60),
                end_date=date.today() + timedelta(days=60), status="open")
            db.add(period)
            db.flush()
            entry = JournalEntry(
                company_id=company.id, period_id=period.id,
                entry_number=f"JE-{name}-{suffix}", entry_date=date.today(),
                description="cron seed", currency="AED", base_currency="AED",
                exchange_rate=Decimal("1"), status="posted",
                reference_type="manual", request_hash="a" * 64,
                created_by=user.id, posted_by=user.id)
            db.add(entry)
            db.flush()
            debit_acct = LedgerAccount(
                company_id=company.id, code="DR", name="Debit",
                account_type="asset", normal_balance="debit", is_active=True)
            credit_acct = LedgerAccount(
                company_id=company.id, code="CR", name="Credit",
                account_type="revenue", normal_balance="credit", is_active=True)
            db.add_all([debit_acct, credit_acct])
            db.flush()
            db.add_all([
                JournalLine(company_id=company.id, entry_id=entry.id,
                            account_id=debit_acct.id, description="d",
                            debit=debit, credit=0,
                            base_debit=debit, base_credit=0),
                JournalLine(company_id=company.id, entry_id=entry.id,
                            account_id=credit_acct.id, description="c",
                            debit=0, credit=credit,
                            base_debit=0, base_credit=credit),
            ])
        db.commit()
    with admin.begin() as c:
        c.execute(text(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
            "WHERE rolname='nova_app') THEN "
            "CREATE ROLE nova_app LOGIN NOSUPERUSER NOBYPASSRLS; "
            "END IF; END $$"))
        c.execute(text("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES "
                       "IN SCHEMA public TO nova_app"))
        c.execute(text("GRANT USAGE,SELECT ON ALL SEQUENCES "
                       "IN SCHEMA public TO nova_app"))
        role = c.execute(text(
            "SELECT rolsuper, rolbypassrls FROM pg_roles "
            "WHERE rolname='nova_app'")).one()
    assert role == (False, False)
    app_engine = create_engine(url.set(username="nova_app", password=None))
    return {"admin": admin, "app": app_engine, "ids": ids, "root": root}


def test_cron_sweep_two_companies_fail_closed(cron_db, monkeypatch):
    monkeypatch.delenv("ACCOUNTING_AI_COMPANY_IDS", raising=False)
    from app.db import (company_context, current_company_id,
                        current_platform_access)
    from app.procurement.accounting_ai_audit import (
        AccountingAuditFinding, _run_and_persist, list_active_company_ids)
    from app.procurement.models import Company

    ids = cron_db["ids"]
    app_session = sessionmaker(bind=cron_db["app"], expire_on_commit=False)
    with app_session() as db:
        listed = list_active_company_ids(db)
        # Platform access confined to the listing: context restored.
        assert current_platform_access.get() is False
        assert current_company_id.get() is None
        db.rollback()
        # Unscoped query after listing exposes nothing.
        assert db.scalars(select(Company)).all() == []
        db.rollback()
    assert ids["Alpha"] in listed and ids["Beta"] in listed
    assert ids["Inactive"] not in listed

    for name in ("Alpha", "Beta"):
        with app_session() as db:
            result = _run_and_persist(db, ids[name], trigger="scheduled")
        assert result["findings_count"] >= 1

    with cron_db["admin"].connect() as c:
        rows = c.execute(text(
            "SELECT company_id, rule_code, source_id "
            "FROM accounting_ai_audit_findings "
            "WHERE company_id IN (:a,:b,:i)"),
            {"a": ids["Alpha"], "b": ids["Beta"],
             "i": ids["Inactive"]}).all()
        entries = {r[0]: r[1] for r in c.execute(text(
            "SELECT id, company_id FROM ledger_journal_entries")).all()}
    by_company = {}
    for company_id, rule, source_id in rows:
        by_company.setdefault(company_id, []).append((rule, source_id))
        if source_id in entries:  # finding source belongs to same company
            assert entries[source_id] == company_id
    for name in ("Alpha", "Beta"):
        assert any(rule == "GL_POSTED_ENTRY_OUT_OF_BALANCE"
                   for rule, _ in by_company.get(ids[name], []))
    assert ids["Inactive"] not in by_company

    # Cross-company finding insert under one company's context is blocked.
    with app_session() as db:
        with pytest.raises(DBAPIError):
            with company_context(db, ids["Alpha"]):
                db.add(AccountingAuditFinding(
                    company_id=ids["Beta"], fingerprint="f" * 64,
                    agent_key="x", rule_code="X", severity="low",
                    title="t", description="d", recommendation="r"))
                db.flush()
        db.rollback()


def test_cron_failure_does_not_skip_other_company(cron_db, monkeypatch):
    monkeypatch.delenv("ACCOUNTING_AI_COMPANY_IDS", raising=False)
    root = cron_db["root"]
    spec = importlib.util.spec_from_file_location(
        "run_accounting_ai_audit", root / "scripts" / "run_accounting_ai_audit.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    app_session = sessionmaker(bind=cron_db["app"], expire_on_commit=False)
    monkeypatch.setattr(script, "SessionLocal", app_session)
    real_run = script._run_and_persist
    seen = []

    def flaky(db, company_id, trigger="scheduled"):
        seen.append(company_id)
        if len(seen) == 1:
            raise RuntimeError("injected failure for first company")
        return real_run(db, company_id, trigger=trigger)

    monkeypatch.setattr(script, "_run_and_persist", flaky)
    assert script.main() == 1
    # Both seeded active companies were attempted despite the failure.
    assert cron_db["ids"]["Alpha"] in seen
    assert cron_db["ids"]["Beta"] in seen
    assert len(seen) >= 2
