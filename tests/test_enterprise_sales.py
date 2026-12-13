"""Enterprise batch 3: sales + inventory integration."""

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
from app.main import app
from app.models import User
from app.procurement.ar_models import ARCustomer, ARInvoice
from app.procurement.enterprise_sales import SalesOrder
from app.procurement.general_ledger_models import FiscalPeriod, LedgerAccount
from app.procurement.inventory_models import (
    InventoryBalance, InventoryBin, InventoryItem,
    InventoryValuationBalance, InventoryWarehouse,
)
from app.procurement.inventory_operations import get_reserved_quantity
from app.procurement.models import (
    Company, CompanyMembership, PurchaseRequest,
)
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
        "sales_mgr_a": ("a", "sales_manager"),
        "sales_user_a": ("a", "sales_user"),
        "gm_a": ("a", "general_manager"),
        "finance_a": ("a", "finance_manager"),
        "accounts_a": ("a", "accounts_manager"),
        "procurement_a": ("a", "procurement_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "hr_a": ("a", "hr_manager"),
        "admin_b": ("b", "company_admin"),
        "sales_b": ("b", "sales_manager"),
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
        items = {}
        for key, sku, stock in (("item", "SKU-1", 10), ("low", "SKU-2", 2)):
            item = InventoryItem(
                company_id=a, sku=sku, name=f"Widget {sku}", unit="ea",
                created_by=users["admin_a"])
            db.add(item)
            db.flush()
            db.add(InventoryBalance(
                company_id=a, warehouse_id=warehouse.id, item_id=item.id,
                bin_id=bin_record.id, quantity=Decimal(stock)))
            db.add(InventoryValuationBalance(
                company_id=a, warehouse_id=warehouse.id, item_id=item.id,
                currency="AED", quantity=Decimal(stock),
                total_cost=Decimal(stock * 40),
                average_unit_cost=Decimal(40)))
            items[key] = item.id
        customer = ARCustomer(
            company_id=a, customer_code="C-1", name="Customer One",
            credit_limit=Decimal(0), payment_terms_days=30)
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
        db.add_all([customer, customer_b, period, cash])
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "warehouse_a": warehouse.id, "bin_a": bin_record.id,
            "customer_a": customer.id, "customer_b": customer_b.id,
            "cash_a": cash.id, "users": users, "tokens": tokens,
            "session_factory": TestingSession, **items,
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
    return f"/procurement/companies/{ctx[f'company_{company}']}/sales"


def _line(ctx, item="item", quantity="10", price="100", discount="100",
          tax="5"):
    return {
        "item_id": ctx[item], "quantity": quantity, "unit_price": price,
        "discount_amount": discount, "tax_rate_percent": tax,
    }


def _approved_order(ctx, number="SO-1", item="item", quantity="10"):
    _auth(ctx, "sales_user_a")
    order = ctx["client"].post(f"{_base(ctx)}/orders", json={
        "customer_id": ctx["customer_a"], "order_number": number,
        "warehouse_id": ctx["warehouse_a"],
        "lines": [_line(ctx, item=item, quantity=quantity)],
    })
    assert order.status_code == 201, order.text
    order = order.json()
    assert ctx["client"].post(
        f"{_base(ctx)}/orders/{order['id']}/submit").status_code == 200
    _auth(ctx, "sales_mgr_a")
    approved = ctx["client"].post(f"{_base(ctx)}/orders/{order['id']}/approve")
    assert approved.status_code == 200, approved.text
    return approved.json()


def _post_journal(ctx, journal_id):
    _auth(ctx, "admin_a")
    response = ctx["client"].post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/ledger/entries/{journal_id}/post")
    assert response.status_code == 200, response.text
    return response.json()


def test_quote_to_order_reserve_partial_delivery_invoice_payment(ctx):
    client = ctx["client"]
    _auth(ctx, "sales_user_a")
    quote = client.post(f"{_base(ctx)}/quotations", json={
        "customer_id": ctx["customer_a"], "quotation_number": "Q-1",
        "valid_until": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [_line(ctx)],
    })
    assert quote.status_code == 201, quote.text
    quote = quote.json()
    assert quote["subtotal"] == "1000.0000"
    assert quote["discount_total"] == "100.0000"
    assert quote["tax_total"] == "45.0000"
    assert quote["total_amount"] == "945.0000"
    assert quote["status"] == "draft"
    # Cannot convert before acceptance.
    early = client.post(
        f"{_base(ctx)}/quotations/{quote['id']}/convert-to-order",
        json={"order_number": "SO-EARLY"})
    assert early.status_code == 409
    assert client.post(
        f"{_base(ctx)}/quotations/{quote['id']}/send").json()["status"] == "sent"
    assert client.post(
        f"{_base(ctx)}/quotations/{quote['id']}/accept"
    ).json()["status"] == "accepted"
    order = client.post(
        f"{_base(ctx)}/quotations/{quote['id']}/convert-to-order",
        json={"order_number": "SO-1", "warehouse_id": ctx["warehouse_a"]})
    assert order.status_code == 201, order.text
    order = order.json()
    assert order["quotation_id"] == quote["id"]
    assert order["total_amount"] == "945.0000"
    # Double conversion is refused.
    assert client.post(
        f"{_base(ctx)}/quotations/{quote['id']}/convert-to-order",
        json={"order_number": "SO-1B"}).status_code == 409
    line_id = order["lines"][0]["id"]

    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/submit").json()["status"] \
        == "pending_approval"
    # Approval notification reached the sales manager.
    _auth(ctx, "sales_mgr_a")
    notifications = client.get(
        f"/procurement/companies/{ctx['company_a']}/notifications")
    assert notifications.status_code == 200
    assert any(n["type"] == "sales_order_approval_needed"
               for n in notifications.json())
    # Sales user cannot approve their own order.
    _auth(ctx, "sales_user_a")
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/approve").status_code == 403
    _auth(ctx, "sales_mgr_a")
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/approve").json()["status"] \
        == "approved"

    _auth(ctx, "sales_user_a")
    confirmed = client.post(
        f"{_base(ctx)}/orders/{order['id']}/confirm", json={})
    assert confirmed.status_code == 200, confirmed.text
    confirmed = confirmed.json()
    assert confirmed["status"] == "confirmed"
    assert confirmed["lines"][0]["reserved_quantity"] == "10.0000"
    assert confirmed["shortages"] == []
    with ctx["session_factory"]() as db:
        assert get_reserved_quantity(
            db, ctx["company_a"], ctx["warehouse_a"], ctx["item"],
            ctx["bin_a"]) == Decimal(10)

    # Partial delivery of 4: stock and reservation both drop.
    delivery = client.post(
        f"{_base(ctx)}/orders/{order['id']}/deliveries", json={
            "delivery_number": "DN-1",
            "lines": [{"order_line_id": line_id, "quantity": "4"}]})
    assert delivery.status_code == 201, delivery.text
    assert delivery.json()["order_status"] == "partially_delivered"
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["item"]))
        assert Decimal(str(balance.quantity)) == Decimal(6)
        assert get_reserved_quantity(
            db, ctx["company_a"], ctx["warehouse_a"], ctx["item"],
            ctx["bin_a"]) == Decimal(6)

    # Partial invoice for the delivered 4 (discount/tax proportional).
    invoice = client.post(f"{_base(ctx)}/orders/{order['id']}/invoices", json={
        "invoice_number": "INV-1",
        "lines": [{"order_line_id": line_id, "quantity": "4"}]})
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()["invoice"]
    assert invoice["subtotal"] == "360.0000"
    assert invoice["tax_amount"] == "18.0000"
    assert invoice["total_amount"] == "378.0000"
    assert invoice["status"] == "draft"
    # Invoicing more than delivered is refused.
    assert client.post(f"{_base(ctx)}/orders/{order['id']}/invoices", json={
        "invoice_number": "INV-X",
        "lines": [{"order_line_id": line_id, "quantity": "1"}],
    }).status_code == 409
    # Sales cannot issue; finance issues through AR, GL posts.
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/invoices/{invoice['id']}/issue"
    ).status_code == 403
    _auth(ctx, "finance_a")
    issued = client.post(
        f"{_base(ctx)}/orders/{order['id']}/invoices/{invoice['id']}/issue")
    assert issued.status_code == 200, issued.text
    _post_journal(ctx, issued.json()["journal_entry_id"])
    with ctx["session_factory"]() as db:
        assert db.get(ARInvoice, invoice["id"]).status == "posted"

    # Customer payment allocation through the AR receipt flow.
    _auth(ctx, "finance_a")
    payment = client.post(f"{_base(ctx)}/orders/{order['id']}/payments", json={
        "payment_reference": "RCPT-1", "customer_id": ctx["customer_a"],
        "payment_date": date.today().isoformat(), "currency": "AED",
        "amount": "200", "settlement_account_id": ctx["cash_a"],
        "allocations": [{"invoice_id": invoice["id"], "amount": "200"}]})
    assert payment.status_code == 201, payment.text
    _post_journal(ctx, payment.json()["journal_entry_id"])
    _auth(ctx, "sales_user_a")
    payments = client.get(f"{_base(ctx)}/orders/{order['id']}/payments")
    assert payments.status_code == 200
    assert payments.json()[0]["allocated_amount"] == "200.0000"
    assert payments.json()[0]["status"] == "posted"

    # Deliver and invoice the remainder; totals reconcile exactly.
    delivery2 = client.post(
        f"{_base(ctx)}/orders/{order['id']}/deliveries", json={
            "delivery_number": "DN-2",
            "lines": [{"order_line_id": line_id, "quantity": "6"}]})
    assert delivery2.json()["order_status"] == "delivered"
    invoice2 = client.post(f"{_base(ctx)}/orders/{order['id']}/invoices", json={
        "invoice_number": "INV-2",
        "lines": [{"order_line_id": line_id, "quantity": "6"}]})
    assert invoice2.status_code == 201, invoice2.text
    invoice2 = invoice2.json()["invoice"]
    assert invoice2["total_amount"] == "567.0000"
    _auth(ctx, "finance_a")
    issued2 = client.post(
        f"{_base(ctx)}/orders/{order['id']}/invoices/{invoice2['id']}/issue")
    assert issued2.status_code == 200, issued2.text
    _post_journal(ctx, issued2.json()["journal_entry_id"])

    _auth(ctx, "sales_mgr_a")
    report = client.get(f"{_base(ctx)}/reports/summary")
    assert report.status_code == 200, report.text
    report = report.json()
    assert report["orders"] == 1
    assert report["by_status"][0]["status"] == "delivered"
    balances = report["by_customer"][0]["ar_balances"]
    assert balances[0]["outstanding"] == "745.0000"  # 378-200+567

    history = client.get(f"{_base(ctx)}/orders/{order['id']}/history")
    actions = [event["action"] for event in history.json()]
    for expected in ("quotation_converted", "order_submitted",
                     "order_approved", "order_confirmed", "delivery_posted",
                     "sales_invoice_created", "sales_invoice_issued",
                     "sales_payment_recorded"):
        assert expected in actions, actions
    ctx["order_id"] = order["id"]
    ctx["line_id"] = line_id
    ctx["invoice2_id"] = invoice2["id"]


def test_return_restocks_and_credit_note_links(ctx):
    order = _approved_order(ctx, number="SO-R", quantity="4")
    client = ctx["client"]
    _auth(ctx, "sales_user_a")
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/confirm", json={}).status_code == 200
    line_id = order["lines"][0]["id"]
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/deliveries", json={
            "delivery_number": "DN-R",
            "lines": [{"order_line_id": line_id, "quantity": "4"}]}
    ).status_code == 201
    invoice = client.post(f"{_base(ctx)}/orders/{order['id']}/invoices", json={
        "invoice_number": "INV-R",
        "lines": [{"order_line_id": line_id, "quantity": "4"}]})
    invoice = invoice.json()["invoice"]
    _auth(ctx, "finance_a")
    issued = client.post(
        f"{_base(ctx)}/orders/{order['id']}/invoices/{invoice['id']}/issue")
    _post_journal(ctx, issued.json()["journal_entry_id"])

    _auth(ctx, "sales_user_a")
    sales_return = client.post(
        f"{_base(ctx)}/orders/{order['id']}/returns", json={
            "return_number": "RET-1", "reason": "Damaged",
            "lines": [{"order_line_id": line_id, "quantity": "1"}]})
    assert sales_return.status_code == 201, sales_return.text
    sales_return = sales_return.json()
    with ctx["session_factory"]() as db:
        balance = db.scalar(select(InventoryBalance).where(
            InventoryBalance.item_id == ctx["item"]))
        assert Decimal(str(balance.quantity)) == Decimal(7)  # 10-4+1
    # Over-return refused.
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/returns", json={
            "return_number": "RET-X",
            "lines": [{"order_line_id": line_id, "quantity": "4"}]}
    ).status_code == 409
    # Sales cannot create the credit note; finance can.
    assert client.post(
        f"{_base(ctx)}/returns/{sales_return['id']}/credit-note", json={
            "invoice_id": invoice["id"], "credit_note_number": "CN-1"}
    ).status_code == 403
    _auth(ctx, "finance_a")
    credit = client.post(
        f"{_base(ctx)}/returns/{sales_return['id']}/credit-note", json={
            "invoice_id": invoice["id"], "credit_note_number": "CN-1"})
    assert credit.status_code == 201, credit.text
    credit = credit.json()["credit_note"]
    # 1 of 4 units: taxable 300/4=75, tax 15/4=3.75.
    assert credit["subtotal"] == "75.0000"
    assert credit["total_amount"] == "78.7500"
    returns = client.get(f"{_base(ctx)}/orders/{order['id']}/returns")
    assert returns.json()[0]["credit_note_id"] == credit["id"]
    assert returns.json()[0]["status"] == "credit_note_created"
    # Independent finance approval + GL posting via AR/GL.
    _auth(ctx, "accounts_a")
    issued_credit = client.post(
        f"/procurement/companies/{ctx['company_a']}"
        f"/receivables/credit-notes/{credit['id']}/issue")
    assert issued_credit.status_code == 200, issued_credit.text
    _post_journal(ctx, issued_credit.json()["journal_entry_id"])


def test_insufficient_stock_creates_purchase_request_not_po(ctx):
    order = _approved_order(ctx, number="SO-SHORT", item="low", quantity="5")
    client = ctx["client"]
    _auth(ctx, "sales_user_a")
    confirmed = client.post(
        f"{_base(ctx)}/orders/{order['id']}/confirm", json={})
    assert confirmed.status_code == 200, confirmed.text
    confirmed = confirmed.json()
    assert confirmed["lines"][0]["reserved_quantity"] == "2.0000"
    assert confirmed["shortages"][0]["shortage_quantity"] == "3.0000"
    assert len(confirmed["purchase_requests_created"]) == 1
    with ctx["session_factory"]() as db:
        pr = db.scalar(select(PurchaseRequest).where(
            PurchaseRequest.company_id == ctx["company_a"]))
        assert pr is not None
        assert pr.status == "submitted"  # approval mandatory
        assert "SO-SHORT" in pr.description
    # Procurement can read the proposal status, but not write sales.
    _auth(ctx, "procurement_a")
    replenishments = client.get(f"{_base(ctx)}/replenishments")
    assert replenishments.status_code == 200
    assert replenishments.json()[0]["purchase_request_status"] == "submitted"
    assert replenishments.json()[0]["approval_required"] is True
    assert client.post(f"{_base(ctx)}/orders", json={
        "customer_id": ctx["customer_a"], "order_number": "SO-PROC",
        "lines": [_line(ctx, quantity="1")]}).status_code == 403
    # Delivery beyond reserved stock is refused.
    _auth(ctx, "sales_user_a")
    line_id = order["lines"][0]["id"]
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/deliveries", json={
            "delivery_number": "DN-SHORT",
            "lines": [{"order_line_id": line_id, "quantity": "3"}]}
    ).status_code == 409
    # Re-confirm does not duplicate the purchase request.
    again = client.post(f"{_base(ctx)}/orders/{order['id']}/confirm", json={})
    assert again.json()["purchase_requests_created"] == []
    # Cancel releases the reservation.
    cancelled = client.post(
        f"{_base(ctx)}/orders/{order['id']}/cancel",
        json={"reason": "Customer withdrew"})
    assert cancelled.json()["status"] == "cancelled"
    with ctx["session_factory"]() as db:
        assert get_reserved_quantity(
            db, ctx["company_a"], ctx["warehouse_a"], ctx["low"],
            ctx["bin_a"]) == Decimal(0)


def test_cross_company_isolation(ctx):
    order = _approved_order(ctx, number="SO-A")
    client = ctx["client"]
    # Company B sales manager: order invisible under B, forbidden under A.
    _auth(ctx, "sales_b")
    assert client.get(
        f"{_base(ctx, 'b')}/orders/{order['id']}").status_code == 404
    assert client.get(
        f"{_base(ctx)}/orders/{order['id']}").status_code == 403
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/confirm", json={}
    ).status_code == 403
    # B cannot reference A's customer or item.
    assert client.post(f"{_base(ctx, 'b')}/quotations", json={
        "customer_id": ctx["customer_a"], "quotation_number": "Q-B1",
        "lines": [_line(ctx, quantity="1")]}).status_code == 404
    assert client.post(f"{_base(ctx, 'b')}/quotations", json={
        "customer_id": ctx["customer_b"], "quotation_number": "Q-B2",
        "lines": [_line(ctx, quantity="1")]}).status_code == 404
    # A's order does not leak into B's report.
    report = client.get(f"{_base(ctx, 'b')}/reports/summary")
    assert report.json()["orders"] == 0


def test_permission_denials(ctx):
    client = ctx["client"]
    order = _approved_order(ctx, number="SO-PERM", quantity="1")
    # HR: no sales access at all.
    _auth(ctx, "hr_a")
    assert client.get(f"{_base(ctx)}/orders").status_code == 403
    assert client.get(f"{_base(ctx)}/customers").status_code == 403
    # Sales pickers work without AR/inventory router access.
    _auth(ctx, "sales_user_a")
    assert client.get(f"{_base(ctx)}/customers").json()[0]["name"] \
        == "Customer One"
    assert client.get(f"{_base(ctx)}/items").status_code == 200
    assert client.get(f"{_base(ctx)}/warehouses").status_code == 200
    _auth(ctx, "hr_a")
    assert client.get(f"{_base(ctx)}/reports/summary").status_code == 403
    # Auditor: read-only.
    _auth(ctx, "auditor_a")
    assert client.get(f"{_base(ctx)}/orders").status_code == 200
    assert client.post(f"{_base(ctx)}/quotations", json={
        "customer_id": ctx["customer_a"], "quotation_number": "Q-AUD",
        "lines": [_line(ctx, quantity="1")]}).status_code == 403
    assert client.post(
        f"{_base(ctx)}/orders/{order['id']}/confirm", json={}
    ).status_code == 403
    # Finance: read + invoice post, but no sales write/approve.
    _auth(ctx, "finance_a")
    assert client.get(f"{_base(ctx)}/orders").status_code == 200
    assert client.post(f"{_base(ctx)}/orders", json={
        "customer_id": ctx["customer_a"], "order_number": "SO-FIN",
        "lines": [_line(ctx, quantity="1")]}).status_code == 403
    # GM may approve.
    _auth(ctx, "sales_user_a")
    gm_order = client.post(f"{_base(ctx)}/orders", json={
        "customer_id": ctx["customer_a"], "order_number": "SO-GM",
        "warehouse_id": ctx["warehouse_a"],
        "lines": [_line(ctx, quantity="1", discount="0", tax="0")]})
    gm_order = gm_order.json()
    client.post(f"{_base(ctx)}/orders/{gm_order['id']}/submit")
    _auth(ctx, "gm_a")
    assert client.post(
        f"{_base(ctx)}/orders/{gm_order['id']}/approve"
    ).json()["status"] == "approved"


def test_quotation_expiry_and_rejection(ctx):
    client = ctx["client"]
    _auth(ctx, "sales_user_a")
    quote = client.post(f"{_base(ctx)}/quotations", json={
        "customer_id": ctx["customer_a"], "quotation_number": "Q-OLD",
        "quotation_date": (date.today() - timedelta(days=10)).isoformat(),
        "valid_until": (date.today() - timedelta(days=1)).isoformat(),
        "lines": [_line(ctx, quantity="1")]})
    assert quote.status_code == 201, quote.text
    fetched = client.get(f"{_base(ctx)}/quotations/{quote.json()['id']}")
    assert fetched.json()["status"] == "expired"
    assert client.post(
        f"{_base(ctx)}/quotations/{quote.json()['id']}/send"
    ).status_code == 409


def test_migration_shape():
    path = (
        pathlib.Path(__file__).parents[1]
        / "migrations" / "versions"
        / "ent20261213c_sales_inventory.py"
    )
    spec = importlib.util.spec_from_file_location("ent_c_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213c"
    assert module.down_revision == "ent20261213b"
    assert len(module.NEW_TABLES) == 11
    assert "sales_orders" in module.NEW_TABLES
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "nullif(current_setting('app.company_id', true), '')" in source
