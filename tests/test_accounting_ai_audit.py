from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register all ORM models before create_all\nfrom app.db import Base
from app.models import User
from app.procurement.models import Company
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.accounting_ai_audit import (
    AccountingAuditFinding, _run_and_persist, _scan_company,
)


@pytest.fixture
def audit_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    user = User(
        email="accounting-audit@example.com", email_verified=True,
        full_name="Audit Test", hashed_password="not-used", role="client",
    )
    company = Company(name="Accounting Audit Test", country="AE", currency="AED")
    db.add_all([user, company])
    db.flush()
    period = FiscalPeriod(
        company_id=company.id, name="FY Audit",
        start_date=date.today() - timedelta(days=60),
        end_date=date.today() + timedelta(days=60), status="open",
    )
    db.add(period)
    db.flush()
    yield db, company, user, period
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def add_posted_entry(db, company, user, period, *, entry_date=None, debit=100, credit=90):
    entry = JournalEntry(
        company_id=company.id, period_id=period.id, entry_number="JE-AUDIT-001",
        entry_date=entry_date or date.today(), description="Audit test journal",
        currency="AED", base_currency="AED", exchange_rate=Decimal("1"),
        status="posted", reference_type="manual", reference_id=None,
        idempotency_key=None, request_hash="a" * 64, created_by=user.id,
        posted_by=user.id,
    )
    db.add(entry)
    db.flush()
    debit_account = LedgerAccount(
        company_id=company.id, code="AUD-DR", name="Audit debit",
        account_type="asset", normal_balance="debit", is_active=True,
    )
    credit_account = LedgerAccount(
        company_id=company.id, code="AUD-CR", name="Audit credit",
        account_type="revenue", normal_balance="credit", is_active=True,
    )
    db.add_all([debit_account, credit_account])
    db.flush()
    db.add_all([
        JournalLine(
            company_id=company.id, entry_id=entry.id, account_id=debit_account.id,
            description="Debit", debit=Decimal(str(debit)), credit=0,
            base_debit=Decimal(str(debit)), base_credit=0,
        ),
        JournalLine(
            company_id=company.id, entry_id=entry.id, account_id=credit_account.id,
            description="Credit", debit=0, credit=Decimal(str(credit)),
            base_debit=0, base_credit=Decimal(str(credit)),
        ),
    ])
    db.flush()
    return entry


def test_audit_detects_posted_journal_out_of_balance(audit_db):
    db, company, user, period = audit_db
    add_posted_entry(db, company, user, period, debit=100, credit=90)
    findings = _scan_company(db, company.id, datetime.now(timezone.utc))
    assert any(item["rule_code"] == "GL_POSTED_ENTRY_OUT_OF_BALANCE" for item in findings)


def test_audit_flags_entry_outside_fiscal_period(audit_db):
    db, company, user, period = audit_db
    add_posted_entry(
        db, company, user, period,
        entry_date=period.start_date - timedelta(days=1), debit=100, credit=100,
    )
    findings = _scan_company(db, company.id, datetime.now(timezone.utc))
    assert any(item["rule_code"] == "GL_ENTRY_OUTSIDE_FISCAL_PERIOD" for item in findings)


def test_audit_deduplicates_findings_and_resolves_after_condition_clears(audit_db):
    db, company, user, period = audit_db
    entry = add_posted_entry(db, company, user, period, debit=100, credit=90)
    db.commit()

    first = _run_and_persist(db, company.id)
    second = _run_and_persist(db, company.id)
    assert first["findings_count"] == second["findings_count"] == 1
    assert db.scalar(select(func.count(AccountingAuditFinding.id)).where(
        AccountingAuditFinding.company_id == company.id,
    )) == 1

    db.query(JournalLine).filter(JournalLine.entry_id == entry.id).delete()
    db.commit()
    _run_and_persist(db, company.id)
    finding = db.scalar(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company.id,
    ))
    assert finding.status == "resolved"
    assert finding.resolved_at is not None


def test_scan_is_company_scoped(audit_db):
    db, company, user, period = audit_db
    other = Company(name="Other audit tenant", country="AE", currency="AED")
    db.add(other)
    db.flush()
    db.flush()
    other_period = FiscalPeriod(
        company_id=other.id, name="Other FY",
        start_date=date.today() - timedelta(days=60),
        end_date=date.today() + timedelta(days=60), status="open",
    )
    db.add(other_period)
    db.flush()
    add_posted_entry(db, other, user, other_period, debit=100, credit=90)
    db.commit()
    assert _scan_company(db, company.id, datetime.now(timezone.utc)) == []
