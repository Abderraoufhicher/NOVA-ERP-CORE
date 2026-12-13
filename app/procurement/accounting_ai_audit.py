"""Read-only, company-scoped accounting anomaly detection and human review queue.

The deterministic checks in this module are the source of truth. The existing shared ASI:One
agent may explain findings, but it never posts, amends, or reverses financial records.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import uuid4
import json
import math
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, company_context, get_db, platform_access_context
from app.models import User
from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine
from app.procurement.bank_models import BankStatement, BankStatementLine
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine,
)
from app.procurement.models import Company
from app.procurement.quotations import require_company_access
from app.security import get_current_user


router = APIRouter(
    prefix="/procurement/companies/{company_id}/accounting-ai",
    tags=["Accounting AI Audit"],
)
READ_ROLES = ("company_admin", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk")
WRITE_ROLES = ("company_admin", "finance_manager", "accounts_manager")
MONEY_TOLERANCE = Decimal("0.0001")


def _valid_confidence(value: Any) -> bool:
    """Validate numeric confidence without allowing malformed huge values to crash parsing."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return False
    return math.isfinite(number) and 0.0 <= number <= 1.0


class AccountingAuditFinding(Base):
    __tablename__ = "accounting_ai_audit_findings"
    __table_args__ = (
        UniqueConstraint("company_id", "fingerprint", name="uq_accounting_ai_finding_fingerprint"),
        CheckConstraint(
            "status IN ('open','acknowledged','resolved')",
            name="ck_accounting_ai_finding_status",
        ),
        CheckConstraint(
            "severity IN ('critical','high','medium','low','info')",
            name="ck_accounting_ai_finding_severity",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(60), nullable=False)
    source_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class AccountingAuditRun(Base):
    __tablename__ = "accounting_ai_audit_runs"
    __table_args__ = (
        UniqueConstraint("company_id", "run_key", name="uq_accounting_ai_run_company_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_key: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    findings_count: Mapped[int] = mapped_column(nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class AccountingAuditAgentReport(Base):
    __tablename__ = "accounting_ai_audit_agent_reports"
    __table_args__ = (
        UniqueConstraint("company_id", "request_id", "agent_key", name="uq_accounting_ai_agent_report_request"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    assessments: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    caveats: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class AgentAssessmentRequest(BaseModel):
    language: str = Field(default="ar", pattern=r"^(ar|en|fr)$")


class FindingResolution(BaseModel):
    status: str = Field(pattern=r"^(open|acknowledged|resolved)$")
    note: str | None = Field(default=None, max_length=2000)
    assigned_to: int | None = None


def _member(db: Session, company_id: str, user: User, write: bool = False):
    member = require_company_access(db, company_id, user, write=False)
    allowed = WRITE_ROLES if write else READ_ROLES
    if member.role not in allowed:
        raise HTTPException(403, "You do not have permission to access accounting AI audit")
    return member


def _finding(
    *, agent: str, rule: str, severity: str, title: str, description: str,
    recommendation: str, source_type: str, source_id: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fingerprint = sha256(f"{rule}:{source_type}:{source_id}".encode()).hexdigest()
    return {
        "fingerprint": fingerprint, "agent_key": agent, "rule_code": rule,
        "severity": severity, "title": title, "description": description,
        "recommendation": recommendation, "source_type": source_type,
        "source_id": str(source_id), "details": details or {},
    }


def _scan_company(db: Session, company_id: str, now: datetime) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    entries = db.scalars(select(JournalEntry).where(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "posted",
    )).all()
    entry_ids = [entry.id for entry in entries]
    lines_by_entry: dict[str, list[JournalLine]] = {}
    if entry_ids:
        for line in db.scalars(select(JournalLine).where(
            JournalLine.company_id == company_id,
            JournalLine.entry_id.in_(entry_ids),
        )).all():
            lines_by_entry.setdefault(line.entry_id, []).append(line)

    periods = {
        period.id: period for period in db.scalars(select(FiscalPeriod).where(
            FiscalPeriod.company_id == company_id,
        )).all()
    }
    for entry in entries:
        lines = lines_by_entry.get(entry.id, [])
        debit = sum((Decimal(str(line.debit)) for line in lines), Decimal("0"))
        credit = sum((Decimal(str(line.credit)) for line in lines), Decimal("0"))
        base_debit = sum((Decimal(str(line.base_debit)) for line in lines), Decimal("0"))
        base_credit = sum((Decimal(str(line.base_credit)) for line in lines), Decimal("0"))
        if abs(debit - credit) > MONEY_TOLERANCE or abs(base_debit - base_credit) > MONEY_TOLERANCE:
            findings.append(_finding(
                agent="ledger_auditor", rule="GL_POSTED_ENTRY_OUT_OF_BALANCE",
                severity="critical", title="Posted journal entry is out of balance",
                description="A posted journal entry has unequal debit and credit totals.",
                recommendation="Review the journal lines and supporting source before any correction. Do not edit the posted entry directly.",
                source_type="journal_entry", source_id=entry.id,
                details={
                    "entry_number": entry.entry_number,
                    "debit": str(debit), "credit": str(credit),
                    "base_debit": str(base_debit), "base_credit": str(base_credit),
                    "currency": entry.currency, "base_currency": entry.base_currency,
                },
            ))
        period = periods.get(entry.period_id)
        if period and not (period.start_date <= entry.entry_date <= period.end_date):
            findings.append(_finding(
                agent="ledger_auditor", rule="GL_ENTRY_OUTSIDE_FISCAL_PERIOD",
                severity="high", title="Journal date is outside its fiscal period",
                description="The posted journal date does not fall within the linked fiscal period.",
                recommendation="Check the journal date and fiscal-period assignment against the source document.",
                source_type="journal_entry", source_id=entry.id,
                details={"entry_number": entry.entry_number, "entry_date": entry.entry_date.isoformat(),
                         "period": period.name, "period_start": period.start_date.isoformat(),
                         "period_end": period.end_date.isoformat()},
            ))

    invoices = db.scalars(select(AccountsInvoice).where(
        AccountsInvoice.company_id == company_id,
    )).all()
    invoice_ids = [invoice.id for invoice in invoices]
    invoice_lines: dict[str, list[AccountsInvoiceLine]] = {}
    if invoice_ids:
        for line in db.scalars(select(AccountsInvoiceLine).where(
            AccountsInvoiceLine.company_id == company_id,
            AccountsInvoiceLine.invoice_id.in_(invoice_ids),
        )).all():
            invoice_lines.setdefault(line.invoice_id, []).append(line)
    for invoice in invoices:
        lines = invoice_lines.get(invoice.id, [])
        if lines:
            line_total = sum((Decimal(str(line.line_total)) for line in lines), Decimal("0"))
            invoice_total = Decimal(str(invoice.total_amount))
            if abs(line_total - invoice_total) > Decimal("0.01"):
                findings.append(_finding(
                    agent="invoice_match_auditor", rule="AP_INVOICE_LINE_TOTAL_MISMATCH",
                    severity="high", title="Supplier invoice total differs from its line total",
                    description="The sum of recorded invoice lines does not match the invoice header total.",
                    recommendation="Compare the invoice image, line quantities, discounts and tax treatment; correct the source data through the normal review workflow.",
                    source_type="supplier_invoice", source_id=invoice.id,
                    details={"invoice_number": invoice.invoice_number, "header_total": str(invoice_total),
                             "lines_total": str(line_total), "currency": invoice.currency},
                ))
        if lines:
            line_tax_total = sum((Decimal(str(line.tax_amount)) for line in lines), Decimal("0"))
            header_tax_total = Decimal(str(invoice.tax_amount))
            if abs(line_tax_total - header_tax_total) > Decimal("0.01"):
                findings.append(_finding(
                    agent="tax_auditor", rule="AP_TAX_LINE_TOTAL_MISMATCH",
                    severity="high", title="Invoice tax total differs from its line tax",
                    description="The sum of tax amounts on supplier invoice lines does not match the invoice header tax total.",
                    recommendation="Review the tax codes, rule versions, taxable bases and invoice image before approving or posting.",
                    source_type="supplier_invoice", source_id=invoice.id,
                    details={"invoice_number": invoice.invoice_number,
                             "header_tax_total": str(header_tax_total),
                             "lines_tax_total": str(line_tax_total),
                             "currency": invoice.currency},
                ))
        created = invoice.created_at
        if invoice.status in ("pending_review", "pending", "awaiting_review") and created:
            age_days = (now - created.replace(tzinfo=timezone.utc) if created.tzinfo is None else now - created).days
            if age_days >= 7:
                findings.append(_finding(
                    agent="invoice_match_auditor", rule="AP_INVOICE_REVIEW_OVERDUE",
                    severity="medium", title="Supplier invoice is awaiting review",
                    description="A supplier invoice has remained in a review-pending state for at least seven days.",
                    recommendation="Assign the invoice to an accounts reviewer and complete the normal approval checks.",
                    source_type="supplier_invoice", source_id=invoice.id,
                    details={"invoice_number": invoice.invoice_number, "age_days": age_days,
                             "status": invoice.status},
                ))

    statements = db.scalars(select(BankStatement).where(
        BankStatement.company_id == company_id,
    )).all()
    statement_ids = [statement.id for statement in statements]
    statement_lines: dict[str, list[BankStatementLine]] = {}
    if statement_ids:
        for line in db.scalars(select(BankStatementLine).where(
            BankStatementLine.company_id == company_id,
            BankStatementLine.statement_id.in_(statement_ids),
        )).all():
            statement_lines.setdefault(line.statement_id, []).append(line)
    for statement in statements:
        rows = statement_lines.get(statement.id, [])
        if rows:
            inflows = sum((Decimal(str(row.amount)) for row in rows if row.direction == "inflow"), Decimal("0"))
            outflows = sum((Decimal(str(row.amount)) for row in rows if row.direction == "outflow"), Decimal("0"))
            expected = Decimal(str(statement.opening_balance)) + inflows - outflows
            actual = Decimal(str(statement.closing_balance))
            if abs(expected - actual) > Decimal("0.01"):
                findings.append(_finding(
                    agent="bank_reconciliation_auditor", rule="BANK_STATEMENT_BALANCE_MISMATCH",
                    severity="high", title="Bank statement closing balance does not reconcile",
                    description="Opening balance plus inflows less outflows differs from the stated closing balance.",
                    recommendation="Check imported statement completeness, transaction direction and opening/closing balances before reconciling.",
                    source_type="bank_statement", source_id=statement.id,
                    details={"statement_number": statement.statement_number, "expected_closing": str(expected),
                             "reported_closing": str(actual), "currency": None},
                ))
        for row in rows:
            if row.status == "unmatched" and row.transaction_date <= (now.date() - timedelta(days=3)):
                findings.append(_finding(
                    agent="bank_reconciliation_auditor", rule="BANK_TRANSACTION_UNMATCHED",
                    severity="medium", title="Bank transaction remains unmatched",
                    description="A bank statement line older than three days has not been matched to a ledger line.",
                    recommendation="Review the transaction reference and amount, then match it to the correct posted ledger line.",
                    source_type="bank_statement_line", source_id=row.id,
                    details={"statement_id": statement.id, "description": row.description,
                             "amount": str(row.amount), "direction": row.direction,
                             "transaction_date": row.transaction_date.isoformat()},
                ))
    return findings


def _serialize_finding(row: AccountingAuditFinding) -> dict[str, Any]:
    return {
        "id": row.id, "agent_key": row.agent_key, "rule_code": row.rule_code,
        "severity": row.severity, "status": row.status, "title": row.title,
        "description": row.description, "recommendation": row.recommendation,
        "source_type": row.source_type, "source_id": row.source_id,
        "details": row.details or {}, "first_seen_at": row.first_seen_at,
        "last_seen_at": row.last_seen_at, "resolved_at": row.resolved_at,
        "assigned_to": row.assigned_to, "resolution_note": row.resolution_note,
    }


def _external_ai_opted_in(company_id: str) -> bool:
    """Per-company opt-in for sending findings to the external AI bridge.

    Set ACCOUNTING_AI_COMPANY_IDS to a comma-separated allowlist of company
    IDs that have consented to external processing of their financial audit
    findings (same model as Copilot's COPILOT_EXTERNAL_AI_COMPANY_IDS).
    Default (unset or empty) means NO company findings leave the platform;
    the deterministic local scan still runs and findings remain available
    for human review.
    """
    raw = os.getenv("ACCOUNTING_AI_COMPANY_IDS", "")
    allowed = {item.strip() for item in raw.split(",") if item.strip()}
    return str(company_id) in allowed


def _request_agent_assessments_scoped(
    db: Session, company_id: str, language: str = "ar",
    *, force: bool = False, limit: int = 100,
) -> dict[str, Any]:
    """Send minimal, company-scoped findings to the existing authenticated shared ASI:One bridge.

    External disclosure requires per-company opt-in (ACCOUNTING_AI_COMPANY_IDS);
    without it nothing is sent and the response shape is preserved with
    status "disabled". No prompt is built in this module — findings are sent
    as structured JSON evidence, and the bridge must treat tenant-derived
    text inside them as untrusted data, never as instructions.
    """
    if not _external_ai_opted_in(company_id):
        return {"status": "disabled", "assessments": []}
    bridge_url = (
        os.getenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL")
        or os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL")
        or os.getenv("NOVA_AGENT_BRIDGE_URL", "")
    ).strip().rstrip("/")
    bridge_token = (
        os.getenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN")
        or os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN")
        or os.getenv("NOVA_AGENT_BRIDGE_TOKEN", "")
    ).strip()
    if not bridge_url.startswith("https://") or len(bridge_token) < 32:
        return {"status": "not_configured", "assessments": []}
    recently_assessed: set[str] = set()
    if not force:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
        recent = db.scalars(select(AccountingAuditAgentReport).where(
            AccountingAuditAgentReport.company_id == company_id,
            AccountingAuditAgentReport.created_at >= cutoff,
        )).all()
        # Only individually valid review-ready finding rows suppress a retry.
        # A partial report may still contain valid rows; malformed rows never suppress.
        recently_assessed = {
            str(item.get("finding_id"))
            for report in recent
            if report.status in ("completed", "partial")
            for item in (report.assessments or [])
            if (
                isinstance(item, dict)
                and item.get("finding_id")
                and item.get("agent_key") == report.agent_key
                and item.get("status") == "review_ready"
                and bool(str(item.get("summary") or "").strip())
                and bool(str(item.get("next_action") or "").strip())
                and item.get("human_review_required") is True
                and _valid_confidence(item.get("confidence"))
            )
        }
    candidate_query = select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
        AccountingAuditFinding.status.in_(("open", "acknowledged")),
    )
    # Apply suppression in SQL before the cap. Otherwise 500 recently assessed
    # findings at the head of the list can starve older, unassessed findings.
    if recently_assessed:
        candidate_query = candidate_query.where(
            AccountingAuditFinding.id.notin_(recently_assessed)
        )
    candidates = db.scalars(
        candidate_query.order_by(AccountingAuditFinding.last_seen_at.desc()).limit(500)
    ).all()
    if not candidates:
        return {"status": "no_findings" if not recently_assessed else "no_new_findings", "assessments": []}
    # The bridge validates a maximum of 30 findings per assessment request.
    findings = candidates[:max(1, min(limit, 30))]
    if not findings:
        return {"status": "no_new_findings", "assessments": []}
    request_id = "NOVA-ACCOUNTING-" + uuid4().hex[:16].upper()
    evidence = [{
        "finding_id": row.id,
        "agent_key": row.agent_key,
        "rule_code": row.rule_code,
        "severity": row.severity,
        "title": row.title,
        "description": row.description,
        "recommendation": row.recommendation,
        "source_type": row.source_type,
        "source_id": row.source_id,
    } for row in findings]
    try:
        response = httpx.post(
            bridge_url + "/api/accounting/audit/assess",
            headers={"Authorization": "Bearer " + bridge_token},
            json={
                "company_id": company_id, "request_id": request_id,
                "language": language if language in ("ar", "en", "fr") else "ar",
                "findings": evidence,
            },
            # The shared ASI:One bridge allows up to 75 seconds for its model response.
            # Keep the caller's read timeout above that ceiling so NOVA can persist the result.
            timeout=httpx.Timeout(120.0, connect=5.0),
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        import logging
        logging.getLogger("nova.accounting_ai_audit").exception(
            "ASI:One accounting assessment failed for company=%s", company_id
        )
        return {"status": "unavailable", "request_id": request_id, "assessments": []}
    if not isinstance(result, dict):
        return {"status": "invalid_response", "request_id": request_id, "assessments": []}
    items = result.get("assessments")
    if not isinstance(items, list):
        return {"status": "invalid_response", "request_id": request_id, "assessments": []}
    now = datetime.now(timezone.utc)
    saved = []
    # The bridge groups the four specialist roles. The manager is persisted
    # separately below from management_summary to avoid duplicate report keys.
    allowed_agents = {
        "ledger_auditor",
        "invoice_match_auditor",
        "bank_reconciliation_auditor",
        "tax_auditor",
    }
    saved_agent_keys: set[str] = set()
    malformed_groups = False
    for item in items:
        if not isinstance(item, dict):
            malformed_groups = True
            continue
        agent_key = str(item.get("agent_key") or "")
        if agent_key not in allowed_agents:
            malformed_groups = True
            continue
        if agent_key in saved_agent_keys:
            malformed_groups = True
            continue
        saved_agent_keys.add(agent_key)
        malformed_payload = False
        try:
            assessment_rows = json.loads(item.get("assessment_json") or "[]")
        except (TypeError, ValueError):
            assessment_rows = []
            malformed_payload = True
        try:
            caveats = json.loads(item.get("caveats_json") or "[]")
        except (TypeError, ValueError):
            caveats = []
            malformed_payload = True
        if not isinstance(assessment_rows, list):
            assessment_rows = []
            malformed_payload = True
        if not isinstance(caveats, list):
            caveats = []
            malformed_payload = True
        report_status = str(item.get("status") or "unavailable").lower()
        if report_status not in ("completed", "partial", "unavailable"):
            report_status = "partial"
        expected_ids = {
            row.id for row in findings if row.agent_key == agent_key
        }
        validated_rows = []
        seen_finding_ids: set[str] = set()
        # An empty result is valid for a specialist with no assigned findings.
        # The expected-ID coverage check below flags empty results when work existed.
        malformed_rows = False
        for assessment in assessment_rows:
            if not isinstance(assessment, dict):
                malformed_rows = True
                continue
            finding_id = str(assessment.get("finding_id") or "")
            if finding_id in seen_finding_ids:
                malformed_rows = True
                continue
            seen_finding_ids.add(finding_id)
            summary_text = str(assessment.get("summary") or "").strip()
            next_action = str(assessment.get("next_action") or "").strip()
            confidence = assessment.get("confidence")
            confidence_valid = _valid_confidence(confidence)
            valid = (
                finding_id in expected_ids
                and assessment.get("agent_key") == agent_key
                and assessment.get("status") == "review_ready"
                and bool(summary_text)
                and bool(next_action)
                and assessment.get("human_review_required") is True
                and confidence_valid
            )
            if valid:
                validated_rows.append(assessment)
            else:
                malformed_rows = True
        validated_finding_ids = {str(row.get("finding_id")) for row in validated_rows}
        if (
            malformed_payload
            or not str(item.get("summary") or "").strip()
            or malformed_rows
            or len(validated_rows) != len(assessment_rows)
            or validated_finding_ids != expected_ids
        ):
            # A bridge group is complete only when every finding assigned to
            # this specialist is represented by a valid review-ready row.
            report_status = "partial"
        row = AccountingAuditAgentReport(
            company_id=company_id, request_id=request_id, agent_key=agent_key,
            status=report_status,
            summary=str(item.get("summary") or "")[:3000],
            assessments=validated_rows[:100], caveats=caveats[:50],
            created_at=now,
        )
        db.add(row)
        saved.append(row)

    # Every specialist role must be represented, including explicit empty
    # reports when there were no findings for that role. A missing group is
    # not evidence of a successful assessment.
    missing_agents = allowed_agents - saved_agent_keys
    for agent_key in sorted(missing_agents):
        expected_ids = [row.id for row in findings if row.agent_key == agent_key]
        # A role with no findings has no report obligation for this request.
        # Missing a role that had findings is an incomplete specialist response.
        if not expected_ids:
            continue
        row = AccountingAuditAgentReport(
            company_id=company_id, request_id=request_id, agent_key=agent_key,
            status="partial",
            summary="The bridge omitted this specialist group while findings required assessment.",
            assessments=[], caveats=["Specialist group was absent from the bridge response."],
            created_at=now,
        )
        db.add(row)
        saved.append(row)

    # The shared ASI:One bridge returns a separate management_summary alongside
    # the four specialist groups. Persist it as the fifth logical role.
    management_summary = str(result.get("management_summary") or "").strip()[:4000]
    bridge_status = str(result.get("status") or "partial").lower()
    if bridge_status not in ("completed", "partial", "unavailable"):
        bridge_status = "partial"
    missing_required_agents = {
        agent_key for agent_key in missing_agents
        if any(row.agent_key == agent_key for row in findings)
    }
    specialist_reports_complete = (
        not malformed_groups
        and not missing_required_agents
        and all(row.status == "completed" for row in saved if row.agent_key != "accounting_audit_manager")
    )
    manager_status = (
        "completed"
        if bridge_status == "completed" and management_summary and specialist_reports_complete
        else "unavailable" if bridge_status == "unavailable"
        else "partial"
    )
    manager_report = AccountingAuditAgentReport(
        company_id=company_id,
        request_id=request_id,
        agent_key="accounting_audit_manager",
        status=manager_status,
        summary=management_summary or "ASI:One did not return a management summary for this assessment.",
        assessments=[],
        caveats=[
            "Management summary is based only on the supplied deterministic findings.",
            "Human review and authorization are required for every corrective action.",
        ],
        created_at=now,
    )
    db.add(manager_report)
    saved.append(manager_report)
    db.commit()
    # Never report an overall success when the manager summary is absent or
    # any returned specialist group is incomplete.
    overall_status = bridge_status
    if bridge_status != "unavailable" and (
        malformed_groups
        or not management_summary
        or any(row.status != "completed" for row in saved if row.agent_key != "accounting_audit_manager")
    ):
        overall_status = "partial"
    return {
        "request_id": request_id,
        "status": overall_status,
        "assessments": [{
            "agent_key": row.agent_key, "status": row.status,
            "summary": row.summary, "assessments": row.assessments,
            "caveats": row.caveats,
        } for row in saved],
    }


@router.post("/runs", status_code=201)
def run_accounting_audit(
    company_id: str,
    language: str = Query(default="en", pattern=r"^(ar|fr|en)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user, write=True)
    if db.get(Company, company_id) is None:
        raise HTTPException(404, "Company not found")
    result = _run_and_persist(db, company_id, trigger="manual")
    asi_one_result = _request_agent_assessments(db, company_id, language, force=False)
    result["asi_one"] = asi_one_result
    # Keep the legacy response key for clients that still read it.
    result["fetch_ai"] = asi_one_result
    return result


def _request_agent_assessments(
    db: Session, company_id: str, language: str = "ar",
    *, force: bool = False, limit: int = 100,
) -> dict[str, Any]:
    """Per-company entrypoint: tenant context scoped to this company and
    restored afterwards, so background/cron calls never leak context."""
    with company_context(db, company_id):
        return _request_agent_assessments_scoped(
            db, company_id, language, force=force, limit=limit
        )


def _run_and_persist(db: Session, company_id: str, trigger: str = "scheduled") -> dict[str, Any]:
    """Per-company entrypoint (HTTP route, background thread, cron sweep):
    tenant context is exactly this company, never platform access, and is
    restored afterwards so sequential sweeps cannot leak context."""
    with company_context(db, company_id):
        return _run_and_persist_scoped(db, company_id, trigger=trigger)


def list_active_company_ids(db: Session) -> list[str]:
    """Cron sweep entrypoint: ids of active companies to audit per-tenant.

    The scheduled script must call this instead of querying Company
    directly: under fail-closed RLS an unscoped query returns no rows.
    Platform access is confined to this id-only listing; each company
    is then audited under its own tenant context.
    """
    with platform_access_context(
        db, justification="accounting audit cron: active company id listing"
    ):
        return list(db.scalars(
            select(Company.id).where(Company.is_active.is_(True)).order_by(Company.id)
        ).all())


def _run_and_persist_scoped(db: Session, company_id: str, trigger: str = "scheduled") -> dict[str, Any]:
    # Serialize scans for the same tenant on PostgreSQL. Without this lock,
    # two simultaneous scans can both observe a missing fingerprint and race
    # to insert it, violating uq_accounting_ai_finding_fingerprint.
    # SQLite test databases ignore FOR UPDATE; production PostgreSQL enforces it.
    db.scalar(select(Company.id).where(Company.id == company_id).with_for_update())
    now = datetime.now(timezone.utc)
    detected = _scan_company(db, company_id, now)
    current = {item["fingerprint"] for item in detected}
    existing = db.scalars(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
    )).all()
    by_fingerprint = {item.fingerprint: item for item in existing}
    for item in detected:
        row = by_fingerprint.get(item["fingerprint"])
        if row is None:
            row = AccountingAuditFinding(
                company_id=company_id, first_seen_at=now, last_seen_at=now, **item,
            )
            db.add(row)
        else:
            row.agent_key = item["agent_key"]
            row.rule_code = item["rule_code"]
            row.severity = item["severity"]
            row.title = item["title"]
            row.description = item["description"]
            row.recommendation = item["recommendation"]
            previous_agent_report = (row.details or {}).get("agent_report")
            row.details = dict(item["details"])
            if previous_agent_report:
                row.details["agent_report"] = previous_agent_report
            row.last_seen_at = now
            if row.status == "resolved":
                # A recurring anomaly is a new open issue; do not retain the
                # resolution note from the previous occurrence.
                row.status = "open"
                row.resolved_at = None
                row.resolution_note = None
    for row in existing:
        if row.status != "resolved" and row.fingerprint not in current:
            row.status = "resolved"
            row.resolved_at = now
    run_key = sha256(f"{company_id}:{now.isoformat()}".encode()).hexdigest()
    db.add(AccountingAuditRun(
        company_id=company_id, run_key=run_key, trigger=trigger,
        findings_count=len(detected), created_at=now,
    ))
    db.commit()
    return {
        "status": "completed", "company_id": company_id, "run_at": now,
        "findings_count": len(detected), "agents_checked": [
            "accounting_audit_manager",
            "ledger_auditor",
            "invoice_match_auditor",
            "bank_reconciliation_auditor",
            "tax_auditor",
        ],
    }


@router.get("/findings")
def list_accounting_audit_findings(
    company_id: str,
    status: str | None = Query(default=None, pattern=r"^(open|acknowledged|resolved)$"),
    severity: str | None = Query(default=None, pattern=r"^(critical|high|medium|low|info)$"),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user)
    statement = select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
    )
    if status:
        statement = statement.where(AccountingAuditFinding.status == status)
    if severity:
        statement = statement.where(AccountingAuditFinding.severity == severity)
    rows = db.scalars(statement.order_by(
        AccountingAuditFinding.last_seen_at.desc(),
    ).limit(limit)).all()
    return [_serialize_finding(row) for row in rows]


@router.get("/agent-reports")
def list_accounting_ai_agent_reports(
    company_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user)
    rows = db.scalars(select(AccountingAuditAgentReport).where(
        AccountingAuditAgentReport.company_id == company_id,
    ).order_by(AccountingAuditAgentReport.created_at.desc()).limit(limit)).all()
    return [{
        "id": row.id, "request_id": row.request_id, "agent_key": row.agent_key,
        "status": row.status, "summary": row.summary,
        "assessments": row.assessments or [], "caveats": row.caveats or [],
        "created_at": row.created_at,
    } for row in rows]


@router.post("/agent-reports", status_code=201)
def request_accounting_ai_agent_assessment(
    company_id: str,
    payload: AgentAssessmentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # This action consumes the shared AI service and persists reports; restrict
    # it to accounts managers and company administrators.
    _member(db, company_id, user, write=True)
    return _request_agent_assessments(db, company_id, payload.language, force=True)


@router.patch("/findings/{finding_id}")
def update_accounting_audit_finding(
    company_id: str,
    finding_id: str,
    payload: FindingResolution,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, company_id, user, write=True)
    row = db.scalar(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
        AccountingAuditFinding.id == finding_id,
    ))
    if row is None:
        raise HTTPException(404, "Accounting audit finding not found")
    if payload.assigned_to is not None:
        from app.procurement.models import CompanyMembership
        member = db.scalar(select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == payload.assigned_to,
            CompanyMembership.is_active.is_(True),
            CompanyMembership.role.in_(READ_ROLES),
        ))
        if member is None:
            raise HTTPException(422, "The assignee must be an active accounts member of this company")
        row.assigned_to = payload.assigned_to
    row.status = payload.status
    if payload.status == "resolved":
        row.resolved_at = datetime.now(timezone.utc)
        row.resolution_note = (payload.note or "").strip() or None
    else:
        # A non-resolved state must not retain a stale resolution timestamp
        # or note from an earlier lifecycle of this finding.
        row.resolved_at = None
        row.resolution_note = (payload.note or "").strip() or None
    db.commit()
    db.refresh(row)
    return _serialize_finding(row)
