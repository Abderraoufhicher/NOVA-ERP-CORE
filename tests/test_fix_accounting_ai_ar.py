"""Batch-6: AR reconciliation 500, credit-limit enforcement, accounting-AI opt-in."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register all ORM models before create_all
from app.db import Base
from app.models import User
from app.procurement import accounting_ai_audit, ar
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement.models import Company, CompanyMembership


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    admin = User(phone="+971500000201", full_name="AR Admin",
                 hashed_password="x" * 20, role="client")
    outsider = User(phone="+971500000202", full_name="Outsider",
                    hashed_password="x" * 20, role="client")
    company = Company(name="Batch6 AR Co", country="AE", currency="AED", is_active=True)
    db.add_all([admin, outsider, company])
    db.flush()
    db.add(CompanyMembership(company_id=company.id, user_id=admin.id,
                             role="company_admin", is_active=True))
    today = date.today()
    db.add(FiscalPeriod(company_id=company.id, name="FY",
                        start_date=today - timedelta(days=30),
                        end_date=today + timedelta(days=30), status="open"))
    db.add(LedgerAccount(company_id=company.id, code="1100",
                         name="Trade receivables", account_type="asset",
                         normal_balance="debit",
                         system_key="accounts_receivable", is_active=True))
    db.commit()
    yield {"db": db, "admin": admin, "outsider": outsider, "company": company}
    db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _customer(ctx, code, credit_limit):
    return ar.create_customer(
        ctx["company"].id,
        ar.CustomerCreate(customer_code=code, name=f"Customer {code}",
                          credit_limit=Decimal(str(credit_limit))),
        ctx["admin"], ctx["db"],
    )


def _invoice(ctx, customer_id, number, amount, currency="AED"):
    return ar.create_invoice(
        ctx["company"].id,
        ar.InvoiceCreate(
            customer_id=customer_id, invoice_number=number,
            invoice_date=date.today(), currency=currency,
            exchange_rate=Decimal("1"),
            lines=[ar.InvoiceLineInput(description="Work", quantity=Decimal("1"),
                                       unit="ea", unit_price=Decimal(str(amount)))],
        ),
        ctx["admin"], ctx["db"],
    )


def _issue(ctx, invoice_id):
    return ar.issue_invoice(ctx["company"].id, invoice_id, ctx["admin"], ctx["db"])


# --- 1. Reconciliation endpoint (was 500: _member missing user argument) ---

def test_reconciliation_ok_for_member(ctx):
    result = ar.receivables_gl_reconciliation(
        ctx["company"].id, None, ctx["admin"], ctx["db"])
    assert result["status"] == "matched"
    assert result["difference_base"] == "0.0000"


def test_reconciliation_forbidden_for_non_member(ctx):
    with pytest.raises(HTTPException) as exc:
        ar.receivables_gl_reconciliation(
            ctx["company"].id, None, ctx["outsider"], ctx["db"])
    assert exc.value.status_code == 403


# --- 2. Credit limit ---

def test_credit_limit_blocks_issue_over_limit(ctx):
    customer = _customer(ctx, "CL-1", 1000)
    first = _invoice(ctx, customer["id"], "CL-INV-1", 600)
    _issue(ctx, first["id"])  # pending_post exposure counts
    second = _invoice(ctx, customer["id"], "CL-INV-2", 500)
    with pytest.raises(HTTPException) as exc:
        _issue(ctx, second["id"])
    assert exc.value.status_code == 409
    assert "Credit limit exceeded" in exc.value.detail
    # Blocked invoice stays draft.
    listed = {x["id"]: x for x in ar.list_invoices(
        ctx["company"].id, None, ctx["admin"], ctx["db"])}
    assert listed[second["id"]]["status"] == "draft"


def test_credit_limit_allows_issue_within_and_at_limit(ctx):
    customer = _customer(ctx, "CL-2", 1000)
    _issue(ctx, _invoice(ctx, customer["id"], "CL-INV-3", 600)["id"])
    issued = _issue(ctx, _invoice(ctx, customer["id"], "CL-INV-4", 400)["id"])
    assert issued["journal_status"] == "draft"


def test_credit_limit_zero_means_unlimited(ctx):
    customer = _customer(ctx, "CL-3", 0)
    issued = _issue(ctx, _invoice(ctx, customer["id"], "CL-INV-5", 999999)["id"])
    assert issued["journal_status"] == "draft"


def test_credit_limit_ignores_other_currency_exposure(ctx):
    customer = _customer(ctx, "CL-4", 1000)
    _issue(ctx, _invoice(ctx, customer["id"], "CL-INV-6", 900, currency="USD")["id"])
    # AED exposure is 0, so an AED invoice at the limit still issues.
    issued = _issue(ctx, _invoice(ctx, customer["id"], "CL-INV-7", 1000)["id"])
    assert issued["journal_status"] == "draft"


# --- 3. Accounting AI opt-in ---

def _seed_finding(ctx):
    row = accounting_ai_audit.AccountingAuditFinding(
        company_id=ctx["company"].id, fingerprint="f" * 64,
        agent_key="ledger_auditor", rule_code="TEST_RULE", severity="high",
        status="open", title="Test finding", description="desc",
        recommendation="fix it", source_type="journal", source_id="1",
        details={}, first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
    )
    ctx["db"].add(row)
    ctx["db"].commit()
    return row


def _configure_bridge(monkeypatch):
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_URL", "https://bridge.example")
    monkeypatch.setenv("NOVA_ACCOUNTING_AUDIT_BRIDGE_TOKEN", "x" * 40)


def test_accounting_ai_not_called_without_opt_in(ctx, monkeypatch):
    _seed_finding(ctx)
    _configure_bridge(monkeypatch)
    monkeypatch.delenv("ACCOUNTING_AI_COMPANY_IDS", raising=False)
    calls = []
    monkeypatch.setattr(accounting_ai_audit.httpx, "post",
                        lambda *a, **k: calls.append((a, k)))
    result = accounting_ai_audit._request_agent_assessments(
        ctx["db"], ctx["company"].id, "en", force=True)
    assert result == {"status": "disabled", "assessments": []}
    assert calls == []


def test_accounting_ai_not_called_for_other_company_opt_in(ctx, monkeypatch):
    _seed_finding(ctx)
    _configure_bridge(monkeypatch)
    monkeypatch.setenv("ACCOUNTING_AI_COMPANY_IDS", "some-other-company-id")
    calls = []
    monkeypatch.setattr(accounting_ai_audit.httpx, "post",
                        lambda *a, **k: calls.append((a, k)))
    result = accounting_ai_audit._request_agent_assessments(
        ctx["db"], ctx["company"].id, "en", force=True)
    assert result["status"] == "disabled"
    assert calls == []


def test_accounting_ai_called_with_opt_in(ctx, monkeypatch):
    _seed_finding(ctx)
    _configure_bridge(monkeypatch)
    monkeypatch.setenv("ACCOUNTING_AI_COMPANY_IDS",
                       f"other-id, {ctx['company'].id}")
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"status": "unavailable", "assessments": [],
                    "management_summary": ""}

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeResponse()

    monkeypatch.setattr(accounting_ai_audit.httpx, "post", fake_post)
    result = accounting_ai_audit._request_agent_assessments(
        ctx["db"], ctx["company"].id, "en", force=True)
    assert len(calls) == 1
    assert calls[0][1]["json"]["company_id"] == ctx["company"].id
    assert result["status"] in ("partial", "unavailable")
    assert "assessments" in result
