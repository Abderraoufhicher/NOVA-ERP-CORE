"""Customer Service batch M4: tickets/complaints/SLA/returns/warranty."""

import importlib.util
import pathlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import AuditEvent, Notification
from app.main import app
from app.models import User
from app.permissions import MODULES, role_has_access
from app.procurement.ar_models import ARCustomer, ARInvoice
from app.procurement.customer_service import add_business_minutes
from app.procurement.customer_service_models import CS_TABLES, CSTicket
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem,
    InventoryValuationBalance, InventoryWarehouse,
)
from app.procurement.member_schemas import KNOWN_ROLES
from app.procurement.models import Company, CompanyMembership
from app.procurement.quality_models import InventoryQualityHold, QualityNcr
from app.security import create_access_token


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    people = {
        "admin_a": ("a", "company_admin"),
        "cs_mgr_a": ("a", "customer_service_manager"),
        "cs_agent_a": ("a", "customer_service_agent"),
        "cs_agent2_a": ("a", "customer_service_agent"),
        "sales_mgr_a": ("a", "sales_manager"),
        "sales_user_a": ("a", "sales_user"),
        "quality_mgr_a": ("a", "quality_manager"),
        "finance_a": ("a", "finance_manager"),
        "accounts_a": ("a", "accounts_manager"),
        "gm_a": ("a", "general_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "hr_a": ("a", "hr_manager"),
        "admin_b": ("b", "company_admin"),
        "cs_agent_b": ("b", "customer_service_agent"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha", country="AE", currency="AED"),
            "b": Company(name="Beta", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, tokens = {}, {}
        for name, (company_key, role) in people.items():
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="<redacted>", role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            db.add(CompanyMembership(
                company_id=companies[company_key].id, user_id=user.id,
                role=role, is_active=True))
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        a = companies["a"].id
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Main",
            created_by=users["admin_a"])
        db.add(warehouse)
        db.flush()
        bin_record = InventoryBin(
            company_id=a, warehouse_id=warehouse.id, bin_code="MAIN",
            name="Main bin", is_default=True, created_by=users["admin_a"])
        db.add(bin_record)
        db.flush()
        item = InventoryItem(
            company_id=a, sku="SKU-1", name="Widget", unit="ea",
            created_by=users["admin_a"])
        db.add(item)
        db.flush()
        db.add(InventoryBalance(
            company_id=a, warehouse_id=warehouse.id, item_id=item.id,
            bin_id=bin_record.id, quantity=Decimal(20)))
        db.add(InventoryValuationBalance(
            company_id=a, warehouse_id=warehouse.id, item_id=item.id,
            currency="AED", quantity=Decimal(20), total_cost=Decimal(800),
            average_unit_cost=Decimal(40)))
        customer = ARCustomer(
            company_id=a, customer_code="C-1", name="Customer One",
            email="one@example.com", credit_limit=Decimal(5000),
            payment_terms_days=30)
        customer_b = ARCustomer(
            company_id=companies["b"].id, customer_code="C-1",
            name="Beta Customer")
        today = date.today()
        period = FiscalPeriod(
            company_id=a, name="FY", start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=60), status="open")
        cash = LedgerAccount(
            company_id=a, code="1000", name="Cash", account_type="asset",
            normal_balance="debit", system_key="cash", is_active=True)
        ncr = QualityNcr(
            company_id=a, ncr_number="NCR-1", severity="major",
            description="Defect", created_by=users["quality_mgr_a"])
        db.add_all([customer, customer_b, period, cash, ncr])
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "warehouse_a": warehouse.id, "bin_a": bin_record.id,
            "item": item.id, "customer_a": customer.id,
            "customer_b": customer_b.id, "ncr_a": ncr.id,
            "users": users, "tokens": tokens,
            "session_factory": TestingSession,
        }

    def override_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def _base(ctx, company="a"):
    return (f"/procurement/companies/{ctx[f'company_{company}']}"
            "/customer-service")


def _ticket(ctx, number="CS-1", who="cs_agent_a", **extra):
    _auth(ctx, who)
    payload = {
        "ticket_number": number, "customer_id": ctx["customer_a"],
        "category": "product", "priority": "high", "channel": "phone",
        "subject": "Widget broken",
        "assigned_agent_user_id": ctx["users"]["cs_agent_a"],
    }
    payload.update(extra)
    return ctx["client"].post(f"{_base(ctx)}/tickets", json=payload)


def _delivered_invoiced_order(ctx, number="SO-1", quantity="4"):
    client = ctx["client"]
    _auth(ctx, "sales_user_a")
    order = client.post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders", json={
            "customer_id": ctx["customer_a"], "order_number": number,
            "warehouse_id": ctx["warehouse_a"],
            "lines": [{"item_id": ctx["item"], "quantity": quantity,
                       "unit_price": "100", "discount_amount": "0",
                       "tax_rate_percent": "5"}]})
    assert order.status_code == 201, order.text
    order = order.json()
    line_id = order["lines"][0]["id"]
    sales = f"/procurement/companies/{ctx['company_a']}/sales"
    assert client.post(f"{sales}/orders/{order['id']}/submit").status_code == 200
    _auth(ctx, "sales_mgr_a")
    assert client.post(f"{sales}/orders/{order['id']}/approve").status_code == 200
    _auth(ctx, "sales_user_a")
    assert client.post(
        f"{sales}/orders/{order['id']}/confirm", json={}).status_code == 200
    delivery = client.post(
        f"{sales}/orders/{order['id']}/deliveries", json={
            "delivery_number": f"DN-{number}",
            "lines": [{"order_line_id": line_id, "quantity": quantity}]})
    assert delivery.status_code == 201, delivery.text
    invoice = client.post(f"{sales}/orders/{order['id']}/invoices", json={
        "invoice_number": f"INV-{number}",
        "lines": [{"order_line_id": line_id, "quantity": quantity}]})
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()["invoice"]
    _auth(ctx, "finance_a")
    issued = client.post(
        f"{sales}/orders/{order['id']}/invoices/{invoice['id']}/issue")
    assert issued.status_code == 200, issued.text
    posted = client.post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/ledger/entries/{issued.json()['journal_entry_id']}/post")
    assert posted.status_code == 200, posted.text
    with ctx["session_factory"]() as db:
        assert db.get(ARInvoice, invoice["id"]).status == "posted"
    return order, line_id, invoice, delivery.json()


def test_roles_matrix_team_policy_and_sla_calendar(ctx):
    assert "customer_service" in MODULES
    for role in ("customer_service_manager", "customer_service_agent"):
        assert role in KNOWN_ROLES
    assert role_has_access(
        "customer_service_manager", "customer_service", "approve")
    assert role_has_access(
        "customer_service_agent", "customer_service", "update")
    assert not role_has_access(
        "customer_service_agent", "customer_service", "approve")
    assert not role_has_access("customer_service_agent", "finance", "read")
    assert not role_has_access("hr_manager", "customer_service", "read")
    assert not role_has_access("internal_auditor", "customer_service", "create")

    # Business-minutes: Fri 16:00 Dubai + 120, Mon holiday -> Tue 10:00.
    from datetime import datetime, timezone
    due = add_business_minutes(
        datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc), 120,
        working_days=[1, 2, 3, 4, 5], work_start="09:00", work_end="17:00",
        tz_name="Asia/Dubai", holidays=frozenset({date(2026, 12, 14)}))
    assert due == datetime(2026, 12, 15, 6, 0, tzinfo=timezone.utc)

    client = ctx["client"]
    # Agent cannot create teams/policies; manager can.
    _auth(ctx, "cs_agent_a")
    assert client.post(f"{_base(ctx)}/teams", json={
        "code": "T1", "name": "Support"}).status_code == 403
    _auth(ctx, "cs_mgr_a")
    team = client.post(f"{_base(ctx)}/teams", json={
        "code": "T1", "name": "Support",
        "lead_user_id": ctx["users"]["cs_mgr_a"]})
    assert team.status_code == 201, team.text
    policy = client.post(f"{_base(ctx)}/sla-policies", json={
        "name": "High product", "priority": "high", "category": "product",
        "customer_type": "premium", "first_response_minutes": 120,
        "resolution_minutes": 480, "working_days": [1, 2, 3, 4, 5],
        "work_start": "09:00", "work_end": "17:00",
        "timezone": "Asia/Dubai"})
    assert policy.status_code == 201, policy.text
    policy = policy.json()
    holiday = client.post(
        f"{_base(ctx)}/sla-policies/{policy['id']}/holidays", json={
            "holiday_date": "2026-12-14", "name": "Holiday"})
    assert holiday.status_code == 201, holiday.text
    # Duplicate policy match conflicts.
    assert client.post(f"{_base(ctx)}/sla-policies", json={
        "name": "Dup", "priority": "high", "category": "product",
        "customer_type": "premium", "first_response_minutes": 60,
        "resolution_minutes": 120}).status_code == 409

    ticket = _ticket(
        ctx, team_id=team.json()["id"], customer_type="premium",
        reported_at="2026-12-11T12:00:00Z", idempotency_key="req-1")
    assert ticket.status_code == 201, ticket.text
    ticket = ticket.json()
    assert ticket["status"] == "assigned"
    assert ticket["sla_policy_id"] == policy["id"]
    assert ticket["first_response_due_at"].startswith("2026-12-15T06:00")
    # Duplicate submission with same idempotency key returns original.
    duplicate = _ticket(ctx, number="CS-OTHER", idempotency_key="req-1")
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == ticket["id"]
    with ctx["session_factory"]() as db:
        assert db.scalar(select(CSTicket).where(
            CSTicket.company_id == ctx["company_a"])) is not None
        rows = db.scalars(select(CSTicket)).all()
        assert len(rows) == 1
    # Duplicate ticket number (new key) conflicts.
    assert _ticket(ctx, idempotency_key="req-2").status_code == 409
    # Cross-company customer link is not leaked.
    cross = _ticket(ctx, number="CS-X", customer_id=ctx["customer_b"])
    assert cross.status_code == 404


def test_ticket_lifecycle_communications_privacy_and_tasks(ctx):
    ticket = _ticket(ctx).json()
    client, base = ctx["client"], _base(ctx)
    tid = ticket["id"]
    # Invalid transition and resolve without summary.
    _auth(ctx, "cs_agent_a")
    assert client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "closed"}).status_code == 409
    assert client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "in_progress"}).json()["status"] == "in_progress"
    assert client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "resolved"}).status_code == 422
    # Another agent cannot work this ticket.
    _auth(ctx, "cs_agent2_a")
    assert client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "waiting_customer"}).status_code == 403
    assert client.post(f"{base}/tickets/{tid}/communications", json={
        "kind": "internal_note", "body": "sneaky"}).status_code == 403
    # Internal note + customer message + phone + email record.
    _auth(ctx, "cs_agent_a")
    note = client.post(f"{base}/tickets/{tid}/communications", json={
        "kind": "internal_note", "body": "SECRET internal diagnosis"})
    assert note.status_code == 201, note.text
    assert note.json()["visibility"] == "internal"
    message = client.post(f"{base}/tickets/{tid}/communications", json={
        "kind": "customer_message", "body": "We are looking into it"})
    assert message.status_code == 201
    phone = client.post(f"{base}/tickets/{tid}/communications", json={
        "kind": "phone_call", "body": "Called customer",
        "duration_minutes": 10})
    assert phone.status_code == 201
    email = client.post(f"{base}/tickets/{tid}/communications", json={
        "kind": "email_record", "body": "Email handled in Outlook"})
    assert email.json()["delivery_status"] == "not_sent_by_system"
    # First response recorded from customer-visible message.
    got = client.get(f"{base}/tickets/{tid}").json()
    assert got["first_responded_at"] is not None
    # Customer view and sales read role never see internal notes.
    customer_view = client.get(
        f"{base}/tickets/{tid}/communications?customer_view=true").json()
    assert all(c["visibility"] == "customer" for c in customer_view)
    assert "SECRET" not in str(customer_view)
    _auth(ctx, "sales_user_a")
    sales_view = client.get(f"{base}/tickets/{tid}/communications").json()
    assert "SECRET" not in str(sales_view)
    timeline = client.get(
        f"{base}/tickets/{tid}/timeline?customer_view=true").json()
    assert "SECRET" not in str(timeline)
    # Follow-up task: internal only, assignee completes.
    _auth(ctx, "cs_agent_a")
    task = client.post(f"{base}/tickets/{tid}/tasks", json={
        "title": "Call back", "assignee_user_id": ctx["users"]["cs_agent_a"]})
    assert task.status_code == 201, task.text
    _auth(ctx, "sales_user_a")
    assert client.get(f"{base}/tickets/{tid}/tasks").status_code == 403
    _auth(ctx, "cs_agent_a")
    assert client.post(
        f"{base}/tasks/{task.json()['id']}/complete").json()["status"] \
        == "completed"
    # Waiting states, resolve, close, reopen with reason.
    for target in ("waiting_customer", "in_progress", "waiting_internal",
                   "in_progress"):
        assert client.post(f"{base}/tickets/{tid}/transition", json={
            "to_status": target}).status_code == 200
    resolved = client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "resolved", "resolution_summary": "Replaced widget"})
    assert resolved.json()["status"] == "resolved"
    assert client.post(f"{base}/tickets/{tid}/transition", json={
        "to_status": "closed"}).json()["status"] == "closed"
    assert client.post(f"{base}/tickets/{tid}/reopen", json={
        "reason": ""}).status_code == 422
    reopened = client.post(f"{base}/tickets/{tid}/reopen", json={
        "reason": "Problem recurred"})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["reopen_count"] == 1
    assert reopened.json()["status"] == "in_progress"
    # Priority change: agent denied (SLA), manager allowed.
    assert client.patch(f"{base}/tickets/{tid}", json={
        "priority": "urgent"}).status_code == 403
    _auth(ctx, "cs_mgr_a")
    changed = client.patch(f"{base}/tickets/{tid}", json={
        "priority": "urgent"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["priority"] == "urgent"


def test_sla_breach_escalation_and_authorized_reset(ctx):
    ticket = _ticket(
        ctx, number="CS-SLA", reported_at="2026-12-07T05:00:00Z").json()
    client, base = ctx["client"], _base(ctx)
    # Agent cannot evaluate or reset.
    _auth(ctx, "cs_agent_a")
    assert client.post(f"{base}/sla/evaluate", json={
        "as_of": "2026-12-20T00:00:00Z"}).status_code == 403
    assert client.post(f"{base}/tickets/{ticket['id']}/sla/reset", json={
        "reason": "please"}).status_code == 403
    _auth(ctx, "cs_mgr_a")
    first = client.post(f"{base}/sla/evaluate", json={
        "as_of": "2026-12-20T00:00:00Z"})
    assert first.status_code == 200, first.text
    assert len(first.json()["breaches"]) == 2
    got = client.get(f"{base}/tickets/{ticket['id']}").json()
    assert got["first_response_breached"] is True
    assert got["resolution_breached"] is True
    assert got["escalation_level"] == 2
    # Re-evaluating is idempotent: no new breaches/escalations/notifications.
    second = client.post(f"{base}/sla/evaluate", json={
        "as_of": "2026-12-21T00:00:00Z"})
    assert second.json()["breaches"] == []
    got = client.get(f"{base}/tickets/{ticket['id']}").json()
    assert got["escalation_level"] == 2
    with ctx["session_factory"]() as db:
        notes = db.scalars(select(Notification).where(
            Notification.company_id == ctx["company_a"],
            Notification.type == "cs_sla_breach")).all()
        assert len(notes) == 4  # 2 breach types x (manager + admin), deduped
    # Manager reset requires reason and preserves history.
    assert client.post(f"{base}/tickets/{ticket['id']}/sla/reset", json={
        "reason": ""}).status_code == 422
    reset = client.post(f"{base}/tickets/{ticket['id']}/sla/reset", json={
        "reason": "Customer paused the case"})
    assert reset.status_code == 200, reset.text
    assert reset.json()["first_response_breached"] is False
    with ctx["session_factory"]() as db:
        actions = [e.action for e in db.scalars(select(AuditEvent).where(
            AuditEvent.company_id == ctx["company_a"],
            AuditEvent.module == "customer_service")).all()]
    assert "ticket_sla_reset" in actions
    assert "sla_evaluated" in actions


def test_complaint_flow_finance_restriction_and_gates(ctx):
    order, line_id, invoice, delivery = _delivered_invoiced_order(ctx)
    ticket = _ticket(ctx, sales_order_id=order["id"],
                     ar_invoice_id=invoice["id"]).json()
    client, base = ctx["client"], _base(ctx)
    _auth(ctx, "cs_agent_a")
    # CS cannot set compensation.
    assert client.post(f"{base}/complaints", json={
        "complaint_number": "CMP-X", "customer_id": ctx["customer_a"],
        "severity": "critical", "description": "Bad",
        "compensation_amount": "100"}).status_code == 403
    complaint = client.post(f"{base}/complaints", json={
        "complaint_number": "CMP-1", "customer_id": ctx["customer_a"],
        "ticket_id": ticket["id"], "severity": "critical",
        "department": "quality", "description": "Widget failed",
        "quality_ncr_id": ctx["ncr_a"], "sales_order_id": order["id"],
        "ar_invoice_id": invoice["id"]})
    assert complaint.status_code == 201, complaint.text
    complaint = complaint.json()
    cid = complaint["id"]
    assert complaint["compensation_amount"] is None
    # Finance sets + approves compensation; CS still cannot see it.
    _auth(ctx, "finance_a")
    set_comp = client.patch(f"{base}/complaints/{cid}/compensation", json={
        "compensation_amount": "250", "compensation_currency": "AED"})
    assert set_comp.status_code == 200, set_comp.text
    assert Decimal(set_comp.json()["compensation_amount"]) == Decimal(250)
    assert client.post(
        f"{base}/complaints/{cid}/approve-compensation").status_code == 200
    _auth(ctx, "cs_mgr_a")
    assert client.get(f"{base}/complaints/{cid}").json()[
        "compensation_amount"] is None
    assert client.patch(f"{base}/complaints/{cid}/compensation", json={
        "compensation_amount": "1",
        "compensation_currency": "AED"}).status_code == 403
    # Escalate, investigate, submit resolution (root cause required).
    _auth(ctx, "cs_agent_a")
    escalated = client.post(f"{base}/complaints/{cid}/escalate", json={
        "reason": "Customer threatening legal"})
    assert escalated.json()["escalation_level"] == 1
    assert client.post(f"{base}/complaints/{cid}/submit-resolution", json={
        "resolution": "Fixed"}).status_code == 422
    submitted = client.post(f"{base}/complaints/{cid}/submit-resolution", json={
        "resolution": "Replaced and refunded shipping",
        "root_cause": "Supplier batch defect",
        "corrective_action": "Quarantined batch, NCR raised"})
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "pending_resolution_approval"
    # Agent cannot approve; manager approves; approver cannot verify.
    assert client.post(
        f"{base}/complaints/{cid}/approve-resolution").status_code == 403
    _auth(ctx, "cs_mgr_a")
    approved = client.post(f"{base}/complaints/{cid}/approve-resolution")
    assert approved.json()["status"] == "resolved"
    assert client.post(
        f"{base}/complaints/{cid}/verify-closure").status_code == 403
    _auth(ctx, "gm_a")
    closed = client.post(f"{base}/complaints/{cid}/verify-closure")
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert closed.json()["closure_verified_by"] == ctx["users"]["gm_a"]


def test_return_warranty_and_refund_flow(ctx):
    order, line_id, invoice, delivery = _delivered_invoiced_order(ctx)
    client, base = ctx["client"], _base(ctx)
    today = date.today()
    _auth(ctx, "cs_agent_a")
    warranty = client.post(f"{base}/warranties", json={
        "warranty_number": "W-1", "customer_id": ctx["customer_a"],
        "item_id": ctx["item"], "sales_order_id": order["id"],
        "sales_delivery_id": delivery["id"], "serial_number": "SN-1",
        "coverage_type": "parts_and_labor",
        "start_date": today.isoformat(),
        "expiry_date": (today + timedelta(days=365)).isoformat()})
    assert warranty.status_code == 201, warranty.text
    warranty = warranty.json()
    assert warranty["is_covered_today"] is True
    expired = client.post(f"{base}/warranties", json={
        "warranty_number": "W-OLD", "customer_id": ctx["customer_a"],
        "item_id": ctx["item"], "coverage_type": "parts",
        "start_date": (today - timedelta(days=400)).isoformat(),
        "expiry_date": (today - timedelta(days=1)).isoformat()})
    assert expired.json()["is_expired"] is True
    # Expired warranty cannot start a warranty claim.
    assert client.post(f"{base}/return-requests", json={
        "request_number": "RMA-OLD", "request_type": "warranty_repair",
        "customer_id": ctx["customer_a"], "item_id": ctx["item"],
        "warranty_id": expired.json()["id"], "quantity": "1",
        "reason": "Broken"}).status_code == 409
    # Warranty repair flow.
    repair = client.post(f"{base}/return-requests", json={
        "request_number": "RMA-1", "request_type": "warranty_repair",
        "customer_id": ctx["customer_a"], "item_id": ctx["item"],
        "warranty_id": warranty["id"], "quantity": "1", "reason": "Broken",
        "idempotency_key": "rma-1"})
    assert repair.status_code == 201, repair.text
    repair = repair.json()
    duplicate = client.post(f"{base}/return-requests", json={
        "request_number": "RMA-1B", "request_type": "warranty_repair",
        "customer_id": ctx["customer_a"], "item_id": ctx["item"],
        "warranty_id": warranty["id"], "quantity": "1", "reason": "Broken",
        "idempotency_key": "rma-1"})
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == repair["id"]
    # Agent cannot authorize; manager can.
    assert client.post(
        f"{base}/return-requests/{repair['id']}/authorize").status_code == 403
    _auth(ctx, "cs_mgr_a")
    assert client.post(
        f"{base}/return-requests/{repair['id']}/authorize").json()["status"] \
        == "authorized"
    _auth(ctx, "cs_agent_a")
    received = client.post(
        f"{base}/return-requests/{repair['id']}/receive",
        json={"warehouse_id": ctx["warehouse_a"]})
    assert received.json()["quality_inspection_id"]
    inspected = client.post(
        f"{base}/return-requests/{repair['id']}/inspect",
        json={"result": "pass", "notes": "Fault confirmed"})
    assert inspected.json()["status"] == "inspecting"
    # Agent cannot verify; quality manager can.
    assert client.post(
        f"{base}/return-requests/{repair['id']}/verify").status_code == 403
    _auth(ctx, "quality_mgr_a")
    assert client.post(
        f"{base}/return-requests/{repair['id']}/verify").json()["status"] \
        == "verified"
    _auth(ctx, "cs_agent_a")
    assert client.post(
        f"{base}/return-requests/{repair['id']}/start-repair"
    ).json()["status"] == "repair_in_progress"
    assert client.post(
        f"{base}/return-requests/{repair['id']}/complete").json()["status"] \
        == "completed"
    assert client.post(
        f"{base}/return-requests/{repair['id']}/close").json()["status"] \
        == "closed"

    # Refund flow: sales return restock + quarantine hold + finance
    # approval creating the AR credit note draft.
    refund = client.post(f"{base}/return-requests", json={
        "request_number": "RMA-2", "request_type": "refund",
        "customer_id": ctx["customer_a"], "sales_order_id": order["id"],
        "sales_order_line_id": line_id, "item_id": ctx["item"],
        "quantity": "1", "reason": "Damaged on arrival"})
    assert refund.status_code == 201, refund.text
    refund = refund.json()
    _auth(ctx, "cs_mgr_a")
    client.post(f"{base}/return-requests/{refund['id']}/authorize")
    _auth(ctx, "cs_agent_a")
    client.post(f"{base}/return-requests/{refund['id']}/receive",
                json={"warehouse_id": ctx["warehouse_a"]})
    client.post(f"{base}/return-requests/{refund['id']}/inspect",
                json={"result": "pass"})
    _auth(ctx, "cs_mgr_a")
    client.post(f"{base}/return-requests/{refund['id']}/verify")
    with ctx["session_factory"]() as db:
        balance_before = Decimal(str(db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["item"])).quantity))
    executed = client.post(
        f"{base}/return-requests/{refund['id']}/execute-return", json={
            "refund_amount": "105", "refund_currency": "AED"})
    assert executed.status_code == 200, executed.text
    executed = executed.json()
    assert executed["status"] == "refund_pending_finance"
    assert executed["sales_return_id"]
    assert executed["quality_hold_id"]
    with ctx["session_factory"]() as db:
        balance_after = Decimal(str(db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["item"])).quantity))
        assert balance_after == balance_before + 1  # restocked
        hold = db.get(InventoryQualityHold, executed["quality_hold_id"])
        assert hold.status == "active"  # quarantined
    # CS manager cannot approve the refund; finance can.
    assert client.post(
        f"{base}/return-requests/{refund['id']}/finance-approve-refund",
        json={"invoice_id": invoice["id"],
              "credit_note_number": "CN-CS-1"}).status_code == 403
    _auth(ctx, "finance_a")
    approved = client.post(
        f"{base}/return-requests/{refund['id']}/finance-approve-refund",
        json={"invoice_id": invoice["id"],
              "credit_note_number": "CN-CS-1"})
    assert approved.status_code == 200, approved.text
    approved = approved.json()
    assert approved["status"] == "completed"
    assert approved["credit_note_id"]
    assert approved["credit_note"]["status"] == "draft"
    assert approved["finance_approved_by"] == ctx["users"]["finance_a"]
    # Quality releases the quarantine hold through the quality module.
    _auth(ctx, "quality_mgr_a")
    released = client.post(
        f"/procurement/companies/{ctx['company_a']}/quality/holds/"
        f"{executed['quality_hold_id']}/release",
        json={"reason": "Verified good"})
    assert released.status_code == 200, released.text


def test_feedback_dashboard_profile_and_cross_company(ctx):
    order, line_id, invoice, delivery = _delivered_invoiced_order(ctx)
    ticket = _ticket(ctx, sales_order_id=order["id"]).json()
    client, base = ctx["client"], _base(ctx)
    _auth(ctx, "cs_agent_a")
    for rating in (5, 3):
        fb = client.post(f"{base}/feedback", json={
            "customer_id": ctx["customer_a"], "ticket_id": ticket["id"],
            "rating": rating, "category": "product", "channel": "phone"})
        assert fb.status_code == 201, fb.text
    trends = client.get(f"{base}/feedback/trends?group_by=category").json()
    assert trends["overall_count"] == 2
    assert trends["overall_average"] == 4.0
    dashboard = client.get(f"{base}/dashboard").json()
    assert dashboard["tickets_total"] == 1
    assert dashboard["feedback_average"] == 4.0
    assert dashboard["tickets_by_status"] == {"assigned": 1}
    # Profile: agent sees documents without financial amounts.
    profile = client.get(
        f"{base}/customers/{ctx['customer_a']}/profile").json()
    assert profile["financials"] is None
    assert profile["customer"]["credit_limit"] is None
    assert profile["invoices"][0]["total_amount"] is None
    assert profile["counts"]["tickets"] == 1
    assert profile["counts"]["sales_orders"] == 1
    # Finance sees financials.
    _auth(ctx, "finance_a")
    fin_profile = client.get(
        f"{base}/customers/{ctx['customer_a']}/profile").json()
    assert Decimal(fin_profile["financials"]["credit_limit"]) == Decimal(5000)
    assert fin_profile["invoices"][0]["total_amount"] is not None
    assert Decimal(fin_profile["financials"]["outstanding_balance"]) > 0
    # Cross-company: B agent cannot read A's ticket/profile; HR denied;
    # auditor read-only.
    _auth(ctx, "cs_agent_b")
    assert client.get(f"{base}/tickets/{ticket['id']}").status_code == 403
    assert client.get(
        f"{_base(ctx, 'b')}/tickets/{ticket['id']}").status_code == 404
    _auth(ctx, "hr_a")
    assert client.get(f"{base}/tickets").status_code == 403
    _auth(ctx, "auditor_a")
    assert client.get(f"{base}/tickets").status_code == 200
    assert client.post(f"{base}/tickets", json={
        "ticket_number": "CS-AUD", "customer_id": ctx["customer_a"],
        "subject": "x"}).status_code == 403


def test_migration_shape():
    path = (pathlib.Path(__file__).parents[1] / "migrations" / "versions"
            / "cs20261213a_customer_service.py")
    spec = importlib.util.spec_from_file_location("cs_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "cs20261213a"
    assert module.down_revision == "mfg20261213c"
    assert tuple(module.NEW_TABLES) == tuple(CS_TABLES)
    assert len(module.NEW_TABLES) == 12
    for role in KNOWN_ROLES:
        if role == "project_engineer":
            continue  # added later by pm20261215a
        assert f"'{role}'" in module._NEW_ROLES
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "tenant_isolation" in source
    # Every new table carries company_id + composite FKs in the models.
    for name in CS_TABLES:
        table = Base.metadata.tables[name]
        assert "company_id" in table.c
