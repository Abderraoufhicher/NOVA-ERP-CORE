"""Enterprise batch 4: projects + cost control."""

import importlib.util
import pathlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.accounts_models import (
    AccountsInstallment, AccountsInstallmentPayment, AccountsInvoice,
)
from app.procurement.ar_models import ARCustomer, ARInvoice
from app.procurement.enterprise_sales import SalesInvoiceLink
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement.inventory_models import (
    InventoryItem, InventoryWarehouse, ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.security import create_access_token


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    people = {
        "admin_a": ("a", "company_admin"),
        "gm_a": ("a", "general_manager"),
        "finance_a": ("a", "finance_manager"),
        "board_a": ("a", "board_member"),
        "auditor_a": ("a", "internal_auditor"),
        "pm_a": ("a", "project_manager"),
        "pm2_a": ("a", "project_manager"),
        "sales_a": ("a", "sales_manager"),
        "hr_a": ("a", "hr_manager"),
        "procurement_a": ("a", "procurement_manager"),
        "accounts_a": ("a", "accounts_manager"),
        "admin_b": ("b", "company_admin"),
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
                full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            db.add(CompanyMembership(
                company_id=companies[company_key].id, user_id=user.id,
                role=role, is_active=True))
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        a = companies["a"].id
        supplier = ProcurementSupplier(
            company_id=a, supplier_code="SUP-1", name="Supplier One",
            bank_name="Secret Bank", bank_iban="AE000000000000000001",
            bank_account_number="123456789")
        customer = ARCustomer(
            company_id=a, customer_code="C-1", name="Customer One")
        warehouse = InventoryWarehouse(
            company_id=a, warehouse_code="WH1", name="Main",
            created_by=users["admin_a"])
        item = InventoryItem(
            company_id=a, sku="SKU-1", name="Widget", unit="ea",
            created_by=users["admin_a"])
        today = date.today()
        period = FiscalPeriod(
            company_id=a, name="FY", start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=60), status="open")
        cash = LedgerAccount(
            company_id=a, code="1000", name="Cash", account_type="asset",
            normal_balance="debit", system_key="cash", is_active=True)
        expense = LedgerAccount(
            company_id=a, code="6000", name="Operating expenses",
            account_type="expense", normal_balance="debit",
            system_key="operating_expenses", is_active=True)
        db.add_all([supplier, customer, warehouse, item, period, cash,
                    expense])
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "supplier_a": supplier.id, "customer_a": customer.id,
            "warehouse_a": warehouse.id, "item_a": item.id,
            "period_a": period.id, "cash_a": cash.id,
            "expense_a": expense.id, "users": users, "tokens": tokens,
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


def _create_project(ctx, code="P-1", who="admin_a", company="a", **extra):
    _auth(ctx, who)
    payload = {
        "project_code": code, "name": f"Project {code}",
        "status": "active", "contract_value": "20000",
        "approved_budget": "10000", "currency": "AED",
        "completion_percent": "40",
        "manager_user_id": ctx["users"]["pm_a"],
        "customer_id": ctx["customer_a"] if company == "a" else None,
    }
    payload.update(extra)
    return ctx["client"].post(_base(ctx, company), json=payload)


def _manual_po(ctx, project_id, quantity="10", price="100"):
    _auth(ctx, "procurement_a")
    response = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}/manual-purchase-orders",
        json={
            "supplier_id": ctx["supplier_a"], "currency": "AED",
            "project_id": project_id, "project_reference": "REF-1",
            "items": [{
                "item_description": "Widget", "quantity": quantity,
                "unit": "ea", "unit_price": price,
            }],
        })
    assert response.status_code == 201, response.text
    order = response.json()
    issued = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/manual-purchase-orders/{order['id']}/issue",
        json={"comment": "issue it"})
    assert issued.status_code == 200, issued.text
    return issued.json()


def _seed_ap(ctx, po_id, total="600", paid="250", project_id=None):
    with ctx["session_factory"]() as db:
        invoice = AccountsInvoice(
            company_id=ctx["company_a"], manual_purchase_order_id=po_id,
            supplier_id=ctx["supplier_a"], project_id=project_id,
            invoice_number="INV-1", currency="AED",
            subtotal=Decimal(total), tax_amount=Decimal(0),
            total_amount=Decimal(total), status="approved",
            original_filename="inv.pdf", content_type="application/pdf",
            file_size=3, file_data=b"pdf",
            uploaded_by=ctx["users"]["admin_a"])
        db.add(invoice)
        db.flush()
        installment = AccountsInstallment(
            invoice_id=invoice.id, amount=Decimal(total),
            due_date=date.today() + timedelta(days=30), status="planned")
        db.add(installment)
        db.flush()
        if Decimal(paid) > 0:
            db.add(AccountsInstallmentPayment(
                company_id=ctx["company_a"], invoice_id=invoice.id,
                installment_id=installment.id, amount=Decimal(paid),
                currency="AED", payment_date=date.today(),
                external_payment_reference="PAY-1",
                status="recorded_external",
                recorded_by=ctx["users"]["admin_a"]))
        db.commit()
        return invoice.id


def test_project_crud_uniqueness_cross_company_and_pm_scope(ctx):
    client = ctx["client"]
    created = _create_project(ctx)
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["project_code"] == "P-1"
    assert project["completion_percent"] == "40.0000"

    # Duplicate code in the same company conflicts; same code in
    # another company is fine.
    assert _create_project(ctx).status_code == 409
    other = _create_project(ctx, who="admin_b", company="b",
                            manager_user_id=None)
    assert other.status_code == 201, other.text

    # Cross-company read is a 404, never a leak.
    _auth(ctx, "admin_b")
    assert client.get(
        f"{_base(ctx, 'b')}/{project['id']}").status_code == 404

    # Cost center master + link.
    _auth(ctx, "finance_a")
    center = client.post(f"{_base(ctx)}/cost-centers", json={
        "code": "CC-100", "name": "Civil works"})
    assert center.status_code == 201, center.text
    assert client.post(f"{_base(ctx)}/cost-centers", json={
        "code": "CC-100", "name": "Duplicate"}).status_code == 409
    _auth(ctx, "admin_a")
    updated = client.patch(f"{_base(ctx)}/{project['id']}", json={
        "cost_center_ids": [center.json()["id"]],
        "completion_percent": "55"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["cost_centers"][0]["code"] == "CC-100"
    assert updated.json()["completion_percent"] == "55.0000"

    # A project manager creates only own projects and sees only own.
    own = _create_project(ctx, code="P-PM", who="pm_a",
                          manager_user_id=None)
    assert own.status_code == 201, own.text
    assert own.json()["manager_user_id"] == ctx["users"]["pm_a"]
    assert _create_project(
        ctx, code="P-X", who="pm_a",
        manager_user_id=ctx["users"]["pm2_a"]).status_code == 403
    _auth(ctx, "pm2_a")
    listed = client.get(_base(ctx)).json()
    assert listed == []
    assert client.get(
        f"{_base(ctx)}/{project['id']}").status_code == 404
    _auth(ctx, "pm_a")
    codes = {row["project_code"] for row in client.get(_base(ctx)).json()}
    assert codes == {"P-1", "P-PM"}

    # Delete: PM cannot; admin cannot delete a linked project but can
    # delete an unlinked one.
    assert client.delete(
        f"{_base(ctx)}/{own.json()['id']}").status_code == 403
    _manual_po(ctx, project["id"])
    _auth(ctx, "admin_a")
    assert client.delete(
        f"{_base(ctx)}/{project['id']}").status_code == 409
    assert client.delete(
        f"{_base(ctx)}/{own.json()['id']}").status_code == 200


def test_po_link_aggregation_no_double_count_and_dashboard_profit(ctx):
    client = ctx["client"]
    project = _create_project(ctx).json()

    # Approved PR: requested stage = 10 x 100 estimated.
    _auth(ctx, "procurement_a")
    pr = client.post(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests",
        json={
            "project_id": project["id"], "department": "Projects",
            "items": [{
                "item_description": "Widget", "quantity": "10",
                "unit": "ea", "estimated_unit_price": "100",
                "currency": "AED",
            }],
        })
    assert pr.status_code == 201, pr.text
    assert pr.json()["project_id"] == project["id"]
    approved = client.post(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests"
        f"/{pr.json()['id']}/approve")
    assert approved.status_code == 200, approved.text

    # Issued manual PO 1000 linked to the project (free-text reference
    # kept), posted receipt of 6, approved AP invoice 600 linked only
    # through the PO (legacy shape), 250 paid.
    order = _manual_po(ctx, project["id"])
    assert order["project_id"] == project["id"]
    assert order["project_reference"] == "REF-1"
    with ctx["session_factory"]() as db:
        receipt = ManualInventoryReceipt(
            company_id=ctx["company_a"], warehouse_id=ctx["warehouse_a"],
            purchase_order_id=order["id"], receipt_number="GRN-1",
            status="posted", received_by=ctx["users"]["admin_a"])
        db.add(receipt)
        db.flush()
        db.add(ManualInventoryReceiptLine(
            company_id=ctx["company_a"], receipt_id=receipt.id,
            purchase_order_id=order["id"],
            purchase_order_item_id=order["items"][0]["id"],
            item_id=ctx["item_a"], quantity=Decimal(6), unit="ea"))
        db.commit()
    _seed_ap(ctx, order["id"])

    # Sales order on the project + posted AR invoice 5000.
    _auth(ctx, "sales_a")
    sales_order = client.post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders", json={
            "customer_id": ctx["customer_a"], "order_number": "SO-1",
            "project_id": project["id"],
            "warehouse_id": ctx["warehouse_a"],
            "lines": [{
                "item_id": ctx["item_a"], "quantity": "1",
                "unit_price": "5000",
            }],
        })
    assert sales_order.status_code == 201, sales_order.text
    assert sales_order.json()["project_id"] == project["id"]
    with ctx["session_factory"]() as db:
        ar_invoice = ARInvoice(
            company_id=ctx["company_a"], customer_id=ctx["customer_a"],
            invoice_number="AR-1", invoice_date=date.today(),
            due_date=date.today() + timedelta(days=30), currency="AED",
            subtotal=Decimal(5000), tax_amount=Decimal(0),
            total_amount=Decimal(5000), status="posted",
            created_by=ctx["users"]["admin_a"])
        db.add(ar_invoice)
        db.flush()
        db.add(SalesInvoiceLink(
            company_id=ctx["company_a"],
            order_id=sales_order.json()["id"],
            ar_invoice_id=ar_invoice.id,
            created_by=ctx["users"]["admin_a"]))
        db.commit()

    _auth(ctx, "admin_a")
    dashboard = client.get(f"{_base(ctx)}/dashboard")
    assert dashboard.status_code == 200, dashboard.text
    row = dashboard.json()["projects"][0]
    assert row["requested"] == "1000.0000"
    assert row["committed"] == "1000.0000"
    assert row["received"] == "600.0000"
    assert row["invoiced"] == "600.0000"
    assert row["paid"] == "250.0000"
    # No GL tags yet: actual is the invoiced stage, labelled as such.
    assert row["actual"] == "600.0000"
    assert row["actual_source"] == "ap_invoiced"
    # Invoiced 600 of the 1000 PO is not subtracted twice:
    # remaining = 10000 budget - 600 actual - 400 still committed.
    assert row["committed_remaining"] == "400.0000"
    assert row["remaining_budget"] == "9000.0000"
    assert row["revenue"] == "5000.0000"
    assert row["profit"] == "4400.0000"
    assert row["margin_percent"] == "88.0000"
    assert row["completion_percent"] == "40.0000"
    assert row["contract_value"] == "20000.0000"
    assert row["remaining_contract"] == "15000.0000"

    # Detail lists the source documents behind the numbers.
    detail = client.get(f"{_base(ctx)}/{project['id']}").json()
    docs = detail["documents"]
    assert len(docs["purchase_requests"]) == 1
    assert len(docs["purchase_orders"]) == 1
    assert len(docs["receipts"]) == 1
    assert len(docs["ap_invoices"]) == 1
    assert len(docs["ap_payments"]) == 1
    assert len(docs["sales_orders"]) == 1
    assert len(docs["sales_invoices"]) == 1

    # A posted project-tagged GL expense line switches the actual
    # basis to GL (700), and profit follows it.
    entry = client.post(
        f"/procurement/companies/{ctx['company_a']}/ledger/entries",
        json={
            "period_id": ctx["period_a"],
            "entry_date": date.today().isoformat(),
            "description": "Project site costs", "currency": "AED",
            "lines": [
                {"account_id": ctx["expense_a"], "project_id": project["id"],
                 "description": "Site costs", "debit": "700"},
                {"account_id": ctx["cash_a"],
                 "description": "Paid cash", "credit": "700"},
            ],
        })
    assert entry.status_code == 201, entry.text
    _auth(ctx, "accounts_a")  # maker-checker: admin made it
    posted = client.post(
        f"/procurement/companies/{ctx['company_a']}/ledger/entries"
        f"/{entry.json()['id']}/post")
    assert posted.status_code == 200, posted.text
    _auth(ctx, "admin_a")
    row = client.get(f"{_base(ctx)}/dashboard").json()["projects"][0]
    assert row["actual"] == "700.0000"
    assert row["actual_source"] == "gl_project_tagged"
    assert row["profit"] == "4300.0000"
    # Invoiced stage is still reported separately, not added to GL.
    assert row["invoiced"] == "600.0000"


def test_profitability_permission_denial_sales_hr_pm(ctx):
    client = ctx["client"]
    project = _create_project(ctx).json()

    # Sales manager reads projects/costs but profit is withheld and
    # the profitability endpoint denies.
    _auth(ctx, "sales_a")
    row = client.get(f"{_base(ctx)}/dashboard").json()["projects"][0]
    assert row["profit"] is None and row["revenue"] is None
    assert row["profit_restricted"] is True
    assert row["approved_budget"] == "10000.0000"
    assert client.get(
        f"{_base(ctx)}/{project['id']}/profitability").status_code == 403

    # HR has no projects access at all.
    _auth(ctx, "hr_a")
    assert client.get(_base(ctx)).status_code == 403
    assert client.get(f"{_base(ctx)}/dashboard").status_code == 403
    assert client.get(
        f"{_base(ctx)}/{project['id']}/profitability").status_code == 403

    # Project manager: own budget/costs, no profit.
    _auth(ctx, "pm_a")
    row = client.get(f"{_base(ctx)}/dashboard").json()["projects"][0]
    assert row["actual"] == "0.0000" and row["profit"] is None
    assert client.get(
        f"{_base(ctx)}/{project['id']}/profitability").status_code == 403

    # Senior roles incl. read-only board/auditor may read profit;
    # auditor still cannot write.
    for who in ("gm_a", "finance_a", "board_a", "auditor_a"):
        _auth(ctx, who)
        response = client.get(f"{_base(ctx)}/{project['id']}/profitability")
        assert response.status_code == 200, (who, response.text)
    _auth(ctx, "auditor_a")
    assert _create_project(ctx, code="P-AUD", who="auditor_a").status_code == 403


def test_supplier_purchase_history(ctx):
    client = ctx["client"]
    project = _create_project(ctx).json()
    order = _manual_po(ctx, project["id"])
    _seed_ap(ctx, order["id"], total="600", paid="250",
             project_id=project["id"])
    # A second, unlinked PO for the same supplier.
    _manual_po(ctx, None, quantity="2", price="50")

    url = (f"/procurement/companies/{ctx['company_a']}/suppliers"
           f"/{ctx['supplier_a']}/purchase-history")
    _auth(ctx, "finance_a")
    history = client.get(url)
    assert history.status_code == 200, history.text
    body = history.json()
    assert body["po_count"] == 2
    assert body["po_total"] == "1100.0000"
    assert body["open_po_total"] == "1100.0000"
    assert body["invoiced"] == "600.0000"
    assert body["paid"] == "250.0000"
    assert body["outstanding"] == "350.0000"
    assert body["currency"] == "AED"
    by_project = {row["project_code"]: row for row in body["by_project"]}
    assert by_project["P-1"]["po_total"] == "1000.0000"
    assert by_project[None]["po_total"] == "100.0000"
    # Bank details never leave through this endpoint.
    assert "AE000000000000000001" not in history.text
    assert "bank" not in history.text.lower()

    # Project filter narrows to that project's documents.
    filtered = client.get(url, params={"project_id": project["id"]}).json()
    assert filtered["po_count"] == 1
    assert filtered["po_total"] == "1000.0000"
    assert filtered["outstanding"] == "350.0000"

    _auth(ctx, "procurement_a")
    assert client.get(url).status_code == 200
    for who in ("sales_a", "pm_a", "hr_a", "auditor_a"):
        _auth(ctx, who)
        assert client.get(url).status_code == 403, who
    # Cross-company supplier is a 404.
    _auth(ctx, "admin_b")
    assert client.get(
        f"/procurement/companies/{ctx['company_b']}/suppliers"
        f"/{ctx['supplier_a']}/purchase-history").status_code == 404


def test_document_project_link_validation_and_amend(ctx):
    client = ctx["client"]
    project = _create_project(ctx).json()
    other = _create_project(ctx, who="admin_b", company="b",
                            manager_user_id=None).json()

    # Manual PO / PR / sales order reject another company's project.
    _auth(ctx, "procurement_a")
    bad_po = client.post(
        f"/procurement/companies/{ctx['company_a']}/manual-purchase-orders",
        json={
            "supplier_id": ctx["supplier_a"], "currency": "AED",
            "project_id": other["id"],
            "items": [{
                "item_description": "Widget", "quantity": "1",
                "unit": "ea", "unit_price": "10",
            }],
        })
    assert bad_po.status_code == 404
    bad_pr = client.post(
        f"/procurement/companies/{ctx['company_a']}/purchase-requests",
        json={
            "project_id": other["id"],
            "items": [{
                "item_description": "Widget", "quantity": "1",
                "unit": "ea", "currency": "AED",
            }],
        })
    assert bad_pr.status_code == 422
    _auth(ctx, "sales_a")
    bad_order = client.post(
        f"/procurement/companies/{ctx['company_a']}/sales/orders", json={
            "customer_id": ctx["customer_a"], "order_number": "SO-BAD",
            "project_id": other["id"],
            "lines": [{
                "item_id": ctx["item_a"], "quantity": "1",
                "unit_price": "10",
            }],
        })
    assert bad_order.status_code == 422

    # Amend links then unlinks a draft manual PO.
    order = _manual_po(ctx, None, quantity="1", price="10")
    _auth(ctx, "procurement_a")
    # Issued PO with no receipts/invoices is still amendable.
    amended = client.post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/manual-purchase-orders/{order['id']}/amend",
        json={"reason": "link to project", "project_id": project["id"]})
    assert amended.status_code == 200, amended.text
    assert amended.json()["project_id"] == project["id"]
    cleared = client.post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/manual-purchase-orders/{order['id']}/amend",
        json={"reason": "unlink project", "clear_project": True})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["project_id"] is None
    bad_amend = client.post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/manual-purchase-orders/{order['id']}/amend",
        json={"reason": "cross company", "project_id": other["id"]})
    assert bad_amend.status_code == 422


def test_migration_shape():
    path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213d_projects_cost_control.py"
    )
    spec = importlib.util.spec_from_file_location("ent_d", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213d"
    assert module.down_revision == "ent20261213c"
    assert set(module.NEW_TABLES) == {
        "cost_centers", "projects", "project_cost_centers"}
    assert set(module.LINK_COLUMNS) == {
        "purchase_requests", "procurement_purchase_orders",
        "procurement_manual_purchase_orders", "accounts_invoices",
        "sales_orders", "ledger_journal_lines"}
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "tenant_isolation" in source
