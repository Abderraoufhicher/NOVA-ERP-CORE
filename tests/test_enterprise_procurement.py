"""Enterprise batch 2: procurement + supplier foundation."""

import importlib.util
import pathlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import User
from app.procurement.inventory_models import InventoryWarehouse
from app.procurement.materials import MaterialCatalogItem
from app.procurement.models import (
    Company,
    CompanyMembership,
    ProcurementSupplier,
    PurchaseRequest,
    PurchaseRequestItem,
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
        bind=engine, autoflush=False, expire_on_commit=False
    )
    people = {
        "admin_a": ("a", "company_admin"),
        "mgr_a": ("a", "procurement_manager"),
        "user_a": ("a", "procurement_user"),
        "accounts_a": ("a", "accounts_manager"),
        "admin_b": ("b", "company_admin"),
        "outsider": (None, None),
    }
    with TestingSession() as db:
        companies = {"a": Company(name="Alpha"), "b": Company(name="Beta")}
        db.add_all(companies.values())
        db.flush()
        users, tokens = {}, {}
        for name, (company_key, role) in people.items():
            user = User(
                email=f"{name}@example.com", email_verified=True,
                full_name=name, hashed_password="x", role="client",
            )
            db.add(user)
            db.flush()
            users[name] = user.id
            if company_key:
                db.add(CompanyMembership(
                    company_id=companies[company_key].id, user_id=user.id,
                    role=role, is_active=True,
                ))
            tokens[name] = create_access_token(str(user.id), mfa_verified=True)
        warehouse = InventoryWarehouse(
            company_id=companies["a"].id, warehouse_code="WH1",
            name="Main", created_by=users["admin_a"],
        )
        db.add(warehouse)
        db.add(MaterialCatalogItem(
            company_id=companies["a"].id, item_no="STL-001",
            description="Steel plate 10mm", unit="kg",
            material_category="Steel", created_by=users["admin_a"],
        ))
        db.commit()
        data = {
            "company_a": companies["a"].id,
            "company_b": companies["b"].id,
            "warehouse_a": warehouse.id,
            "users": users,
            "tokens": tokens,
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
        {"Authorization": "Bearer " + ctx["tokens"][who]}
    )


def _base(ctx, company="a"):
    return f"/procurement/companies/{ctx[f'company_{company}']}"


def _create_supplier(ctx, who="admin_a", company="a", **overrides):
    _auth(ctx, who)
    payload = {
        "name": "Acme Supplies",
        "supplier_code": "SUP-1",
        "classification": "subcontractor",
        "contact_person": "Sara Khan",
        "email": "sales@acme.example",
        "phone": "+971500000001",
        "whatsapp": "+971500000002",
        "country": "AE",
        "address": "Dubai",
        "tax_registration_number": "TRN-100",
        "payment_terms_text": "Net 30",
    }
    payload.update(overrides)
    response = ctx["client"].post(f"{_base(ctx, company)}/suppliers", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_manual_po(ctx, supplier_id, who="user_a", **overrides):
    _auth(ctx, who)
    payload = {
        "supplier_id": supplier_id,
        "currency": "AED",
        "project_name": "Tower A",
        "project_reference": "PRJ-9",
        "cost_center": "CC-1",
        "warehouse_id": ctx["warehouse_a"],
        "delivery_days": 5,
        "items": [{
            "item_no": "STL-001",
            "item_description": "Steel plate 10mm",
            "quantity": "10",
            "unit": "kg",
            "unit_price": "100",
        }],
    }
    payload.update(overrides)
    response = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders", json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _issue_manual_po(ctx, po_id, who="mgr_a"):
    _auth(ctx, who)
    response = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po_id}/issue",
        json={"comment": "Issued for delivery"},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------- 1. supplier


def test_supplier_profile_extension_and_bank_masking(ctx):
    supplier = _create_supplier(
        ctx,
        bank_name="Test Bank",
        bank_account_number="1234567890",
        bank_iban="AE070331234567890123456",
    )
    assert supplier["classification"] == "subcontractor"
    assert supplier["contact_person"] == "Sara Khan"
    assert supplier["tax_registration_number"] == "TRN-100"
    assert supplier["status"] == "active"
    assert supplier["approval_status"] == "approved"
    # Admin sees full bank details.
    assert supplier["bank_account_number"] == "1234567890"
    assert supplier["bank_details_masked"] is False

    # procurement_user sees only a masked tail, never the full value.
    _auth(ctx, "user_a")
    rows = ctx["client"].get(f"{_base(ctx)}/suppliers").json()
    row = next(r for r in rows if r["id"] == supplier["id"])
    assert row["bank_details_masked"] is True
    assert row["bank_account_number"] == "****7890"
    assert "1234567890" not in str(row)
    assert "AE070331234567890123456" not in str(row)

    # procurement_manager is also masked (finance/admin only).
    _auth(ctx, "mgr_a")
    rows = ctx["client"].get(f"{_base(ctx)}/suppliers").json()
    assert rows[0]["bank_details_masked"] is True

    # accounts_manager (finance) sees full details.
    _auth(ctx, "accounts_a")
    rows = ctx["client"].get(f"{_base(ctx)}/suppliers").json()
    assert rows[0]["bank_account_number"] == "1234567890"

    # procurement_user cannot set/change bank details or approval.
    _auth(ctx, "user_a")
    response = ctx["client"].patch(
        f"{_base(ctx)}/suppliers/{supplier['id']}",
        json={"bank_account_number": "9999999999"},
    )
    assert response.status_code == 403
    response = ctx["client"].patch(
        f"{_base(ctx)}/suppliers/{supplier['id']}",
        json={"approval_status": "rejected"},
    )
    assert response.status_code == 403
    response = ctx["client"].post(
        f"{_base(ctx)}/suppliers",
        json={"name": "Sneaky Co", "bank_iban": "AE000000000000000000000"},
    )
    assert response.status_code == 403

    # Duplicate code per company is a 409; same code in company B is fine.
    _auth(ctx, "admin_a")
    response = ctx["client"].post(
        f"{_base(ctx)}/suppliers",
        json={"name": "Copy Co", "supplier_code": "SUP-1"},
    )
    assert response.status_code == 409
    other = _create_supplier(ctx, who="admin_b", company="b")
    assert other["supplier_code"] == "SUP-1"

    # Invalid classification rejected.
    _auth(ctx, "admin_a")
    response = ctx["client"].post(
        f"{_base(ctx)}/suppliers",
        json={"name": "Bad Class", "classification": "partner"},
    )
    assert response.status_code == 422


def test_supplier_payment_term_link_same_company_only(ctx):
    _auth(ctx, "admin_a")
    terms = ctx["client"].post(
        f"{_base(ctx)}/material-catalog/payment-terms",
        json={"description": "50% advance, 50% on delivery"},
    )
    assert terms.status_code == 201, terms.text
    term = terms.json()[0]
    # Description-based creation auto-names and auto-codes.
    assert term["name"].startswith("50% advance")
    assert term["code"].startswith("PT-")

    supplier = _create_supplier(
        ctx, supplier_code="SUP-2", payment_term_id=term["id"]
    )
    assert supplier["payment_term_id"] == term["id"]

    # A payment term from company B cannot be linked in company A.
    _auth(ctx, "admin_b")
    other_terms = ctx["client"].post(
        f"{_base(ctx, 'b')}/material-catalog/payment-terms",
        json={"description": "Net 60"},
    ).json()
    _auth(ctx, "admin_a")
    response = ctx["client"].post(
        f"{_base(ctx)}/suppliers",
        json={
            "name": "Cross Co", "supplier_code": "SUP-3",
            "payment_term_id": other_terms[0]["id"],
        },
    )
    assert response.status_code == 422


# ------------------------------------------------- 2. documents / audits


def test_supplier_documents_and_audit_reports(ctx):
    supplier = _create_supplier(ctx)
    _auth(ctx, "user_a")
    doc = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents",
        json={
            "title": "Trade licence", "document_type": "licence",
            "file_ref": "files/licence.pdf", "file_name": "licence.pdf",
        },
    )
    assert doc.status_code == 201, doc.text
    assert doc.json()["kind"] == "document"
    assert doc.json()["uploaded_by"] == ctx["users"]["user_a"]

    report = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/audit-reports",
        json={
            "title": "Annual supplier audit", "report_number": "AUD-2026-1",
            "audit_date": "2026-12-01", "findings": "Two minor findings",
            "file_ref": "files/audit1.pdf",
        },
    )
    assert report.status_code == 201, report.text
    report = report.json()
    assert report["kind"] == "audit_report"

    # Duplicate report number for same supplier+company -> 409.
    duplicate = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/audit-reports",
        json={
            "title": "Again", "report_number": "AUD-2026-1",
            "audit_date": "2026-12-02",
        },
    )
    assert duplicate.status_code == 409

    # Audit report without number/date -> 422.
    incomplete = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/audit-reports",
        json={"title": "No number"},
    )
    assert incomplete.status_code == 422

    # Edit before approval works; review approves; then immutable.
    edited = ctx["client"].patch(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents/{report['id']}",
        json={"findings": "Two minor findings, CAPA agreed"},
    )
    assert edited.status_code == 200
    # procurement_user cannot review.
    denied = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents/{report['id']}/review",
        json={"decision": "approved"},
    )
    assert denied.status_code == 403
    _auth(ctx, "mgr_a")
    reviewed = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents/{report['id']}/review",
        json={"decision": "approved", "review_notes": "Accepted"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "approved"
    assert reviewed.json()["reviewed_by"] == ctx["users"]["mgr_a"]

    _auth(ctx, "admin_a")
    immutable = ctx["client"].patch(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents/{report['id']}",
        json={"findings": "rewritten"},
    )
    assert immutable.status_code == 409
    undeletable = ctx["client"].delete(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents/{report['id']}"
    )
    assert undeletable.status_code == 409

    # Cross-company: B's admin cannot see A's supplier documents.
    _auth(ctx, "admin_b")
    assert ctx["client"].get(
        f"{_base(ctx)}/suppliers/{supplier['id']}/documents"
    ).status_code == 403
    assert ctx["client"].get(
        f"{_base(ctx, 'b')}/suppliers/{supplier['id']}/documents"
    ).status_code == 404


# ------------------------------------------------------- 3. evaluation


def test_supplier_evaluation_insufficient_then_scored(ctx):
    supplier = _create_supplier(ctx)
    _auth(ctx, "mgr_a")
    criteria = ctx["client"].get(
        f"{_base(ctx)}/supplier-evaluation-criteria"
    ).json()
    keys = {row["key"] for row in criteria}
    assert {"delivery_performance", "quality"} <= keys

    # No PO/receipt data and no manual scores: insufficient, no score.
    run = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/evaluations", json={}
    )
    assert run.status_code == 201, run.text
    run = run.json()
    assert run["status"] == "insufficient_data"
    assert run["overall_score"] is None
    assert "delivery_performance" in run["missing_criteria"]

    # Manual scores for manual criteria but still no delivery data.
    run = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/evaluations",
        json={"manual_scores": {
            "quality": "80", "price_competitiveness": "70",
            "service_responsiveness": "90",
        }},
    ).json()
    assert run["status"] == "insufficient_data"
    assert run["missing_criteria"] == ["delivery_performance"]

    # Deliver a PO on time, then delivery score is computed (100%).
    po = _create_manual_po(ctx, supplier["id"])
    _issue_manual_po(ctx, po["id"])
    _auth(ctx, "user_a")
    receipt = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={"po_number": po["po_number"], "receive_all_remaining": True},
    )
    assert receipt.status_code == 201, receipt.text

    _auth(ctx, "mgr_a")
    run = ctx["client"].post(
        f"{_base(ctx)}/suppliers/{supplier['id']}/evaluations",
        json={"manual_scores": {
            "quality": "80", "price_competitiveness": "70",
            "service_responsiveness": "90",
        }},
    ).json()
    assert run["status"] == "scored", run
    # (100*40 + 80*30 + 70*20 + 90*10) / 100 = 87
    assert Decimal(str(run["overall_score"])) == Decimal("87")
    assert run["computed_metrics"]["delivery"]["orders_evaluated"] == 1
    assert run["computed_metrics"]["delivery"]["on_time_percent"] == "100.00"

    history = ctx["client"].get(
        f"{_base(ctx)}/suppliers/{supplier['id']}/evaluations"
    ).json()
    assert len(history) == 3

    comparison = ctx["client"].get(
        f"{_base(ctx)}/supplier-evaluations/comparison"
    ).json()
    assert comparison["ranked"][0]["supplier_id"] == supplier["id"]
    assert Decimal(str(comparison["ranked"][0]["overall_score"])) == Decimal("87")

    # Cross-company evaluation access denied.
    _auth(ctx, "admin_b")
    assert ctx["client"].get(
        f"{_base(ctx, 'b')}/suppliers/{supplier['id']}/evaluations"
    ).status_code == 404


def test_evaluation_criteria_weights_configurable(ctx):
    _auth(ctx, "mgr_a")
    created = ctx["client"].post(
        f"{_base(ctx)}/supplier-evaluation-criteria",
        json={"key": "documentation", "name": "Documentation", "weight": "5"},
    )
    assert created.status_code == 201, created.text
    duplicate = ctx["client"].post(
        f"{_base(ctx)}/supplier-evaluation-criteria",
        json={"key": "documentation", "name": "Again", "weight": "5"},
    )
    assert duplicate.status_code == 409
    # procurement_user cannot change weights.
    _auth(ctx, "user_a")
    denied = ctx["client"].post(
        f"{_base(ctx)}/supplier-evaluation-criteria",
        json={"key": "other", "name": "Other", "weight": "5"},
    )
    assert denied.status_code == 403


# ---------------------------------------------------------------- 4. RFQ


def test_rfq_multi_supplier_contacts_and_honest_delivery(ctx):
    first = _create_supplier(ctx)
    second = _create_supplier(
        ctx, supplier_code="SUP-2", name="Beta Materials",
        email="hello@beta.example", whatsapp="+971500000009",
        contact_person="Omar",
    )
    # Approved purchase request with one item, created directly.
    with ctx["session_factory"]() as db:
        request = PurchaseRequest(
            company_id=ctx["company_a"], request_number="PR-1",
            requested_by=ctx["users"]["user_a"], status="approved",
        )
        db.add(request)
        db.flush()
        db.add(PurchaseRequestItem(
            company_id=ctx["company_a"],
            purchase_request_id=request.id,
            item_description="Steel plate", quantity=Decimal("10"),
            unit="kg",
        ))
        db.commit()
        request_id = request.id

    _auth(ctx, "user_a")
    rfq = ctx["client"].post(
        f"{_base(ctx)}/rfqs",
        json={
            "purchase_request_id": request_id,
            "title": "Steel RFQ",
            "supplier_ids": [first["id"], second["id"]],
            "channels": ["email", "whatsapp"],
        },
    )
    assert rfq.status_code == 201, rfq.text
    rfq = rfq.json()
    assert len(rfq["suppliers"]) == 4  # 2 suppliers x 2 channels
    by_supplier = {}
    for invitation in rfq["suppliers"]:
        by_supplier.setdefault(invitation["supplier_id"], invitation)
    # Email/WhatsApp/contact auto-pulled from supplier profiles.
    assert by_supplier[first["id"]]["supplier_email"] == "sales@acme.example"
    assert by_supplier[first["id"]]["supplier_whatsapp"] == "+971500000002"
    assert by_supplier[first["id"]]["contact_person"] == "Sara Khan"
    assert by_supplier[second["id"]]["supplier_email"] == "hello@beta.example"
    assert by_supplier[first["id"]]["delivery_status"] == "pending"

    # Issuing with no email/WhatsApp provider configured records
    # not_configured honestly (never a fake sent) and surfaces 503.
    issued = ctx["client"].post(f"{_base(ctx)}/rfqs/{rfq['id']}/issue")
    assert issued.status_code == 503, issued.text
    communications = ctx["client"].get(
        f"{_base(ctx)}/rfqs/{rfq['id']}/communications"
    ).json()
    assert communications
    assert {row["delivery_status"] for row in communications} == {
        "not_configured"
    }
    assert all(row["sent_at"] is None for row in communications)


# ----------------------------------------------------------------- 5. PO


def test_manual_po_discounts_tax_and_computed_status(ctx):
    supplier = _create_supplier(ctx)
    po = _create_manual_po(
        ctx, supplier["id"],
        discount_type="percent", discount_percent="10",
        stamp_ref="files/stamp.png", signature_ref="files/sig.png",
        notes="Handle with care",
        items=[{
            "item_no": "STL-001", "item_description": "Steel plate 10mm",
            "quantity": "10", "unit": "kg", "unit_price": "100",
            "discount_type": "percent", "discount_percent": "5",
            "tax_rate_percent": "5",
        }],
    )
    # Gross 1000, line discount 50, doc discount 10% of 950 = 95,
    # tax 5% of 950 = 47.50, total 1000 - 145 + 47.50 = 902.50.
    assert Decimal(str(po["subtotal"])) == Decimal("1000")
    assert Decimal(str(po["discount_amount"])) == Decimal("145")
    assert Decimal(str(po["tax_amount"])) == Decimal("47.5")
    assert Decimal(str(po["total_amount"])) == Decimal("902.5")
    assert po["computed_status"] == "draft"
    assert po["supplier_contact_name_snapshot"] == "Sara Khan"
    assert po["supplier_whatsapp_snapshot"] == "+971500000002"
    assert po["project_reference"] == "PRJ-9"
    assert po["stamp_ref"] == "files/stamp.png"
    line = po["items"][0]
    assert line["item_code"] == "STL-001"
    assert Decimal(str(line["remaining_quantity"])) == Decimal("10")
    assert Decimal(str(line["received_quantity"])) == Decimal("0")

    issued = _issue_manual_po(ctx, po["id"])
    assert issued["computed_status"] == "open"


def test_po_partial_receipt_cancel_remaining_and_close(ctx):
    supplier = _create_supplier(ctx)
    po = _create_manual_po(ctx, supplier["id"])
    _issue_manual_po(ctx, po["id"])
    item_id = po["items"][0]["id"]

    # Simplified receipt by PO number: partial 4 of 10.
    _auth(ctx, "user_a")
    receipt = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={
            "po_number": po["po_number"],
            "lines": [{"item_code": "STL-001", "quantity": "4"}],
        },
    )
    assert receipt.status_code == 201, receipt.text

    lookup = ctx["client"].get(
        f"{_base(ctx)}/purchase-order-lookup/{po['po_number']}"
    ).json()
    assert lookup["computed_status"] == "partially_received"
    assert Decimal(str(lookup["lines"][0]["received_quantity"])) == Decimal("4")
    assert Decimal(str(lookup["lines"][0]["remaining_quantity"])) == Decimal("6")

    # Financial edits are not accepted on the simplified receipt.
    rejected = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={
            "po_number": po["po_number"], "receive_all_remaining": True,
            "unit_price": "1",
        },
    )
    assert rejected.status_code == 422

    # Cancelling more than remaining violates received+cancelled<=ordered.
    _auth(ctx, "mgr_a")
    too_much = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/cancel-remaining",
        json={
            "reason": "Supplier cannot deliver balance",
            "lines": [{"item_id": item_id, "quantity": "7"}],
        },
    )
    assert too_much.status_code == 409

    cancelled = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/cancel-remaining",
        json={"reason": "Supplier cannot deliver balance"},
    )
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["computed_status"] == "received"
    assert Decimal(str(body["items"][0]["cancelled_quantity"])) == Decimal("6")
    assert Decimal(str(body["items"][0]["remaining_quantity"])) == Decimal("0")

    # Cancelled quantity can never be received afterwards.
    _auth(ctx, "user_a")
    late = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={
            "po_number": po["po_number"],
            "lines": [{"purchase_order_item_id": item_id, "quantity": "1"}],
        },
    )
    assert late.status_code == 409

    # Close, then computed status is closed.
    _auth(ctx, "mgr_a")
    closed = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/close",
        json={"reason": "Order complete, balance cancelled"},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["computed_status"] == "closed"


def test_po_amendment_supplier_change_and_reapproval(ctx):
    supplier = _create_supplier(ctx)
    replacement = _create_supplier(
        ctx, supplier_code="SUP-2", name="Replacement Co",
        email="rep@example.com", contact_person="Lina",
    )
    po = _create_manual_po(ctx, supplier["id"])
    _issue_manual_po(ctx, po["id"])

    # Supplier change pre-receipt: back to draft + reapproval flag.
    _auth(ctx, "user_a")
    amended = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/amend",
        json={
            "reason": "Original supplier withdrew",
            "supplier_id": replacement["id"],
        },
    )
    assert amended.status_code == 200, amended.text
    body = amended.json()
    assert body["supplier_id"] == replacement["id"]
    assert body["supplier_contact_name_snapshot"] == "Lina"
    assert body["requires_reapproval"] is True
    assert body["status"] == "draft"
    assert body["amendment_count"] == 1

    # Cannot issue before reapproval.
    _auth(ctx, "mgr_a")
    blocked = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/issue",
        json={"comment": "Reissue after amendment"},
    )
    assert blocked.status_code == 409

    # Maker-checker: amender (user_a is not a manager anyway); a
    # manager who amended cannot reapprove their own amendment.
    _auth(ctx, "mgr_a")
    amended_again = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/amend",
        json={"reason": "Price update", "lines": [{
            "item_id": po["items"][0]["id"], "unit_price": "90",
        }]},
    )
    assert amended_again.status_code == 200, amended_again.text
    assert Decimal(str(amended_again.json()["total_amount"])) == Decimal("900")
    own = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/reapprove",
        json={"reason": "Looks fine"},
    )
    assert own.status_code == 403

    _auth(ctx, "admin_a")
    reapproved = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/reapprove",
        json={"reason": "Reviewed amendment"},
    )
    assert reapproved.status_code == 200, reapproved.text
    assert reapproved.json()["requires_reapproval"] is False

    history = ctx["client"].get(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/amendments"
    ).json()
    assert [row["action"] for row in history] == [
        "amended", "amended", "reapproved",
    ]
    assert history[0]["reason"] == "Original supplier withdrew"

    # After receipt, amendment is blocked.
    _issue_manual_po(ctx, po["id"])
    _auth(ctx, "user_a")
    receipt = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={
            "po_number": po["po_number"],
            "lines": [{"item_code": "STL-001", "quantity": "1"}],
        },
    )
    assert receipt.status_code == 201, receipt.text
    blocked_amend = ctx["client"].post(
        f"{_base(ctx)}/manual-purchase-orders/{po['id']}/amend",
        json={"reason": "Too late", "notes": "x"},
    )
    assert blocked_amend.status_code == 409

    # Cross-company amendment denied / not found.
    _auth(ctx, "admin_b")
    assert ctx["client"].post(
        f"{_base(ctx, 'b')}/manual-purchase-orders/{po['id']}/amend",
        json={"reason": "Cross company"},
    ).status_code == 404


# ------------------------------------------------- 6. UoM / currency etc


def test_uom_catalog_conversions_and_currency(ctx):
    _auth(ctx, "user_a")
    units = ctx["client"].get(f"{_base(ctx)}/units-of-measure").json()
    codes = {row["code"] for row in units}
    assert {"kg", "g", "t", "l", "ml", "m", "cm", "m2", "pcs"} <= codes

    converted = ctx["client"].post(
        f"{_base(ctx)}/units-of-measure/convert",
        json={"quantity": "2.5", "from_unit": "t", "to_unit": "kg"},
    ).json()
    assert Decimal(str(converted["converted_quantity"])) == Decimal("2500")
    converted = ctx["client"].post(
        f"{_base(ctx)}/units-of-measure/convert",
        json={"quantity": "1500", "from_unit": "ml", "to_unit": "l"},
    ).json()
    assert Decimal(str(converted["converted_quantity"])) == Decimal("1.5")
    # Incompatible categories rejected.
    bad = ctx["client"].post(
        f"{_base(ctx)}/units-of-measure/convert",
        json={"quantity": "1", "from_unit": "kg", "to_unit": "m"},
    )
    assert bad.status_code == 422

    currencies = ctx["client"].get(f"{_base(ctx)}/currencies").json()
    assert currencies["default_currency"] == "AED"
    assert "USD" in {row["code"] for row in currencies["currencies"]}

    # Only admin sets the company default currency; ISO validated.
    denied = ctx["client"].patch(
        f"{_base(ctx)}/default-currency", json={"currency": "USD"}
    )
    assert denied.status_code == 403
    _auth(ctx, "admin_a")
    bad_code = ctx["client"].patch(
        f"{_base(ctx)}/default-currency", json={"currency": "XXX"}
    )
    assert bad_code.status_code == 422
    updated = ctx["client"].patch(
        f"{_base(ctx)}/default-currency", json={"currency": "sar"}
    )
    assert updated.status_code == 200
    assert updated.json()["default_currency"] == "SAR"


def test_item_lookup_and_mandatory_uom(ctx):
    _auth(ctx, "user_a")
    lookup = ctx["client"].get(
        f"{_base(ctx)}/item-lookup", params={"code": "stl-001"}
    )
    assert lookup.status_code == 200, lookup.text
    assert lookup.json()["description"] == "Steel plate 10mm"
    assert lookup.json()["unit"] == "kg"

    # Cross-company lookup finds nothing.
    _auth(ctx, "admin_b")
    assert ctx["client"].get(
        f"{_base(ctx, 'b')}/item-lookup", params={"code": "STL-001"}
    ).status_code == 404

    # UoM is mandatory on new material and inventory items.
    _auth(ctx, "admin_a")
    missing_unit = ctx["client"].post(
        f"{_base(ctx)}/material-catalog/items",
        json={"item_no": "NEW-1", "description": "No unit item"},
    )
    assert missing_unit.status_code == 422
    blank_unit = ctx["client"].post(
        f"{_base(ctx)}/material-catalog/items",
        json={"item_no": "NEW-1", "description": "Blank unit", "unit": "  "},
    )
    assert blank_unit.status_code == 422
    missing_inventory_unit = ctx["client"].post(
        f"{_base(ctx)}/inventory/items",
        json={"sku": "NEW-2", "name": "No unit inventory item"},
    )
    assert missing_inventory_unit.status_code == 422


def test_payment_term_description_only_and_cross_company(ctx):
    _auth(ctx, "admin_a")
    created = ctx["client"].post(
        f"{_base(ctx)}/material-catalog/payment-terms",
        json={"description": "Net 45 from invoice date"},
    )
    assert created.status_code == 201, created.text
    term = created.json()[0]
    assert term["name"] == "Net 45 from invoice date"
    assert term["code"].startswith("PT-NET-45")
    # Empty description+name rejected.
    empty = ctx["client"].post(
        f"{_base(ctx)}/material-catalog/payment-terms", json={}
    )
    assert empty.status_code == 422
    # Outsider denied everywhere new.
    _auth(ctx, "outsider")
    for path in (
        "/units-of-measure", "/currencies",
        "/supplier-evaluation-criteria", "/supplier-evaluations/comparison",
    ):
        assert ctx["client"].get(f"{_base(ctx)}{path}").status_code == 403


def test_receive_by_number_requires_inventory_write_role(ctx):
    # accounts_manager is in procurement READ_ROLES but may not
    # receive goods; the gate fires before PO lookup, so even a
    # nonexistent PO number yields 403 (no existence leak), while a
    # procurement_user passes the gate and gets the honest 404.
    _auth(ctx, "accounts_a")
    denied = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={"po_number": "NOPE-404", "receive_all_remaining": True},
    )
    assert denied.status_code == 403, denied.text
    _auth(ctx, "user_a")
    missing = ctx["client"].post(
        f"{_base(ctx)}/purchase-orders/receive-by-number",
        json={"po_number": "NOPE-404", "receive_all_remaining": True},
    )
    assert missing.status_code == 404, missing.text


# ------------------------------------------------------------ migration


def test_migration_shape():
    path = (
        pathlib.Path(__file__).parents[1]
        / "migrations" / "versions"
        / "ent20261213b_procurement_supplier_po.py"
    )
    spec = importlib.util.spec_from_file_location("ent_b_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "ent20261213b"
    assert module.down_revision == "ent20261213a"
    assert set(module.NEW_TABLES) == {
        "supplier_documents",
        "supplier_evaluation_criteria",
        "supplier_evaluations",
    }
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "nullif(current_setting('app.company_id', true), '')" in source
