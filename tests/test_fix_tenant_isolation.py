"""Batch-3: cross-tenant isolation regression tests + schema backstops.

Two companies (A/B), each with its own admin and records. Company A's
admin (JWT and API key) must never reach company B's data through
company-scoped endpoints, and the schema must refuse cross-tenant
references / duplicate manual PO numbers even if application code
forgets a company_id filter. These tests are the regression net that
stands in for database Row Level Security until that exists.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.accounts_models import AccountsInvoice
from app.procurement.copilot_models import CompanyCopilotMessage
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.manual_purchase_orders import ManualPurchaseOrder
from app.procurement.models import (
    Company,
    CompanyMembership,
    EmailSenderAudit,
    EmailSenderProfile,
    ProcurementRFQ,
    ProcurementSupplier,
    PurchaseRequest,
)
from app.procurement.payroll_models import PayrollRun
from app.security import create_access_token


@pytest.fixture
def iso_client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with TestingSession() as db:
        admin_a = User(email="iso-admin-a@example.com", email_verified=True,
                       full_name="Admin A", hashed_password="x", role="client")
        admin_b = User(email="iso-admin-b@example.com", email_verified=True,
                       full_name="Admin B", hashed_password="x", role="client")
        company_a = Company(name="Isolation Company A")
        company_b = Company(name="Isolation Company B")
        db.add_all([admin_a, admin_b, company_a, company_b])
        db.flush()
        member_a = CompanyMembership(company_id=company_a.id, user_id=admin_a.id,
                                     role="company_admin", is_active=True)
        member_b = CompanyMembership(company_id=company_b.id, user_id=admin_b.id,
                                     role="company_admin", is_active=True)
        supplier_b = ProcurementSupplier(company_id=company_b.id,
                                         name="Secret B Supplier", is_active=True)
        db.add_all([member_a, member_b, supplier_b])
        db.flush()
        invoice_b = AccountsInvoice(
            company_id=company_b.id, supplier_id=supplier_b.id,
            invoice_number="INV-B-1", currency="AED",
            subtotal=Decimal("100"), total_amount=Decimal("100"),
            original_filename="invoice.pdf", content_type="application/pdf",
            file_size=10, file_data=b"%PDF-test", uploaded_by=admin_b.id,
        )
        payroll_b = PayrollRun(
            company_id=company_b.id, run_number="PAY-B-1",
            period_start=date(2026, 12, 1), period_end=date(2026, 12, 31),
            pay_date=date(2026, 12, 31), currency="AED",
            gross_total=Decimal("5000"), net_total=Decimal("5000"),
            created_by=admin_b.id,
        )
        conversation_b = str(uuid4())
        db.add_all([
            invoice_b, payroll_b,
            EmployeeProfile(company_id=company_b.id, membership_id=member_b.id,
                            department="Secret B Department"),
            CompanyCopilotMessage(company_id=company_b.id, user_id=admin_b.id,
                                  conversation_id=conversation_b, role="user",
                                  content="Secret B copilot question"),
        ])
        db.commit()
        ctx = {
            "a": company_a.id, "b": company_b.id,
            "admin_a": admin_a, "admin_b": admin_b,
            "supplier_b": supplier_b.id, "invoice_b": invoice_b.id,
            "conversation_b": conversation_b,
            "session_factory": TestingSession,
            "tokens": {
                "a": create_access_token(str(admin_a.id), mfa_verified=True),
                "b": create_access_token(str(admin_b.id), mfa_verified=True),
            },
        }

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        yield client, ctx
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def _auth(client, ctx, who="a"):
    client.headers.pop("X-API-Key", None)
    client.headers.update({"Authorization": "Bearer " + ctx["tokens"][who]})


def test_suppliers_of_other_company_are_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/suppliers").status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/suppliers/{ctx['supplier_b']}/contacts"
    ).status_code == 403
    # Same supplier id under A's own company path: not found, no leak.
    assert client.get(
        f"/procurement/companies/{ctx['a']}/suppliers/{ctx['supplier_b']}/contacts"
    ).status_code == 404
    own = client.get(f"/procurement/companies/{ctx['a']}/suppliers")
    assert own.status_code == 200
    assert "Secret B Supplier" not in own.text


def test_finance_of_other_company_is_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/accounts").status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/accounts/aging").status_code == 403
    # B's invoice id under A's company path must not resolve.
    assert client.get(
        f"/procurement/companies/{ctx['a']}/accounts/{ctx['invoice_b']}/lines"
    ).status_code == 404
    # Sanity: B's admin can read B's invoice lines.
    _auth(client, ctx, "b")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/accounts/{ctx['invoice_b']}/lines"
    ).status_code == 200


def test_general_ledger_of_other_company_is_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    for path in ("ledger/accounts", "ledger/entries",
                 "ledger/profit-and-loss?from_date=2026-01-01&to_date=2026-12-31",
                 "ledger/trial-balance"):
        assert client.get(
            f"/procurement/companies/{ctx['b']}/{path}").status_code == 403, path
    assert client.get(
        f"/procurement/companies/{ctx['a']}/ledger/accounts").status_code == 200


def test_hr_of_other_company_is_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/hr/employees").status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/hr/leave-requests").status_code == 403
    own = client.get(f"/procurement/companies/{ctx['a']}/hr/employees")
    assert own.status_code == 200
    assert "Secret B Department" not in own.text


def test_payroll_of_other_company_is_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/people-finance/payroll-runs"
    ).status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/people-finance/compensations"
    ).status_code == 403
    own = client.get(
        f"/procurement/companies/{ctx['a']}/people-finance/payroll-runs")
    assert own.status_code == 200
    assert "PAY-B-1" not in own.text


def test_copilot_of_other_company_is_unreachable(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    assert client.get(
        f"/procurement/companies/{ctx['b']}/copilot/knowledge").status_code == 403
    assert client.post(
        f"/procurement/companies/{ctx['b']}/copilot/chat",
        json={"message": "How many suppliers are registered?", "language": "en"},
    ).status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/copilot/conversations/{ctx['conversation_b']}"
    ).status_code == 403
    # B's conversation id under A's company: empty, never B's content.
    own = client.get(
        f"/procurement/companies/{ctx['a']}/copilot/conversations/{ctx['conversation_b']}")
    assert own.status_code == 200
    assert "Secret B copilot question" not in own.text


def test_api_key_cannot_cross_companies(iso_client):
    client, ctx = iso_client
    _auth(client, ctx, "a")
    created = client.post("/tokens", json={"name": "iso-test", "expires_in_days": 30})
    assert created.status_code == 201, created.text
    raw_key = created.json()["api_key"]

    client.headers.pop("Authorization", None)
    client.headers.update({"X-API-Key": raw_key})
    assert client.get(
        f"/procurement/companies/{ctx['a']}/suppliers").status_code == 200
    assert client.get(
        f"/procurement/companies/{ctx['b']}/suppliers").status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/accounts").status_code == 403
    assert client.get(
        f"/procurement/companies/{ctx['b']}/people-finance/payroll-runs"
    ).status_code == 403


def _manual_po(ctx, company_id, supplier_id, po_number):
    return ManualPurchaseOrder(
        company_id=company_id, supplier_id=supplier_id, po_number=po_number,
        currency="AED", subtotal=Decimal("10"), total_amount=Decimal("10"),
        supplier_name_snapshot="Snapshot", created_by=ctx["admin_b"].id,
    )


def test_manual_po_number_unique_per_company_only(iso_client):
    _client, ctx = iso_client
    with ctx["session_factory"]() as db:
        supplier_a = ProcurementSupplier(company_id=ctx["a"], name="A Supplier",
                                         is_active=True)
        db.add(supplier_a)
        db.flush()
        db.add(_manual_po(ctx, ctx["b"], ctx["supplier_b"], "PO-26-0001"))
        db.commit()
        # Same number in another company is legitimate.
        db.add(_manual_po(ctx, ctx["a"], supplier_a.id, "PO-26-0001"))
        db.commit()
        # Duplicate within the same company is refused by the schema.
        db.add(_manual_po(ctx, ctx["b"], ctx["supplier_b"], "PO-26-0001"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_email_sender_audit_cannot_reference_other_company(iso_client):
    _client, ctx = iso_client
    with ctx["session_factory"]() as db:
        request_b = PurchaseRequest(company_id=ctx["b"], request_number="PR-B-1",
                                    requested_by=ctx["admin_b"].id)
        db.add(request_b)
        db.flush()
        rfq_b = ProcurementRFQ(company_id=ctx["b"],
                               purchase_request_id=request_b.id,
                               rfq_number="RFQ-B-1", title="B RFQ",
                               created_by=ctx["admin_b"].id)
        profile_b = EmailSenderProfile(company_id=ctx["b"],
                                       email="sender-b@example.com",
                                       sender_name="B Sender")
        db.add_all([rfq_b, profile_b])
        db.commit()

        # Same-tenant audit row is fine.
        db.add(EmailSenderAudit(
            company_id=ctx["b"], rfq_id=rfq_b.id,
            sender_profile_id=profile_b.id,
            sender_email="sender-b@example.com",
            recipient_email="supplier@example.com", status="sent"))
        db.commit()

        # Cross-tenant RFQ reference is refused by the composite FK.
        db.add(EmailSenderAudit(
            company_id=ctx["a"], rfq_id=rfq_b.id, sender_profile_id=None,
            sender_email="sender-a@example.com",
            recipient_email="supplier@example.com", status="sent"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Cross-tenant sender profile reference is refused too. Use a
        # same-tenant RFQ for A so only the sender FK can fail.
        request_a = PurchaseRequest(company_id=ctx["a"], request_number="PR-A-1",
                                    requested_by=ctx["admin_a"].id)
        db.add(request_a)
        db.flush()
        rfq_a = ProcurementRFQ(company_id=ctx["a"],
                               purchase_request_id=request_a.id,
                               rfq_number="RFQ-A-1", title="A RFQ",
                               created_by=ctx["admin_a"].id)
        db.add(rfq_a)
        db.commit()
        db.add(EmailSenderAudit(
            company_id=ctx["a"], rfq_id=rfq_a.id,
            sender_profile_id=profile_b.id,
            sender_email="sender-b@example.com",
            recipient_email="supplier@example.com", status="sent"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
