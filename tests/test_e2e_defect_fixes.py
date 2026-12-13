"""E2E defect fixes: inventory/HR role alignment + AP reconciliation.

Covers the verification-evidence failures: warehouse_user (matrix
inventory OPERATE, no procurement) must work in Inventory without
seeing priced purchase orders; hr_manager must not read inventory
bins/movements but may read the member list; AP reconciliation on a
fresh company must not 409 on load order.
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder, ManualPurchaseOrderItem,
)
from app.procurement.general_ledger_models import LedgerAccount
from app.procurement.models import Company, CompanyMembership, ProcurementSupplier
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
        "admin": "company_admin",
        "warehouse": "warehouse_user",
        "hr": "hr_manager",
        "sales": "sales_user",
        "clerk": "accounts_clerk",
    }
    with TestingSession() as db:
        company = Company(name="Fresh Co", country="AE", currency="AED")
        db.add(company)
        db.flush()
        tokens, ids = {}, {}
        for name, role in people.items():
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            ids[name] = user.id
            db.add(CompanyMembership(company_id=company.id, user_id=user.id,
                                     role=role, is_active=True))
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        supplier = ProcurementSupplier(
            company_id=company.id, supplier_code="SUP-1", name="Supplier One")
        db.add(supplier)
        db.flush()
        po = ManualPurchaseOrder(
            company_id=company.id, supplier_id=supplier.id, po_number="MPO-1",
            status="issued", currency="AED", subtotal=Decimal(400),
            total_amount=Decimal(400), supplier_name_snapshot=supplier.name,
            created_by=ids["admin"])
        db.add(po)
        db.flush()
        db.add(ManualPurchaseOrderItem(
            company_id=company.id, purchase_order_id=po.id, item_no="SKU-1",
            item_description="Widget", quantity=Decimal(10), unit="ea",
            unit_price=Decimal(40), line_total=Decimal(400), currency="AED"))
        db.commit()
        data = {"company": company.id, "tokens": tokens,
                "session_factory": TestingSession}

    def override_db():
        with TestingSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        data["client"] = TestClient(app)
        yield data
    finally:
        app.dependency_overrides.pop(get_db, None)


def _get(ctx, who, path):
    return ctx["client"].get(
        f"/procurement/companies/{ctx['company']}{path}",
        headers={"Authorization": f"Bearer {ctx['tokens'][who]}"})


def test_warehouse_user_inventory_without_procurement_pricing(ctx):
    assert _get(ctx, "warehouse", "/inventory/movements").status_code == 200
    assert _get(ctx, "warehouse", "/inventory/bins").status_code == 200
    receiving = _get(ctx, "warehouse", "/inventory/receiving-orders")
    assert receiving.status_code == 200, receiving.text
    orders = receiving.json()
    assert [o["po_number"] for o in orders] == ["MPO-1"]
    assert orders[0]["source"] == "manual"
    assert orders[0]["items"][0]["item_no"] == "SKU-1"
    # No commercial data may leak to a role with no procurement access.
    blob = receiving.text
    for forbidden in ("unit_price", "line_total", "total_amount", "subtotal"):
        assert forbidden not in blob
    # Priced PO lists stay procurement-gated (matrix: no access).
    assert _get(ctx, "warehouse", "/purchase-orders").status_code == 403
    assert _get(ctx, "warehouse", "/manual-purchase-orders").status_code == 403


def test_hr_manager_no_inventory_but_member_read(ctx):
    assert _get(ctx, "hr", "/inventory/bins").status_code == 403
    assert _get(ctx, "hr", "/inventory/movements").status_code == 403
    assert _get(ctx, "hr", "/inventory/receiving-orders").status_code == 403
    members = _get(ctx, "hr", "/members")
    assert members.status_code == 200, members.text
    assert {m["role"] for m in members.json()} >= {"hr_manager", "warehouse_user"}
    # Read-only: inviting stays manager-only.
    invite = ctx["client"].post(
        f"/procurement/companies/{ctx['company']}/members/invite",
        json={"email": "new@example.com", "role": "viewer"},
        headers={"Authorization": f"Bearer {ctx['tokens']['hr']}"})
    assert invite.status_code == 403


def test_inventory_read_matrix_edges(ctx):
    # sales_user has matrix inventory READ; accounts_clerk does not.
    assert _get(ctx, "sales", "/inventory/bins").status_code == 200
    assert _get(ctx, "sales", "/inventory/movements").status_code == 200
    assert _get(ctx, "sales", "/inventory/receiving-orders").status_code == 403
    # accounts_clerk has no matrix inventory read, so bin layout
    # stays hidden; but it is in procurement READ_ROLES, so general
    # stock reads (movements/warehouses/...) remain available, as
    # tests/test_fix_read_roles.py requires.
    assert _get(ctx, "clerk", "/inventory/bins").status_code == 403
    assert _get(ctx, "clerk", "/inventory/movements").status_code == 200
    assert _get(ctx, "clerk", "/inventory/warehouses").status_code == 200


def test_ap_reconciliation_fresh_company_no_load_order_409(ctx):
    first = _get(ctx, "admin", "/accounts/reconciliation")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "matched"
    assert body["control_account_code"] == "2000"
    assert body["difference_base"] == "0.0000"
    # Idempotent: a second call provisions nothing new.
    second = _get(ctx, "admin", "/accounts/reconciliation")
    assert second.status_code == 200
    assert second.json()["control_account_id"] == body["control_account_id"]


def test_ap_reconciliation_not_configured_returns_nulls_not_zeros(ctx):
    # Default AP code 2000 taken by a non-system account: the control
    # account cannot be auto-provisioned, so balances/counts must be
    # null (unknown), never fabricated zeros reading as "matched".
    with ctx["session_factory"]() as db:
        db.add(LedgerAccount(
            company_id=ctx["company"], code="2000",
            name="Custom payables", account_type="liability",
            normal_balance="credit", system_key=None))
        db.commit()
    response = _get(ctx, "admin", "/accounts/reconciliation")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "not_configured"
    assert body["control_account_id"] is None
    for field in (
        "gl_control_balance_base", "supplier_subledger_balance_base",
        "difference_base", "source_journal_count",
        "source_reversal_count", "partial_payment_count",
        "partial_payment_unresolved_count",
    ):
        assert body[field] is None, field
