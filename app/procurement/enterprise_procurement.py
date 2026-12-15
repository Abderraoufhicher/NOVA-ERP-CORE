"""Enterprise batch 2: procurement + supplier foundation.

Extends (never duplicates) the existing supplier / RFQ / PO /
inventory / payment-term models:

* Supplier documents + audit reports (one table, ``kind`` separates
  plain documents from audit reports; approved reports immutable).
* Supplier evaluation: configurable criteria weights, runs scored
  from real PO delivery data + entered manual scores. Missing data
  yields ``insufficient_data`` with no fabricated score.
* UoM catalog (seeded list) + conversions, ISO currency catalog,
  company default currency, item-code lookup (description/UoM).
* PO lifecycle for both PO tables: amendment pre-receipt with
  reason + audit history, supplier change (manual PO) triggering
  reapproval, cancel-remaining, close, reapprove, and simplified
  receipt by PO number (delegates to the inventory receipt flow;
  no financial fields are editable there).
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.procurement.inventory_models import (
    InventoryItem,
    InventoryReceipt,
    InventoryWarehouse,
    ManualInventoryReceipt,
)
from app.procurement.manual_purchase_orders import (
    ManualPurchaseOrder,
    ManualPurchaseOrderAudit,
    ManualPurchaseOrderItem,
    order_response as manual_order_response,
)
from app.procurement.materials import MaterialCatalogItem
from app.procurement.models import (
    Company, ProcurementRFQ, ProcurementSupplier, PurchaseRequest,
)
from app.procurement.po_lifecycle import (
    computed_status,
    enrich_lines,
    line_quantities,
)
from app.procurement.purchase_orders import (
    PurchaseOrder,
    PurchaseOrderAudit,
    PurchaseOrderItem,
    _response as award_order_response,
)
from app.procurement.project_models import validate_project_id
from app.procurement.quality_models import supplier_quality_metrics
from app.procurement.quotations import READ_ROLES, require_company_access
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}",
    tags=["Enterprise Procurement"],
)

WRITE_ROLES = ("company_admin", "procurement_manager", "procurement_user")
# Receiving goods is an inventory write: exactly the roles the
# delegated inventory receipt flow accepts (inventory WRITE_ROLES).
# Read-only procurement roles (accounts_*, board_member,
# internal_auditor, general/finance manager, ...) must be rejected
# before any PO lookup, not after it.
RECEIVE_ROLES = (
    "company_admin", "procurement_manager", "procurement_user",
    "warehouse_manager", "warehouse_user", "operations_manager",
)
# Batch 7: GM/finance_manager may approve procurement (matrix
# read+approve) but may not edit procurement documents (criteria,
# cancel-remaining, close stay with procurement management).
MANAGER_ROLES = ("company_admin", "procurement_manager")
APPROVE_ROLES = MANAGER_ROLES + ("general_manager", "finance_manager")
REVIEW_ROLES = APPROVE_ROLES + ("quality_manager",)


def _id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _money(value) -> Decimal:
    return _dec(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _require(db, company_id, user, roles):
    return require_company_access(
        db, company_id, user, write=False, allowed_roles=roles
    )


def _supplier_or_404(db, company_id, supplier_id):
    supplier = db.scalar(
        select(ProcurementSupplier).where(
            ProcurementSupplier.id == supplier_id,
            ProcurementSupplier.company_id == company_id,
        )
    )
    if supplier is None:
        raise HTTPException(404, "Supplier not found")
    return supplier


# ---------------------------------------------------------------- models


class SupplierDocument(Base):
    """Supplier document or audit report (``kind`` distinguishes)."""

    __tablename__ = "supplier_documents"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_supplier_document_company_id"),
        UniqueConstraint(
            "company_id", "supplier_id", "report_number",
            name="uq_supplier_document_company_supplier_report",
        ),
        CheckConstraint(
            "kind IN ('document', 'audit_report')",
            name="ck_supplier_document_kind",
        ),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'approved', 'rejected')",
            name="ck_supplier_document_status",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_supplier_document_company_supplier",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(
        String(20), default="document", server_default="document", nullable=False
    )
    document_type: Mapped[str | None] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    report_number: Mapped[str | None] = mapped_column(String(80))
    audit_date: Mapped[date | None] = mapped_column(Date)
    file_ref: Mapped[str | None] = mapped_column(String(1000))
    file_name: Mapped[str | None] = mapped_column(String(255))
    findings: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft", nullable=False
    )
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )


class SupplierEvaluationCriterion(Base):
    __tablename__ = "supplier_evaluation_criteria"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "key", name="uq_supplier_eval_criterion_company_key"
        ),
        UniqueConstraint(
            "company_id", "id", name="uq_supplier_eval_criterion_company_id"
        ),
        CheckConstraint("weight > 0", name="ck_supplier_eval_criterion_weight"),
        CheckConstraint(
            "source IN ('manual', 'delivery', 'quality')",
            name="ck_supplier_eval_criterion_source",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    source: Mapped[str] = mapped_column(
        String(20), default="manual", server_default="manual", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )


class SupplierEvaluation(Base):
    __tablename__ = "supplier_evaluations"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_supplier_evaluation_company_id"),
        CheckConstraint(
            "status IN ('scored', 'insufficient_data')",
            name="ck_supplier_evaluation_status",
        ),
        ForeignKeyConstraint(
            ["company_id", "supplier_id"],
            ["procurement_suppliers.company_id", "procurement_suppliers.id"],
            name="fk_supplier_evaluation_company_supplier",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    company_id: Mapped[str] = mapped_column(
        ForeignKey("companies.id"), nullable=False, index=True
    )
    supplier_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    # Null when status is insufficient_data: never fabricate a score.
    overall_score: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    criteria_snapshot: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    manual_scores: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    computed_metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    missing_criteria: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    evaluated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


# ------------------------------------------------------------- UoM / FX

# Seeded UoM catalog (spec 3.12): code, name, category, factor to the
# category base unit (None = not convertible, e.g. box/pack sizes vary).
UOM_CATALOG = [
    ("pcs", "Pieces", "count", "1"), ("each", "Each", "count", "1"),
    ("dozen", "Dozen", "count", "12"), ("pair", "Pair", "count", "2"),
    ("set", "Set", "count", None), ("box", "Box", "count", None),
    ("pack", "Pack", "count", None), ("carton", "Carton", "count", None),
    ("pallet", "Pallet", "count", None), ("bag", "Bag", "count", None),
    ("drum", "Drum", "count", None), ("roll", "Roll", "count", None),
    ("sheet", "Sheet", "count", None), ("lot", "Lot", "count", None),
    ("kg", "Kilogram", "mass", "1"), ("g", "Gram", "mass", "0.001"),
    ("mg", "Milligram", "mass", "0.000001"), ("t", "Metric tonne", "mass", "1000"),
    ("lb", "Pound", "mass", "0.45359237"), ("oz", "Ounce", "mass", "0.028349523125"),
    ("l", "Litre", "volume", "1"), ("ml", "Millilitre", "volume", "0.001"),
    ("m3", "Cubic metre", "volume", "1000"),
    ("gal", "US gallon", "volume", "3.785411784"),
    ("m", "Metre", "length", "1"), ("cm", "Centimetre", "length", "0.01"),
    ("mm", "Millimetre", "length", "0.001"), ("km", "Kilometre", "length", "1000"),
    ("in", "Inch", "length", "0.0254"), ("ft", "Foot", "length", "0.3048"),
    ("yd", "Yard", "length", "0.9144"),
    ("m2", "Square metre", "area", "1"), ("cm2", "Square centimetre", "area", "0.0001"),
    ("ha", "Hectare", "area", "10000"), ("ft2", "Square foot", "area", "0.09290304"),
    ("hr", "Hour", "time", "1"), ("day", "Day", "time", "24"),
    ("month", "Month", "time", None),
    ("kwh", "Kilowatt-hour", "energy", "1"),
    ("%", "Percent", "other", None), ("lump_sum", "Lump sum", "other", None),
]
_UOM_BY_CODE = {row[0]: row for row in UOM_CATALOG}

CURRENCY_CATALOG = [
    ("AED", "UAE Dirham"), ("SAR", "Saudi Riyal"), ("QAR", "Qatari Riyal"),
    ("KWD", "Kuwaiti Dinar"), ("BHD", "Bahraini Dinar"), ("OMR", "Omani Rial"),
    ("USD", "US Dollar"), ("EUR", "Euro"), ("GBP", "Pound Sterling"),
    ("CHF", "Swiss Franc"), ("JPY", "Japanese Yen"), ("CNY", "Chinese Yuan"),
    ("INR", "Indian Rupee"), ("PKR", "Pakistani Rupee"), ("BDT", "Bangladeshi Taka"),
    ("PHP", "Philippine Peso"), ("EGP", "Egyptian Pound"), ("JOD", "Jordanian Dinar"),
    ("LBP", "Lebanese Pound"), ("IQD", "Iraqi Dinar"), ("TRY", "Turkish Lira"),
    ("AUD", "Australian Dollar"), ("CAD", "Canadian Dollar"),
    ("SGD", "Singapore Dollar"), ("HKD", "Hong Kong Dollar"),
    ("KRW", "South Korean Won"), ("ZAR", "South African Rand"),
    ("NGN", "Nigerian Naira"), ("KES", "Kenyan Shilling"),
    ("MAD", "Moroccan Dirham"), ("TND", "Tunisian Dinar"),
    ("DZD", "Algerian Dinar"), ("LYD", "Libyan Dinar"),
    ("SDG", "Sudanese Pound"), ("YER", "Yemeni Rial"),
    ("AFN", "Afghan Afghani"), ("NPR", "Nepalese Rupee"),
    ("LKR", "Sri Lankan Rupee"), ("IDR", "Indonesian Rupiah"),
    ("MYR", "Malaysian Ringgit"), ("THB", "Thai Baht"),
    ("VND", "Vietnamese Dong"), ("RUB", "Russian Rouble"),
    ("PLN", "Polish Zloty"), ("SEK", "Swedish Krona"),
    ("NOK", "Norwegian Krone"), ("DKK", "Danish Krone"),
    ("NZD", "New Zealand Dollar"), ("BRL", "Brazilian Real"),
    ("MXN", "Mexican Peso"),
]
_CURRENCY_CODES = {code for code, _ in CURRENCY_CATALOG}


@router.get("/units-of-measure")
def list_units_of_measure(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    return [
        {
            "code": code,
            "name": name,
            "category": category,
            "factor_to_base": factor,
            "convertible": factor is not None,
        }
        for code, name, category, factor in UOM_CATALOG
    ]


class UomConvertRequest(BaseModel):
    quantity: Decimal = Field(max_digits=18, decimal_places=6)
    from_unit: str = Field(min_length=1, max_length=30)
    to_unit: str = Field(min_length=1, max_length=30)


@router.post("/units-of-measure/convert")
def convert_unit_of_measure(
    company_id: str,
    payload: UomConvertRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    source = _UOM_BY_CODE.get(payload.from_unit.strip().lower())
    target = _UOM_BY_CODE.get(payload.to_unit.strip().lower())
    if source is None or target is None:
        raise HTTPException(422, "Unknown unit of measure")
    if source[2] != target[2] or source[3] is None or target[3] is None:
        raise HTTPException(
            422,
            f"Cannot convert {source[0]} to {target[0]}: "
            "different category or undefined conversion factor",
        )
    converted = payload.quantity * Decimal(source[3]) / Decimal(target[3])
    return {
        "quantity": payload.quantity,
        "from_unit": source[0],
        "to_unit": target[0],
        "converted_quantity": converted.quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        ),
    }


@router.get("/currencies")
def list_currencies(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    company = db.get(Company, company_id)
    return {
        "default_currency": company.currency if company else None,
        "currencies": [
            {"code": code, "name": name} for code, name in CURRENCY_CATALOG
        ],
    }


class DefaultCurrencyRequest(BaseModel):
    currency: str = Field(min_length=3, max_length=3)


@router.patch("/default-currency")
def set_default_currency(
    company_id: str,
    payload: DefaultCurrencyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, ("company_admin",))
    code = payload.currency.strip().upper()
    if code not in _CURRENCY_CODES:
        raise HTTPException(422, f"Unknown ISO currency code: {code}")
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(404, "Company not found")
    company.currency = code
    db.commit()
    return {"company_id": company_id, "default_currency": code}


@router.get("/item-lookup")
def item_lookup(
    company_id: str,
    code: str = Query(min_length=1, max_length=80),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Item code -> description/UoM auto-fill for PO lines."""
    _require(db, company_id, user, READ_ROLES)
    cleaned = code.strip()
    catalog = db.scalar(
        select(MaterialCatalogItem).where(
            MaterialCatalogItem.company_id == company_id,
            func.lower(MaterialCatalogItem.item_no) == cleaned.lower(),
            MaterialCatalogItem.is_active.is_(True),
        )
    )
    if catalog is not None:
        return {
            "item_code": catalog.item_no,
            "description": catalog.description,
            "unit": catalog.unit,
            "category": catalog.material_category,
            "source": "material_catalog",
            "catalog_item_id": catalog.id,
            "inventory_item_id": None,
        }
    item = db.scalar(
        select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            func.lower(InventoryItem.sku) == cleaned.lower(),
            InventoryItem.is_active.is_(True),
        )
    )
    if item is not None:
        return {
            "item_code": item.sku,
            "description": item.description or item.name,
            "unit": item.unit,
            "category": item.category,
            "source": "inventory",
            "catalog_item_id": item.material_catalog_item_id,
            "inventory_item_id": item.id,
        }
    raise HTTPException(404, "No active item with this code in this company")


# ------------------------------------------------------- supplier docs


class SupplierDocumentCreate(BaseModel):
    kind: str = Field(default="document", pattern="^(document|audit_report)$")
    document_type: str | None = Field(default=None, max_length=80)
    title: str = Field(min_length=2, max_length=250)
    report_number: str | None = Field(default=None, max_length=80)
    audit_date: date | None = None
    file_ref: str | None = Field(default=None, max_length=1000)
    file_name: str | None = Field(default=None, max_length=255)
    findings: str | None = Field(default=None, max_length=10000)
    status: str = Field(
        default="draft", pattern="^(draft|submitted)$"
    )


class SupplierDocumentUpdate(BaseModel):
    document_type: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, min_length=2, max_length=250)
    report_number: str | None = Field(default=None, max_length=80)
    audit_date: date | None = None
    file_ref: str | None = Field(default=None, max_length=1000)
    file_name: str | None = Field(default=None, max_length=255)
    findings: str | None = Field(default=None, max_length=10000)
    status: str | None = Field(default=None, pattern="^(draft|submitted)$")


class SupplierDocumentReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_notes: str | None = Field(default=None, max_length=4000)


def _document_out(row: SupplierDocument) -> dict:
    return {
        column.name: getattr(row, column.name)
        for column in SupplierDocument.__table__.columns
    }


def _document_or_404(db, company_id, supplier_id, document_id):
    row = db.scalar(
        select(SupplierDocument).where(
            SupplierDocument.id == document_id,
            SupplierDocument.company_id == company_id,
            SupplierDocument.supplier_id == supplier_id,
        )
    )
    if row is None:
        raise HTTPException(404, "Supplier document not found")
    return row


def _create_document(db, company_id, supplier_id, payload, user, kind=None):
    _supplier_or_404(db, company_id, supplier_id)
    effective_kind = kind or payload.kind
    if effective_kind == "audit_report" and (
        not payload.report_number or payload.audit_date is None
    ):
        raise HTTPException(
            422, "An audit report requires report_number and audit_date"
        )
    row = SupplierDocument(
        company_id=company_id,
        supplier_id=supplier_id,
        kind=effective_kind,
        document_type=payload.document_type,
        title=payload.title.strip(),
        report_number=(payload.report_number or "").strip() or None,
        audit_date=payload.audit_date,
        file_ref=payload.file_ref,
        file_name=payload.file_name,
        findings=payload.findings,
        status=payload.status,
        uploaded_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "A document with this report number already exists "
            "for this supplier in this company",
        )
    db.refresh(row)
    return _document_out(row)


@router.post("/suppliers/{supplier_id}/documents", status_code=201)
def create_supplier_document(
    company_id: str,
    supplier_id: str,
    payload: SupplierDocumentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, WRITE_ROLES)
    return _create_document(db, company_id, supplier_id, payload, user)


@router.post("/suppliers/{supplier_id}/audit-reports", status_code=201)
def create_supplier_audit_report(
    company_id: str,
    supplier_id: str,
    payload: SupplierDocumentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, WRITE_ROLES)
    return _create_document(
        db, company_id, supplier_id, payload, user, kind="audit_report"
    )


@router.get("/suppliers/{supplier_id}/documents")
def list_supplier_documents(
    company_id: str,
    supplier_id: str,
    kind: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    _supplier_or_404(db, company_id, supplier_id)
    stmt = select(SupplierDocument).where(
        SupplierDocument.company_id == company_id,
        SupplierDocument.supplier_id == supplier_id,
    )
    if kind:
        if kind not in ("document", "audit_report"):
            raise HTTPException(422, "kind must be document or audit_report")
        stmt = stmt.where(SupplierDocument.kind == kind)
    rows = db.scalars(stmt.order_by(SupplierDocument.created_at.desc())).all()
    return [_document_out(row) for row in rows]


@router.patch("/suppliers/{supplier_id}/documents/{document_id}")
def update_supplier_document(
    company_id: str,
    supplier_id: str,
    document_id: str,
    payload: SupplierDocumentUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, WRITE_ROLES)
    row = _document_or_404(db, company_id, supplier_id, document_id)
    if row.status == "approved":
        raise HTTPException(
            409, "An approved supplier document/report is immutable"
        )
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "At least one field must be provided")
    for field, value in changes.items():
        setattr(row, field, value)
    row.updated_at = _now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "A document with this report number already exists "
            "for this supplier in this company",
        )
    db.refresh(row)
    return _document_out(row)


@router.post("/suppliers/{supplier_id}/documents/{document_id}/review")
def review_supplier_document(
    company_id: str,
    supplier_id: str,
    document_id: str,
    payload: SupplierDocumentReview,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, REVIEW_ROLES)
    row = _document_or_404(db, company_id, supplier_id, document_id)
    if row.status == "approved":
        raise HTTPException(
            409, "An approved supplier document/report is immutable"
        )
    row.status = payload.decision
    row.review_notes = payload.review_notes
    row.reviewed_by = user.id
    row.reviewed_at = _now()
    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return _document_out(row)


@router.delete("/suppliers/{supplier_id}/documents/{document_id}")
def delete_supplier_document(
    company_id: str,
    supplier_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, WRITE_ROLES)
    row = _document_or_404(db, company_id, supplier_id, document_id)
    if row.status == "approved":
        raise HTTPException(
            409, "An approved supplier document/report cannot be deleted"
        )
    db.delete(row)
    db.commit()
    return {"success": True}


# --------------------------------------------------- supplier evaluation

DEFAULT_CRITERIA = (
    ("delivery_performance", "Delivery performance", "40", "delivery"),
    ("quality", "Quality", "30", "quality"),
    ("price_competitiveness", "Price competitiveness", "20", "manual"),
    ("service_responsiveness", "Service & responsiveness", "10", "manual"),
)


def _criteria(db, company_id, user_id=None, seed=False):
    rows = list(
        db.scalars(
            select(SupplierEvaluationCriterion)
            .where(SupplierEvaluationCriterion.company_id == company_id)
            .order_by(SupplierEvaluationCriterion.key)
        ).all()
    )
    if not rows and seed:
        rows = [
            SupplierEvaluationCriterion(
                company_id=company_id, key=key, name=name,
                weight=Decimal(weight), source=source, created_by=user_id,
            )
            for key, name, weight, source in DEFAULT_CRITERIA
        ]
        db.add_all(rows)
        db.commit()
        for row in rows:
            db.refresh(row)
    return rows


def _criterion_out(row):
    return {
        "id": row.id, "company_id": row.company_id, "key": row.key,
        "name": row.name, "weight": row.weight, "source": row.source,
        "is_active": row.is_active,
    }


@router.get("/supplier-evaluation-criteria")
def list_evaluation_criteria(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    return [
        _criterion_out(row)
        for row in _criteria(db, company_id, user.id, seed=True)
    ]


class CriterionInput(BaseModel):
    key: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=150)
    weight: Decimal = Field(gt=0, le=1000, max_digits=9, decimal_places=4)
    source: str = Field(default="manual", pattern="^(manual|delivery|quality)$")
    is_active: bool = True


@router.post("/supplier-evaluation-criteria", status_code=201)
def create_evaluation_criterion(
    company_id: str,
    payload: CriterionInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, MANAGER_ROLES)
    _criteria(db, company_id, user.id, seed=True)
    row = SupplierEvaluationCriterion(
        company_id=company_id, key=payload.key, name=payload.name,
        weight=payload.weight, source=payload.source,
        is_active=payload.is_active, created_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A criterion with this key already exists")
    db.refresh(row)
    return _criterion_out(row)


@router.put("/supplier-evaluation-criteria/{criterion_id}")
def update_evaluation_criterion(
    company_id: str,
    criterion_id: str,
    payload: CriterionInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, MANAGER_ROLES)
    row = db.scalar(
        select(SupplierEvaluationCriterion).where(
            SupplierEvaluationCriterion.id == criterion_id,
            SupplierEvaluationCriterion.company_id == company_id,
        )
    )
    if row is None:
        raise HTTPException(404, "Evaluation criterion not found")
    row.key, row.name, row.weight = payload.key, payload.name, payload.weight
    row.source, row.is_active = payload.source, payload.is_active
    row.updated_at = _now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A criterion with this key already exists")
    db.refresh(row)
    return _criterion_out(row)


def _delivery_metrics(db, company_id, supplier_id, period_start, period_end):
    """On-time delivery from real PO + posted receipt data, or None."""
    evaluated = on_time = 0
    delay_days_total = Decimal("0")
    for order_model, receipt_model in (
        (PurchaseOrder, InventoryReceipt),
        (ManualPurchaseOrder, ManualInventoryReceipt),
    ):
        orders = db.scalars(
            select(order_model).where(
                order_model.company_id == company_id,
                order_model.supplier_id == supplier_id,
                order_model.issued_at.is_not(None),
                order_model.delivery_days_snapshot.is_not(None),
                order_model.status != "cancelled",
            )
        ).all()
        for order in orders:
            issued = order.issued_at
            if issued.tzinfo is None:
                issued = issued.replace(tzinfo=timezone.utc)
            if period_start and issued.date() < period_start:
                continue
            if period_end and issued.date() > period_end:
                continue
            last_receipt = db.scalar(
                select(func.max(receipt_model.received_at)).where(
                    receipt_model.company_id == company_id,
                    receipt_model.purchase_order_id == order.id,
                    receipt_model.status == "posted",
                )
            )
            if last_receipt is None:
                continue
            if last_receipt.tzinfo is None:
                last_receipt = last_receipt.replace(tzinfo=timezone.utc)
            expected = issued + timedelta(days=order.delivery_days_snapshot)
            evaluated += 1
            if last_receipt <= expected:
                on_time += 1
            else:
                delay_days_total += Decimal(
                    str((last_receipt - expected).total_seconds())
                ) / Decimal("86400")
    if evaluated == 0:
        return None
    return {
        "orders_evaluated": evaluated,
        "orders_on_time": on_time,
        "on_time_percent": str(
            (Decimal(on_time) * 100 / Decimal(evaluated)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        ),
        "average_delay_days": str(
            (delay_days_total / Decimal(evaluated)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        ),
    }


class EvaluationCreate(BaseModel):
    period_start: date | None = None
    period_end: date | None = None
    manual_scores: dict[str, Decimal] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=4000)


def _evaluation_out(row: SupplierEvaluation) -> dict:
    return {
        column.name: getattr(row, column.name)
        for column in SupplierEvaluation.__table__.columns
    }


@router.post("/suppliers/{supplier_id}/evaluations", status_code=201)
def create_supplier_evaluation(
    company_id: str,
    supplier_id: str,
    payload: EvaluationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, WRITE_ROLES)
    _supplier_or_404(db, company_id, supplier_id)
    if (
        payload.period_start and payload.period_end
        and payload.period_end < payload.period_start
    ):
        raise HTTPException(422, "period_end cannot be before period_start")
    criteria = [
        row for row in _criteria(db, company_id, user.id, seed=True)
        if row.is_active
    ]
    if not criteria:
        raise HTTPException(409, "No active evaluation criteria configured")
    known_keys = {row.key for row in criteria}
    unknown = set(payload.manual_scores) - known_keys
    if unknown:
        raise HTTPException(
            422, f"Unknown evaluation criteria: {', '.join(sorted(unknown))}"
        )
    for key, score in payload.manual_scores.items():
        if score < 0 or score > 100:
            raise HTTPException(422, f"Score for {key} must be between 0 and 100")

    delivery = _delivery_metrics(
        db, company_id, supplier_id, payload.period_start, payload.period_end
    )
    # Batch 6: computed quality feed (passed/total completed
    # inspections). A manual score for the criterion still wins,
    # so existing manual quality scoring keeps working.
    quality = supplier_quality_metrics(
        db, company_id, supplier_id, payload.period_start, payload.period_end
    )
    snapshot, missing = [], []
    weighted_total = Decimal("0")
    weight_total = Decimal("0")
    for criterion in criteria:
        score = None
        origin = None
        if criterion.key in payload.manual_scores:
            score = _dec(payload.manual_scores[criterion.key])
            origin = "manual"
        elif criterion.source == "delivery" and delivery is not None:
            score = Decimal(delivery["on_time_percent"])
            origin = "computed_delivery"
        elif criterion.source == "quality" and quality is not None:
            score = Decimal(quality["pass_rate_percent"])
            origin = "computed_quality"
        if score is None:
            missing.append(criterion.key)
        else:
            weighted_total += score * _dec(criterion.weight)
            weight_total += _dec(criterion.weight)
        snapshot.append({
            "key": criterion.key, "name": criterion.name,
            "weight": str(criterion.weight), "source": criterion.source,
            "score": str(score) if score is not None else None,
            "score_origin": origin,
        })

    if missing:
        status, overall = "insufficient_data", None
    else:
        status = "scored"
        overall = (weighted_total / weight_total).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    row = SupplierEvaluation(
        company_id=company_id,
        supplier_id=supplier_id,
        period_start=payload.period_start,
        period_end=payload.period_end,
        status=status,
        overall_score=overall,
        criteria_snapshot=snapshot,
        manual_scores={k: str(v) for k, v in payload.manual_scores.items()},
        computed_metrics={
            key: value for key, value in
            (("delivery", delivery), ("quality", quality)) if value
        },
        missing_criteria=missing,
        notes=payload.notes,
        evaluated_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _evaluation_out(row)


@router.get("/suppliers/{supplier_id}/evaluations")
def list_supplier_evaluations(
    company_id: str,
    supplier_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    _supplier_or_404(db, company_id, supplier_id)
    rows = db.scalars(
        select(SupplierEvaluation)
        .where(
            SupplierEvaluation.company_id == company_id,
            SupplierEvaluation.supplier_id == supplier_id,
        )
        .order_by(SupplierEvaluation.created_at.desc())
    ).all()
    return [_evaluation_out(row) for row in rows]


@router.get("/supplier-evaluations/comparison")
def compare_supplier_evaluations(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Latest scored evaluation per supplier, ranked. Suppliers with
    only insufficient_data runs are listed separately, unranked."""
    _require(db, company_id, user, READ_ROLES)
    rows = db.scalars(
        select(SupplierEvaluation)
        .where(SupplierEvaluation.company_id == company_id)
        .order_by(SupplierEvaluation.created_at.desc())
    ).all()
    latest_scored, insufficient = {}, set()
    for row in rows:
        if row.status == "scored" and row.supplier_id not in latest_scored:
            latest_scored[row.supplier_id] = row
        elif row.status == "insufficient_data":
            insufficient.add(row.supplier_id)
    insufficient -= set(latest_scored)

    def supplier_name(supplier_id):
        supplier = db.scalar(
            select(ProcurementSupplier).where(
                ProcurementSupplier.id == supplier_id,
                ProcurementSupplier.company_id == company_id,
            )
        )
        return supplier.name if supplier else None

    ranked = sorted(
        latest_scored.values(),
        key=lambda row: _dec(row.overall_score), reverse=True,
    )
    return {
        "ranked": [
            {
                "supplier_id": row.supplier_id,
                "supplier_name": supplier_name(row.supplier_id),
                "overall_score": row.overall_score,
                "evaluation_id": row.id,
                "evaluated_at": row.created_at,
            }
            for row in ranked
        ],
        "insufficient_data_supplier_ids": sorted(insufficient),
    }


# ------------------------------------------------------------ PO actions

_PO_KINDS = {
    "rfq": (PurchaseOrder, PurchaseOrderItem, PurchaseOrderAudit),
    "manual": (ManualPurchaseOrder, ManualPurchaseOrderItem, ManualPurchaseOrderAudit),
}


def _load_po(db, company_id, order_id, kind, lock=False):
    order_model, item_model, audit_model = _PO_KINDS[kind]
    stmt = select(order_model).where(
        order_model.id == order_id, order_model.company_id == company_id
    )
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if order is None:
        raise HTTPException(404, "Purchase order not found")
    items = list(
        db.scalars(
            select(item_model)
            .where(
                item_model.purchase_order_id == order.id,
                item_model.company_id == company_id,
            )
            .order_by(item_model.id)
        ).all()
    )
    return order, items, audit_model


def _po_response(db, order, kind):
    if kind == "manual":
        return manual_order_response(db, order)
    return award_order_response(db, order)


def _po_state(order):
    return {
        "purchase_order_id": order.id,
        "po_number": order.po_number,
        "status": order.status,
        "supplier_id": order.supplier_id,
        "currency": order.currency,
        "subtotal": str(order.subtotal),
        "tax_amount": str(order.tax_amount),
        "discount_amount": str(order.discount_amount),
        "total_amount": str(order.total_amount),
        "project_name": order.project_name,
        "project_reference": order.project_reference,
        "project_id": order.project_id,
        "purchase_request_id": getattr(
            order, "purchase_request_id", None) or getattr(
            order, "source_purchase_request_id", None),
        "cost_center": order.cost_center,
        "warehouse_id": order.warehouse_id,
        "requires_reapproval": order.requires_reapproval,
        "amendment_count": order.amendment_count,
    }


def _assert_po_amendable(db, company_id, order, items, kind):
    if order.status in ("cancelled", "received") or order.is_closed:
        raise HTTPException(
            409,
            f"A {order.status} purchase order cannot be amended",
        )
    quantities = line_quantities(db, company_id, order.id, kind)
    if any(_dec(q.get("received")) > 0 for q in quantities.values()):
        raise HTTPException(
            409,
            "Purchase order cannot be amended after goods receipt; "
            "cancel the remaining quantity or close it instead",
        )
    if any(_dec(q.get("invoiced")) > 0 for q in quantities.values()):
        raise HTTPException(
            409, "Purchase order cannot be amended after supplier invoicing"
        )
    return quantities


class POAmendmentLine(BaseModel):
    item_id: str = Field(min_length=1, max_length=36)
    quantity: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4
    )
    unit_price: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4
    )
    discount_type: str | None = Field(
        default=None, pattern="^(fixed|percent)$"
    )
    discount_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4
    )
    discount_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4
    )
    tax_rate_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4
    )


class POAmendment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=2000)
    supplier_id: str | None = Field(default=None, max_length=36)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    project_name: str | None = Field(default=None, max_length=250)
    project_reference: str | None = Field(default=None, max_length=120)
    project_id: str | None = Field(default=None, max_length=36)
    clear_project: bool = False
    cost_center: str | None = Field(default=None, max_length=120)
    warehouse_id: str | None = Field(default=None, max_length=36)
    notes: str | None = Field(default=None, max_length=4000)
    payment_terms: str | None = Field(default=None, max_length=4000)
    stamp_ref: str | None = Field(default=None, max_length=500)
    signature_ref: str | None = Field(default=None, max_length=500)
    discount_type: str | None = Field(default=None, pattern="^(fixed|percent)$")
    discount_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4
    )
    discount_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4
    )
    tax_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4
    )
    lines: list[POAmendmentLine] = Field(default_factory=list, max_length=200)


def _amend_po(db, company_id, order_id, kind, payload, user):
    order, items, audit_model = _load_po(
        db, company_id, order_id, kind, lock=True
    )
    _assert_po_amendable(db, company_id, order, items, kind)
    before = _po_state(order)
    old_total = _dec(order.total_amount)
    supplier_changed = False

    if payload.supplier_id and payload.supplier_id != order.supplier_id:
        if kind == "rfq":
            raise HTTPException(
                409,
                "Supplier on an award-generated PO is bound to the "
                "approved award and cannot be changed; cancel and "
                "re-award, or create a manual PO for the new supplier",
            )
        supplier = db.scalar(
            select(ProcurementSupplier).where(
                ProcurementSupplier.id == payload.supplier_id,
                ProcurementSupplier.company_id == company_id,
                ProcurementSupplier.is_active.is_(True),
            )
        )
        if supplier is None:
            raise HTTPException(404, "Active supplier not found in this company")
        order.supplier_id = supplier.id
        order.supplier_name_snapshot = supplier.name
        order.supplier_email_snapshot = supplier.email
        order.supplier_phone_snapshot = supplier.phone
        order.supplier_contact_name_snapshot = supplier.contact_person
        order.supplier_whatsapp_snapshot = supplier.whatsapp
        supplier_changed = True

    if payload.clear_project and payload.project_id:
        raise HTTPException(
            422, "Use either project_id or clear_project, not both")
    # Batch 2 provenance: a PO originating from a project request
    # (award chain or manual source request) keeps that project;
    # amendment may not reassign or clear it. Legacy POs without
    # provenance may still be linked/corrected as before.
    provenance_project_id = None
    source_request_id = getattr(order, "purchase_request_id", None) \
        or getattr(order, "source_purchase_request_id", None)
    if source_request_id:
        source_request = db.scalar(select(PurchaseRequest).where(
            PurchaseRequest.company_id == company_id,
            PurchaseRequest.id == source_request_id))
        provenance_project_id = (
            source_request.project_id if source_request else None)
    if not provenance_project_id and kind == "rfq":
        rfq = db.scalar(select(ProcurementRFQ).where(
            ProcurementRFQ.company_id == company_id,
            ProcurementRFQ.id == order.rfq_id))
        provenance_project_id = rfq.project_id if rfq else None
    if provenance_project_id and (
            payload.clear_project
            or (payload.project_id
                and payload.project_id.strip()
                != provenance_project_id)):
        raise HTTPException(
            409, "This purchase order originates from a project "
                 "request; its project allocation cannot be "
                 "changed or cleared")
    if payload.project_id:
        project = validate_project_id(
            db, company_id, payload.project_id.strip())
        order.project_id = payload.project_id.strip()
        if project is not None:
            order.project_name = project.name
            order.project_reference = project.project_code
    elif payload.clear_project:
        order.project_id = None
    if payload.warehouse_id:
        warehouse = db.scalar(
            select(InventoryWarehouse).where(
                InventoryWarehouse.id == payload.warehouse_id,
                InventoryWarehouse.company_id == company_id,
                InventoryWarehouse.is_active.is_(True),
            )
        )
        if warehouse is None:
            raise HTTPException(422, "Warehouse not found in this company")
        order.warehouse_id = warehouse.id
    if payload.currency:
        code = payload.currency.strip().upper()
        if code not in _CURRENCY_CODES:
            raise HTTPException(422, f"Unknown ISO currency code: {code}")
        order.currency = code
        for item in items:
            item.currency = code
    for field in (
        "project_name", "project_reference", "cost_center", "notes",
        "stamp_ref", "signature_ref",
    ):
        value = getattr(payload, field)
        if value is not None:
            setattr(order, field, value.strip() or None)
    if payload.payment_terms is not None:
        order.payment_terms_snapshot = payload.payment_terms.strip() or None

    items_by_id = {item.id: item for item in items}
    for line in payload.lines:
        item = items_by_id.get(line.item_id)
        if item is None:
            raise HTTPException(422, "Amendment line is not on this purchase order")
        if line.quantity is not None:
            if line.quantity < _dec(item.cancelled_quantity):
                raise HTTPException(
                    422,
                    "Amended quantity cannot be below the cancelled quantity",
                )
            item.quantity = line.quantity
        if line.unit_price is not None:
            item.unit_price = line.unit_price
        if line.discount_type is not None:
            item.discount_type = line.discount_type
        if line.discount_percent is not None:
            item.discount_percent = line.discount_percent
        if line.discount_amount is not None:
            item.discount_amount = line.discount_amount
        if line.tax_rate_percent is not None:
            item.tax_rate_percent = line.tax_rate_percent

    # Recompute totals from lines (line_total stays gross qty x price,
    # matching existing AP/inventory semantics).
    old_line_discounts = sum(
        (_dec(item.discount_amount) for item in items), Decimal("0")
    )
    subtotal = Decimal("0")
    line_discount_total = Decimal("0")
    line_tax_total = Decimal("0")
    any_line_tax = False
    for item in items:
        gross = _money(_dec(item.quantity) * _dec(item.unit_price))
        item.line_total = gross
        if item.discount_type == "percent" and item.discount_percent is not None:
            item.discount_amount = _money(
                gross * _dec(item.discount_percent) / Decimal("100")
            )
        if _dec(item.discount_amount) > gross:
            raise HTTPException(422, "Line discount cannot exceed the line total")
        if item.tax_rate_percent:
            any_line_tax = True
            item.tax_amount = _money(
                (gross - _dec(item.discount_amount))
                * _dec(item.tax_rate_percent) / Decimal("100")
            )
        else:
            item.tax_amount = Decimal("0")
        subtotal += gross
        line_discount_total += _dec(item.discount_amount)
        line_tax_total += _dec(item.tax_amount)
    if subtotal <= 0:
        raise HTTPException(422, "Purchase order subtotal must be greater than zero")

    after_line_discounts = subtotal - line_discount_total
    if payload.discount_type is not None:
        order.discount_type = payload.discount_type
    if payload.discount_percent is not None:
        order.discount_percent = payload.discount_percent
    if order.discount_type == "percent" and order.discount_percent is not None:
        document_discount = _money(
            after_line_discounts * _dec(order.discount_percent) / Decimal("100")
        )
    elif payload.discount_amount is not None:
        document_discount = _money(payload.discount_amount)
    else:
        # Preserve the previous document-level discount component.
        document_discount = max(
            _dec(order.discount_amount) - old_line_discounts, Decimal("0")
        )
    if document_discount > after_line_discounts:
        raise HTTPException(422, "Discount cannot exceed the merchandise subtotal")
    order.subtotal = subtotal
    order.discount_amount = document_discount + line_discount_total
    if any_line_tax:
        if payload.tax_amount is not None and _money(payload.tax_amount) > 0:
            raise HTTPException(
                422,
                "Use either per-line tax rates or a document tax amount, not both",
            )
        order.tax_amount = line_tax_total
    elif payload.tax_amount is not None:
        order.tax_amount = _money(payload.tax_amount)
    order.total_amount = _money(
        subtotal + _dec(order.tax_amount) - _dec(order.discount_amount)
    )
    if order.total_amount < 0:
        raise HTTPException(422, "Purchase order total cannot be negative")

    total_changed = order.total_amount != old_total
    if supplier_changed or total_changed:
        order.requires_reapproval = True
        if order.status == "issued":
            order.status = "draft"
            order.issued_by = None
            order.issued_at = None
    order.amendment_count = (order.amendment_count or 0) + 1
    order.last_amended_by = user.id
    db.add(audit_model(
        purchase_order_id=order.id, company_id=company_id,
        actor_id=user.id, action="amended", reason=payload.reason.strip(),
        before_state=before, after_state=_po_state(order),
    ))
    db.commit()
    db.refresh(order)
    return _po_response(db, order, kind)


@router.post("/purchase-orders/{order_id}/amend")
def amend_award_po(company_id: str, order_id: str, payload: POAmendment,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _require(db, company_id, user, WRITE_ROLES)
    return _amend_po(db, company_id, order_id, "rfq", payload, user)


@router.post("/manual-purchase-orders/{order_id}/amend")
def amend_manual_po(company_id: str, order_id: str, payload: POAmendment,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, company_id, user, WRITE_ROLES)
    return _amend_po(db, company_id, order_id, "manual", payload, user)


class POReasonRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


def _reapprove_po(db, company_id, order_id, kind, payload, user):
    order, items, audit_model = _load_po(db, company_id, order_id, kind, lock=True)
    if not order.requires_reapproval:
        raise HTTPException(409, "This purchase order does not require reapproval")
    if order.last_amended_by is not None and order.last_amended_by == user.id:
        raise HTTPException(
            403,
            "Maker-checker: the user who amended this PO cannot reapprove it",
        )
    before = _po_state(order)
    order.requires_reapproval = False
    db.add(audit_model(
        purchase_order_id=order.id, company_id=company_id,
        actor_id=user.id, action="reapproved", reason=payload.reason.strip(),
        before_state=before, after_state=_po_state(order),
    ))
    db.commit()
    db.refresh(order)
    return _po_response(db, order, kind)


@router.post("/purchase-orders/{order_id}/reapprove")
def reapprove_award_po(company_id: str, order_id: str, payload: POReasonRequest,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _require(db, company_id, user, APPROVE_ROLES)
    return _reapprove_po(db, company_id, order_id, "rfq", payload, user)


@router.post("/manual-purchase-orders/{order_id}/reapprove")
def reapprove_manual_po(company_id: str, order_id: str, payload: POReasonRequest,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _require(db, company_id, user, APPROVE_ROLES)
    return _reapprove_po(db, company_id, order_id, "manual", payload, user)


class CancelRemainingLine(BaseModel):
    item_id: str = Field(min_length=1, max_length=36)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class CancelRemainingRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)
    lines: list[CancelRemainingLine] = Field(
        default_factory=list, max_length=200
    )


def _cancel_remaining(db, company_id, order_id, kind, payload, user):
    order, items, audit_model = _load_po(db, company_id, order_id, kind, lock=True)
    if order.status in ("draft", "cancelled") or order.is_closed:
        raise HTTPException(
            409,
            "Only an issued purchase order can cancel remaining quantity",
        )
    quantities = line_quantities(db, company_id, order.id, kind)
    enriched = enrich_lines(items, quantities)
    items_by_id = {item.id: item for item in items}
    targets = (
        [(line.item_id, line.quantity) for line in payload.lines]
        if payload.lines
        else [
            (item.id, enriched[item.id]["remaining_quantity"])
            for item in items
            if enriched[item.id]["remaining_quantity"] > 0
        ]
    )
    if not targets:
        raise HTTPException(409, "No remaining quantity to cancel")
    before = _po_state(order)
    for item_id, quantity in targets:
        item = items_by_id.get(item_id)
        if item is None:
            raise HTTPException(422, "Line is not on this purchase order")
        remaining = enriched[item_id]["remaining_quantity"]
        # Enforces received + cancelled <= ordered.
        if quantity > remaining:
            raise HTTPException(
                409,
                f"Cannot cancel {quantity} of '{item.item_description}': "
                f"only {remaining} remains (received + cancelled "
                "cannot exceed ordered)",
            )
        item.cancelled_quantity = _dec(item.cancelled_quantity) + quantity
    db.flush()
    quantities = line_quantities(db, company_id, order.id, kind)
    enriched = enrich_lines(items, quantities)
    if all(
        row["remaining_quantity"] == 0 for row in enriched.values()
    ) and any(
        row["received_quantity"] > 0 for row in enriched.values()
    ):
        order.status = "received"
    db.add(audit_model(
        purchase_order_id=order.id, company_id=company_id,
        actor_id=user.id, action="cancelled_remaining",
        reason=payload.reason.strip(),
        before_state=before, after_state=_po_state(order),
    ))
    db.commit()
    db.refresh(order)
    return _po_response(db, order, kind)


@router.post("/purchase-orders/{order_id}/cancel-remaining")
def cancel_remaining_award_po(
    company_id: str, order_id: str, payload: CancelRemainingRequest,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _require(db, company_id, user, MANAGER_ROLES)
    return _cancel_remaining(db, company_id, order_id, "rfq", payload, user)


@router.post("/manual-purchase-orders/{order_id}/cancel-remaining")
def cancel_remaining_manual_po(
    company_id: str, order_id: str, payload: CancelRemainingRequest,
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _require(db, company_id, user, MANAGER_ROLES)
    return _cancel_remaining(db, company_id, order_id, "manual", payload, user)


def _close_po(db, company_id, order_id, kind, payload, user):
    order, items, audit_model = _load_po(db, company_id, order_id, kind, lock=True)
    if order.status in ("draft", "cancelled") or order.is_closed:
        raise HTTPException(409, "This purchase order cannot be closed")
    quantities = line_quantities(db, company_id, order.id, kind)
    enriched = enrich_lines(items, quantities)
    if any(row["remaining_quantity"] > 0 for row in enriched.values()):
        raise HTTPException(
            409,
            "Purchase order still has remaining quantity; receive it "
            "or cancel the remaining quantity before closing",
        )
    before = _po_state(order)
    order.is_closed = True
    order.closed_by = user.id
    order.closed_at = _now()
    db.add(audit_model(
        purchase_order_id=order.id, company_id=company_id,
        actor_id=user.id, action="closed", reason=payload.reason.strip(),
        before_state=before, after_state=_po_state(order),
    ))
    db.commit()
    db.refresh(order)
    return _po_response(db, order, kind)


@router.post("/purchase-orders/{order_id}/close")
def close_award_po(company_id: str, order_id: str, payload: POReasonRequest,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _require(db, company_id, user, MANAGER_ROLES)
    return _close_po(db, company_id, order_id, "rfq", payload, user)


@router.post("/manual-purchase-orders/{order_id}/close")
def close_manual_po(company_id: str, order_id: str, payload: POReasonRequest,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, company_id, user, MANAGER_ROLES)
    return _close_po(db, company_id, order_id, "manual", payload, user)


@router.get("/purchase-orders/{order_id}/amendments")
def award_po_amendments(company_id: str, order_id: str,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _require(db, company_id, user, READ_ROLES)
    order, _, audit_model = _load_po(db, company_id, order_id, "rfq")
    return _amendment_history(db, company_id, order, audit_model)


@router.get("/manual-purchase-orders/{order_id}/amendments")
def manual_po_amendments(company_id: str, order_id: str,
                         user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _require(db, company_id, user, READ_ROLES)
    order, _, audit_model = _load_po(db, company_id, order_id, "manual")
    return _amendment_history(db, company_id, order, audit_model)


def _amendment_history(db, company_id, order, audit_model):
    rows = db.scalars(
        select(audit_model)
        .where(
            audit_model.purchase_order_id == order.id,
            audit_model.company_id == company_id,
            audit_model.action.in_(
                ("amended", "reapproved", "cancelled_remaining", "closed")
            ),
        )
        .order_by(audit_model.created_at)
    ).all()
    return [
        {
            "id": row.id, "action": row.action, "reason": row.reason,
            "actor_id": row.actor_id, "before_state": row.before_state,
            "after_state": row.after_state, "created_at": row.created_at,
        }
        for row in rows
    ]


# ------------------------------------------- simplified receipt by number


def _find_po_by_number(db, company_id, po_number, kind=None):
    matches = []
    kinds = [kind] if kind else ["rfq", "manual"]
    for candidate in kinds:
        order_model = _PO_KINDS[candidate][0]
        order = db.scalar(
            select(order_model).where(
                order_model.company_id == company_id,
                func.lower(order_model.po_number) == po_number.strip().lower(),
            )
        )
        if order is not None:
            matches.append((candidate, order))
    if not matches:
        raise HTTPException(404, "Purchase order not found in this company")
    if len(matches) > 1:
        raise HTTPException(
            409,
            "This PO number exists as both an award and a manual PO; "
            "specify purchase_order_type",
        )
    return matches[0]


@router.get("/purchase-order-lookup/{po_number}")
def lookup_po_by_number(
    company_id: str,
    po_number: str,
    purchase_order_type: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, READ_ROLES)
    if purchase_order_type not in (None, "rfq", "manual"):
        raise HTTPException(422, "purchase_order_type must be rfq or manual")
    kind, order = _find_po_by_number(db, company_id, po_number, purchase_order_type)
    _, items, _ = _load_po(db, company_id, order.id, kind)
    quantities = line_quantities(db, company_id, order.id, kind)
    enriched = enrich_lines(items, quantities)
    return {
        "purchase_order_id": order.id,
        "po_number": order.po_number,
        "purchase_order_type": kind,
        "supplier_id": order.supplier_id,
        "supplier_name": order.supplier_name_snapshot,
        "status": order.status,
        "computed_status": computed_status(order, items, quantities),
        "currency": order.currency,
        "warehouse_id": order.warehouse_id,
        "lines": [
            {
                "item_id": item.id,
                "item_code": getattr(item, "item_code", None)
                or getattr(item, "item_no", None),
                "item_description": item.item_description,
                "unit": item.unit,
                **enriched[item.id],
            }
            for item in items
        ],
    }


class ReceiveByNumberLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_order_item_id: str | None = Field(default=None, max_length=36)
    item_code: str | None = Field(default=None, max_length=80)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class ReceiveByNumberRequest(BaseModel):
    """Simplified receipt: quantities only, no financial edits."""

    model_config = ConfigDict(extra="forbid")

    po_number: str = Field(min_length=1, max_length=80)
    purchase_order_type: str | None = Field(
        default=None, pattern="^(rfq|manual)$"
    )
    warehouse_id: str | None = Field(default=None, max_length=36)
    receipt_number: str | None = Field(default=None, max_length=80)
    supplier_delivery_note: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)
    receive_all_remaining: bool = False
    lines: list[ReceiveByNumberLine] = Field(
        default_factory=list, max_length=200
    )


@router.post("/purchase-orders/receive-by-number", status_code=201)
def receive_po_by_number(
    company_id: str,
    payload: ReceiveByNumberRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require(db, company_id, user, RECEIVE_ROLES)
    kind, order = _find_po_by_number(
        db, company_id, payload.po_number, payload.purchase_order_type
    )
    _, items, _ = _load_po(db, company_id, order.id, kind)
    warehouse_id = payload.warehouse_id or order.warehouse_id
    if not warehouse_id:
        raise HTTPException(
            422,
            "warehouse_id is required (this PO has no default warehouse)",
        )
    quantities = line_quantities(db, company_id, order.id, kind)
    enriched = enrich_lines(items, quantities)
    receipt_lines = []
    if payload.receive_all_remaining:
        if payload.lines:
            raise HTTPException(
                422, "Use either receive_all_remaining or explicit lines"
            )
        for item in items:
            remaining = enriched[item.id]["remaining_quantity"]
            if remaining > 0:
                receipt_lines.append({
                    "purchase_order_item_id": item.id,
                    "quantity": remaining,
                })
    else:
        if not payload.lines:
            raise HTTPException(
                422, "Provide receipt lines or receive_all_remaining"
            )
        for line in payload.lines:
            item = None
            if line.purchase_order_item_id:
                item = next(
                    (row for row in items if row.id == line.purchase_order_item_id),
                    None,
                )
            elif line.item_code:
                matches = [
                    row for row in items
                    if (
                        getattr(row, "item_code", None)
                        or getattr(row, "item_no", None)
                        or ""
                    ).lower() == line.item_code.strip().lower()
                ]
                if len(matches) > 1:
                    raise HTTPException(
                        422,
                        f"Item code {line.item_code} matches multiple PO lines",
                    )
                item = matches[0] if matches else None
            if item is None:
                raise HTTPException(422, "Receipt line is not on this purchase order")
            receipt_lines.append({
                "purchase_order_item_id": item.id,
                "quantity": line.quantity,
            })
    if not receipt_lines:
        raise HTTPException(409, "Nothing remains to receive on this purchase order")

    from app.procurement.inventory import ReceiptCreate, receive_purchase_order

    receipt_number = (
        payload.receipt_number
        or f"GRN-{order.po_number}-{uuid4().hex[:6].upper()}"
    )
    data = ReceiptCreate(
        warehouse_id=warehouse_id,
        purchase_order_id=order.id,
        purchase_order_type=kind,
        receipt_number=receipt_number,
        supplier_delivery_note=payload.supplier_delivery_note,
        notes=payload.notes,
        lines=receipt_lines,
    )
    return receive_purchase_order(company_id, data, user, db)
