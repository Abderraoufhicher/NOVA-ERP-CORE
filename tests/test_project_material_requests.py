"""Project Management Batch 2: material requests, configurable
approval, idempotent transfer to Procurement, traceability chain."""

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
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.inventory_models import InventoryWarehouse
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier, PurchaseRequest,
)
from app.security import create_access_token

PMR_TABLES = (
    "project_material_approval_policies",
    "project_material_approval_steps",
    "project_material_request_history",
    "project_material_request_attachments",
)


@pytest.fixture(autouse=True)
def mock_rfq_delivery(monkeypatch):
    # Dummy delivery only; no external message is sent in tests.
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_outlook_rfq",
        lambda recipient, subject, body: "test-message")
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_whatsapp_rfq",
        lambda *args: "test-message")
    monkeypatch.setattr(
        "app.procurement.rfq_router.send_rfq_email",
        lambda *args, **kwargs: "test-message")


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    people = {
        "admin": ("a", "company_admin"),
        "gm": ("a", "general_manager"),
        "ops": ("a", "operations_manager"),
        "pm": ("a", "project_manager"),
        "engineer": ("a", "project_engineer"),
        "engineer2": ("a", "project_engineer"),
        "finance": ("a", "finance_manager"),
        "proc_mgr": ("a", "procurement_manager"),
        "proc_user": ("a", "procurement_user"),
        "accounts": ("a", "accounts_manager"),
        "warehouse": ("a", "warehouse_manager"),
        "requester": ("a", "requester"),
        "auditor": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
        "engineer_b": ("b", "project_engineer"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha PMR", country="AE", currency="AED"),
            "b": Company(name="Beta PMR", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, members, tokens = {}, {}, {}
        for name, (key, role) in people.items():
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            member = CompanyMembership(
                company_id=companies[key].id, user_id=user.id, role=role,
                is_active=True)
            db.add(member)
            db.flush()
            users[name], members[name] = user.id, member.id
            tokens[name] = create_access_token(
                str(user.id), mfa_verified=True)
        supplier = ProcurementSupplier(
            company_id=companies["a"].id, supplier_code="SUP-1",
            name="Steel Supplier", email="sup@example.com",
            is_active=True)
        supplier_b = ProcurementSupplier(
            company_id=companies["b"].id, supplier_code="SUP-B",
            name="Beta Supplier", is_active=True)
        warehouse = InventoryWarehouse(
            company_id=companies["a"].id, warehouse_code="WH1",
            name="Site Store", is_active=True,
            created_by=users["admin"])
        db.add_all([supplier, supplier_b, warehouse])
        db.commit()
        data = {"company_a": companies["a"].id,
                "company_b": companies["b"].id, "users": users,
                "members": members, "tokens": tokens,
                "supplier": supplier.id, "supplier_b": supplier_b.id,
                "warehouse": warehouse.id,
                "session_factory": TestingSession}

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


def _projects(ctx, key="a"):
    return f"/procurement/companies/{ctx['company_' + key]}/projects"


def _active_project(ctx, code="P-1", budget="100000"):
    _auth(ctx, "admin")
    created = ctx["client"].post(_projects(ctx), json={
        "project_code": code, "name": "Tower One",
        "approved_budget": budget, "manager_user_id": ctx["users"]["pm"]})
    assert created.status_code == 201, created.text
    project = created.json()
    for who, to in (("pm", "pending"), ("gm", "approved"),
                    ("pm", "active")):
        resp = ctx["client"].post(
            f"{_projects(ctx)}/{project['id']}/transition",
            json={"to_status": to}) if who == "pm" else None
        if who != "pm":
            _auth(ctx, who)
            resp = ctx["client"].post(
                f"{_projects(ctx)}/{project['id']}/transition",
                json={"to_status": to})
            _auth(ctx, "pm")
        assert resp.status_code == 200, resp.text
    # Assign the engineer and create a phase.
    _auth(ctx, "pm")
    assigned = ctx["client"].post(
        f"{_projects(ctx)}/{project['id']}/team", json={
            "membership_id": ctx["members"]["engineer"],
            "role_on_project": "engineer", "allocation_percent": "50"})
    assert assigned.status_code == 201, assigned.text
    phase = ctx["client"].post(
        f"{_projects(ctx)}/{project['id']}/phases", json={
            "code": "STR", "name": "Structure",
            "budget_amount": str(min(50000, int(budget)))})
    assert phase.status_code == 201, phase.text
    project["phase"] = phase.json()
    return project


def _mr(ctx, project_id):
    return f"{_projects(ctx)}/{project_id}/material-requests"


def _payload(ctx, project, **overrides):
    payload = {
        "description": "Rebar for slab",
        "department": "Construction",
        "project_phase_id": project["phase"]["id"],
        "priority": "high",
        "required_date": "2027-01-15T00:00:00Z",
        "delivery_location": "Tower One site gate 2",
        "justification": "Slab pour scheduled; stock exhausted",
        "preferred_supplier_id": ctx["supplier"],
        "items": [
            {"item_description": "Rebar 16mm", "specification": "BS4449",
             "quantity": "10", "unit": "t",
             "estimated_unit_price": "2000",
             "project_phase_id": project["phase"]["id"]},
            {"item_description": "Binding wire", "quantity": "5",
             "unit": "roll", "estimated_unit_price": "100"},
        ],
    }
    payload.update(overrides)
    return payload


def _policy(ctx, **overrides):
    _auth(ctx, "admin")
    payload = {
        "name": "Standard", "min_amount": "10000",
        "levels": [{"label": "Finance review",
                    "approver_role": "finance_manager"},
                   {"label": "Operations sign-off",
                    "approver_membership_id": ctx["members"]["ops"]}],
    }
    payload.update(overrides)
    resp = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        "/project-material-approval-policies", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_multi_level_approval_transfer_idempotent_no_bypass(ctx):
    project = _active_project(ctx)
    _policy(ctx)
    # Engineer creates + attaches + submits (total 20500 >= policy).
    _auth(ctx, "engineer")
    created = ctx["client"].post(
        _mr(ctx, project["id"]), json=_payload(ctx, project))
    assert created.status_code == 201, created.text
    req = created.json()
    assert req["status"] == "draft"
    assert req["estimated_total"] == "20500.0000"
    assert req["engineer_user_id"] == ctx["users"]["engineer"]
    assert req["phase"]["code"] == "STR"
    attached = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/attachments",
        files={"file": ("spec.pdf", b"%PDF-1.4 dummy", "application/pdf")},
        data={"title": "Rebar spec"})
    assert attached.status_code == 201, attached.text
    submitted = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/submit")
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "pending_approval"
    assert [s["label"] for s in body["approval_steps"]] == [
        "Project manager", "Finance review", "Operations sign-off"]
    # Self-approval, wrong-level approval, generic bypass, RFQ early.
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve",
        json={}).status_code == 403
    _auth(ctx, "finance")
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve",
        json={}).status_code == 403
    _auth(ctx, "proc_mgr")
    generic = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests"
        f"/{req['id']}/approve")
    assert generic.status_code == 409
    rfq_early = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/rfqs", json={
            "purchase_request_id": req["id"], "title": "Early RFQ",
            "supplier_ids": [ctx["supplier"]]})
    assert rfq_early.status_code == 409
    # Inbox shows it to PM only.
    _auth(ctx, "pm")
    inbox = ctx["client"].get(
        f"/procurement/companies/{ctx['company_a']}"
        "/project-material-approvals/pending")
    assert [row["request"]["id"] for row in inbox.json()] == [req["id"]]
    # Walk the levels.
    approved1 = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve",
        json={"comment": "Quantities verified"})
    assert approved1.json()["current_approval_level"] == 2
    _auth(ctx, "finance")
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve",
        json={}).json()["current_approval_level"] == 3
    _auth(ctx, "ops")
    final = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve", json={})
    assert final.status_code == 200, final.text
    final = final.json()
    assert final["status"] == "approved"
    assert final["transferred_at"] is not None
    assert final["procurement"]["purchase_request_id"] == req["id"]
    assert final["attachments"][0]["original_filename"] == "spec.pdf"
    # Duplicate transfer / approval: same row, no duplicate PR.
    again = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/transfer")
    assert again.status_code == 200
    assert again.json()["id"] == req["id"]
    assert again.json()["transferred_at"] == final["transferred_at"]
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve",
        json={}).status_code == 200
    with ctx["session_factory"]() as db:
        rows = db.scalars(select(PurchaseRequest).where(
            PurchaseRequest.company_id == ctx["company_a"])).all()
        assert len(rows) == 1
        types = db.scalars(select(Notification.type).where(
            Notification.company_id == ctx["company_a"])).all()
        assert "project_material_approval" in types
        assert "project_material_transferred" in types
        audits = db.scalars(select(AuditEvent.action).where(
            AuditEvent.company_id == ctx["company_a"],
            AuditEvent.module == "projects")).all()
        assert "material_request_transferred_to_procurement" in audits
    # Procurement view: same id/number/lines, project filter works.
    _auth(ctx, "proc_mgr")
    listed = ctx["client"].get(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests",
        params={"project_id": project["id"],
                "source_type": "project_material"})
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == req["id"]
    rebar_line = next(item for item in listed.json()[0]["items"] if item["item_description"] == "Rebar 16mm")
    assert rebar_line["specification"] == "BS4449"
    # History preserved end to end.
    _auth(ctx, "engineer")
    history = ctx["client"].get(
        f"{_mr(ctx, project['id'])}/{req['id']}/history")
    events = [row["event_type"] for row in history.json()]
    assert events == ["created", "attachment_added", "submitted",
                      "level_approved", "level_approved", "approved",
                      "transferred_to_procurement"]


def test_revision_reject_resubmit_and_cancel(ctx):
    project = _active_project(ctx)
    _auth(ctx, "engineer")
    req = ctx["client"].post(
        _mr(ctx, project["id"]),
        json=_payload(ctx, project, submit=True)).json()
    # No policy: manager only.
    assert len(req["approval_steps"]) == 1
    _auth(ctx, "pm")
    revised = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/request-revision",
        json={"reason": "Reduce rebar quantity"})
    assert revised.json()["status"] == "revision_requested"
    _auth(ctx, "engineer")
    edited = ctx["client"].patch(
        f"{_mr(ctx, project['id'])}/{req['id']}", json={
            "items": [{"item_description": "Rebar 16mm",
                       "specification": "BS4449", "quantity": "8",
                       "unit": "t", "estimated_unit_price": "2000"}]})
    assert edited.status_code == 200, edited.text
    assert edited.json()["estimated_total"] == "16000.0000"
    resubmitted = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/submit")
    assert resubmitted.json()["approval_round"] == 2
    _auth(ctx, "pm")
    rejected = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/reject",
        json={"reason": "Budget frozen this month"})
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["rejection_reason"] == \
        "Budget frozen this month"
    # Reject without reason is refused (fresh request).
    _auth(ctx, "engineer")
    req2 = ctx["client"].post(
        _mr(ctx, project["id"]),
        json=_payload(ctx, project, submit=True)).json()
    _auth(ctx, "pm")
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req2['id']}/reject",
        json={}).status_code == 422
    _auth(ctx, "engineer")
    cancelled = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req2['id']}/cancel",
        json={"reason": "No longer needed"})
    assert cancelled.json()["status"] == "cancelled"
    assert ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req2['id']}/submit"
    ).status_code == 409


def test_validation_assignment_status_and_cross_tenant(ctx):
    project = _active_project(ctx)
    # Unassigned engineer cannot create (404 scoped) nor be named.
    _auth(ctx, "engineer2")
    assert ctx["client"].post(
        _mr(ctx, project["id"]),
        json=_payload(ctx, project)).status_code == 404
    _auth(ctx, "admin")
    assert ctx["client"].post(
        _mr(ctx, project["id"]), json=_payload(
            ctx, project,
            engineer_membership_id=ctx["members"]["engineer2"])
    ).status_code == 422
    # Cross-tenant supplier / phase / engineer are refused.
    _auth(ctx, "engineer")
    assert ctx["client"].post(
        _mr(ctx, project["id"]), json=_payload(
            ctx, project, preferred_supplier_id=ctx["supplier_b"])
    ).status_code == 422
    assert ctx["client"].post(
        _mr(ctx, project["id"]), json=_payload(
            ctx, project, project_phase_id="0" * 36)
    ).status_code == 422
    # Other company's engineer sees nothing.
    _auth(ctx, "engineer_b")
    assert ctx["client"].get(
        f"{_projects(ctx)}/{project['id']}/material-requests"
    ).status_code in (403, 404)
    # Draft project: no material requests.
    _auth(ctx, "admin")
    draft = ctx["client"].post(_projects(ctx), json={
        "project_code": "P-DRAFT", "name": "Draft",
        "manager_user_id": ctx["users"]["pm"]}).json()
    assert ctx["client"].post(
        _mr(ctx, draft["id"]), json=_payload(
            ctx, project, project_phase_id=None,
            engineer_membership_id=ctx["members"]["pm"],
            items=[{"item_description": "Cement", "quantity": "1",
                    "unit": "bag", "estimated_unit_price": "10"}])
    ).status_code == 422
    # Generic PR against a project by requester = bypass, refused.
    _auth(ctx, "requester")
    assert ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests",
        json={"project_id": project["id"], "items": [{
            "item_description": "Cement", "quantity": "1",
            "unit": "bag"}]}).status_code == 422
    # Policy: read-only approver role and cross-tenant member refused;
    # non-admin cannot configure.
    _auth(ctx, "admin")
    bad = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        "/project-material-approval-policies", json={
            "name": "Bad", "levels": [
                {"approver_role": "internal_auditor"}]})
    assert bad.status_code == 422
    bad2 = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        "/project-material-approval-policies", json={
            "name": "Bad2", "levels": [{
                "approver_membership_id": ctx["members"]["engineer_b"]}]})
    assert bad2.status_code == 422
    _auth(ctx, "engineer")
    assert ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        "/project-material-approval-policies",
        json={"name": "Nope", "levels": []}).status_code == 403
    # Over-budget without policy adds a GM level.
    small = _active_project(ctx, code="P-SMALL", budget="1000")
    _auth(ctx, "engineer")
    req = ctx["client"].post(
        _mr(ctx, small["id"]),
        json=_payload(ctx, small, submit=True))
    assert req.status_code == 201, req.text
    labels = [s["label"] for s in req.json()["approval_steps"]]
    assert any("over approved budget" in label for label in labels)
    assert req.json()["budget"]["over_budget"] is True


def _approved_request(ctx, project):
    _auth(ctx, "engineer")
    req = ctx["client"].post(
        _mr(ctx, project["id"]),
        json=_payload(ctx, project, submit=True)).json()
    _auth(ctx, "pm")
    done = ctx["client"].post(
        f"{_mr(ctx, project['id'])}/{req['id']}/approve", json={})
    assert done.json()["status"] == "approved", done.text
    return req


def test_traceability_chain_rfq_award_po_receipt_invoice(ctx):
    project = _active_project(ctx)
    req = _approved_request(ctx, project)
    company = ctx["company_a"]
    _auth(ctx, "proc_user")
    # RFQ project cannot be reassigned; inherited otherwise.
    other = _active_project(ctx, code="P-OTHER")
    _auth(ctx, "proc_user")
    mismatch = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs", json={
            "purchase_request_id": req["id"], "title": "Rebar RFQ",
            "project_id": other["id"],
            "supplier_ids": [ctx["supplier"]]})
    assert mismatch.status_code == 422
    rfq = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs", json={
            "purchase_request_id": req["id"], "title": "Rebar RFQ",
            "supplier_ids": [ctx["supplier"]]})
    assert rfq.status_code == 201, rfq.text
    rfq = rfq.json()
    assert rfq["project_id"] == project["id"]
    assert rfq["project_code"] == "P-1"
    assert rfq["delivery_location"] == "Tower One site gate 2"
    rebar_item = next(i for i in rfq["items"]
                      if i["item_description"] == "Rebar 16mm")
    wire_item = next(i for i in rfq["items"]
                     if i["item_description"] == "Binding wire")
    assert rebar_item["project_phase_id"] == project["phase"]["id"]
    listed = ctx["client"].get(
        f"/procurement/companies/{company}/rfqs",
        params={"project_id": project["id"]})
    assert [row["id"] for row in listed.json()] == [rfq["id"]]
    assert ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}/issue"
    ).status_code == 200
    invitation = rfq["suppliers"][0]
    quotation = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/suppliers/{invitation['id']}/quotation", json={
            "quotation_number": "Q-1", "currency": "AED",
            "items": [
                {"rfq_item_id": rebar_item["id"],
                 "quantity": "10", "unit": "t", "unit_price": "1900"},
                {"rfq_item_id": wire_item["id"],
                 "quantity": "5", "unit": "roll",
                 "unit_price": "90"}]})
    assert quotation.status_code == 201, quotation.text
    quotation = quotation.json()
    assert quotation["project_id"] == project["id"]
    assert ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}/close"
    ).status_code == 200
    award = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        "/award-decisions", json={
            "quotation_id": quotation["id"],
            "selection_reason": "Lowest compliant price and delivery"})
    assert award.status_code == 201, award.text
    award = award.json()
    assert award["project_id"] == project["id"]
    _auth(ctx, "proc_mgr")
    assert ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/award-decisions/{award['id']}/approve",
        json={"comment": "Approved"}).status_code == 200
    # PO project override to another project is refused.
    bad_po = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/awards/{award['id']}/purchase-order",
        json={"project_id": other["id"]})
    assert bad_po.status_code == 422
    po = ctx["client"].post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/awards/{award['id']}/purchase-order", json={})
    assert po.status_code == 201, po.text
    po = po.json()
    assert po["project_id"] == project["id"]
    assert po["project_code"] == "P-1"
    assert po["purchase_request_id"] == req["id"]
    assert po["purchase_request_number"] == req["request_number"]
    filtered = ctx["client"].get(
        f"/procurement/companies/{company}/purchase-orders",
        params={"project_id": project["id"]})
    assert [row["id"] for row in filtered.json()] == [po["id"]]
    # Amendment cannot clear provenance project.
    amend = ctx["client"].post(
        f"/procurement/companies/{company}/purchase-orders"
        f"/{po['id']}/amend",
        json={"reason": "try clear", "clear_project": True})
    assert amend.status_code == 409
    assert ctx["client"].post(
        f"/procurement/companies/{company}/purchase-orders"
        f"/{po['id']}/issue",
        json={"comment": "Issue to supplier"}).status_code == 200
    # Goods receipt inherits project.
    _auth(ctx, "warehouse")
    receipt = ctx["client"].post(
        f"/procurement/companies/{company}/inventory/receipts", json={
            "warehouse_id": ctx["warehouse"],
            "purchase_order_id": po["id"],
            "purchase_order_type": "rfq", "receipt_number": "GRN-1",
            "lines": [{"purchase_order_item_id": next(
                i["id"] for i in po["items"]
                if i["item_description"] == "Rebar 16mm"),
                       "quantity": "10"}]})
    assert receipt.status_code == 201, receipt.text
    assert receipt.json()["project_id"] == project["id"]
    receipts = ctx["client"].get(
        f"/procurement/companies/{company}/inventory/receipts",
        params={"project_id": project["id"]})
    assert len(receipts.json()) == 1
    # Supplier invoice: project mismatch refused, inherited otherwise.
    _auth(ctx, "accounts")
    invoice_form = {
        "invoice_number": "INV-1", "supplier_id": ctx["supplier"],
        "currency": "AED", "subtotal": "19450", "tax_amount": "0",
        "total_amount": "19450", "purchase_order_id": po["id"],
        "purchase_order_type": "award"}
    bad_invoice = ctx["client"].post(
        f"/procurement/companies/{company}/accounts",
        data={**invoice_form, "project_id": other["id"]},
        files={"file": ("inv.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert bad_invoice.status_code == 422, bad_invoice.text
    invoice = ctx["client"].post(
        f"/procurement/companies/{company}/accounts",
        data=invoice_form,
        files={"file": ("inv.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()
    assert invoice["project_id"] == project["id"]
    # Seed a posted supplier-invoice journal as posting would create
    # (project-tagged lines) to verify the accounting leg of trace.
    with ctx["session_factory"]() as db:
        period = FiscalPeriod(
            company_id=company, name="2027-01",
            start_date=date(2027, 1, 1), end_date=date(2027, 1, 31),
            status="open")
        account = LedgerAccount(
            company_id=company, code="5100", name="Materials",
            account_type="expense", normal_balance="debit",
            is_active=True)
        db.add_all([period, account])
        db.flush()
        entry = JournalEntry(
            company_id=company, period_id=period.id,
            entry_number="JE-1", entry_date=date(2027, 1, 10),
            description="Supplier invoice INV-1", currency="AED",
            base_currency="AED", exchange_rate=Decimal("1"),
            status="posted", reference_type="supplier_invoice",
            reference_id=invoice["id"], idempotency_key="test-je-1",
            request_hash="0" * 64,
            created_by=ctx["users"]["accounts"])
        db.add(entry)
        db.flush()
        db.add(JournalLine(
            company_id=company, entry_id=entry.id,
            account_id=account.id, project_id=project["id"],
            description="Materials", debit=Decimal("19450"),
            credit=Decimal("0"), base_debit=Decimal("19450"),
            base_credit=Decimal("0")))
        db.commit()
    # Full chain from the material request; engineer amounts redacted.
    _auth(ctx, "finance")
    trace = ctx["client"].get(
        f"{_mr(ctx, project['id'])}/{req['id']}/traceability")
    assert trace.status_code == 200, trace.text
    trace = trace.json()
    assert trace["amounts_visible"] is True
    assert trace["rfqs"][0]["id"] == rfq["id"]
    assert trace["quotations"][0]["id"] == quotation["id"]
    assert trace["awards"][0]["project_id"] == project["id"]
    assert trace["purchase_orders"][0]["id"] == po["id"]
    assert trace["goods_receipts"][0]["project_id"] == project["id"]
    assert trace["supplier_invoices"][0]["id"] == invoice["id"]
    assert trace["journal_entries"][0]["lines"][0]["project_id"] == \
        project["id"]
    _auth(ctx, "engineer")
    redacted = ctx["client"].get(
        f"{_mr(ctx, project['id'])}/{req['id']}/traceability").json()
    assert redacted["amounts_visible"] is False
    assert redacted["purchase_orders"][0]["total_amount"] is None
    assert redacted["purchase_orders"][0]["po_number"] == po["po_number"]


def test_manual_po_from_approved_request_keeps_provenance(ctx):
    project = _active_project(ctx)
    req = _approved_request(ctx, project)
    company = ctx["company_a"]
    _auth(ctx, "proc_user")
    po = ctx["client"].post(
        f"/procurement/companies/{company}/manual-purchase-orders",
        json={
            "supplier_id": ctx["supplier"], "currency": "AED",
            "source_purchase_request_id": req["id"],
            "items": [{"item_description": "Rebar 16mm",
                       "quantity": "10", "unit": "t",
                       "unit_price": "1950"}]})
    assert po.status_code == 201, po.text
    po = po.json()
    assert po["project_id"] == project["id"]
    assert po["project_code"] == "P-1"
    assert po["source_purchase_request_id"] == req["id"]
    detail = ctx["client"].get(
        f"/procurement/companies/{company}/manual-purchase-orders"
        f"/{po['id']}")
    assert detail.status_code == 200
    listed = ctx["client"].get(
        f"/procurement/companies/{company}/manual-purchase-orders",
        params={"project_id": project["id"]})
    assert [row["id"] for row in listed.json()] == [po["id"]]
    # Unapproved source request cannot spawn a manual PO.
    _auth(ctx, "engineer")
    draft = ctx["client"].post(
        _mr(ctx, project["id"]), json=_payload(ctx, project)).json()
    _auth(ctx, "proc_user")
    assert ctx["client"].post(
        f"/procurement/companies/{company}/manual-purchase-orders",
        json={
            "supplier_id": ctx["supplier"], "currency": "AED",
            "source_purchase_request_id": draft["id"],
            "items": [{"item_description": "Rebar", "quantity": "1",
                       "unit": "t", "unit_price": "10"}]}
    ).status_code == 409


def test_migration_and_diagnostics_shape():
    root = pathlib.Path(__file__).parents[1]
    path = (root / "migrations" / "versions"
            / "pm20261215b_project_material_requests.py")
    spec = importlib.util.spec_from_file_location("pmr_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "pm20261215b"
    assert module.down_revision == "pm20261215a"
    assert tuple(module.NEW_TABLES) == PMR_TABLES
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    for name in PMR_TABLES + ("purchase_request_items",):
        table = Base.metadata.tables[name]
        assert "company_id" in table.c
        assert any(
            len(con.columns) > 1
            for con in table.constraints
            if con.__class__.__name__ == "ForeignKeyConstraint"), name
    diagnostics = (root / "docs" / "staging-operator-diagnostics.sql") \
        .read_text()
    for name in PMR_TABLES + ("purchase_request_items",):
        assert diagnostics.count(f"('{name}')") == 5, name
    assert "expect 200 ENABLED_FORCED" in diagnostics
    assert "pm20261215c" in diagnostics
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    assert ScriptDirectory.from_config(config).get_heads() == [
        "roles20261216a"]
