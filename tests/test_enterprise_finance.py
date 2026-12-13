"""Enterprise batch 5: finance (supplier advances, AP hardening,
unified payables/receivables) + fixed assets."""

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
from app.procurement.ar_models import ARCustomer, ARInvoice
from app.procurement.general_ledger_models import (
    FiscalPeriod, JournalEntry, LedgerAccount,
)
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
from app.security import create_access_token

ACCOUNTS = [
    ("1000", "Cash", "asset", "debit", "cash"),
    ("1100", "Trade receivables", "asset", "debit", "accounts_receivable"),
    ("1350", "Supplier advances", "asset", "debit", "supplier_advances"),
    ("1500", "Fixed assets at cost", "asset", "debit", "fixed_assets"),
    ("1510", "Accumulated depreciation", "asset", "debit",
     "accumulated_depreciation"),
    ("2000", "Trade payables", "liability", "credit", "accounts_payable"),
    ("4200", "Gain on asset disposal", "revenue", "credit",
     "asset_disposal_gain"),
    ("6000", "Operating expenses", "expense", "debit", "operating_expenses"),
    ("6100", "Depreciation expense", "expense", "debit",
     "depreciation_expense"),
    ("6110", "Impairment loss", "expense", "debit", "impairment_loss"),
    ("6120", "Loss on asset disposal", "expense", "debit",
     "asset_disposal_loss"),
]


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
        "finance_a": ("a", "finance_manager"),
        "gm_a": ("a", "general_manager"),
        "accounts_a": ("a", "accounts_manager"),
        "clerk_a": ("a", "accounts_clerk"),
        "procurement_a": ("a", "procurement_manager"),
        "auditor_a": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
        "finance_b": ("b", "finance_manager"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha", country="AE", currency="AED"),
            "b": Company(name="Beta", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, tokens, memberships = {}, {}, {}
        for name, (company_key, role) in people.items():
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            users[name] = user.id
            membership = CompanyMembership(
                company_id=companies[company_key].id, user_id=user.id,
                role=role, is_active=True)
            db.add(membership)
            db.flush()
            memberships[name] = membership.id
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        a = companies["a"].id
        supplier = ProcurementSupplier(
            company_id=a, supplier_code="SUP-1", name="Supplier One")
        supplier_b = ProcurementSupplier(
            company_id=companies["b"].id, supplier_code="SUP-1",
            name="Supplier One B")
        customer = ARCustomer(
            company_id=a, customer_code="C-1", name="Customer One")
        period = FiscalPeriod(
            company_id=a, name="FY", start_date=date(2025, 1, 1),
            end_date=date(2027, 12, 31), status="open")
        period_b = FiscalPeriod(
            company_id=companies["b"].id, name="FY",
            start_date=date(2025, 1, 1), end_date=date(2027, 12, 31),
            status="open")
        accounts = {}
        for code, name, kind, normal, key in ACCOUNTS:
            account = LedgerAccount(
                company_id=a, code=code, name=name, account_type=kind,
                normal_balance=normal, system_key=key, is_active=True)
            db.add(account)
            db.flush()
            accounts[key] = account.id
        db.add_all([supplier, supplier_b, customer, period, period_b])
        db.commit()
        data = {
            "company_a": a, "company_b": companies["b"].id,
            "supplier_a": supplier.id, "supplier_b": supplier_b.id,
            "customer_a": customer.id, "period_a": period.id,
            "accounts": accounts, "users": users, "tokens": tokens,
            "memberships": memberships, "session_factory": TestingSession,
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


def _co(ctx, company="a"):
    return f"/procurement/companies/{ctx[f'company_{company}']}"


def _manual_po(ctx, quantity="10", price="100"):
    _auth(ctx, "procurement_a")
    response = ctx["client"].post(
        f"{_co(ctx)}/manual-purchase-orders",
        json={
            "supplier_id": ctx["supplier_a"], "currency": "AED",
            "items": [{
                "item_description": "Widget", "quantity": quantity,
                "unit": "ea", "unit_price": price,
            }],
        })
    assert response.status_code == 201, response.text
    order = response.json()
    issued = ctx["client"].post(
        f"{_co(ctx)}/manual-purchase-orders/{order['id']}/issue",
        json={"comment": "issue it"})
    assert issued.status_code == 200, issued.text
    return issued.json()


def _upload_invoice(ctx, po_id, number="INV-1", total="1000", who="clerk_a"):
    _auth(ctx, who)
    return ctx["client"].post(
        f"{_co(ctx)}/accounts",
        data={
            "invoice_number": number, "supplier_id": ctx["supplier_a"],
            "currency": "AED", "subtotal": total, "tax_amount": "0",
            "total_amount": total, "purchase_order_id": po_id,
            "purchase_order_type": "manual",
            "invoice_date": "2026-06-01T00:00:00",
        },
        files={"file": ("inv.pdf", b"%PDF-1.4 test", "application/pdf")})


def _approve_and_post_invoice(ctx, invoice_id, total="1000"):
    _auth(ctx, "clerk_a")
    submitted = ctx["client"].post(
        f"{_co(ctx)}/accounts/{invoice_id}/submit-for-approval")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["approval_state"] == "pending_approval"
    _auth(ctx, "accounts_a")
    approved = ctx["client"].post(
        f"{_co(ctx)}/accounts/{invoice_id}/approve",
        json={"note": "po-only match reviewed"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["approval_state"] == "approved"
    prepared = ctx["client"].post(
        f"{_co(ctx)}/accounts/{invoice_id}/prepare-ledger-posting",
        json={
            "period_id": ctx["period_a"],
            "payable_account_id": ctx["accounts"]["accounts_payable"],
            "allocations": [{
                "account_id": ctx["accounts"]["operating_expenses"],
                "amount": total,
            }],
        })
    assert prepared.status_code == 201, prepared.text
    journal_id = prepared.json()["id"]
    _auth(ctx, "finance_a")
    posted = ctx["client"].post(
        f"{_co(ctx)}/ledger/entries/{journal_id}/post")
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "posted"
    return journal_id


def _post_journal(ctx, journal_id, who="finance_a"):
    _auth(ctx, who)
    response = ctx["client"].post(
        f"{_co(ctx)}/ledger/entries/{journal_id}/post")
    assert response.status_code == 200, response.text
    return response.json()


def test_advance_to_invoice_apply_e2e_and_duplicate_guards(ctx):
    client = ctx["client"]
    po = _manual_po(ctx)  # 10 x 100 = 1000
    invoice = _upload_invoice(ctx, po["id"])
    assert invoice.status_code == 201, invoice.text
    invoice = invoice.json()
    assert invoice["approval_state"] == "registered"

    # Duplicate supplier invoice number per company+supplier: 409.
    duplicate = _upload_invoice(ctx, po["id"])
    assert duplicate.status_code == 409, duplicate.text

    _approve_and_post_invoice(ctx, invoice["id"])

    _auth(ctx, "accounts_a")
    schedule = client.post(
        f"{_co(ctx)}/accounts/{invoice['id']}/installments",
        json={"installments": [
            {"amount": "600",
             "due_date": str(date.today() - timedelta(days=10))},
            {"amount": "400",
             "due_date": str(date.today() + timedelta(days=30))},
        ]})
    assert schedule.status_code == 201, schedule.text

    # Advance created by clerk; journal is a draft until finance posts.
    _auth(ctx, "clerk_a")
    advance = client.post(
        f"{_co(ctx)}/finance/supplier-advances",
        json={
            "supplier_id": ctx["supplier_a"],
            "manual_purchase_order_id": po["id"],
            "reference": "ADV-1", "amount": "700", "currency": "AED",
            "paid_date": str(date.today() - timedelta(days=20)),
        })
    assert advance.status_code == 201, advance.text
    advance = advance.json()
    assert advance["status"] == "open"
    assert advance["journal_status"] == "draft"

    # Cannot apply before the advance journal is posted.
    _auth(ctx, "finance_a")
    early = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/apply",
        json={"invoice_id": invoice["id"], "amount": "700"})
    assert early.status_code == 409, early.text

    _post_journal(ctx, advance["journal_entry_id"])

    # Clerk cannot apply (approve action); finance can.
    _auth(ctx, "clerk_a")
    denied = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/apply",
        json={"invoice_id": invoice["id"], "amount": "700"})
    assert denied.status_code == 403, denied.text

    _auth(ctx, "finance_a")
    applied = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/apply",
        json={"invoice_id": invoice["id"], "amount": "700",
              "idempotency_key": "apply-adv-1"})
    assert applied.status_code == 201, applied.text
    body = applied.json()
    assert body["advance"]["status"] == "applied"
    assert body["advance"]["remaining_amount"] == "0.0000"
    assert body["invoice_remaining_payable"] == "300.0000"
    # FIFO: 600 to the overdue installment, 100 to the next.
    assert [a["amount"] for a in body["applications"]] == [
        "600.0000", "100.0000"]

    # Idempotent replay does not apply twice.
    replay = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/apply",
        json={"invoice_id": invoice["id"], "amount": "700",
              "idempotency_key": "apply-adv-1"})
    assert replay.status_code == 201, replay.text
    assert replay.json()["idempotent_replay"] is True

    # A second, excess application is refused.
    excess = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/apply",
        json={"invoice_id": invoice["id"], "amount": "1"})
    assert excess.status_code == 409, excess.text

    _post_journal(ctx, body["journal_entry_id"])

    # Installments reflect the advance; unified view shows only 300 due
    # in the future (not_due), nothing overdue.
    _auth(ctx, "finance_a")
    installments = client.get(
        f"{_co(ctx)}/accounts/{invoice['id']}/installments").json()
    assert installments[0]["status"] == "paid"
    assert installments[0]["advance_applied_amount"] == "600.0000"
    assert installments[1]["remaining_amount"] == "300.0000"

    unified = client.get(f"{_co(ctx)}/finance/payables-receivables")
    assert unified.status_code == 200, unified.text
    items = unified.json()["items"]
    assert len(items) == 1
    assert items[0]["outstanding"] == "300.0000"
    assert items[0]["due_state"] == "not_due"
    assert items[0]["bucket"] == "current"

    outstanding = client.get(
        f"{_co(ctx)}/finance/supplier-advances/outstanding").json()
    assert outstanding["advances"] == []

    # Reversing the application restores the payable and the advance.
    application_id = body["applications"][0]["id"]
    reversed_ = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}"
        f"/applications/{application_id}/reverse",
        json={"reason": "applied to the wrong invoice"})
    assert reversed_.status_code == 200, reversed_.text
    assert reversed_.json()["advance"]["status"] == "open"
    assert reversed_.json()["advance"]["remaining_amount"] == "700.0000"
    # Reversal journals keep maker-checker: a different poster.
    _post_journal(ctx, reversed_.json()["reversal_entry_id"],
                  who="accounts_a")
    unified = client.get(
        f"{_co(ctx)}/finance/payables-receivables",
        params={"direction": "payable"}).json()
    assert sum(Decimal(i["outstanding"]) for i in unified["items"]) == 1000


def test_over_po_exception_requires_finance_or_gm_with_reason(ctx):
    client = ctx["client"]
    po = _manual_po(ctx)  # eligible 1000
    first = _upload_invoice(ctx, po["id"], number="INV-A", total="800")
    assert first.status_code == 201, first.text
    _auth(ctx, "accounts_a")
    approved = client.post(
        f"{_co(ctx)}/accounts/{first.json()['id']}/approve",
        json={"note": "reviewed"})
    assert approved.status_code == 200, approved.text

    # Partial invoices accumulate: 800 + 400 > 1000 eligible.
    second = _upload_invoice(ctx, po["id"], number="INV-B", total="400")
    assert second.status_code == 201, second.text
    second_id = second.json()["id"]

    _auth(ctx, "accounts_a")
    blocked = client.post(
        f"{_co(ctx)}/accounts/{second_id}/approve",
        json={"note": "reviewed"})
    assert blocked.status_code == 409, blocked.text

    # accounts_manager cannot grant the exception.
    denied = client.post(
        f"{_co(ctx)}/accounts/{second_id}/approve",
        json={"over_po_exception": True,
              "exception_reason": "price increase agreed"})
    assert denied.status_code == 403, denied.text

    # finance_manager needs a recorded reason.
    _auth(ctx, "finance_a")
    no_reason = client.post(
        f"{_co(ctx)}/accounts/{second_id}/approve",
        json={"over_po_exception": True})
    assert no_reason.status_code == 422, no_reason.text

    granted = client.post(
        f"{_co(ctx)}/accounts/{second_id}/approve",
        json={"over_po_exception": True,
              "exception_reason": "supplier price increase approved "
                                  "by GM in writing"})
    assert granted.status_code == 200, granted.text
    exception = granted.json()["over_po_exception"]
    assert exception["reason"].startswith("supplier price increase")
    assert exception["eligible_amount"] == "1000.0000"
    assert exception["cumulative_amount"] == "1200.0000"


def test_approval_posting_sod_and_procurement_cannot_post(ctx):
    client = ctx["client"]
    po = _manual_po(ctx)
    # Uploaded by accounts_manager: same person cannot approve while
    # another eligible approver exists.
    invoice = _upload_invoice(ctx, po["id"], who="accounts_a")
    assert invoice.status_code == 201, invoice.text
    invoice_id = invoice.json()["id"]
    _auth(ctx, "accounts_a")
    self_approve = client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/approve",
        json={"note": "reviewed"})
    assert self_approve.status_code == 403, self_approve.text

    # Procurement cannot approve, prepare or post the invoice journal.
    _auth(ctx, "procurement_a")
    assert client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/approve",
        json={"note": "x"}).status_code == 403
    assert client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/prepare-ledger-posting",
        json={"period_id": ctx["period_a"],
              "payable_account_id": ctx["accounts"]["accounts_payable"],
              "allocations": [{
                  "account_id": ctx["accounts"]["operating_expenses"],
                  "amount": "1000"}]}).status_code == 403

    _auth(ctx, "gm_a")
    approved = client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/approve",
        json={"note": "GM reviewed"})
    assert approved.status_code == 200, approved.text

    _auth(ctx, "finance_a")
    prepared = client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/prepare-ledger-posting",
        json={"period_id": ctx["period_a"],
              "payable_account_id": ctx["accounts"]["accounts_payable"],
              "allocations": [{
                  "account_id": ctx["accounts"]["operating_expenses"],
                  "amount": "1000"}]})
    assert prepared.status_code == 201, prepared.text
    journal_id = prepared.json()["id"]

    _auth(ctx, "procurement_a")
    assert client.post(
        f"{_co(ctx)}/ledger/entries/{journal_id}/post"
    ).status_code == 403
    # Auditor is read-only in finance.
    _auth(ctx, "auditor_a")
    assert client.post(
        f"{_co(ctx)}/ledger/entries/{journal_id}/post"
    ).status_code == 403
    assert client.get(
        f"{_co(ctx)}/finance/payables-receivables").status_code == 200
    assert client.post(
        f"{_co(ctx)}/finance/supplier-advances",
        json={"supplier_id": ctx["supplier_a"], "reference": "ADV-X",
              "amount": "10", "currency": "AED",
              "paid_date": str(date.today())}).status_code == 403


def test_unified_receivables_aging_and_filters(ctx):
    client = ctx["client"]
    today = date.today()
    with ctx["session_factory"]() as db:
        journal = JournalEntry(
            company_id=ctx["company_a"], period_id=ctx["period_a"],
            entry_number="JE-AR-1", entry_date=today - timedelta(days=50),
            description="Sales invoice SI-1", currency="AED",
            base_currency="AED", exchange_rate=Decimal("1"),
            status="posted", reference_type="ar_invoice",
            reference_id="pending", idempotency_key="ar-invoice:test-1",
            request_hash="0" * 64, created_by=ctx["users"]["admin_a"])
        db.add(journal)
        db.flush()
        invoice = ARInvoice(
            company_id=ctx["company_a"], customer_id=ctx["customer_a"],
            invoice_number="SI-1", invoice_date=today - timedelta(days=50),
            due_date=today - timedelta(days=45), currency="AED",
            subtotal=Decimal("500"), tax_amount=Decimal("0"),
            total_amount=Decimal("500"), status="posted",
            journal_entry_id=journal.id,
            created_by=ctx["users"]["admin_a"])
        db.add(invoice)
        db.flush()
        journal.reference_id = invoice.id
        db.commit()

    _auth(ctx, "finance_a")
    unified = client.get(
        f"{_co(ctx)}/finance/payables-receivables",
        params={"direction": "receivable", "due_state": "overdue"})
    assert unified.status_code == 200, unified.text
    items = unified.json()["items"]
    assert len(items) == 1
    assert items[0]["bucket"] == "31_60"
    assert items[0]["days_overdue"] == 45
    assert items[0]["outstanding"] == "500.0000"
    assert items[0]["party_name"] == "Customer One"

    filtered = client.get(
        f"{_co(ctx)}/finance/payables-receivables",
        params={"direction": "receivable", "due_state": "not_due"})
    assert filtered.json()["items"] == []


def test_fixed_asset_capitalize_depreciate_idempotent_dispose(ctx):
    client = ctx["client"]
    po = _manual_po(ctx, quantity="1", price="12000")
    invoice = _upload_invoice(ctx, po["id"], number="INV-FA", total="12000")
    assert invoice.status_code == 201, invoice.text
    invoice_id = invoice.json()["id"]
    _auth(ctx, "accounts_a")
    assert client.post(
        f"{_co(ctx)}/accounts/{invoice_id}/approve",
        json={"note": "reviewed"}).status_code == 200

    _auth(ctx, "finance_a")
    asset = client.post(
        f"{_co(ctx)}/fixed-assets/capitalize",
        json={
            "ap_invoice_id": invoice_id, "asset_code": "FA-001",
            "name": "CNC machine", "category": "machinery",
            "acquisition_date": "2026-01-15", "useful_life_months": 12,
            "location": "Workshop 1",
            "responsible_membership_id": ctx["memberships"]["finance_a"],
        })
    assert asset.status_code == 201, asset.text
    asset = asset.json()
    assert asset["acquisition_cost"] == "12000.0000"
    assert asset["net_book_value"] == "12000.0000"
    assert asset["supplier_id"] == ctx["supplier_a"]

    # Duplicate capitalization of the same invoice is refused.
    duplicate = client.post(
        f"{_co(ctx)}/fixed-assets/capitalize",
        json={"ap_invoice_id": invoice_id, "asset_code": "FA-002",
              "category": "machinery", "useful_life_months": 12})
    assert duplicate.status_code == 409, duplicate.text
    # Duplicate asset code is refused.
    duplicate_code = client.post(
        f"{_co(ctx)}/fixed-assets",
        json={"asset_code": "FA-001", "name": "Other",
              "category": "machinery", "acquisition_date": "2026-01-15",
              "acquisition_cost": "100", "currency": "AED",
              "useful_life_months": 12})
    assert duplicate_code.status_code == 409, duplicate_code.text

    # Depreciation: Feb + Mar 2026, 1000/month straight line.
    run1 = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 2})
    assert run1.status_code == 201, run1.text
    assert run1.json()["amount"] == "1000.0000"
    replay = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 2})
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == run1.json()["id"]
    assert replay.json()["idempotent_replay"] is True

    # Skipping a month is refused.
    skipped = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 4})
    assert skipped.status_code == 409, skipped.text

    run2 = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 3})
    assert run2.status_code == 201, run2.text
    assert run2.json()["asset"]["accumulated_depreciation"] == "2000.0000"
    assert run2.json()["asset"]["net_book_value"] == "10000.0000"

    # Disposal blocked until depreciation journals are posted.
    blocked = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/dispose",
        json={"disposal_date": "2026-04-10", "proceeds": "11000",
              "reason": "sold to another workshop"})
    assert blocked.status_code == 409, blocked.text
    _post_journal(ctx, run1.json()["journal_entry_id"])
    _post_journal(ctx, run2.json()["journal_entry_id"])

    # Maintenance + document history.
    maintenance = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/maintenance",
        json={"maintenance_date": "2026-03-20",
              "description": "Annual service", "cost": "250"})
    assert maintenance.status_code == 201, maintenance.text
    document = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/documents",
        json={"document_type": "warranty", "title": "Warranty card",
              "reference": "docs/warranty-fa001.pdf"})
    assert document.status_code == 201, document.text

    disposed = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/dispose",
        json={"disposal_date": "2026-04-10", "proceeds": "11000",
              "reason": "sold to another workshop"})
    assert disposed.status_code == 200, disposed.text
    body = disposed.json()
    assert body["asset"]["status"] == "sold"
    assert body["gain_loss"] == "1000.0000"
    _post_journal(ctx, body["journal_entry_id"])

    detail = client.get(f"{_co(ctx)}/fixed-assets/{asset['id']}").json()
    assert len(detail["depreciation_runs"]) == 2
    assert len(detail["maintenance"]) == 1
    assert len(detail["documents"]) == 1
    assert detail["events"][0]["event_type"] == "sale"


def test_asset_transfer_impairment_declining_and_cross_company(ctx):
    client = ctx["client"]
    _auth(ctx, "finance_a")
    asset = client.post(
        f"{_co(ctx)}/fixed-assets",
        json={
            "asset_code": "FA-100", "name": "Delivery van",
            "category": "vehicles", "acquisition_date": "2026-01-10",
            "acquisition_cost": "24000", "currency": "AED",
            "depreciation_method": "declining_balance",
            "useful_life_months": 24, "residual_value": "2000",
            "location": "Depot A",
        })
    assert asset.status_code == 201, asset.text
    asset = asset.json()

    # Double-declining: 24000 * 2/24 = 2000 first month.
    run = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 2})
    assert run.status_code == 201, run.text
    assert run.json()["amount"] == "2000.0000"

    transferred = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/transfer",
        json={"transfer_date": "2026-03-01", "to_location": "Depot B",
              "reason": "route reorganisation"})
    assert transferred.status_code == 200, transferred.text
    assert transferred.json()["asset"]["location"] == "Depot B"
    assert transferred.json()["event"]["from_location"] == "Depot A"

    impaired = client.post(
        f"{_co(ctx)}/fixed-assets/{asset['id']}/impair",
        json={"impairment_date": "2026-03-15", "amount": "2000",
              "reason": "accident damage reduced recoverable amount"})
    assert impaired.status_code == 200, impaired.text
    assert impaired.json()["asset"]["net_book_value"] == "20000.0000"
    assert impaired.json()["asset"]["status"] == "impaired"

    # Cross-company: company B finance sees nothing of company A.
    _auth(ctx, "finance_b")
    assert client.get(
        f"{_co(ctx, 'b')}/fixed-assets/{asset['id']}").status_code == 404
    assert client.get(
        f"{_co(ctx, 'b')}/fixed-assets").json()["assets"] == []
    assert client.get(
        f"{_co(ctx, 'b')}/finance/supplier-advances").json() == []
    # Company A asset id under company B path cannot be depreciated.
    assert client.post(
        f"{_co(ctx, 'b')}/fixed-assets/{asset['id']}/depreciate",
        json={"period_year": 2026, "period_month": 3}).status_code == 404
    # Advance for company A supplier under company B is refused.
    assert client.post(
        f"{_co(ctx, 'b')}/finance/supplier-advances",
        json={"supplier_id": ctx["supplier_a"], "reference": "ADV-B",
              "amount": "10", "currency": "AED",
              "paid_date": str(date.today())}).status_code == 404


def test_advance_cancel_and_outstanding_report(ctx):
    client = ctx["client"]
    _auth(ctx, "clerk_a")
    advance = client.post(
        f"{_co(ctx)}/finance/supplier-advances",
        json={"supplier_id": ctx["supplier_a"], "reference": "ADV-C",
              "amount": "500", "currency": "AED",
              "paid_date": str(date.today() - timedelta(days=100))})
    assert advance.status_code == 201, advance.text
    advance = advance.json()

    _auth(ctx, "finance_a")
    outstanding = client.get(
        f"{_co(ctx)}/finance/supplier-advances/outstanding").json()
    assert len(outstanding["advances"]) == 1
    assert outstanding["advances"][0]["bucket"] == "over_90"
    assert outstanding["totals"][0]["amount"] == "500.0000"

    cancelled = client.post(
        f"{_co(ctx)}/finance/supplier-advances/{advance['id']}/cancel",
        json={"reason": "supplier refunded the advance"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    # Its draft journal can no longer be posted.
    _auth(ctx, "finance_a")
    assert client.post(
        f"{_co(ctx)}/ledger/entries/{advance['journal_entry_id']}/post"
    ).status_code == 409


def test_migration_shape():
    path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "migrations" / "versions"
        / "ent20261213e_finance_fixed_assets.py")
    spec = importlib.util.spec_from_file_location("ent_e", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213e"
    assert module.down_revision == "ent20261213d"
    assert set(module.NEW_TABLES) == {
        "supplier_advances", "supplier_advance_applications",
        "fixed_assets", "fixed_asset_depreciation_runs",
        "fixed_asset_events", "fixed_asset_maintenance",
        "fixed_asset_documents"}
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "tenant_isolation" in source
