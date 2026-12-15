"""Spec 25 acceptance E2E (permanent): one construction project from
creation to paid supplier invoice, through the real APIs only.

Admin creates project -> manager + engineers assigned -> engineer
real login, scoped open -> multi-line material request -> multi-level
approval -> automatic procurement transfer -> RFQ -> two quotations
-> comparison/award -> PO with project reference -> goods receipt
-> inventory -> issue to project -> supplier invoice + accounting
journal -> estimated/committed/actual/paid kept separate on the
dashboard/financials -> remaining budget + variance -> unauthorized
user denied -> other company denied -> existing-module regression
subset (generic PR, manual PO without project). Dummy data only;
no external delivery (RFQ senders are stubbed).
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.general_ledger_models import (
    FiscalPeriod, LedgerAccount,
)
from app.procurement.inventory_models import (
    InventoryBin, InventoryItem, InventoryWarehouse,
)
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier,
)
from app.security import create_access_token, hash_password

PASSWORD = "Dummy-Pass-123!"


@pytest.fixture(autouse=True)
def mock_rfq_delivery(monkeypatch):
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
    factory = sessionmaker(bind=engine, autoflush=False,
                           expire_on_commit=False)
    people = {
        "admin": ("a", "company_admin"),
        "gm": ("a", "general_manager"),
        "pm": ("a", "project_manager"),
        "engineer": ("a", "project_engineer"),
        "site_engineer": ("a", "project_engineer"),
        "outsider": ("a", "project_engineer"),
        "hr": ("a", "hr_manager"),
        "finance": ("a", "finance_manager"),
        "proc_mgr": ("a", "procurement_manager"),
        "proc_user": ("a", "procurement_user"),
        "warehouse": ("a", "warehouse_manager"),
        "accounts": ("a", "accounts_manager"),
        "clerk": ("a", "accounts_clerk"),
        "admin_b": ("b", "company_admin"),
        "engineer_b": ("b", "project_engineer"),
    }
    hashed = hash_password(PASSWORD)
    with factory() as db:
        companies = {"a": Company(name="Alpha Construction",
                                  country="AE", currency="AED"),
                     "b": Company(name="Beta", country="AE",
                                  currency="AED")}
        db.add_all(companies.values())
        db.flush()
        users, members, tokens = {}, {}, {}
        for name, (key, role) in people.items():
            user = User(email=f"{name}@example.com",
                        email_verified=True, full_name=name,
                        hashed_password=hashed, role="client")
            db.add(user)
            db.flush()
            member = CompanyMembership(
                company_id=companies[key].id, user_id=user.id,
                role=role, is_active=True)
            db.add(member)
            db.flush()
            users[name], members[name] = user.id, member.id
            tokens[name] = create_access_token(
                str(user.id), mfa_verified=True)
        a = companies["a"].id
        suppliers = [
            ProcurementSupplier(
                company_id=a, supplier_code="SUP-1",
                name="Steel Supplier", email="s1@example.com",
                is_active=True),
            ProcurementSupplier(
                company_id=a, supplier_code="SUP-2",
                name="Metal Trading", email="s2@example.com",
                is_active=True),
        ]
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Site Store",
            is_active=True, created_by=users["admin"])
        items = [
            InventoryItem(company_id=a, sku="REBAR-16",
                          name="Rebar 16mm", unit="t",
                          category="material", is_active=True,
                          created_by=users["admin"]),
            InventoryItem(company_id=a, sku="WIRE-1",
                          name="Binding wire", unit="roll",
                          category="material", is_active=True,
                          created_by=users["admin"]),
        ]
        today = date.today()
        period = FiscalPeriod(
            company_id=a, name="FY",
            start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=60), status="open")
        expense = LedgerAccount(
            company_id=a, code="5100", name="Project materials",
            account_type="expense", normal_balance="debit",
            is_active=True)
        payable = LedgerAccount(
            company_id=a, code="2000", name="Trade payables",
            account_type="liability", normal_balance="credit",
            system_key="accounts_payable", is_active=True)
        db.add_all(suppliers + [warehouse, period, expense, payable]
                   + items)
        db.flush()
        bin_record = InventoryBin(
            company_id=a, warehouse_id=warehouse.id, bin_code="MAIN",
            name="Main", is_default=True, is_active=True,
            created_by=users["admin"])
        db.add(bin_record)
        db.commit()
        data = {"company_a": a, "company_b": companies["b"].id,
                "users": users, "members": members, "tokens": tokens,
                "suppliers": [s.id for s in suppliers],
                "warehouse": warehouse.id, "bin": bin_record.id,
                "items": [i.id for i in items], "period": period.id,
                "expense_account": expense.id,
                "payable_account": payable.id}

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def test_spec25_construction_acceptance_e2e(ctx):
    client = ctx["client"]
    company = ctx["company_a"]
    projects = f"/procurement/companies/{company}/projects"

    # 1. Admin creates the construction project.
    _auth(ctx, "admin")
    created = client.post(projects, json={
        "project_code": "TOWER-1", "name": "Tower One",
        "project_type": "construction", "category": "residential",
        "client_name": "Client LLC", "location": "Dubai",
        "contract_value": "150000", "approved_budget": "100000",
        "currency": "AED", "manager_user_id": ctx["users"]["pm"]})
    assert created.status_code == 201, created.text
    project = created.json()
    pid = project["id"]
    assert project["status"] == "draft"
    # A second project the engineer is NOT assigned to (scoping).
    other = client.post(projects, json={
        "project_code": "TOWER-2", "name": "Tower Two",
        "approved_budget": "50000", "currency": "AED",
        "manager_user_id": ctx["users"]["pm"]}).json()

    # 2. Manager + engineers assigned; phase; lifecycle to active.
    for who, role in (("engineer", "engineer"),
                      ("site_engineer", "site_engineer")):
        assigned = client.post(f"{projects}/{pid}/team", json={
            "membership_id": ctx["members"][who],
            "role_on_project": role, "allocation_percent": "60"})
        assert assigned.status_code == 201, assigned.text
    phase = client.post(f"{projects}/{pid}/phases", json={
        "code": "STR", "name": "Structure",
        "budget_amount": "40000", "weight_percent": "50"})
    assert phase.status_code == 201, phase.text
    phase = phase.json()
    for who, to in (("pm", "pending"), ("gm", "approved"),
                    ("pm", "active")):
        _auth(ctx, who)
        resp = client.post(f"{projects}/{pid}/transition",
                           json={"to_status": to})
        assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "active"

    # Estimated cost by category (separate stage, total 70000).
    _auth(ctx, "finance")
    estimates = client.put(f"{projects}/{pid}/estimates", json={
        "lines": [
            {"category": "material", "amount": "30000"},
            {"category": "labor", "amount": "20000"},
            {"category": "subcontract", "amount": "10000"},
            {"category": "equipment", "amount": "5000"},
            {"category": "other", "amount": "5000"}]})
    assert estimates.status_code == 200, estimates.text
    assert estimates.json()["total"] == "70000.0000"

    # 3. Engineer real login; scoped list/open; no financials.
    login = client.post("/auth/login", data={
        "username": "engineer@example.com", "password": PASSWORD})
    assert login.status_code == 200, login.text
    assert "access_token" in login.json(), login.json()
    client.headers.update(
        {"Authorization": "Bearer " + login.json()["access_token"]})
    listed = client.get(projects)
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    rows = rows["projects"] if isinstance(rows, dict) else rows
    assert [row["id"] for row in rows] == [pid]
    opened = client.get(f"{projects}/{pid}")
    assert opened.status_code == 200, opened.text
    assert opened.json()["financials_restricted"] is True
    assert client.get(f"{projects}/{other['id']}").status_code == 404
    assert client.get(
        f"{projects}/{pid}/financials").status_code == 403

    # Approval policy: above 10000 needs finance after the PM.
    _auth(ctx, "admin")
    policy = client.post(
        f"/procurement/companies/{company}"
        "/project-material-approval-policies", json={
            "name": "Standard", "min_amount": "10000",
            "levels": [{"label": "Finance review",
                        "approver_role": "finance_manager"}]})
    assert policy.status_code == 201, policy.text

    # 4. Engineer multi-line material request (total 20500).
    _auth(ctx, "engineer")
    mr = client.post(f"{projects}/{pid}/material-requests", json={
        "description": "Rebar for slab", "department": "Construction",
        "project_phase_id": phase["id"], "priority": "high",
        "required_date": "2027-01-15T00:00:00Z",
        "delivery_location": "Tower One site gate 2",
        "justification": "Slab pour scheduled; stock exhausted",
        "preferred_supplier_id": ctx["suppliers"][0],
        "submit": True,
        "items": [
            {"item_description": "Rebar 16mm",
             "specification": "BS4449", "quantity": "10", "unit": "t",
             "estimated_unit_price": "2000",
             "project_phase_id": phase["id"]},
            {"item_description": "Binding wire", "quantity": "5",
             "unit": "roll", "estimated_unit_price": "100"}]})
    assert mr.status_code == 201, mr.text
    mr = mr.json()
    assert mr["status"] == "pending_approval"
    assert mr["estimated_total"] == "20500.0000"
    assert [s["label"] for s in mr["approval_steps"]] == [
        "Project manager", "Finance review"]

    # 5. Approval (PM then finance) -> 6. automatic procurement
    # transfer of the SAME purchase-request row.
    _auth(ctx, "pm")
    step1 = client.post(
        f"{projects}/{pid}/material-requests/{mr['id']}/approve",
        json={"comment": "Quantities verified"})
    assert step1.status_code == 200, step1.text
    _auth(ctx, "finance")
    final = client.post(
        f"{projects}/{pid}/material-requests/{mr['id']}/approve",
        json={})
    assert final.status_code == 200, final.text
    final = final.json()
    assert final["status"] == "approved"
    assert final["transferred_at"] is not None
    assert final["procurement"]["purchase_request_id"] == mr["id"]

    # 7. RFQ to two suppliers, project inherited.
    _auth(ctx, "proc_user")
    rfq = client.post(f"/procurement/companies/{company}/rfqs", json={
        "purchase_request_id": mr["id"], "title": "Rebar RFQ",
        "supplier_ids": ctx["suppliers"]})
    assert rfq.status_code == 201, rfq.text
    rfq = rfq.json()
    assert rfq["project_id"] == pid
    assert rfq["project_code"] == "TOWER-1"
    assert client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}/issue"
    ).status_code == 200
    rebar = next(i for i in rfq["items"]
                 if i["item_description"] == "Rebar 16mm")
    wire = next(i for i in rfq["items"]
                if i["item_description"] == "Binding wire")
    invitations = {inv["supplier_id"]: inv
                   for inv in rfq["suppliers"]}

    # 8. Two quotations (19450 vs 21475).
    quotations = {}
    for supplier_id, number, prices in (
            (ctx["suppliers"][0], "Q-1", ("1900", "90")),
            (ctx["suppliers"][1], "Q-2", ("2100", "95"))):
        quote = client.post(
            f"/procurement/companies/{company}/rfqs/{rfq['id']}"
            f"/suppliers/{invitations[supplier_id]['id']}/quotation",
            json={"quotation_number": number, "currency": "AED",
                  "delivery_days": 7,
                  "items": [
                      {"rfq_item_id": rebar["id"], "quantity": "10",
                       "unit": "t", "unit_price": prices[0]},
                      {"rfq_item_id": wire["id"], "quantity": "5",
                       "unit": "roll", "unit_price": prices[1]}]})
        assert quote.status_code == 201, quote.text
        quotations[supplier_id] = quote.json()
        assert quote.json()["project_id"] == pid

    # 9. Comparison recommends the cheaper compliant quotation.
    comparison = client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        "/quotations/compare", json={
            "assessments": [
                {"quotation_id": q["id"],
                 "payment_terms_score": "80",
                 "delivery_terms_score": "80"}
                for q in quotations.values()]})
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["recommendation"]["quotation_id"] == \
        quotations[ctx["suppliers"][0]]["id"]

    # 10. Award + approval.
    assert client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}/close"
    ).status_code == 200
    award = client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        "/award-decisions", json={
            "quotation_id": quotations[ctx["suppliers"][0]]["id"],
            "selection_reason": "Lowest compliant price and delivery"})
    assert award.status_code == 201, award.text
    award = award.json()
    assert award["project_id"] == pid
    _auth(ctx, "proc_mgr")
    assert client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/award-decisions/{award['id']}/approve",
        json={"comment": "Approved"}).status_code == 200

    # 11. PO carries the project + source request reference.
    po = client.post(
        f"/procurement/companies/{company}/rfqs/{rfq['id']}"
        f"/awards/{award['id']}/purchase-order", json={})
    assert po.status_code == 201, po.text
    po = po.json()
    assert po["project_id"] == pid
    assert po["project_code"] == "TOWER-1"
    assert po["purchase_request_id"] == mr["id"]
    assert client.post(
        f"/procurement/companies/{company}/purchase-orders"
        f"/{po['id']}/issue",
        json={"comment": "Issue to supplier"}).status_code == 200
    po_items = {i["item_description"]: i for i in po["items"]}

    # 12. Goods receipt into inventory (both lines, stocked).
    _auth(ctx, "warehouse")
    receipt = client.post(
        f"/procurement/companies/{company}/inventory/receipts", json={
            "warehouse_id": ctx["warehouse"],
            "purchase_order_id": po["id"],
            "purchase_order_type": "rfq", "receipt_number": "GRN-1",
            "lines": [
                {"purchase_order_item_id":
                 po_items["Rebar 16mm"]["id"],
                 "item_id": ctx["items"][0], "bin_id": ctx["bin"],
                 "quantity": "10"},
                {"purchase_order_item_id":
                 po_items["Binding wire"]["id"],
                 "item_id": ctx["items"][1], "bin_id": ctx["bin"],
                 "quantity": "5"}]})
    assert receipt.status_code == 201, receipt.text
    assert receipt.json()["project_id"] == pid
    # Finance posts the receipt valuation (GRNI) draft journals so
    # the supplier invoice can clear GRNI without double counting.
    _auth(ctx, "finance")
    for item_id in ctx["items"]:
        txs = client.get(
            f"/procurement/companies/{company}/inventory/valuation"
            f"/{item_id}/transactions")
        assert txs.status_code == 200, txs.text
        for tx in txs.json():
            if tx["movement_type"] == "receipt" \
                    and tx["journal_entry_id"]:
                posted_tx = client.post(
                    f"/procurement/companies/{company}/ledger/entries"
                    f"/{tx['journal_entry_id']}/post")
                assert posted_tx.status_code == 200, posted_tx.text
    _auth(ctx, "warehouse")

    # 13. Issue 4t of rebar to the project (physical consumption of
    # already-invoiced material: not charged to actual twice).
    issue = client.post(f"{projects}/{pid}/materials/issue", json={
        "warehouse_id": ctx["warehouse"], "item_id": ctx["items"][0],
        "quantity": "4", "phase_id": phase["id"],
        "counts_toward_actual": False})
    assert issue.status_code == 201, issue.text
    assert issue.json()["balance_after"] == "6.0000"
    materials = client.get(f"{projects}/{pid}/materials")
    assert materials.status_code == 200, materials.text
    rebar_row = next(
        row for row in materials.json()["items"]
        if row["item_id"] == ctx["items"][0])
    assert rebar_row["received_quantity"] == "10.0000"
    assert rebar_row["issued_quantity"] == "4.0000"

    # 14. Supplier invoice (19450) + approval + accounting journal
    # posted with project-tagged lines + partial payment 10000.
    _auth(ctx, "clerk")
    invoice = client.post(
        f"/procurement/companies/{company}/accounts",
        data={"invoice_number": "INV-1",
              "supplier_id": ctx["suppliers"][0], "currency": "AED",
              "subtotal": "19450", "tax_amount": "0",
              "total_amount": "19450",
              "purchase_order_id": po["id"],
              "purchase_order_type": "award",
              "invoice_date": f"{date.today().isoformat()}T00:00:00"},
        files={"file": ("inv.pdf", b"%PDF-1.4 x",
                        "application/pdf")})
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()
    assert invoice["project_id"] == pid
    lines = client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/lines", json={"lines": [
            {"purchase_order_item_id": po_items["Rebar 16mm"]["id"],
             "quantity": "10", "unit": "t", "unit_price": "1900"},
            {"purchase_order_item_id": po_items["Binding wire"]["id"],
             "quantity": "5", "unit": "roll", "unit_price": "90"}]})
    assert lines.status_code == 201, lines.text
    invoice_lines = lines.json()["lines"]
    assert client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/submit-for-approval").status_code == 200
    _auth(ctx, "accounts")
    approved = client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/approve",
        json={"note": "PO + receipt matched"})
    assert approved.status_code == 200, approved.text
    prepared = client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/prepare-ledger-posting", json={
            "period_id": ctx["period"],
            "payable_account_id": ctx["payable_account"],
            "allocations": [
                {"invoice_line_id": invoice_lines[0]["id"],
                 "account_id": ctx["expense_account"],
                 "amount": "19000"},
                {"invoice_line_id": invoice_lines[1]["id"],
                 "account_id": ctx["expense_account"],
                 "amount": "450"}]})
    assert prepared.status_code == 201, prepared.text
    journal_id = prepared.json()["id"]
    _auth(ctx, "finance")
    posted = client.post(
        f"/procurement/companies/{company}/ledger/entries"
        f"/{journal_id}/post")
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "posted"
    _auth(ctx, "accounts")
    schedule = client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/installments", json={"installments": [{
            "amount": "19450",
            "due_date": str(date.today() + timedelta(days=30))}]})
    assert schedule.status_code == 201, schedule.text
    installment = schedule.json()[0] \
        if isinstance(schedule.json(), list) \
        else schedule.json()["installments"][0]
    payment = client.post(
        f"/procurement/companies/{company}/accounts"
        f"/{invoice['id']}/installments/{installment['id']}/payments",
        json={"amount": "10000",
              "external_payment_reference": "PAY-E2E-1",
              "payment_date": str(date.today())})
    assert payment.status_code == 201, payment.text

    # Traceability: the whole chain from the material request.
    _auth(ctx, "finance")
    trace = client.get(
        f"{projects}/{pid}/material-requests/{mr['id']}"
        "/traceability")
    assert trace.status_code == 200, trace.text
    trace = trace.json()
    assert trace["rfqs"][0]["id"] == rfq["id"]
    assert len(trace["quotations"]) == 2
    assert trace["awards"][0]["id"] == award["id"]
    assert trace["purchase_orders"][0]["id"] == po["id"]
    assert trace["goods_receipts"][0]["project_id"] == pid
    assert trace["supplier_invoices"][0]["id"] == invoice["id"]
    assert trace["payments"], trace
    journal_lines = trace["journal_entries"][0]["lines"]
    assert any(line["project_id"] == pid for line in journal_lines)

    # 15/16. Cost stages separate (never added together), remaining
    # budget and variance. Receipt + unflagged issue are physical
    # stages only; actual is the approved invoice value (the
    # posted journal clears GRNI, so no GL expense line replaces
    # the AP-invoiced component).
    fin = client.get(f"{projects}/{pid}/financials")
    assert fin.status_code == 200, fin.text
    fin = fin.json()
    costs = fin["costs"]
    assert costs["estimated_total"] == "70000.0000"
    assert costs["requested"] == "20500.0000"
    assert costs["committed"] == "19450.0000"
    assert costs["received"] == "19450.0000"
    assert costs["invoiced"] == "19450.0000"
    assert costs["actual"] == "19450.0000", costs
    assert costs["actual_source"] == "ap_invoiced"
    assert costs["paid"] == "10000.0000"
    assert costs["committed_remaining"] == "0.0000"
    assert costs["forecast_at_completion"] == "19450.0000"
    assert costs["budget_variance"] == "80550.0000"
    assert fin["budget"]["remaining"] == "80550.0000"
    # Dashboard shows the same separate stages.
    dashboard = client.get(f"{projects}/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    row = next(r for r in dashboard.json()["projects"]
               if r["id"] == pid)
    assert row["estimated_total"] == "70000.0000"
    assert row["committed"] == "19450.0000"
    assert row["actual"] == "19450.0000"
    assert row["paid"] == "10000.0000"
    assert row["remaining_budget"] == "80550.0000"

    # 17. Unauthorized users denied (unassigned engineer, HR).
    _auth(ctx, "outsider")
    assert client.get(f"{projects}/{pid}").status_code == 404
    assert client.get(
        f"{projects}/{pid}/material-requests").status_code == 404
    assert client.get(
        f"{projects}/{pid}/financials").status_code in (403, 404)
    _auth(ctx, "hr")
    assert client.get(projects).status_code == 403
    assert client.get(f"{projects}/{pid}").status_code == 403

    # 18. Other company denied on every project surface.
    for who in ("admin_b", "engineer_b"):
        _auth(ctx, who)
        assert client.get(
            f"{projects}/{pid}").status_code in (403, 404), who
        assert client.get(
            f"{projects}/{pid}/financials").status_code in (403, 404)
        assert client.get(
            f"{projects}/{pid}/material-requests"
        ).status_code in (403, 404)

    # 19/20. Existing-module regression subset: generic purchase
    # request (no project) and manual PO (no project) still work,
    # and neither leaks into the project costs.
    _auth(ctx, "proc_user")
    generic = client.post(
        f"/procurement/companies/{company}/purchase-requests", json={
            "items": [{"item_description": "Office paper",
                       "quantity": "2", "unit": "box",
                       "estimated_unit_price": "50"}]})
    assert generic.status_code == 201, generic.text
    generic = generic.json()
    assert generic.get("project_id") is None
    assert generic["status"] == "submitted"
    _auth(ctx, "proc_mgr")
    assert client.post(
        f"/procurement/companies/{company}/purchase-requests"
        f"/{generic['id']}/approve").status_code == 200
    manual = client.post(
        f"/procurement/companies/{company}/manual-purchase-orders",
        json={"supplier_id": ctx["suppliers"][0], "currency": "AED",
              "items": [{"item_description": "Office paper",
                         "quantity": "2", "unit": "box",
                         "unit_price": "50"}]})
    assert manual.status_code == 201, manual.text
    assert manual.json().get("project_id") is None
    assert client.post(
        f"/procurement/companies/{company}/manual-purchase-orders"
        f"/{manual.json()['id']}/issue",
        json={"comment": "issue"}).status_code == 200
    _auth(ctx, "finance")
    costs_after = client.get(
        f"{projects}/{pid}/financials").json()["costs"]
    assert costs_after["committed"] == "19450.0000"
    assert costs_after["actual"] == "19450.0000"
