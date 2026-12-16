"""Project Management Batch 3: costs, budgets, materials, expenses,
labour, portfolio/reports. Dummy data only."""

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
from app.enterprise_foundation import Notification
from app.main import app
from app.models import User
from app.procurement.accounts_models import (
    AccountsInstallment, AccountsInstallmentPayment, AccountsInvoice,
)
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, JournalLine, LedgerAccount,
)
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem,
    InventoryValuationBalance, InventoryWarehouse,
    ManualInventoryReceipt, ManualInventoryReceiptLine,
)
from app.procurement.models import (
    Company, CompanyMembership, ProcurementSupplier,
)
from app.security import create_access_token

FINANCE_TABLES = (
    "project_cost_estimates", "project_budget_revisions",
    "project_budget_revision_lines", "project_expenses",
    "project_labor_entries",
)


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
        "finance": ("a", "finance_manager"),
        "ops": ("a", "operations_manager"),
        "pm": ("a", "project_manager"),
        "engineer": ("a", "project_engineer"),
        "proc": ("a", "procurement_manager"),
        "accounts": ("a", "accounts_manager"),
        "warehouse": ("a", "warehouse_manager"),
        "auditor": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha", country="AE", currency="AED"),
            "b": Company(name="Beta", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, members, tokens = {}, {}, {}
        for name, (key, role) in people.items():
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name, hashed_password="<redacted>",
                        role="client")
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
        a = companies["a"].id
        supplier = ProcurementSupplier(
            company_id=a, supplier_code="SUP-1", name="Supplier",
            is_active=True)
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Site Store",
            is_active=True, created_by=users["admin"])
        item = InventoryItem(
            company_id=a, sku="STL-1", name="Steel", unit="t",
            category="material", is_active=True,
            created_by=users["admin"])
        today = date.today()
        period = FiscalPeriod(
            company_id=a, name="FY",
            start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=60), status="open")
        expense_account = LedgerAccount(
            company_id=a, code="6100", name="Site expenses",
            account_type="expense", normal_balance="debit",
            is_active=True)
        payable = LedgerAccount(
            company_id=a, code="2000", name="Trade payables",
            account_type="liability", normal_balance="credit",
            system_key="accounts_payable", is_active=True)
        db.add_all([supplier, warehouse, item, period, expense_account,
                    payable])
        db.flush()
        bin_record = InventoryBin(
            company_id=a, warehouse_id=warehouse.id, bin_code="MAIN",
            name="Main", is_default=True, is_active=True,
            created_by=users["admin"])
        db.add(bin_record)
        db.flush()
        db.add_all([
            InventoryBalance(
                company_id=a, warehouse_id=warehouse.id, item_id=item.id,
                bin_id=bin_record.id, quantity=Decimal(20)),
            InventoryValuationBalance(
                company_id=a, warehouse_id=warehouse.id, item_id=item.id,
                currency="AED", quantity=Decimal(20),
                total_cost=Decimal(2000),
                average_unit_cost=Decimal(100)),
        ])
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "supplier": supplier.id, "warehouse": warehouse.id,
            "item": item.id, "bin": bin_record.id,
            "period": period.id, "expense_account": expense_account.id,
            "users": users, "members": members, "tokens": tokens,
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
    return f"/procurement/companies/{ctx[f'company_{company}']}/projects"


def _project(ctx, code="P-1", budget="10000", who="admin"):
    _auth(ctx, who)
    response = ctx["client"].post(_base(ctx), json={
        "project_code": code, "name": f"Project {code}",
        "status": "active", "contract_value": "20000",
        "approved_budget": budget, "currency": "AED",
        "manager_user_id": ctx["users"]["pm"],
    })
    assert response.status_code == 201, response.text
    return response.json()


def _phase(ctx, project_id, code="PH1", budget="4000"):
    _auth(ctx, "admin")
    response = ctx["client"].post(
        f"{_base(ctx)}/{project_id}/phases", json={
            "code": code, "name": "Structure",
            "budget_amount": budget, "weight_percent": "50"})
    assert response.status_code == 201, response.text
    return response.json()


def _assign_engineer(ctx, project_id):
    _auth(ctx, "admin")
    response = ctx["client"].post(
        f"{_base(ctx)}/{project_id}/team", json={
            "membership_id": ctx["members"]["engineer"],
            "role_on_project": "site_engineer",
            "allocation_percent": "50"})
    assert response.status_code == 201, response.text


def _manual_po(ctx, project_id, quantity="10", price="100",
               category="material"):
    _auth(ctx, "proc")
    response = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        "/manual-purchase-orders", json={
            "supplier_id": ctx["supplier"], "currency": "AED",
            "project_id": project_id,
            "items": [{
                "item_description": "Steel", "category": category,
                "quantity": quantity, "unit": "t",
                "unit_price": price}]})
    assert response.status_code == 201, response.text
    order = response.json()
    issued = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/manual-purchase-orders/{order['id']}/issue",
        json={"comment": "issue"})
    assert issued.status_code == 200, issued.text
    return issued.json()


def _seed_receipt_invoice(ctx, order, project_id, qty="6",
                          total="600", paid="250"):
    with ctx["session_factory"]() as db:
        receipt = ManualInventoryReceipt(
            company_id=ctx["company_a"], warehouse_id=ctx["warehouse"],
            purchase_order_id=order["id"], project_id=project_id,
            receipt_number="GRN-1", status="posted",
            received_by=ctx["users"]["admin"])
        db.add(receipt)
        db.flush()
        db.add(ManualInventoryReceiptLine(
            company_id=ctx["company_a"], receipt_id=receipt.id,
            purchase_order_id=order["id"],
            purchase_order_item_id=order["items"][0]["id"],
            item_id=ctx["item"], quantity=Decimal(qty), unit="t"))
        invoice = AccountsInvoice(
            company_id=ctx["company_a"],
            manual_purchase_order_id=order["id"],
            supplier_id=ctx["supplier"], project_id=project_id,
            invoice_number="INV-1", invoice_date=date.today(),
            currency="AED", subtotal=Decimal(total),
            tax_amount=Decimal(0), total_amount=Decimal(total),
            status="approved", original_filename="inv.pdf",
            content_type="application/pdf", file_size=3,
            file_data=b"pdf", uploaded_by=ctx["users"]["admin"])
        db.add(invoice)
        db.flush()
        installment = AccountsInstallment(
            invoice_id=invoice.id, amount=Decimal(total),
            due_date=date.today() + timedelta(days=30),
            status="planned")
        db.add(installment)
        db.flush()
        if Decimal(paid) > 0:
            db.add(AccountsInstallmentPayment(
                company_id=ctx["company_a"], invoice_id=invoice.id,
                installment_id=installment.id, amount=Decimal(paid),
                currency="AED", payment_date=date.today(),
                external_payment_reference="PAY-1",
                status="recorded_external",
                recorded_by=ctx["users"]["admin"]))
        db.commit()
        return invoice.id


def test_no_double_count_po_receipt_invoice_expense_labor_issue(ctx):
    project = _project(ctx)
    phase = _phase(ctx, project["id"])
    order = _manual_po(ctx, project["id"])  # committed 1000
    invoice_id = _seed_receipt_invoice(ctx, order, project["id"])
    # Approved expense 300 (not on AP) + labour 200 + issue 2t @100
    # charged to actual; issue of invoiced material flagged off.
    _auth(ctx, "pm")
    expense = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses", json={
            "expense_number": "EXP-1", "category": "equipment",
            "phase_id": phase["id"], "expense_date": str(date.today()),
            "description": "Crane rental", "amount": "300",
            "supplier_id": ctx["supplier"]})
    assert expense.status_code == 201, expense.text
    eid = expense.json()["id"]
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/submit"
    ).status_code == 200
    _auth(ctx, "finance")
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/approve",
        json={"expense_account_id": ctx["expense_account"]}
    ).status_code == 200
    _auth(ctx, "pm")
    labor = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/labor-entries", json={
            "membership_id": ctx["members"]["engineer"],
            "phase_id": phase["id"], "work_date": str(date.today()),
            "hours": "10", "hourly_rate": "20"})
    assert labor.status_code == 201, labor.text
    _auth(ctx, "finance")
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/labor-entries/"
        f"{labor.json()['id']}/approve", json={}).status_code == 200
    _auth(ctx, "warehouse")
    issue = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/issue", json={
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "2", "phase_id": phase["id"],
            "counts_toward_actual": True})
    assert issue.status_code == 201, issue.text
    assert issue.json()["total_value"] == "200.0000"
    # Invoiced material issue: physical only, not charged again.
    issue2 = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/issue", json={
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "1", "counts_toward_actual": False})
    assert issue2.status_code == 201, issue2.text

    _auth(ctx, "finance")
    fin = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/financials").json()
    costs = fin["costs"]
    assert costs["committed"] == "1000.0000"
    assert costs["received"] == "600.0000"
    assert costs["invoiced"] == "600.0000"
    assert costs["paid"] == "250.0000"
    # actual = 600 invoiced + 300 expense + 200 labour + 200 issue.
    # Receipt (600) and unflagged issue (100) are NOT added.
    assert costs["actual"] == "1300.0000", costs
    assert costs["actual_source"] == "components"
    assert costs["actual_components"] == {
        "supplier_invoices": "600.0000",
        "project_expenses": "300.0000", "labor": "200.0000",
        "inventory_consumption": "200.0000", "gl_tagged": "0.0000"}
    assert costs["committed_remaining"] == "400.0000"
    assert costs["forecast_at_completion"] == "1700.0000"
    assert costs["outstanding"] == "850.0000"  # 350 AP+300 exp+200 lab
    assert fin["budget"]["remaining"] == "8300.0000"
    assert costs["actual_by_category"]["equipment"] == "300.0000"
    assert costs["actual_by_category"]["labor"] == "200.0000"
    assert costs["actual_by_category"]["material"] == "800.0000"
    assert invoice_id in {
        d["id"] for d in fin["documents"]["ap_invoices"]}


def test_estimates_budget_revision_approval_and_gate(ctx):
    project = _project(ctx, budget="0")
    phase = _phase(ctx, project["id"], budget="0")
    _auth(ctx, "finance")
    estimates = ctx["client"].put(
        f"{_base(ctx)}/{project['id']}/estimates", json={"lines": [
            {"category": "material", "amount": "5000"},
            {"category": "labor", "amount": "2000"},
            {"category": "subcontract", "amount": "2000"},
            {"category": "equipment", "amount": "500"},
            {"category": "other", "amount": "500"}]})
    assert estimates.status_code == 200, estimates.text
    assert estimates.json()["total"] == "10000.0000"
    # Initial budget revision by PM, approved by finance (not self).
    _auth(ctx, "pm")
    revision = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions", json={
            "reason": "Initial approved budget",
            "lines": [
                {"category": "material", "phase_id": phase["id"],
                 "amount": "6000"},
                {"category": "labor", "amount": "4000"}]})
    assert revision.status_code == 201, revision.text
    rid = revision.json()["id"]
    assert revision.json()["revision_type"] == "initial"
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions/{rid}/submit"
    ).status_code == 200
    # PM cannot approve own revision (role + segregation).
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions/{rid}/approve",
        json={}).status_code == 403
    _auth(ctx, "finance")
    approved = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions/{rid}/approve",
        json={"note": "ok"})
    assert approved.status_code == 200, approved.text
    budget = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/budget").json()
    assert budget["approved_budget"] == "10000.0000"
    assert budget["budget_by_category"]["material"] == "6000.0000"
    assert budget["budget_by_phase"][phase["id"]] == "6000.0000"
    # Decrease revision supersedes; history retained.
    _auth(ctx, "pm")
    rev2 = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions", json={
            "reason": "Scope reduction",
            "lines": [{"category": "material", "amount": "5000"},
                      {"category": "labor", "amount": "3000"}]})
    rid2 = rev2.json()["id"]
    assert rev2.json()["revision_type"] == "decrease"
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions/{rid2}/submit")
    _auth(ctx, "gm")
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/budget-revisions/{rid2}/approve",
        json={}).status_code == 200
    budget = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/budget").json()
    assert budget["approved_budget"] == "8000.0000"
    statuses = {r["revision_number"]: r["status"]
                for r in budget["revisions"]}
    assert statuses == {1: "superseded", 2: "approved"}
    # Over-remaining expense approval gate: PM blocked, GM+reason ok.
    _auth(ctx, "pm")
    expense = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses", json={
            "expense_number": "EXP-BIG", "category": "other",
            "expense_date": str(date.today()),
            "description": "Large fee", "amount": "9000"})
    eid = expense.json()["id"]
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/submit")
    _auth(ctx, "ops")
    blocked = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/approve", json={})
    assert blocked.status_code == 422, blocked.text
    _auth(ctx, "gm")
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/approve",
        json={}).status_code == 422  # reason required
    ok = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/approve",
        json={"over_budget_override_reason": "Client variation approved"})
    assert ok.status_code == 200, ok.text
    budget = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/budget").json()
    assert "over_budget_forecast" in budget["alerts"]
    with ctx["session_factory"]() as db:
        alerts = db.scalars(select(Notification).where(
            Notification.company_id == ctx["company_a"],
            Notification.type == "project_budget_alert")).all()
        assert alerts


def test_expense_posting_payment_void_and_ap_link_exclusion(ctx):
    project = _project(ctx)
    order = _manual_po(ctx, project["id"])
    invoice_id = _seed_receipt_invoice(ctx, order, project["id"])
    _auth(ctx, "pm")
    # Expense linked to AP invoice: excluded from actual addition.
    linked = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses", json={
            "expense_number": "EXP-AP", "category": "material",
            "expense_date": str(date.today()),
            "description": "Steel per invoice", "amount": "600",
            "ap_invoice_id": invoice_id})
    lid = linked.json()["id"]
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{lid}/submit")
    _auth(ctx, "finance")
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{lid}/approve", json={})
    fin = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/financials").json()
    assert fin["costs"]["actual"] == "600.0000"  # invoiced once only
    # Standalone expense -> journal draft -> payment -> void blocked.
    _auth(ctx, "pm")
    expense = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses", json={
            "expense_number": "EXP-2", "category": "other",
            "expense_date": str(date.today()),
            "description": "Permits", "amount": "100",
            "tax_amount": "5", "supplier_id": ctx["supplier"],
            "document_reference": "PERMIT-9"})
    eid = expense.json()["id"]
    assert expense.json()["total_amount"] == "105.0000"
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/submit")
    _auth(ctx, "finance")
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/approve",
        json={"expense_account_id": ctx["expense_account"]})
    _auth(ctx, "accounts")
    journal = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/prepare-journal",
        json={"period_id": ctx["period"]})
    assert journal.status_code == 201, journal.text
    journal_id = journal.json()["journal_entry_id"]
    with ctx["session_factory"]() as db:
        entry = db.get(JournalEntry, journal_id)
        assert entry.status == "draft"
        assert entry.reference_type == "project_expense"
        lines = db.scalars(select(JournalLine).where(
            JournalLine.entry_id == journal_id)).all()
        debit = [line for line in lines if Decimal(
            str(line.debit)) > 0][0]
        assert debit.project_id == project["id"]
        assert Decimal(str(debit.debit)) == Decimal("105")
    paid = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/record-payment",
        json={"amount": "105"})
    assert paid.json()["payment_status"] == "paid"
    _auth(ctx, "finance")
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses/{eid}/void",
        json={"note": "x"}).status_code == 409  # payments exist


def test_material_reserve_issue_return_transfer_valuation(ctx):
    project = _project(ctx)
    other = _project(ctx, code="P-2")
    order = _manual_po(ctx, project["id"], quantity="10", price="100")
    _seed_receipt_invoice(ctx, order, project["id"], qty="10",
                          total="1000", paid="0")
    _auth(ctx, "warehouse")
    reserve = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/reserve", json={
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "5"})
    assert reserve.status_code == 201, reserve.text
    # Issue 3 of the reservation (partial), then return 1.
    issue = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/issue", json={
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "3",
            "reservation_id": reserve.json()["id"],
            "counts_toward_actual": True})
    assert issue.status_code == 201, issue.text
    assert issue.json()["unit_cost"] == "100.0000"  # WAC
    assert issue.json()["balance_after"] == "17.0000"
    returned = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/return", json={
            "issue_movement_id": issue.json()["id"],
            "warehouse_id": ctx["warehouse"], "quantity": "1"})
    assert returned.status_code == 201, returned.text
    assert returned.json()["total_value"] == "100.0000"
    assert returned.json()["balance_after"] == "18.0000"
    # Over-return rejected by valuation guard.
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/return", json={
            "issue_movement_id": issue.json()["id"],
            "warehouse_id": ctx["warehouse"],
            "quantity": "3"}).status_code == 409
    # Transfer 4t of site stock to P-2 at WAC; over-transfer blocked.
    transfer = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/transfer", json={
            "destination_project_id": other["id"],
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "4", "counts_toward_actual": True})
    assert transfer.status_code == 201, transfer.text
    assert transfer.json()["outgoing"]["total_value"] == "400.0000"
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/transfer", json={
            "destination_project_id": other["id"],
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "99"}).status_code == 409
    _auth(ctx, "finance")
    materials = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/materials").json()
    item = materials["items"][0]
    assert item["received_quantity"] == "10.0000"
    assert item["reserved_quantity"] == "2.0000"
    assert item["issued_quantity"] == "3.0000"
    assert item["returned_quantity"] == "1.0000"
    assert item["transferred_out_quantity"] == "4.0000"
    assert item["consumed_value"] == "200.0000"  # 300-100
    assert materials["purchased"][0]["purchased_quantity"] == "10.0000"
    # Destination actual picks up transferred-in consumption charge;
    # source actual = invoiced 1000 + net issue 200 - transfer 400.
    fin_other = ctx["client"].get(
        f"{_base(ctx)}/{other['id']}/financials").json()
    assert fin_other["costs"]["actual_components"][
        "inventory_consumption"] == "400.0000"
    fin = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/financials").json()
    assert fin["costs"]["actual"] == "800.0000", fin["costs"]


def test_reports_portfolio_filters_and_csv(ctx):
    project = _project(ctx)
    phase = _phase(ctx, project["id"])
    order = _manual_po(ctx, project["id"], category="subcontract")
    _seed_receipt_invoice(ctx, order, project["id"])
    _auth(ctx, "pm")
    ctx["client"].post(f"{_base(ctx)}/{project['id']}/expenses", json={
        "expense_number": "EXP-R", "category": "other",
        "expense_date": str(date.today()),
        "description": "Site fee", "amount": "50"})
    _auth(ctx, "warehouse")
    ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/materials/issue", json={
            "warehouse_id": ctx["warehouse"], "item_id": ctx["item"],
            "quantity": "1", "counts_toward_actual": False})
    _auth(ctx, "finance")
    ctx["client"].put(f"{_base(ctx)}/{project['id']}/estimates",
                      json={"lines": [
                          {"category": "subcontract",
                           "amount": "8000"}]})
    portfolio = ctx["client"].get(f"{_base(ctx)}/portfolio")
    assert portfolio.status_code == 200, portfolio.text
    totals = portfolio.json()["totals_by_currency"][0]
    assert totals["approved_budget"] == "10000.0000"
    assert totals["actual"] == "600.0000"
    reports = ctx["client"].get(f"{_base(ctx)}/reports").json()
    assert len(reports["reports"]) == 10
    for name in reports["reports"]:
        response = ctx["client"].get(
            f"{_base(ctx)}/reports/{name}",
            params={"project_id": project["id"]})
        assert response.status_code == 200, (name, response.text)
        assert response.json()["count"] >= 1, name
    category = ctx["client"].get(
        f"{_base(ctx)}/reports/cost_by_category",
        params={"category": "subcontract"}).json()["rows"][0]
    assert category["estimated"] == "8000.0000"
    assert category["committed"] == "1000.0000"
    assert category["actual"] == "600.0000"
    invoices = ctx["client"].get(
        f"{_base(ctx)}/reports/supplier_invoices",
        params={"supplier_id": ctx["supplier"]}).json()["rows"]
    assert invoices[0]["outstanding"] == "350.0000"
    assert ctx["client"].get(
        f"{_base(ctx)}/reports/supplier_invoices",
        params={"supplier_id": "nope"}).json()["count"] == 0
    phase_rows = ctx["client"].get(
        f"{_base(ctx)}/reports/cost_by_phase",
        params={"phase_id": phase["id"]}).json()["rows"]
    assert phase_rows[0]["budget"] == "4000.0000"
    csv_response = ctx["client"].get(
        f"{_base(ctx)}/reports/budget_vs_actual",
        params={"format": "csv"})
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert "P-1" in csv_response.text
    assert ctx["client"].get(
        f"{_base(ctx)}/reports/nope").status_code == 404


def test_engineer_no_financials_and_tenant_isolation(ctx):
    project = _project(ctx)
    _assign_engineer(ctx, project["id"])
    _auth(ctx, "engineer")
    detail = ctx["client"].get(f"{_base(ctx)}/{project['id']}").json()
    assert detail["financials_restricted"] is True
    assert detail["costs"] is None
    assert detail["approved_budget"] is None
    dashboard = ctx["client"].get(f"{_base(ctx)}/dashboard").json()
    assert dashboard["projects"][0]["actual"] is None
    assert dashboard["projects"][0]["financials_restricted"] is True
    for path in ("financials", "budget", "estimates", "expenses",
                 "labor-entries", "portfolio", "reports",
                 "reports/budget_vs_actual"):
        assert ctx["client"].get(
            f"{_base(ctx)}/{project['id']}/{path}"
            if path not in ("portfolio", "reports",
                            "reports/budget_vs_actual")
            else f"{_base(ctx)}/{path}").status_code == 403, path
    # Quantities visible, values redacted.
    materials = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/materials")
    assert materials.status_code == 200, materials.text
    assert materials.json()["financials_restricted"] is True
    timeline = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/timeline")
    assert timeline.status_code == 200
    # Cross-tenant: company B admin gets 404 everywhere.
    _auth(ctx, "admin_b")
    assert ctx["client"].get(
        f"{_base(ctx, 'b')}/{project['id']}/financials"
    ).status_code == 404
    assert ctx["client"].get(
        f"{_base(ctx, 'b')}/portfolio").json()["projects"] == []
    # Auditor read-only financials.
    _auth(ctx, "auditor")
    assert ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/financials").status_code == 200
    assert ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/expenses", json={
            "expense_number": "EXP-A", "category": "other",
            "expense_date": str(date.today()),
            "description": "Nope", "amount": "1"}).status_code in (403, 422)


def test_milestone_notification_and_timeline(ctx):
    project = _project(ctx)
    _auth(ctx, "admin")
    milestone = ctx["client"].post(
        f"{_base(ctx)}/{project['id']}/milestones", json={
            "name": "Foundation done",
            "due_date": str(date.today() + timedelta(days=7))})
    assert milestone.status_code == 201, milestone.text
    updated = ctx["client"].patch(
        f"{_base(ctx)}/{project['id']}/milestones/"
        f"{milestone.json()['id']}",
        json={"status": "achieved", "progress_percent": "100"})
    assert updated.status_code == 200, updated.text
    with ctx["session_factory"]() as db:
        notes = db.scalars(select(Notification).where(
            Notification.company_id == ctx["company_a"],
            Notification.type == "project_milestone")).all()
        assert notes
    timeline = ctx["client"].get(
        f"{_base(ctx)}/{project['id']}/timeline").json()
    assert timeline["milestones"][0]["status"] == "achieved"
    assert any(e["event_type"] == "project_milestone_updated"
               for e in timeline["events"])


def test_migration_head_and_rls_inventory():
    versions = pathlib.Path("migrations/versions")
    spec = importlib.util.spec_from_file_location(
        "pm_c", versions / "pm20261215c_project_finance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "pm20261215c"
    assert module.down_revision == "pm20261215b"
    assert set(module.NEW_TABLES) == set(FINANCE_TABLES)
    diagnostics = pathlib.Path(
        "docs/staging-operator-diagnostics.sql").read_text()
    for table in FINANCE_TABLES:
        assert diagnostics.count(f"('{table}')") == 5, table
    assert "201" in diagnostics
    assert diagnostics.count("('fixed_asset_usage_records')") == 5
    # Single migration head.
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    root = pathlib.Path(".")
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    assert ScriptDirectory.from_config(config).get_heads() == [
        "fau20261216a"]
