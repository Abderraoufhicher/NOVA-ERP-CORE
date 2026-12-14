from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register all ORM models before create_all
from app.db import Base
from app.models import User
from app.procurement.models import Company, CompanyMembership
from app.procurement.general_ledger_models import FiscalPeriod, JournalEntry, JournalLine, LedgerAccount
from app.procurement.accounting_ai_audit import (
    AgentAssessmentRequest, FindingResolution, AccountingAuditAgentReport, AccountingAuditFinding,
    _request_agent_assessments, _run_and_persist, _scan_company,
    list_accounting_ai_agent_reports, request_accounting_ai_agent_assessment,
    update_accounting_audit_finding,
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
    assert first["agents_checked"] == [
        "accounting_audit_manager", "ledger_auditor", "invoice_match_auditor",
        "bank_reconciliation_auditor", "tax_auditor",
    ]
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



def _add_open_finding(db, company, *, agent_key="ledger_auditor", suffix=""):
    now = datetime.now(timezone.utc)
    row = AccountingAuditFinding(
        company_id=company.id, fingerprint=sha256(f"{company.id}:{agent_key}:{suffix}".encode()).hexdigest(),
        agent_key=agent_key, rule_code="TEST_RULE", severity="high", status="open",
        title="Test finding", description="Verified test evidence",
        recommendation="Review the source record", source_type="test", source_id="test-1",
        details={}, first_seen_at=now, last_seen_at=now,
    )
    db.add(row)
    db.flush()
    return row


class _BridgeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_partial_agent_report_does_not_suppress_retry_and_manager_summary_is_saved(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-partial",
        agent_key="ledger_auditor", status="partial", summary="Incomplete",
        assessments=[{"finding_id": finding.id, "status": "partial"}],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial",
            "management_summary": "Management review summary",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "partial",
                "summary": "Partial specialist result",
                "assessment_json": json.dumps([{
                    "finding_id": finding.id, "status": "partial",
                    "summary": "Partial result",
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)

    assert [item["finding_id"] for item in sent["findings"]] == [finding.id]
    assert result["status"] == "partial"
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert {row.agent_key for row in reports} == {
        "ledger_auditor", "accounting_audit_manager",
    }
    manager = next(row for row in reports if row.agent_key == "accounting_audit_manager")
    assert manager.summary == "Management review summary"
    assert manager.status == "partial"


def test_only_fully_review_ready_reports_suppress_recent_assessments(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-complete",
        agent_key="ledger_auditor", status="completed", summary="Complete",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        }],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def unexpected_post(*args, **kwargs):
        pytest.fail("A fully completed review-ready report should suppress a duplicate request")

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", unexpected_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "no_new_findings"


def test_valid_finding_assessment_in_partial_report_suppresses_only_that_finding(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-partial-valid-row",
        agent_key="ledger_auditor", status="partial", summary="Partially completed",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        }],
        caveats=["Another finding could not be assessed."],
        created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def unexpected_post(*args, **kwargs):
        pytest.fail("A valid review-ready finding inside a partial report should not be reassessed")

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", unexpected_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "no_new_findings"


def test_legacy_or_malformed_completed_report_does_not_suppress_retry(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="legacy-complete",
        agent_key="ledger_auditor", status="completed", summary="Legacy report",
        assessments=[{"finding_id": finding.id, "status": "review_ready"}],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "partial"
    assert [item["finding_id"] for item in sent["findings"]] == [finding.id]



def test_recently_assessed_findings_do_not_starve_unassessed_rows_beyond_candidate_cap(audit_db, monkeypatch):
    db, company, user, period = audit_db
    now = datetime.now(timezone.utc)
    findings = [
        _add_open_finding(db, company, suffix=f"cap-{index}")
        for index in range(501)
    ]
    # The first 500 rows are recent, valid assessments. The final row is older
    # and must still be selected even though the old implementation capped
    # candidates before removing recently assessed IDs.
    for index, finding in enumerate(findings):
        finding.last_seen_at = now - timedelta(seconds=index)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-cap",
        agent_key="ledger_auditor", status="completed", summary="Complete",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        } for finding in findings[:500]],
        caveats=[], created_at=now,
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({"status": "partial", "management_summary": "", "assessments": []})

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "partial"
    assert [item["finding_id"] for item in sent["findings"]] == [findings[500].id]

def test_agent_report_listing_is_company_scoped(audit_db, monkeypatch):
    db, company, user, period = audit_db
    other = Company(name="Other report tenant", country="AE", currency="AED")
    db.add(other)
    db.flush()
    now = datetime.now(timezone.utc)
    db.add_all([
        CompanyMembership(company_id=company.id, user_id=user.id, role="accounts_clerk", is_active=True),
        AccountingAuditAgentReport(
            company_id=company.id, request_id="company-a", agent_key="ledger_auditor",
            status="completed", summary="Company A only", assessments=[], caveats=[], created_at=now,
        ),
        AccountingAuditAgentReport(
            company_id=other.id, request_id="company-b", agent_key="tax_auditor",
            status="completed", summary="Company B private", assessments=[], caveats=[], created_at=now,
        ),
    ])
    db.commit()

    rows = list_accounting_ai_agent_reports(company.id, 30, user, db)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Company A only"
    with pytest.raises(HTTPException) as exc:
        list_accounting_ai_agent_reports(other.id, 30, user, db)
    assert exc.value.status_code == 403



def test_bridge_request_uses_documented_env_aliases_and_caps_findings_at_30(audit_db, monkeypatch):
    db, company, user, period = audit_db
    for index in range(35):
        _add_open_finding(db, company, agent_key="ledger_auditor" if index == 0 else "tax_auditor", suffix=str(index))
    db.commit()
    monkeypatch.delenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_TOKEN", raising=False)
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "y" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True, limit=100)
    assert len(sent["findings"]) == 30



def test_malformed_bridge_response_is_rejected_without_saving_reports(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "z" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse(["not", "an", "object"]),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)
    assert result["status"] == "invalid_response"
    assert db.scalar(select(func.count(AccountingAuditAgentReport.id))) == 0



def test_agent_assessment_payload_never_contains_other_company_findings(audit_db, monkeypatch):
    db, company, user, period = audit_db
    own_finding = _add_open_finding(db, company, suffix="own")
    other = Company(name="Assessment isolation tenant", country="AE", currency="AED")
    db.add(other)
    db.flush()
    other_finding = _add_open_finding(db, other, suffix="other")
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "q" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True)

    assert sent["company_id"] == company.id
    assert [item["finding_id"] for item in sent["findings"]] == [own_finding.id]
    assert other_finding.id not in {item["finding_id"] for item in sent["findings"]}

def test_bridge_client_timeout_exceeds_shared_asi_one_model_timeout(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "t" * 40)
    captured = {}

    def fake_post(url, **kwargs):
        captured["timeout"] = kwargs["timeout"]
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review completed.",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True)

    assert captured["timeout"].read >= 110
    assert captured["timeout"].connect <= 5


def test_agent_assessment_request_requires_write_role(audit_db, monkeypatch):
    db, company, user, period = audit_db
    calls = {}

    def require_write(db_arg, company_id, user_arg, write=False):
        calls["write"] = write
        if not write:
            raise AssertionError("Assessment endpoint must require write access")

    monkeypatch.setattr("app.procurement.accounting_ai_audit._member", require_write)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit._request_agent_assessments",
        lambda *args, **kwargs: {"status": "completed", "assessments": []},
    )
    result = request_accounting_ai_agent_assessment(
        company.id, AgentAssessmentRequest(language="en"), user, db,
    )
    assert calls["write"] is True
    assert result["status"] == "completed"


def test_completed_bridge_with_missing_management_summary_returns_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed", "management_summary": "", "assessments": [],
        }),
    )
    result = _request_agent_assessments(db, company.id, "en", force=True)
    assert result["status"] == "partial"


def test_duplicate_finding_assessment_rows_mark_specialist_report_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    valid = {
        "finding_id": finding.id, "agent_key": "ledger_auditor",
        "status": "review_ready", "summary": "Verified explanation",
        "next_action": "Human reviewer checks the source.",
        "confidence": 0.9, "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed", "management_summary": "Review summary",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "completed",
                "summary": "Duplicate row test",
                "assessment_json": json.dumps([valid, valid]),
                "caveats_json": "[]",
            }],
        }),
    )
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report.status == "partial"
    assert len(report.assessments) == 1
    assert result["status"] == "partial"


def test_empty_specialist_group_is_completed_when_it_has_no_findings(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed", "management_summary": "All findings reviewed.",
            "assessments": [
                {
                    "agent_key": agent_key, "status": "completed",
                    "summary": "Specialist review complete.",
                    "assessment_json": json.dumps([{
                        "finding_id": kwargs["json"]["findings"][0]["finding_id"],
                        "agent_key": agent_key, "status": "review_ready",
                        "summary": "Verified explanation",
                        "next_action": "Human reviewer checks the source.",
                        "confidence": 0.9, "human_review_required": True,
                    }] if agent_key == "ledger_auditor" else []),
                    "caveats_json": "[]",
                }
                for agent_key in (
                    "ledger_auditor", "invoice_match_auditor",
                    "bank_reconciliation_auditor", "tax_auditor",
                )
            ],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert result["status"] == "completed"
    assert len(reports) == 5
    assert next(row for row in reports if row.agent_key == "tax_auditor").status == "completed"


def test_missing_specialist_group_is_persisted_and_marks_overall_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    _add_open_finding(db, company, agent_key="tax_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        finding = kwargs["json"]["findings"][0]
        return _BridgeResponse({
            "status": "completed", "management_summary": "Partial response.",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "completed",
                "summary": "Ledger review complete.",
                "assessment_json": json.dumps([{
                    "finding_id": finding["finding_id"], "agent_key": "ledger_auditor",
                    "status": "review_ready", "summary": "Verified explanation",
                    "next_action": "Human reviewer checks the source.",
                    "confidence": 0.9, "human_review_required": True,
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    missing = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "tax_auditor",
    ))
    assert missing is not None
    assert missing.status == "partial"
    manager = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "accounting_audit_manager",
    ))
    assert manager is not None
    assert manager.status == "partial"
    assert result["status"] == "partial"


def test_completed_bridge_group_missing_expected_finding_is_saved_as_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding_one = _add_open_finding(db, company, suffix="missing-row-1")
    finding_two = _add_open_finding(db, company, suffix="missing-row-2")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Only one of two findings was returned.",
                "assessment_json": json.dumps([{
                    "finding_id": finding_one.id,
                    "agent_key": "ledger_auditor",
                    "status": "review_ready",
                    "summary": "Verified explanation",
                    "next_action": "Human reviewer checks the source.",
                    "confidence": 0.9,
                    "human_review_required": True,
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report.status == "partial"
    assert [row["finding_id"] for row in report.assessments] == [finding_one.id]


def test_completed_bridge_group_with_empty_assessment_rows_is_saved_as_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "v" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "A summary was returned.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Group summary without finding-level evidence.",
                "assessment_json": "[]",
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report is not None
    assert report.status == "partial"
    assert report.assessments == []

def test_duplicate_specialist_group_marks_bridge_response_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "d" * 40)
    valid_assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Verified explanation",
        "next_action": "Human reviewer checks the source.",
        "confidence": 0.9,
        "human_review_required": True,
    }

    def fake_post(url, **kwargs):
        group = {
            "agent_key": "ledger_auditor",
            "status": "completed",
            "summary": "Ledger review complete.",
            "assessment_json": json.dumps([valid_assessment]),
            "caveats_json": "[]",
        }
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [group, dict(group)],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "partial"
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert len(reports) == 2  # one specialist report and the manager report
    assert next(row for row in reports if row.agent_key == "ledger_auditor").status == "completed"
    assert next(row for row in reports if row.agent_key == "accounting_audit_manager").status == "partial"

def test_malformed_empty_specialist_payload_cannot_be_marked_completed(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "m" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger reviewed.",
                "assessment_json": "[]",
                "caveats_json": "[]",
            }, {
                "agent_key": "tax_auditor",
                "status": "completed",
                "summary": "Tax group empty but malformed.",
                "assessment_json": "{invalid-json",
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "partial"
    tax_report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "tax_auditor",
    ))
    assert tax_report is not None
    assert tax_report.status == "partial"

def test_unavailable_bridge_status_is_preserved_for_empty_incomplete_response(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "u" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "unavailable", "management_summary": "", "assessments": [],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "unavailable"
    manager = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "accounting_audit_manager",
    ))
    assert manager is not None
    assert manager.status == "unavailable"


def test_extremely_large_confidence_is_rejected_without_crashing(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "w" * 40)
    assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Malformed confidence must not crash the API.",
        "next_action": "Human reviewer checks the source.",
        "confidence": 10 ** 400,
        "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger review.",
                "assessment_json": json.dumps([assessment]),
                "caveats_json": "[]",
            }],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert result["status"] == "partial"
    assert report.status == "partial"
    assert report.assessments == []

@pytest.mark.parametrize("confidence", [True, float("nan"), float("inf"), float("-inf")])
def test_non_finite_or_boolean_confidence_is_rejected(audit_db, monkeypatch, confidence):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "z" * 40)
    assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Confidence boundary validation.",
        "next_action": "Human reviewer verifies source.",
        "confidence": confidence,
        "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger review.",
                "assessment_json": json.dumps([assessment]),
                "caveats_json": "[]",
            }],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert result["status"] == "partial"
    assert report.status == "partial"
    assert report.assessments == []

def test_recurring_finding_clears_previous_resolution_note(audit_db):
    db, company, user, period = audit_db
    entry = add_posted_entry(db, company, user, period, debit=100, credit=90)
    _run_and_persist(db, company.id)
    finding = db.scalar(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company.id,
    ))
    finding.status = "resolved"
    finding.resolved_at = datetime.now(timezone.utc)
    finding.resolution_note = "The previous occurrence was corrected."
    db.commit()

    result = _run_and_persist(db, company.id)
    db.refresh(finding)

    assert result["findings_count"] == 1
    assert finding.status == "open"
    assert finding.resolved_at is None
    assert finding.resolution_note is None

def test_reopening_finding_clears_stale_resolution_details(audit_db):
    db, company, user, period = audit_db
    db.add(CompanyMembership(
        company_id=company.id, user_id=user.id, role="company_admin", is_active=True,
    ))
    finding = _add_open_finding(db, company)
    finding.status = "resolved"
    finding.resolved_at = datetime.now(timezone.utc)
    finding.resolution_note = "Old resolution."
    db.commit()

    updated = update_accounting_audit_finding(
        company.id,
        finding.id,
        FindingResolution(status="open"),
        user,
        db,
    )

    assert updated["status"] == "open"
    assert updated["resolved_at"] is None
    assert updated["resolution_note"] is None




def _add_open_finding(db, company, *, agent_key="ledger_auditor", suffix=""):
    now = datetime.now(timezone.utc)
    row = AccountingAuditFinding(
        company_id=company.id, fingerprint=sha256(f"{company.id}:{agent_key}:{suffix}".encode()).hexdigest(),
        agent_key=agent_key, rule_code="TEST_RULE", severity="high", status="open",
        title="Test finding", description="Verified test evidence",
        recommendation="Review the source record", source_type="test", source_id="test-1",
        details={}, first_seen_at=now, last_seen_at=now,
    )
    db.add(row)
    db.flush()
    return row


class _BridgeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_partial_agent_report_does_not_suppress_retry_and_manager_summary_is_saved(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-partial",
        agent_key="ledger_auditor", status="partial", summary="Incomplete",
        assessments=[{"finding_id": finding.id, "status": "partial"}],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial",
            "management_summary": "Management review summary",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "partial",
                "summary": "Partial specialist result",
                "assessment_json": json.dumps([{
                    "finding_id": finding.id, "status": "partial",
                    "summary": "Partial result",
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)

    assert [item["finding_id"] for item in sent["findings"]] == [finding.id]
    assert result["status"] == "partial"
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert {row.agent_key for row in reports} == {
        "ledger_auditor", "accounting_audit_manager",
    }
    manager = next(row for row in reports if row.agent_key == "accounting_audit_manager")
    assert manager.summary == "Management review summary"
    assert manager.status == "partial"


def test_only_fully_review_ready_reports_suppress_recent_assessments(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-complete",
        agent_key="ledger_auditor", status="completed", summary="Complete",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        }],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def unexpected_post(*args, **kwargs):
        pytest.fail("A fully completed review-ready report should suppress a duplicate request")

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", unexpected_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "no_new_findings"


def test_valid_finding_assessment_in_partial_report_suppresses_only_that_finding(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-partial-valid-row",
        agent_key="ledger_auditor", status="partial", summary="Partially completed",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        }],
        caveats=["Another finding could not be assessed."],
        created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def unexpected_post(*args, **kwargs):
        pytest.fail("A valid review-ready finding inside a partial report should not be reassessed")

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", unexpected_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "no_new_findings"


def test_legacy_or_malformed_completed_report_does_not_suppress_retry(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="legacy-complete",
        agent_key="ledger_auditor", status="completed", summary="Legacy report",
        assessments=[{"finding_id": finding.id, "status": "review_ready"}],
        caveats=[], created_at=datetime.now(timezone.utc),
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "partial"
    assert [item["finding_id"] for item in sent["findings"]] == [finding.id]



def test_recently_assessed_findings_do_not_starve_unassessed_rows_beyond_candidate_cap(audit_db, monkeypatch):
    db, company, user, period = audit_db
    now = datetime.now(timezone.utc)
    findings = [
        _add_open_finding(db, company, suffix=f"cap-{index}")
        for index in range(501)
    ]
    # The first 500 rows are recent, valid assessments. The final row is older
    # and must still be selected even though the old implementation capped
    # candidates before removing recently assessed IDs.
    for index, finding in enumerate(findings):
        finding.last_seen_at = now - timedelta(seconds=index)
    db.add(AccountingAuditAgentReport(
        company_id=company.id, request_id="prior-cap",
        agent_key="ledger_auditor", status="completed", summary="Complete",
        assessments=[{
            "finding_id": finding.id,
            "agent_key": "ledger_auditor",
            "status": "review_ready",
            "summary": "Verified explanation",
            "next_action": "Human reviewer checks the source.",
            "confidence": 0.9,
            "human_review_required": True,
        } for finding in findings[:500]],
        caveats=[], created_at=now,
    ))
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({"status": "partial", "management_summary": "", "assessments": []})

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=False)
    assert result["status"] == "partial"
    assert [item["finding_id"] for item in sent["findings"]] == [findings[500].id]

def test_agent_report_listing_is_company_scoped(audit_db, monkeypatch):
    db, company, user, period = audit_db
    other = Company(name="Other report tenant", country="AE", currency="AED")
    db.add(other)
    db.flush()
    now = datetime.now(timezone.utc)
    db.add_all([
        CompanyMembership(company_id=company.id, user_id=user.id, role="accounts_clerk", is_active=True),
        AccountingAuditAgentReport(
            company_id=company.id, request_id="company-a", agent_key="ledger_auditor",
            status="completed", summary="Company A only", assessments=[], caveats=[], created_at=now,
        ),
        AccountingAuditAgentReport(
            company_id=other.id, request_id="company-b", agent_key="tax_auditor",
            status="completed", summary="Company B private", assessments=[], caveats=[], created_at=now,
        ),
    ])
    db.commit()

    rows = list_accounting_ai_agent_reports(company.id, 30, user, db)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Company A only"
    with pytest.raises(HTTPException) as exc:
        list_accounting_ai_agent_reports(other.id, 30, user, db)
    assert exc.value.status_code == 403



def test_bridge_request_uses_documented_env_aliases_and_caps_findings_at_30(audit_db, monkeypatch):
    db, company, user, period = audit_db
    for index in range(35):
        _add_open_finding(db, company, agent_key="ledger_auditor" if index == 0 else "tax_auditor", suffix=str(index))
    db.commit()
    monkeypatch.delenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("NOVA_AGENT_BRIDGE_TOKEN", raising=False)
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "y" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True, limit=100)
    assert len(sent["findings"]) == 30



def test_malformed_bridge_response_is_rejected_without_saving_reports(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "z" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse(["not", "an", "object"]),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)
    assert result["status"] == "invalid_response"
    assert db.scalar(select(func.count(AccountingAuditAgentReport.id))) == 0



def test_agent_assessment_payload_never_contains_other_company_findings(audit_db, monkeypatch):
    db, company, user, period = audit_db
    own_finding = _add_open_finding(db, company, suffix="own")
    other = Company(name="Assessment isolation tenant", country="AE", currency="AED")
    db.add(other)
    db.flush()
    other_finding = _add_open_finding(db, other, suffix="other")
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "q" * 40)
    sent = {}

    def fake_post(url, **kwargs):
        sent.update(kwargs["json"])
        return _BridgeResponse({
            "status": "partial", "management_summary": "",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True)

    assert sent["company_id"] == company.id
    assert [item["finding_id"] for item in sent["findings"]] == [own_finding.id]
    assert other_finding.id not in {item["finding_id"] for item in sent["findings"]}

def test_bridge_client_timeout_exceeds_shared_asi_one_model_timeout(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "t" * 40)
    captured = {}

    def fake_post(url, **kwargs):
        captured["timeout"] = kwargs["timeout"]
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review completed.",
            "assessments": [],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    _request_agent_assessments(db, company.id, "en", force=True)

    assert captured["timeout"].read >= 110
    assert captured["timeout"].connect <= 5


def test_agent_assessment_request_requires_write_role(audit_db, monkeypatch):
    db, company, user, period = audit_db
    calls = {}

    def require_write(db_arg, company_id, user_arg, write=False):
        calls["write"] = write
        if not write:
            raise AssertionError("Assessment endpoint must require write access")

    monkeypatch.setattr("app.procurement.accounting_ai_audit._member", require_write)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit._request_agent_assessments",
        lambda *args, **kwargs: {"status": "completed", "assessments": []},
    )
    result = request_accounting_ai_agent_assessment(
        company.id, AgentAssessmentRequest(language="en"), user, db,
    )
    assert calls["write"] is True
    assert result["status"] == "completed"


def test_completed_bridge_with_missing_management_summary_returns_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company)
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed", "management_summary": "", "assessments": [],
        }),
    )
    result = _request_agent_assessments(db, company.id, "en", force=True)
    assert result["status"] == "partial"


def test_duplicate_finding_assessment_rows_mark_specialist_report_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)
    valid = {
        "finding_id": finding.id, "agent_key": "ledger_auditor",
        "status": "review_ready", "summary": "Verified explanation",
        "next_action": "Human reviewer checks the source.",
        "confidence": 0.9, "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed", "management_summary": "Review summary",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "completed",
                "summary": "Duplicate row test",
                "assessment_json": json.dumps([valid, valid]),
                "caveats_json": "[]",
            }],
        }),
    )
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report.status == "partial"
    assert len(report.assessments) == 1
    assert result["status"] == "partial"


def test_empty_specialist_group_is_completed_when_it_has_no_findings(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed", "management_summary": "All findings reviewed.",
            "assessments": [
                {
                    "agent_key": agent_key, "status": "completed",
                    "summary": "Specialist review complete.",
                    "assessment_json": json.dumps([{
                        "finding_id": kwargs["json"]["findings"][0]["finding_id"],
                        "agent_key": agent_key, "status": "review_ready",
                        "summary": "Verified explanation",
                        "next_action": "Human reviewer checks the source.",
                        "confidence": 0.9, "human_review_required": True,
                    }] if agent_key == "ledger_auditor" else []),
                    "caveats_json": "[]",
                }
                for agent_key in (
                    "ledger_auditor", "invoice_match_auditor",
                    "bank_reconciliation_auditor", "tax_auditor",
                )
            ],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert result["status"] == "completed"
    assert len(reports) == 5
    assert next(row for row in reports if row.agent_key == "tax_auditor").status == "completed"


def test_missing_specialist_group_is_persisted_and_marks_overall_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    _add_open_finding(db, company, agent_key="tax_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        finding = kwargs["json"]["findings"][0]
        return _BridgeResponse({
            "status": "completed", "management_summary": "Partial response.",
            "assessments": [{
                "agent_key": "ledger_auditor", "status": "completed",
                "summary": "Ledger review complete.",
                "assessment_json": json.dumps([{
                    "finding_id": finding["finding_id"], "agent_key": "ledger_auditor",
                    "status": "review_ready", "summary": "Verified explanation",
                    "next_action": "Human reviewer checks the source.",
                    "confidence": 0.9, "human_review_required": True,
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    missing = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "tax_auditor",
    ))
    assert missing is not None
    assert missing.status == "partial"
    manager = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "accounting_audit_manager",
    ))
    assert manager is not None
    assert manager.status == "partial"
    assert result["status"] == "partial"


def test_completed_bridge_group_missing_expected_finding_is_saved_as_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding_one = _add_open_finding(db, company, suffix="missing-row-1")
    finding_two = _add_open_finding(db, company, suffix="missing-row-2")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Only one of two findings was returned.",
                "assessment_json": json.dumps([{
                    "finding_id": finding_one.id,
                    "agent_key": "ledger_auditor",
                    "status": "review_ready",
                    "summary": "Verified explanation",
                    "next_action": "Human reviewer checks the source.",
                    "confidence": 0.9,
                    "human_review_required": True,
                }]),
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report.status == "partial"
    assert [row["finding_id"] for row in report.assessments] == [finding_one.id]


def test_completed_bridge_group_with_empty_assessment_rows_is_saved_as_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company)
    db.commit()
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "v" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "A summary was returned.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Group summary without finding-level evidence.",
                "assessment_json": "[]",
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)
    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert report is not None
    assert report.status == "partial"
    assert report.assessments == []

def test_duplicate_specialist_group_marks_bridge_response_partial(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "d" * 40)
    valid_assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Verified explanation",
        "next_action": "Human reviewer checks the source.",
        "confidence": 0.9,
        "human_review_required": True,
    }

    def fake_post(url, **kwargs):
        group = {
            "agent_key": "ledger_auditor",
            "status": "completed",
            "summary": "Ledger review complete.",
            "assessment_json": json.dumps([valid_assessment]),
            "caveats_json": "[]",
        }
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [group, dict(group)],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "partial"
    reports = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
    )).all()
    assert len(reports) == 2  # one specialist report and the manager report
    assert next(row for row in reports if row.agent_key == "ledger_auditor").status == "completed"
    assert next(row for row in reports if row.agent_key == "accounting_audit_manager").status == "partial"

def test_malformed_empty_specialist_payload_cannot_be_marked_completed(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "m" * 40)

    def fake_post(url, **kwargs):
        return _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger reviewed.",
                "assessment_json": "[]",
                "caveats_json": "[]",
            }, {
                "agent_key": "tax_auditor",
                "status": "completed",
                "summary": "Tax group empty but malformed.",
                "assessment_json": "{invalid-json",
                "caveats_json": "[]",
            }],
        })

    monkeypatch.setattr("app.procurement.accounting_ai_audit.httpx.post", fake_post)
    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "partial"
    tax_report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "tax_auditor",
    ))
    assert tax_report is not None
    assert tax_report.status == "partial"

def test_unavailable_bridge_status_is_preserved_for_empty_incomplete_response(audit_db, monkeypatch):
    db, company, user, period = audit_db
    _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "u" * 40)
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "unavailable", "management_summary": "", "assessments": [],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    assert result["status"] == "unavailable"
    manager = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "accounting_audit_manager",
    ))
    assert manager is not None
    assert manager.status == "unavailable"


def test_extremely_large_confidence_is_rejected_without_crashing(audit_db, monkeypatch):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "w" * 40)
    assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Malformed confidence must not crash the API.",
        "next_action": "Human reviewer checks the source.",
        "confidence": 10 ** 400,
        "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger review.",
                "assessment_json": json.dumps([assessment]),
                "caveats_json": "[]",
            }],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert result["status"] == "partial"
    assert report.status == "partial"
    assert report.assessments == []

@pytest.mark.parametrize("confidence", [True, float("nan"), float("inf"), float("-inf")])
def test_non_finite_or_boolean_confidence_is_rejected(audit_db, monkeypatch, confidence):
    db, company, user, period = audit_db
    finding = _add_open_finding(db, company, agent_key="ledger_auditor")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "z" * 40)
    assessment = {
        "finding_id": finding.id,
        "agent_key": "ledger_auditor",
        "status": "review_ready",
        "summary": "Confidence boundary validation.",
        "next_action": "Human reviewer verifies source.",
        "confidence": confidence,
        "human_review_required": True,
    }
    monkeypatch.setattr(
        "app.procurement.accounting_ai_audit.httpx.post",
        lambda *args, **kwargs: _BridgeResponse({
            "status": "completed",
            "management_summary": "Review summary.",
            "assessments": [{
                "agent_key": "ledger_auditor",
                "status": "completed",
                "summary": "Ledger review.",
                "assessment_json": json.dumps([assessment]),
                "caveats_json": "[]",
            }],
        }),
    )

    result = _request_agent_assessments(db, company.id, "en", force=True)

    report = db.scalar(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company.id,
        AccountingAuditAgentReport.request_id == result["request_id"],
        AccountingAuditAgentReport.agent_key == "ledger_auditor",
    ))
    assert result["status"] == "partial"
    assert report.status == "partial"
    assert report.assessments == []

def test_recurring_finding_clears_previous_resolution_note(audit_db):
    db, company, user, period = audit_db
    entry = add_posted_entry(db, company, user, period, debit=100, credit=90)
    _run_and_persist(db, company.id)
    finding = db.scalar(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company.id,
    ))
    finding.status = "resolved"
    finding.resolved_at = datetime.now(timezone.utc)
    finding.resolution_note = "The previous occurrence was corrected."
    db.commit()

    result = _run_and_persist(db, company.id)
    db.refresh(finding)

    assert result["findings_count"] == 1
    assert finding.status == "open"
    assert finding.resolved_at is None
    assert finding.resolution_note is None

def test_reopening_finding_clears_stale_resolution_details(audit_db):
    db, company, user, period = audit_db
    db.add(CompanyMembership(
        company_id=company.id, user_id=user.id, role="company_admin", is_active=True,
    ))
    finding = _add_open_finding(db, company)
    finding.status = "resolved"
    finding.resolved_at = datetime.now(timezone.utc)
    finding.resolution_note = "Old resolution."
    db.commit()

    updated = update_accounting_audit_finding(
        company.id,
        finding.id,
        FindingResolution(status="open"),
        user,
        db,
    )

    assert updated["status"] == "open"
    assert updated["resolved_at"] is None
    assert updated["resolution_note"] is None

