
import pytest
from pydantic import ValidationError
from decimal import Decimal
from datetime import date

from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

# Register all SQLAlchemy models.
import app.main  # noqa: F401

from app.db import Base
from app.models import User
from app.procurement.models import (
    Company,
    CompanyMembership,
    ProcurementSupplier,
)
from app.procurement.projects import (
    Project, ProjectMembership, ProjectUpdate, ProjectMemberUpdate,
    update_project, update_project_member, project_cost_summary,
)
from app.procurement.materials import MaterialCatalogItem
from app.procurement.accounts_models import AccountsInvoice, AccountsInvoiceLine
from app.procurement.accounts import (
    InvoiceLinesCreate,
    _persist_invoice_lines,
    _refresh_match,
    InvoiceLedgerPosting,
    InvoiceReview,
    approve_invoice,
    prepare_invoice_ledger_posting,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder,
    ManualPurchaseOrderItem,
    ManualPurchaseOrderAudit,
    ManualPurchaseOrderCreate,
    IssueManualPurchaseOrderRequest,
    CancelManualPurchaseOrderRequest,
    create_manual_purchase_order,
    issue_manual_purchase_order,
    cancel_manual_purchase_order,
)
from app.procurement.purchase_order_audit import (
    ManualPurchaseOrderUpdate,
    update_manual_purchase_order_draft,
)
from app.procurement.inventory import (
    ReceiptCreate,
    ReceiptInspectionStatusUpdate,
    get_purchase_order_received_quantities,
    receive_purchase_order,
    update_supplier_return_status,
)
from app.procurement.general_ledger_models import (
    FiscalPeriod, LedgerAccount, JournalEntry, JournalLine,
)
from app.procurement.general_ledger import post_entry
from app.procurement.inventory_models import (
    InventoryItem,
    InventoryBalance,
    InventoryWarehouse,
    ProcurementReceiptInspection,
    InventoryCostTransaction,
    InventoryInvoiceCostSettlement,
    ManualInventoryReceipt,
    ManualInventoryReceiptLine,
)


@pytest.fixture
def procurement_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    with Session(engine, expire_on_commit=False) as db:
        manager = User(
            phone="+971500000001",
            full_name="Procurement Manager",
            hashed_password="test-password",
            role="client",
        )
        buyer = User(
            phone="+971500000002",
            full_name="Procurement Buyer",
            hashed_password="test-password",
            role="client",
        )
        company = Company(
            name="NOVA Test Company",
            country="AE",
            currency="AED",
        )

        db.add_all([manager, buyer, company])
        db.flush()

        project = Project(
            company_id=company.id,
            code="PRJ-TEST",
            name="Test Construction Project",
            status="active",
            currency="AED",
            created_by=manager.id,
        )
        db.add(project)
        db.flush()

        db.add_all([
            CompanyMembership(
                company_id=company.id,
                user_id=manager.id,
                role="procurement_manager",
                is_active=True,
            ),
            CompanyMembership(
                company_id=company.id,
                user_id=buyer.id,
                role="procurement_user",
                is_active=True,
            ),
        ])

        supplier = ProcurementSupplier(
            company_id=company.id,
            name="Test Steel Supplier",
            supplier_code="TEST-001",
            is_active=True,
        )
        db.add(supplier)
        db.commit()

        yield {
            "db": db,
            "manager": manager,
            "buyer": buyer,
            "company": company,
            "supplier": supplier,
            "project": project,
        }

    Base.metadata.drop_all(engine)
    engine.dispose()


def create_payload(supplier_id, project_id=None):
    return ManualPurchaseOrderCreate(
        supplier_id=supplier_id,
        project_id=project_id,
        currency="AED",
        project_name="Test Construction Project",
        cost_center="CC-100",
        tax_amount=Decimal("15"),
        discount_amount=Decimal("10"),
        payment_terms="30 days",
        delivery_terms="Delivered to site",
        delivery_days=7,
        delivery_location="Dubai, UAE",
        items=[
            {
                "item_description": "Steel Round Bar",
                "specification": "Grade S275",
                "category": "Structural Steel",
                "quantity": Decimal("3"),
                "unit": "TON",
                "unit_price": Decimal("100"),
            },
            {
                "item_description": "Steel Plate",
                "specification": "Grade S275",
                "category": "Steel Plates",
                "quantity": Decimal("2"),
                "unit": "PCS",
                "unit_price": Decimal("50"),
            },
        ],
    )


def post_pending_receipt_cost_journals(context):
    db = context["db"]
    company_id = context["company"].id
    pending = db.scalars(select(InventoryCostTransaction).where(
        InventoryCostTransaction.company_id == company_id,
        InventoryCostTransaction.journal_entry_id.is_not(None),
        InventoryCostTransaction.accounting_status == "draft_created",
    )).all()
    for transaction in pending:
        post_entry(company_id, transaction.journal_entry_id, context["manager"], db)


def create_order(context):
    return create_manual_purchase_order(
        company_id=context["company"].id,
        payload=create_payload(context["supplier"].id),
        user=context["manager"],
        db=context["db"],
    )


def test_create_manual_po_saves_project_categories_and_totals(
    procurement_db,
):
    context = procurement_db
    db = context["db"]

    result = create_order(context)

    assert result["status"] == "draft"
    assert result["project_name"] == "Test Construction Project"
    assert result["cost_center"] == "CC-100"
    assert result["currency"] == "AED"

    assert Decimal(str(result["subtotal"])) == Decimal("400.0000")
    assert Decimal(str(result["tax_amount"])) == Decimal("15.0000")
    assert Decimal(str(result["discount_amount"])) == Decimal("10.0000")
    assert Decimal(str(result["total_amount"])) == Decimal("405.0000")

    assert len(result["items"]) == 2

    categories_by_description = {
        item["item_description"]: item["category"]
        for item in result["items"]
    }

    assert categories_by_description == {
        "Steel Round Bar": "Structural Steel",
        "Steel Plate": "Steel Plates",
    }

    saved = db.get(ManualPurchaseOrder, result["id"])
    assert saved is not None
    assert saved.created_by == context["manager"].id

    audit = db.scalar(
        select(ManualPurchaseOrderAudit).where(
            ManualPurchaseOrderAudit.purchase_order_id == saved.id
        )
    )
    assert audit is not None
    assert audit.action == "created"
    assert audit.actor_id == context["manager"].id


def test_update_manual_draft_changes_items_totals_and_audit(
    procurement_db,
):
    context = procurement_db
    db = context["db"]

    created = create_order(context)

    update_payload = ManualPurchaseOrderUpdate(
        supplier_id=context["supplier"].id,
        currency="AED",
        project_name="Updated Construction Project",
        cost_center="CC-200",
        tax_amount=Decimal("20"),
        discount_amount=Decimal("5"),
        payment_terms="45 days",
        delivery_terms="Delivered to revised site",
        delivery_days=10,
        delivery_location="Abu Dhabi, UAE",
        reason="Updated quantities and project details",
        items=[
            {
                "item_description": "Updated Steel Round Bar",
                "specification": "Grade S355",
                "category": "Structural Steel",
                "quantity": Decimal("4"),
                "unit": "TON",
                "unit_price": Decimal("120"),
                "notes": "Revised quantity",
            },
        ],
    )

    updated = update_manual_purchase_order_draft(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=update_payload,
        user=context["manager"],
        db=db,
    )

    assert updated["status"] == "draft"
    assert updated["project_name"] == "Updated Construction Project"
    assert updated["cost_center"] == "CC-200"
    assert updated["payment_terms_snapshot"] == "45 days"
    assert updated["delivery_days_snapshot"] == 10

    assert Decimal(str(updated["subtotal"])) == Decimal("480.0000")
    assert Decimal(str(updated["tax_amount"])) == Decimal("20.0000")
    assert Decimal(str(updated["discount_amount"])) == Decimal("5.0000")
    assert Decimal(str(updated["total_amount"])) == Decimal("495.0000")

    assert len(updated["items"]) == 1
    assert updated["items"][0]["item_description"] == (
        "Updated Steel Round Bar"
    )
    assert updated["items"][0]["category"] == "Structural Steel"
    assert Decimal(str(updated["items"][0]["line_total"])) == (
        Decimal("480.0000")
    )

    audit = db.scalar(
        select(ManualPurchaseOrderAudit).where(
            ManualPurchaseOrderAudit.purchase_order_id == created["id"],
            ManualPurchaseOrderAudit.action == "updated",
        )
    )

    assert audit is not None
    assert audit.actor_id == context["manager"].id
    assert audit.reason == "Updated quantities and project details"
    assert audit.before_state["project_name"] == "Test Construction Project"
    assert audit.after_state["project_name"] == "Updated Construction Project"
    assert len(audit.before_state["items"]) == 2
    assert len(audit.after_state["items"]) == 1


def test_issued_manual_po_cannot_be_updated(procurement_db):
    context = procurement_db
    created = create_order(context)

    issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved for supplier issuance"
        ),
        user=context["manager"],
        db=context["db"],
    )

    update_payload = ManualPurchaseOrderUpdate(
        **create_payload(context["supplier"].id).model_dump(),
        reason="Attempt to modify an issued order",
    )

    with pytest.raises(HTTPException) as error:
        update_manual_purchase_order_draft(
            company_id=context["company"].id,
            order_id=created["id"],
            payload=update_payload,
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 409

    saved = context["db"].get(ManualPurchaseOrder, created["id"])
    assert saved.status == "issued"


def test_issue_manual_po_records_user_date_and_audit(procurement_db):
    context = procurement_db
    result = create_order(context)

    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=result["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved for supplier issuance"
        ),
        user=context["manager"],
        db=context["db"],
    )

    assert issued["status"] == "issued"
    assert issued["issued_by"] == context["manager"].id
    assert issued["issued_at"] is not None

    audits = context["db"].scalars(
        select(ManualPurchaseOrderAudit).where(
            ManualPurchaseOrderAudit.purchase_order_id == result["id"]
        )
    ).all()

    assert any(a.action == "issued" for a in audits)


def test_cancellation_records_reason_user_and_audit(procurement_db):
    context = procurement_db
    result = create_order(context)

    cancelled = cancel_manual_purchase_order(
        company_id=context["company"].id,
        order_id=result["id"],
        payload=CancelManualPurchaseOrderRequest(
            reason="Supplier could not meet delivery deadline"
        ),
        user=context["manager"],
        db=context["db"],
    )

    assert cancelled["status"] == "cancelled"
    assert cancelled["cancellation_reason"] == (
        "Supplier could not meet delivery deadline"
    )
    assert cancelled["cancelled_by"] == context["manager"].id
    assert cancelled["cancelled_at"] is not None

    audit = context["db"].scalar(
        select(ManualPurchaseOrderAudit).where(
            ManualPurchaseOrderAudit.purchase_order_id == result["id"],
            ManualPurchaseOrderAudit.action == "cancelled",
        )
    )

    assert audit is not None
    assert audit.actor_id == context["manager"].id
    assert audit.reason == "Supplier could not meet delivery deadline"


def test_invalid_or_empty_cancellation_reason_is_rejected():
    with pytest.raises(Exception):
        CancelManualPurchaseOrderRequest(reason="  ")


def test_discount_cannot_exceed_subtotal_plus_tax(procurement_db):
    context = procurement_db
    payload = create_payload(context["supplier"].id)
    payload.discount_amount = Decimal("9999")

    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 422


def test_procurement_user_cannot_issue_purchase_order(procurement_db):
    context = procurement_db
    result = create_order(context)

    with pytest.raises(HTTPException) as error:
        issue_manual_purchase_order(
            company_id=context["company"].id,
            order_id=result["id"],
            payload=IssueManualPurchaseOrderRequest(
                comment="Attempted issue"
            ),
            user=context["buyer"],
            db=context["db"],
        )

    assert error.value.status_code == 403

    saved = context["db"].get(ManualPurchaseOrder, result["id"])
    assert saved.status == "draft"


def test_already_issued_order_cannot_be_issued_again(procurement_db):
    context = procurement_db
    result = create_order(context)

    issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=result["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="First issue"
        ),
        user=context["manager"],
        db=context["db"],
    )

    with pytest.raises(HTTPException) as error:
        issue_manual_purchase_order(
            company_id=context["company"].id,
            order_id=result["id"],
            payload=IssueManualPurchaseOrderRequest(
                comment="Second issue"
            ),
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 409


def test_cancelled_order_cannot_be_cancelled_again(procurement_db):
    context = procurement_db
    result = create_order(context)

    cancel_manual_purchase_order(
        company_id=context["company"].id,
        order_id=result["id"],
        payload=CancelManualPurchaseOrderRequest(
            reason="First cancellation"
        ),
        user=context["manager"],
        db=context["db"],
    )

    with pytest.raises(HTTPException) as error:
        cancel_manual_purchase_order(
            company_id=context["company"].id,
            order_id=result["id"],
            payload=CancelManualPurchaseOrderRequest(
                reason="Second cancellation"
            ),
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 409



def test_issued_manual_purchase_order_can_be_received_and_tracked(
    procurement_db,
):
    context = procurement_db
    db = context["db"]

    created = create_order(context)
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved for material delivery"
        ),
        user=context["manager"],
        db=db,
    )

    assert issued["status"] == "issued"
    po_line = issued["items"][0]

    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="MAIN",
        name="Main warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-MANUAL-001",
            lines=[
                {
                    "purchase_order_item_id": po_line["id"],
                    "quantity": "1.25",
                }
            ],
        ),
        user=context["manager"],
        db=db,
    )

    assert receipt["purchase_order_id"] == issued["id"]
    assert receipt["purchase_order_number"] == issued["po_number"]
    assert receipt["purchase_order_type"] == "manual"
    assert receipt["lines"][0]["quantity_received"] == "1.25"

    saved_receipt = db.get(ManualInventoryReceipt, receipt["receipt_id"])
    assert saved_receipt is not None
    assert saved_receipt.purchase_order_id == issued["id"]

    saved_lines = db.query(ManualInventoryReceiptLine).filter_by(
        receipt_id=receipt["receipt_id"]
    ).all()
    assert len(saved_lines) == 1
    assert saved_lines[0].purchase_order_item_id == po_line["id"]

    progress = get_purchase_order_received_quantities(
        company_id=context["company"].id,
        purchase_order_id=issued["id"],
        purchase_order_type="manual",
        user=context["manager"],
        db=db,
    )
    tracked = next(
        line for line in progress["lines"]
        if line["purchase_order_item_id"] == po_line["id"]
    )
    assert Decimal(tracked["received_quantity"]) == Decimal("1.25")
    expected_remaining = Decimal(str(po_line["quantity"])) - Decimal("1.25")
    assert Decimal(tracked["remaining_quantity"]) == expected_remaining



def test_manual_po_partial_receipt_rejects_overreceipt_and_closes_on_final_receipt(
    procurement_db,
):
    context = procurement_db
    db = context["db"]

    created = create_order(context)
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved for staged delivery"
        ),
        user=context["manager"],
        db=db,
    )
    po_line = issued["items"][0]
    ordered_quantity = Decimal(str(po_line["quantity"]))
    first_quantity = ordered_quantity - Decimal("0.25")
    assert first_quantity > 0

    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="STAGED",
        name="Staged receipt warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    first_receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-STAGED-001",
            lines=[{
                "purchase_order_item_id": po_line["id"],
                "quantity": str(first_quantity),
            }],
        ),
        user=context["manager"],
        db=db,
    )
    assert Decimal(first_receipt["lines"][0]["remaining_after_receipt"]) == Decimal("0.25")

    with pytest.raises(HTTPException) as cancel_error:
        cancel_manual_purchase_order(
            company_id=context["company"].id,
            order_id=issued["id"],
            payload=CancelManualPurchaseOrderRequest(
                reason="Attempted cancellation after partial delivery"
            ),
            user=context["manager"],
            db=db,
        )
    assert cancel_error.value.status_code == 409
    assert db.get(ManualPurchaseOrder, issued["id"]).status == "issued"

    with pytest.raises(HTTPException) as error:
        receive_purchase_order(
            company_id=context["company"].id,
            data=ReceiptCreate(
                warehouse_id=warehouse.id,
                purchase_order_id=issued["id"],
                purchase_order_type="manual",
                receipt_number="GRN-STAGED-OVER",
                lines=[{
                    "purchase_order_item_id": po_line["id"],
                    "quantity": "0.50",
                }],
            ),
            user=context["manager"],
            db=db,
        )
    assert error.value.status_code == 409
    db.rollback()

    assert db.query(ManualInventoryReceipt).filter_by(
        company_id=context["company"].id,
        receipt_number="GRN-STAGED-OVER",
    ).first() is None

    final_receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-STAGED-002",
            lines=[
                {"purchase_order_item_id": po_line["id"], "quantity": "0.25"},
                {"purchase_order_item_id": issued["items"][1]["id"],
                 "quantity": str(issued["items"][1]["quantity"])},
            ],
        ),
        user=context["manager"],
        db=db,
    )
    assert Decimal(final_receipt["lines"][0]["remaining_after_receipt"]) == Decimal("0")

    saved_order = db.get(ManualPurchaseOrder, issued["id"])
    assert saved_order.status == "received"
    assert db.query(ManualInventoryReceipt).filter_by(
        company_id=context["company"].id,
        purchase_order_id=issued["id"],
        status="posted",
    ).count() == 2


def test_catalog_linked_manual_po_persists_catalog_number_and_requires_matching_unit(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    catalog_item = MaterialCatalogItem(
        company_id=context["company"].id,
        item_no="RB-025",
        description="Steel round bar 25mm",
        unit="TON",
        material_category="Structural Steel",
        is_active=True,
        created_by=context["manager"].id,
    )
    db.add(catalog_item)
    db.commit()

    payload = ManualPurchaseOrderCreate(
        supplier_id=context["supplier"].id,
        currency="AED",
        items=[{
            "catalog_item_id": catalog_item.id,
            "item_description": "Steel round bar 25mm",
            "quantity": Decimal("2"),
            "unit": "TON",
            "unit_price": Decimal("100"),
        }],
    )
    created = create_manual_purchase_order(
        company_id=context["company"].id,
        payload=payload,
        user=context["manager"],
        db=db,
    )
    assert created["items"][0]["item_no"] == "RB-025"

    saved_line = db.query(ManualPurchaseOrderItem).filter_by(
        purchase_order_id=created["id"]
    ).one()
    assert saved_line.catalog_item_id == catalog_item.id
    assert saved_line.company_id == context["company"].id
    assert saved_line.item_no == "RB-025"

    invalid_payload = ManualPurchaseOrderCreate(
        supplier_id=context["supplier"].id,
        currency="AED",
        items=[{
            "catalog_item_id": catalog_item.id,
            "item_description": "Steel round bar 25mm",
            "quantity": Decimal("1"),
            "unit": "PCS",
            "unit_price": Decimal("100"),
        }],
    )
    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=invalid_payload,
            user=context["manager"],
            db=db,
        )
    assert error.value.status_code == 422



def test_catalog_linked_manual_po_receiving_reuses_one_inventory_item(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    catalog_item = MaterialCatalogItem(
        company_id=context["company"].id,
        item_no="RB-050",
        description="Steel round bar 50mm",
        unit="TON",
        material_category="Structural Steel",
        is_active=True,
        created_by=context["manager"].id,
    )
    db.add(catalog_item)
    db.commit()

    payload = ManualPurchaseOrderCreate(
        supplier_id=context["supplier"].id,
        currency="AED",
        items=[{
            "catalog_item_id": catalog_item.id,
            "item_description": "Steel round bar 50mm",
            "quantity": Decimal("2"),
            "unit": "TON",
            "unit_price": Decimal("120"),
        }],
    )
    created = create_manual_purchase_order(
        company_id=context["company"].id,
        payload=payload,
        user=context["manager"],
        db=db,
    )
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved catalog-linked material order"
        ),
        user=context["manager"],
        db=db,
    )
    po_line = issued["items"][0]
    invoice = AccountsInvoice(
        company_id=context["company"].id,
        purchase_order_id=None,
        manual_purchase_order_id=issued["id"],
        supplier_id=context["supplier"].id,
        invoice_number="INV-CATALOG-001",
        currency="AED",
        subtotal=Decimal("120"),
        tax_amount=Decimal("0"),
        total_amount=Decimal("120"),
        status="pending_review",
        match_status="not_matched",
        original_filename="invoice.pdf",
        content_type="application/pdf",
        file_size=5,
        file_data=b"%PDF-",
        uploaded_by=context["manager"].id,
    )
    db.add(invoice)
    db.flush()
    _persist_invoice_lines(
        db,
        context["company"].id,
        invoice,
        InvoiceLinesCreate(lines=[{
            "manual_purchase_order_item_id": po_line["id"],
            "quantity": "1",
            "unit": po_line["unit"],
            "unit_price": "120",
            "tax_amount": "0",
        }]),
    )
    db.commit()
    _refresh_match(db, invoice)
    assert invoice.match_status == "awaiting_receipt"

    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="CATALOG",
        name="Catalog-linked warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    first = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-CATALOG-001",
            lines=[{
                "purchase_order_item_id": po_line["id"],
                "quantity": "0.5",
            }],
        ),
        user=context["manager"],
        db=db,
    )
    second = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-CATALOG-002",
            lines=[{
                "purchase_order_item_id": po_line["id"],
                "quantity": "0.5",
            }],
        ),
        user=context["manager"],
        db=db,
    )

    assert first["lines"][0]["item_id"] == second["lines"][0]["item_id"]
    stock_items = db.query(InventoryItem).filter_by(
        company_id=context["company"].id,
        material_catalog_item_id=catalog_item.id,
    ).all()
    assert len(stock_items) == 1
    assert stock_items[0].sku == "RB-050"
    assert stock_items[0].unit == "TON"
    _refresh_match(db, invoice)
    assert invoice.match_status == "matched"


def test_manual_po_rejects_catalog_material_from_another_company(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    other_company = Company(
        name="Other NOVA Company",
        country="AE",
        currency="AED",
    )
    db.add(other_company)
    db.flush()
    foreign_material = MaterialCatalogItem(
        company_id=other_company.id,
        item_no="FOREIGN-001",
        description="Foreign company material",
        unit="PCS",
        is_active=True,
        created_by=context["manager"].id,
    )
    db.add(foreign_material)
    db.commit()

    payload = ManualPurchaseOrderCreate(
        supplier_id=context["supplier"].id,
        currency="AED",
        items=[{
            "catalog_item_id": foreign_material.id,
            "item_description": "Foreign company material",
            "quantity": Decimal("1"),
            "unit": "PCS",
            "unit_price": Decimal("1"),
        }],
    )
    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=db,
        )
    assert error.value.status_code == 422



def test_invoice_lines_match_po_price_and_posted_manual_receipts(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    created = create_order(context)
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Issue order for invoice three-way match"
        ),
        user=context["manager"],
        db=db,
    )
    po_line = next(
        item for item in issued["items"]
        if item["item_description"] == "Steel Round Bar"
    )
    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="3WAY",
        name="Three-way match warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    invoice = AccountsInvoice(
        company_id=context["company"].id,
        purchase_order_id=None,
        manual_purchase_order_id=issued["id"],
        supplier_id=context["supplier"].id,
        invoice_number="INV-3WAY-001",
        currency="AED",
        subtotal=Decimal("97.5"),
        tax_amount=Decimal("3.75"),
        total_amount=Decimal("101.25"),
        status="pending_review",
        match_status="not_matched",
        original_filename="invoice.pdf",
        content_type="application/pdf",
        file_size=5,
        file_data=b"%PDF-",
        uploaded_by=context["manager"].id,
    )
    db.add(invoice)
    db.flush()
    _persist_invoice_lines(
        db,
        context["company"].id,
        invoice,
        InvoiceLinesCreate(lines=[{
            "manual_purchase_order_item_id": po_line["id"],
            "quantity": "1",
            "unit": po_line["unit"],
            "unit_price": "97.5",
            "tax_amount": "3.75",
        }]),
    )
    _refresh_match(db, invoice)
    assert invoice.match_status == "awaiting_receipt", invoice.match_notes
    db.commit()

    receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-3WAY-001",
            lines=[{
                "purchase_order_item_id": po_line["id"],
                "quantity": "1",
            }],
        ),
        user=context["manager"],
        db=db,
    )
    post_pending_receipt_cost_journals(context)
    _refresh_match(db, invoice)
    assert invoice.match_status == "matched"
    assert "Three-way match passed" in invoice.match_notes
    receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id, purchase_order_id=issued["id"],
            purchase_order_type="manual", receipt_number="GRN-3WAY-002",
            lines=[{"purchase_order_item_id": po_line["id"], "quantity": "2"}],
        ),
        user=context["manager"], db=db,
    )
    post_pending_receipt_cost_journals(context)

    price_variance_invoice = AccountsInvoice(
        company_id=context["company"].id,
        purchase_order_id=None,
        manual_purchase_order_id=issued["id"],
        supplier_id=context["supplier"].id,
        invoice_number="INV-3WAY-002",
        currency="AED",
        subtotal=Decimal("98.5"),
        tax_amount=Decimal("3.79"),
        total_amount=Decimal("102.29"),
        status="pending_review",
        match_status="not_matched",
        original_filename="invoice-2.pdf",
        content_type="application/pdf",
        file_size=5,
        file_data=b"%PDF-",
        uploaded_by=context["manager"].id,
    )
    db.add(price_variance_invoice)
    db.flush()
    _persist_invoice_lines(
        db,
        context["company"].id,
        price_variance_invoice,
        InvoiceLinesCreate(lines=[{
            "manual_purchase_order_item_id": po_line["id"],
            "quantity": "1",
            "unit": po_line["unit"],
            "unit_price": "98.5",
            "tax_amount": "3.79",
        }]),
    )
    _refresh_match(db, price_variance_invoice)
    assert price_variance_invoice.match_status == "price_variance"
    assert "PO net unit price" in price_variance_invoice.match_notes

    tax_variance_invoice = AccountsInvoice(
        company_id=context["company"].id,
        purchase_order_id=None,
        manual_purchase_order_id=issued["id"],
        supplier_id=context["supplier"].id,
        invoice_number="INV-3WAY-003",
        currency="AED",
        subtotal=Decimal("100"),
        tax_amount=Decimal("4.5"),
        total_amount=Decimal("104.5"),
        status="pending_review",
        match_status="not_matched",
        original_filename="invoice-3.pdf",
        content_type="application/pdf",
        file_size=5,
        file_data=b"%PDF-",
        uploaded_by=context["manager"].id,
    )
    db.add(tax_variance_invoice)
    db.flush()
    _persist_invoice_lines(
        db,
        context["company"].id,
        tax_variance_invoice,
        InvoiceLinesCreate(lines=[{
            "manual_purchase_order_item_id": po_line["id"],
            "quantity": "1",
            "unit": po_line["unit"],
            "unit_price": "100",
            "tax_amount": "4.5",
        }]),
    )
    _refresh_match(db, tax_variance_invoice)
    assert tax_variance_invoice.match_status == "exception", tax_variance_invoice.match_notes
    assert "tax variance" in tax_variance_invoice.match_notes



def test_material_catalog_foreign_keys_are_company_scoped(procurement_db):
    db = procurement_db["db"]
    inspector = inspect(db.get_bind())

    inventory_fks = {
        fk["name"]: fk
        for fk in inspector.get_foreign_keys("inventory_items")
    }
    assert "fk_inventory_item_company_catalog_material" in inventory_fks
    assert inventory_fks["fk_inventory_item_company_catalog_material"]["constrained_columns"] == [
        "company_id",
        "material_catalog_item_id",
    ]
    assert inventory_fks["fk_inventory_item_company_catalog_material"]["referred_columns"] == [
        "company_id",
        "id",
    ]

    manual_line_fks = {
        fk["name"]: fk
        for fk in inspector.get_foreign_keys("procurement_manual_purchase_order_items")
    }
    assert "fk_manual_po_item_company_catalog_material" in manual_line_fks
    assert "fk_manual_po_item_company_order" in manual_line_fks
    assert manual_line_fks["fk_manual_po_item_company_catalog_material"]["constrained_columns"] == [
        "company_id",
        "catalog_item_id",
    ]
    assert manual_line_fks["fk_manual_po_item_company_order"]["constrained_columns"] == [
        "company_id",
        "purchase_order_id",
    ]


def test_supplier_invoice_clears_grni_by_exact_receipt_and_records_price_variance(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    created = create_manual_purchase_order(
        company_id=context["company"].id,
        payload=ManualPurchaseOrderCreate(
            supplier_id=context["supplier"].id,
            currency="USD",
            items=[{
                "item_description": "Copper cable",
                "quantity": Decimal("1"),
                "unit": "M",
                "unit_price": Decimal("10"),
            }],
        ),
        user=context["manager"],
        db=db,
    )
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(comment="Approved for receipt-cost test"),
        user=context["manager"],
        db=db,
    )
    po_line = issued["items"][0]
    period = FiscalPeriod(
        company_id=context["company"].id,
        name="FY2026",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
        status="open",
    )
    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="GRNI",
        name="GRNI test warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add_all([period, warehouse])
    db.commit()

    first_receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-GRNI-001",
            exchange_rate=Decimal("3.6"),
            lines=[{"purchase_order_item_id": po_line["id"], "quantity": "0.5"}],
        ),
        user=context["manager"],
        db=db,
    )
    second_receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-GRNI-002",
            exchange_rate=Decimal("3.8"),
            lines=[{"purchase_order_item_id": po_line["id"], "quantity": "0.5"}],
        ),
        user=context["manager"],
        db=db,
    )
    assert first_receipt["lines"][0]["item_id"] == second_receipt["lines"][0]["item_id"]


    payable = LedgerAccount(
        company_id=context["company"].id,
        code="2000",
        name="Accounts Payable",
        account_type="liability",
        normal_balance="credit",
        system_key="accounts_payable",
    )
    db.add(payable)
    db.commit()

    membership = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == context["company"].id,
        CompanyMembership.user_id == context["manager"].id,
    ))
    membership.role = "company_admin"
    invoice_reviewer = User(
        phone="+971500000099",
        full_name="Independent Accounts Reviewer",
        hashed_password="test-password",
        role="client",
    )
    db.add(invoice_reviewer)
    db.flush()
    db.add(CompanyMembership(
        company_id=context["company"].id,
        user_id=invoice_reviewer.id,
        role="accounts_manager",
        is_active=True,
    ))
    db.commit()

    settlements = []
    for index, invoice_rate in enumerate((Decimal("3.7"), Decimal("3.9")), start=1):
        invoice = AccountsInvoice(
            company_id=context["company"].id,
            purchase_order_id=None,
            manual_purchase_order_id=issued["id"],
            supplier_id=context["supplier"].id,
            invoice_number=f"INV-GRNI-{index:03d}",
            currency="USD",
            subtotal=Decimal("5"),
            tax_amount=Decimal("0"),
            total_amount=Decimal("5"),
            status="pending_review",
            match_status="not_matched",
            original_filename="invoice.pdf",
            content_type="application/pdf",
            file_size=5,
            file_data=b"%PDF-",
            uploaded_by=context["manager"].id,
        )
        db.add(invoice)
        db.flush()
        _persist_invoice_lines(
            db,
            context["company"].id,
            invoice,
            InvoiceLinesCreate(lines=[{
                "manual_purchase_order_item_id": po_line["id"],
                "quantity": "0.5",
                "unit": po_line["unit"],
                "unit_price": "10",
                "tax_amount": "0",
            }]),
        )
        db.commit()
        _refresh_match(db, invoice)
        assert invoice.match_status == "matched"

        approve_invoice(
            company_id=context["company"].id,
            invoice_id=invoice.id,
            payload=InvoiceReview(note="Three-way match reviewed"),
            db=db,
            user=invoice_reviewer,
        )
        posting_payload = InvoiceLedgerPosting(
            period_id=period.id,
            payable_account_id=payable.id,
            exchange_rate=invoice_rate,
            allocations=[{
                "invoice_line_id": db.scalar(select(AccountsInvoiceLine.id).where(
                    AccountsInvoiceLine.invoice_id == invoice.id
                )),
                "account_id": db.scalar(select(LedgerAccount.id).where(
                    LedgerAccount.company_id == context["company"].id,
                    LedgerAccount.system_key == "inventory",
                )),
                "amount": Decimal("5"),
            }],
        )
        if index == 1:
            with pytest.raises(HTTPException) as preparation_error:
                prepare_invoice_ledger_posting(
                    company_id=context["company"].id,
                    invoice_id=invoice.id,
                    payload=posting_payload,
                    db=db,
                    user=context["manager"],
                )
            assert preparation_error.value.status_code == 409
            db.rollback()
            receipt_journals = db.scalars(select(JournalEntry).where(
                JournalEntry.company_id == context["company"].id,
                JournalEntry.reference_type == "inventory_cost",
            ).order_by(JournalEntry.entry_date, JournalEntry.id)).all()
            assert len(receipt_journals) == 2
            for receipt_journal in receipt_journals:
                post_entry(
                    company_id=context["company"].id,
                    entry_id=receipt_journal.id,
                    user=context["manager"],
                    db=db,
                )
        result = prepare_invoice_ledger_posting(
            company_id=context["company"].id,
            invoice_id=invoice.id,
            payload=posting_payload,
            db=db,
            user=context["manager"],
        )
        assert result["inventory_grni_lines_settled"] == 1
        invoice_journal = db.scalar(select(JournalEntry).where(
            JournalEntry.company_id == context["company"].id,
            JournalEntry.reference_type == "supplier_invoice",
            JournalEntry.reference_id == invoice.id,
        ))
        post_entry(
            company_id=context["company"].id,
            entry_id=invoice_journal.id,
            user=context["manager"],
            db=db,
        )
        settlement = db.scalar(select(InventoryInvoiceCostSettlement).where(
            InventoryInvoiceCostSettlement.invoice_id == invoice.id
        ))
        settlements.append(settlement)
        assert settlement is not None
        assert len(settlement.receipt_cost_allocations) == 1
        assert Decimal(settlement.receipt_cost_allocations[0]["quantity"]) == Decimal("0.5")

    assert settlements[0].grni_amount_base == Decimal("18.0000")
    assert settlements[0].price_variance_base == Decimal("0.5000")
    assert settlements[1].grni_amount_base == Decimal("19.0000")
    assert settlements[1].price_variance_base == Decimal("0.5000")
    assert settlements[0].receipt_cost_allocations[0]["cost_transaction_id"] != settlements[1].receipt_cost_allocations[0]["cost_transaction_id"]
    assert db.scalar(select(func.count(JournalEntry.id)).where(
        JournalEntry.company_id == context["company"].id,
        JournalEntry.reference_type == "supplier_invoice",
    )) == 2



def test_manual_po_discount_cannot_exceed_merchandise_subtotal(
    procurement_db,
):
    context = procurement_db
    payload = create_payload(context["supplier"].id)
    # The previous rule incorrectly allowed discounts to consume tax.
    payload.discount_amount = Decimal("401")

    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 422
    assert "merchandise subtotal" in str(error.value.detail).lower()


def test_manual_po_draft_update_rejects_discount_above_subtotal(
    procurement_db,
):
    context = procurement_db
    created = create_order(context)
    payload = create_payload(context["supplier"].id)
    payload.discount_amount = Decimal("401")
    update_payload = ManualPurchaseOrderUpdate(
        **payload.model_dump(),
        reason="Correct discount exceeding merchandise value",
    )

    with pytest.raises(HTTPException) as error:
        update_manual_purchase_order_draft(
            company_id=context["company"].id,
            order_id=created["id"],
            payload=update_payload,
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 422
    saved = context["db"].get(ManualPurchaseOrder, created["id"])
    assert Decimal(str(saved.discount_amount)) == Decimal("10.0000")



def test_manual_po_rejects_zero_merchandise_subtotal(procurement_db):
    context = procurement_db
    payload = create_payload(context["supplier"].id)
    for item in payload.items:
        item.unit_price = Decimal("0")

    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 422
    assert "subtotal" in str(error.value.detail).lower()


def test_manual_purchase_order_currency_requires_three_ascii_letters():
    valid = ManualPurchaseOrderCreate(
        supplier_id="supplier-id",
        currency="usd",
        items=[{
            "item_description": "Test material",
            "quantity": Decimal("1"),
            "unit": "each",
            "unit_price": Decimal("10"),
        }],
    )
    assert valid.currency == "USD"

    for invalid_currency in ("1$?", "US1", "A B", "US"):
        with pytest.raises(ValidationError):
            ManualPurchaseOrderCreate(
                supplier_id="supplier-id",
                currency=invalid_currency,
                items=[{
                    "item_description": "Test material",
                    "quantity": Decimal("1"),
                    "unit": "each",
                    "unit_price": Decimal("10"),
                }],
            )

def test_manual_purchase_order_issue_rejects_supplier_deactivated_after_creation(
    procurement_db,
):
    context = procurement_db
    created = create_order(context)

    context["supplier"].is_active = False
    context["db"].commit()

    with pytest.raises(HTTPException) as error:
        issue_manual_purchase_order(
            company_id=context["company"].id,
            order_id=created["id"],
            payload=IssueManualPurchaseOrderRequest(
                comment="Attempt to issue to a deactivated supplier"
            ),
            user=context["manager"],
            db=context["db"],
        )

    assert error.value.status_code == 409
    assert "supplier" in str(error.value.detail).lower()
    assert "inactive" in str(error.value.detail).lower()
    assert context["db"].get(ManualPurchaseOrder, created["id"]).status == "draft"



def test_manual_po_quality_rejection_only_posts_accepted_quantity_and_tracks_collection(
    procurement_db,
):
    context = procurement_db
    db = context["db"]
    created = create_order(context)
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(
            comment="Approved for quality-controlled delivery"
        ),
        user=context["manager"],
        db=db,
    )
    po_line = issued["items"][0]
    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="QUALITY",
        name="Quality inspection warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    receipt = receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-QUALITY-001",
            lines=[{
                "purchase_order_item_id": po_line["id"],
                "quantity": "1.50",
                "accepted_quantity": "0.75",
                "rejection_reason": "Damaged packaging",
            }],
        ),
        user=context["manager"],
        db=db,
    )

    line = receipt["lines"][0]
    assert Decimal(line["quantity_delivered"]) == Decimal("1.50")
    assert Decimal(line["quantity_received"]) == Decimal("0.75")
    assert Decimal(line["quantity_rejected"]) == Decimal("0.75")
    assert line["return_status"] == "awaiting_supplier_collection"

    inspection = db.scalar(select(ProcurementReceiptInspection).where(
        ProcurementReceiptInspection.company_id == context["company"].id,
        ProcurementReceiptInspection.manual_receipt_id == receipt["receipt_id"],
        ProcurementReceiptInspection.manual_purchase_order_item_id == po_line["id"],
    ))
    assert inspection is not None
    assert inspection.return_status == "awaiting_supplier_collection"
    assert inspection.rejection_reason == "Damaged packaging"

    stock_quantity = db.scalar(select(func.coalesce(func.sum(InventoryBalance.quantity), 0)).where(
        InventoryBalance.company_id == context["company"].id,
        InventoryBalance.warehouse_id == warehouse.id,
        InventoryBalance.item_id == line["item_id"],
    ))
    assert Decimal(str(stock_quantity)) == Decimal("0.75")

    progress = get_purchase_order_received_quantities(
        company_id=context["company"].id,
        purchase_order_id=issued["id"],
        purchase_order_type="manual",
        user=context["manager"],
        db=db,
    )
    tracked = next(
        row for row in progress["lines"]
        if row["purchase_order_item_id"] == po_line["id"]
    )
    assert Decimal(tracked["received_quantity"]) == Decimal("0.75")
    assert Decimal(tracked["remaining_quantity"]) == (
        Decimal(str(po_line["quantity"])) - Decimal("0.75")
    )
    assert db.get(ManualPurchaseOrder, issued["id"]).status == "issued"

    collected = update_supplier_return_status(
        company_id=context["company"].id,
        inspection_id=inspection.id,
        payload=ReceiptInspectionStatusUpdate(status="collected"),
        user=context["manager"],
        db=db,
    )
    assert collected["return_status"] == "collected"
    assert collected["status_updated_by"] == context["manager"].id
    assert db.get(ProcurementReceiptInspection, inspection.id).return_status == "collected"



def test_manual_purchase_order_can_link_tenant_project_and_snapshot_name(procurement_db):
    context = procurement_db
    payload = create_payload(context["supplier"].id, context["project"].id)

    created = create_manual_purchase_order(
        company_id=context["company"].id,
        payload=payload,
        user=context["manager"],
        db=context["db"],
    )

    saved = context["db"].get(ManualPurchaseOrder, created["id"])
    assert saved.project_id == context["project"].id
    assert saved.project_name == context["project"].name
    assert created["project_id"] == context["project"].id


def test_manual_purchase_order_rejects_project_from_another_company(procurement_db):
    context = procurement_db
    other_company = Company(name="Other Company", country="AE", currency="AED")
    context["db"].add(other_company)
    context["db"].flush()
    foreign_project = Project(
        company_id=other_company.id,
        code="FOREIGN",
        name="Foreign project",
        status="active",
        currency="AED",
        created_by=context["manager"].id,
    )
    context["db"].add(foreign_project)
    context["db"].commit()

    payload = create_payload(context["supplier"].id, foreign_project.id)
    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=context["db"],
        )
    assert error.value.status_code == 404


def test_manual_purchase_order_rejects_closed_project(procurement_db):
    context = procurement_db
    context["project"].status = "completed"
    context["db"].commit()
    payload = create_payload(context["supplier"].id, context["project"].id)

    with pytest.raises(HTTPException) as error:
        create_manual_purchase_order(
            company_id=context["company"].id,
            payload=payload,
            user=context["manager"],
            db=context["db"],
        )
    assert error.value.status_code == 409



def test_project_lifecycle_can_be_updated_and_reopened_by_company_manager(procurement_db):
    context = procurement_db
    project = context["project"]

    completed = update_project(
        company_id=context["company"].id,
        project_id=project.id,
        payload=ProjectUpdate(status="completed", description="Work completed"),
        db=context["db"],
        user=context["manager"],
    )
    assert completed.status == "completed"

    reopened = update_project(
        company_id=context["company"].id,
        project_id=project.id,
        payload=ProjectUpdate(status="active"),
        db=context["db"],
        user=context["manager"],
    )
    assert reopened.status == "active"


def test_project_team_cannot_remove_last_active_project_manager(procurement_db):
    context = procurement_db
    assignment = ProjectMembership(
        company_id=context["company"].id,
        project_id=context["project"].id,
        membership_id=context["db"].scalar(
            select(CompanyMembership.id).where(
                CompanyMembership.company_id == context["company"].id,
                CompanyMembership.user_id == context["manager"].id,
            )
        ),
        project_role="project_manager",
        is_active=True,
        assigned_by=context["manager"].id,
    )
    context["db"].add(assignment)
    context["db"].commit()

    with pytest.raises(HTTPException) as error:
        update_project_member(
            company_id=context["company"].id,
            project_id=context["project"].id,
            membership_id=assignment.id,
            payload=ProjectMemberUpdate(is_active=False),
            db=context["db"],
            user=context["manager"],
        )
    assert error.value.status_code == 409
    assert "at least one active project manager" in str(error.value.detail).lower()



def test_project_cost_summary_includes_manual_po_commitment_and_posted_receipt(procurement_db):
    context = procurement_db
    db = context["db"]
    payload = create_payload(context["supplier"].id, context["project"].id)
    created = create_manual_purchase_order(
        company_id=context["company"].id,
        payload=payload,
        user=context["manager"],
        db=db,
    )
    issued = issue_manual_purchase_order(
        company_id=context["company"].id,
        order_id=created["id"],
        payload=IssueManualPurchaseOrderRequest(comment="Issue linked project purchase order"),
        user=context["manager"],
        db=db,
    )
    warehouse = InventoryWarehouse(
        company_id=context["company"].id,
        warehouse_code="PROJECT-COST",
        name="Project cost test warehouse",
        created_by=context["manager"].id,
        is_active=True,
    )
    db.add(warehouse)
    db.commit()

    # Select the $100 unit-price line explicitly. The PO response is not
    # guaranteed to preserve the request's original item order.
    target_line = next(
        item for item in issued["items"]
        if item["item_description"] == "Steel Round Bar"
    )
    assert Decimal(str(target_line["unit_price"])) == Decimal("100.0000")

    receive_purchase_order(
        company_id=context["company"].id,
        data=ReceiptCreate(
            warehouse_id=warehouse.id,
            purchase_order_id=issued["id"],
            purchase_order_type="manual",
            receipt_number="GRN-PROJECT-COST-001",
            lines=[{
                "purchase_order_item_id": target_line["id"],
                "quantity": "1.50",
            }],
        ),
        user=context["manager"],
        db=db,
    )

    summary = project_cost_summary(
        company_id=context["company"].id,
        project_id=context["project"].id,
        db=db,
        user=context["manager"],
    )
    assert summary["committed_purchase_orders"] == [{"currency": "AED", "amount": "405.0000"}]
    assert summary["received_merchandise_value"] == [{"currency": "AED", "amount": "150.0000"}]
