"""Read-only, company-scoped accounting anomaly detection and human review queue.

The deterministic checks in this module are the source of truth. Fetch.ai agents may
explain findings, but they never post, amend, or reverse financial records.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import uuid4
import json
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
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
READ_ROLES = ("company_admin", "accounts_manager", "accounts_clerk")
WRITE_ROLES = ("company_admin", "accounts_manager")
MONEY_TOLERANCE = Decimal("0.0001")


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
                    agent="invoice_match_auditor", rule="AP_TAX_LINE_TOTAL_MISMATCH",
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


def enrich_findings_with_fetch_ai(db: Session, company_id: str, limit: int = 20, language: str = "en") -> dict[str, Any]:
    """Ask the separate Fetch.ai team to explain verified findings; never changes ledger data."""
    bridge_url = os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_url or len(bridge_token) < 32:
        return {"status": "not_configured", "assessments_count": 0}
    candidates = db.scalars(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
        AccountingAuditFinding.status.in_(("open", "acknowledged")),
    ).order_by(AccountingAuditFinding.last_seen_at.desc()).limit(500)).all()
    now = datetime.now(timezone.utc)
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    rows = []
    for candidate in candidates:
        report = (candidate.details or {}).get("agent_report") or {}
        generated = report.get("generated_at")
        fresh = False
        if generated:
            try:
                generated_at = datetime.fromisoformat(str(generated).replace("Z", "+00:00"))
                if generated_at.tzinfo is None:
                    generated_at = generated_at.replace(tzinfo=timezone.utc)
                fresh = now - generated_at < timedelta(hours=6)
            except ValueError:
                fresh = False
        if not fresh:
            rows.append(candidate)
    rows.sort(key=lambda row: (severity_order.get(row.severity, 9), -row.last_seen_at.timestamp()))
    rows = rows[:max(1, min(limit, 20))]
    if not rows:
        return {"status": "no_new_findings", "assessments_count": 0}
    findings = [{
        "request_id": str(uuid4()),
        "finding_id": row.id,
        "agent_key": row.agent_key,
        "rule_code": row.rule_code,
        "severity": row.severity,
        "title": row.title,
        "description": row.description,
        "recommendation": row.recommendation,
        "source_type": row.source_type,
        "source_id": row.source_id,
    } for row in rows]
    request_id = "NOVA-SCHEDULED-ACCOUNTING-" + uuid4().hex[:16].upper()
    try:
        response = httpx.post(
            bridge_url + "/api/accounting/audit/assess",
            headers={"Authorization": "Bearer " + bridge_token},
            json={
                "company_id": company_id,
                "request_id": request_id,
                "language": language if language in ("ar", "fr", "en") else "en",
                "findings": findings,
            },
            timeout=httpx.Timeout(60.0, connect=5.0),
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        import logging
        logging.getLogger("nova.accounting_ai_audit").exception(
            "Fetch.ai accounting report generation failed for company=%s", company_id
        )
        return {"status": "unavailable", "assessments_count": 0}

    by_id: dict[str, dict[str, Any]] = {}
    agent_summaries: dict[str, str] = {}
    for group in result.get("assessments", []):
        if not isinstance(group, dict):
            continue
        agent_key = str(group.get("agent_key") or "")
        agent_summaries[agent_key] = str(group.get("summary") or "")[:3000]
        try:
            items = json.loads(group.get("assessment_json") or "[]")
        except (TypeError, ValueError):
            items = []
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("finding_id"):
                    item["agent_key"] = agent_key
                    by_id[str(item["finding_id"])] = item

    generated_at = datetime.now(timezone.utc).isoformat()
    for row in rows:
        assessment = by_id.get(row.id)
        if assessment:
            details = dict(row.details or {})
            agent_key = str(assessment.get("agent_key") or row.agent_key)
            details["agent_report"] = {
                "status": str(assessment.get("status") or "unknown"),
                "summary": str(assessment.get("summary") or agent_summaries.get(agent_key, ""))[:2000],
                "next_action": str(assessment.get("next_action") or row.recommendation)[:2000],
                "provider": "Fetch.ai / ASI:One",
                "management_summary": agent_summaries.get(agent_key, "")[:3000],
                "generated_at": generated_at,
                "human_review_required": True,
            }
            row.details = details
    db.commit()
    return {
        "status": str(result.get("status") or "partial"),
        "assessments_count": len(by_id),
        "summary_provider": "Fetch.ai / ASI:One",
    }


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
    result["fetch_ai"] = enrich_findings_with_fetch_ai(db, company_id, language=language)
    return result


def _run_and_persist(db: Session, company_id: str, trigger: str = "scheduled") -> dict[str, Any]:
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
                row.status = "open"
                row.resolved_at = None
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
            "ledger_auditor", "invoice_match_auditor", "bank_reconciliation_auditor", "tax_auditor",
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
    _member(db, company_id, user)
    bridge_url = os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_URL", "").strip().rstrip("/")
    bridge_token = os.getenv("NOVA_ACCOUNTING_AGENT_BRIDGE_TOKEN", "").strip()
    if not bridge_url.startswith("https://") or len(bridge_token) < 32:
        raise HTTPException(503, "Fetch.ai accounting bridge is not configured on NOVA.")
    findings = db.scalars(select(AccountingAuditFinding).where(
        AccountingAuditFinding.company_id == company_id,
        AccountingAuditFinding.status.in_(("open", "acknowledged")),
    ).order_by(AccountingAuditFinding.last_seen_at.desc()).limit(30)).all()
    if not findings:
        return {"status": "no_findings", "assessments": []}
    request_id = "NOVA-ACCOUNTING-" + uuid4().hex[:16].upper()
    evidence = []
    for row in findings:
        item = _serialize_finding(row)
        for key in ("first_seen_at", "last_seen_at", "resolved_at"):
            if item.get(key) is not None:
                item[key] = item[key].isoformat()
        evidence.append(item)
    try:
        response = httpx.post(
            bridge_url + "/api/accounting/audit/assess",
            headers={"Authorization": "Bearer " + bridge_token},
            json={
                "company_id": company_id, "request_id": request_id,
                "language": payload.language, "findings": evidence,
            },
            timeout=httpx.Timeout(45.0, connect=5.0),
        )
        response.raise_for_status()
        result = response.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, "Fetch.ai accounting bridge rejected the assessment request.") from exc
    except (httpx.RequestError, ValueError) as exc:
        raise HTTPException(502, "Fetch.ai accounting agents could not be reached.") from exc
    assessments = result.get("assessments")
    if not isinstance(assessments, list):
        raise HTTPException(502, "Fetch.ai bridge returned an invalid assessment response.")
    now = datetime.now(timezone.utc)
    saved = []
    for item in assessments:
        if not isinstance(item, dict):
            continue
        agent_key = str(item.get("agent_key") or "")
        if agent_key not in ("ledger_auditor", "invoice_match_auditor", "bank_reconciliation_auditor", "tax_auditor"):
            continue
        try:
            assessment_rows = json.loads(item.get("assessment_json") or "[]")
        except (TypeError, ValueError):
            assessment_rows = []
        try:
            caveats = json.loads(item.get("caveats_json") or "[]")
        except (TypeError, ValueError):
            caveats = []
        row = AccountingAuditAgentReport(
            company_id=company_id, request_id=request_id, agent_key=agent_key,
            status=str(item.get("status") or "unavailable"),
            summary=str(item.get("summary") or "")[:3000],
            assessments=assessment_rows if isinstance(assessment_rows, list) else [],
            caveats=caveats if isinstance(caveats, list) else [],
            created_at=now,
        )
        db.add(row)
        saved.append(row)
    db.commit()
    return {
        "request_id": request_id,
        "status": result.get("status", "partial"),
        "assessments": [{
            "agent_key": row.agent_key, "status": row.status, "summary": row.summary,
            "assessments": row.assessments, "caveats": row.caveats,
        } for row in saved],
    }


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
        row.resolved_at = None
        if payload.note is not None:
            row.resolution_note = payload.note.strip() or None
    db.commit()
    db.refresh(row)
    return _serialize_finding(row)
