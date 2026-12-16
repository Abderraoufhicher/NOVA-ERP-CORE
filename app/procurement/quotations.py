
"""Supplier quotation submission, retrieval, and weighted comparison."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import (
    Company,
    CompanyMembership,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQ,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
    ProcurementScoringProfile,
)
from app.procurement.project_models import Project
from app.procurement.schemas import (
    ProcurementQuotationCreate,
    ProcurementQuotationOut,
)
from app.security import get_current_user

router = APIRouter(prefix="/procurement", tags=["Procurement Quotations"])

WRITE_ROLES = ("company_admin", "procurement_manager", "procurement_user")
# Read access to procurement commercial data (suppliers, prices, RFQs,
# inventory valuation). Finance roles are included for AP/PO context;
# hr_manager/viewer/requester and unknown roles are denied by default.
READ_ROLES = (
    "company_admin",
    "company_admin_limited",
    "procurement_manager",
    "procurement_user",
    "accounts_manager",
    "accounts_clerk",
    # Enterprise roles with procurement read in the batch-1 matrix.
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
    # Batch 7: remaining matrix procurement-read roles. Sales/HR are
    # deliberately absent (supplier pricing is not sales/HR data;
    # sales sees PO status counts via Copilot only).
    "project_manager",
    "quality_manager",
    "operations_manager",
)
CENT = Decimal("0.0001")
SCORE_QUANTUM = Decimal("0.01")


# ---------------------------------------------------------------------------
# Comparison request schemas
# ---------------------------------------------------------------------------

class QuotationComparisonWeights(BaseModel):
    """Weights are percentages; the service normalizes their total."""

    price: Decimal = Field(default=Decimal("35"), ge=0, le=100)
    delivery: Decimal = Field(default=Decimal("20"), ge=0, le=100)
    payment_terms: Decimal = Field(default=Decimal("15"), ge=0, le=100)
    delivery_terms: Decimal = Field(default=Decimal("15"), ge=0, le=100)
    validity: Decimal = Field(default=Decimal("5"), ge=0, le=100)
    completeness: Decimal = Field(default=Decimal("10"), ge=0, le=100)

    @model_validator(mode="after")
    def validate_total_weight(self):
        total = sum(self.model_dump().values(), Decimal("0"))
        if total <= 0:
            raise ValueError("At least one comparison weight must be greater than zero")
        return self


class ScoringProfileCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    weights: QuotationComparisonWeights
    is_default: bool = False

    @field_validator("name")
    @classmethod
    def clean_profile_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Scoring profile name must contain at least 2 characters")
        return value

    @model_validator(mode="after")
    def require_percentage_total(self):
        total = sum(self.weights.model_dump().values(), Decimal("0"))
        if total != Decimal("100"):
            raise ValueError("Saved scoring profile weights must total exactly 100 percent")
        return self


class ScoringProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    weights: QuotationComparisonWeights | None = None
    is_default: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_updated_profile_name(cls, value):
        if value is None:
            return None
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Scoring profile name must contain at least 2 characters")
        return value

    @model_validator(mode="after")
    def require_updated_percentage_total(self):
        if self.weights is not None:
            total = sum(self.weights.model_dump().values(), Decimal("0"))
            if total != Decimal("100"):
                raise ValueError("Saved scoring profile weights must total exactly 100 percent")
        return self


class SupplierComparisonAssessment(BaseModel):
    """Human-entered assessments for free-text commercial terms."""

    quotation_id: str = Field(min_length=1, max_length=36)
    payment_terms_score: Decimal | None = Field(
        default=None, ge=0, le=100
    )
    delivery_terms_score: Decimal | None = Field(
        default=None, ge=0, le=100
    )
    notes: str | None = Field(default=None, max_length=2000)

    @staticmethod
    def clean_text(value):
        value = value.strip() if value else None
        return value or None


class QuotationComparisonRequest(BaseModel):
    weights: QuotationComparisonWeights = Field(
        default_factory=QuotationComparisonWeights
    )
    assessments: list[SupplierComparisonAssessment] = Field(
        default_factory=list,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_assessments(self):
        ids = [item.quotation_id for item in self.assessments]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate quotation assessments are not allowed")
        return self


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def now_utc():
    return datetime.now(timezone.utc)


def money(value):
    return Decimal(str(value or 0)).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )


def score_value(value):
    return Decimal(str(value)).quantize(
        SCORE_QUANTUM,
        rounding=ROUND_HALF_UP,
    )


def require_company_access(db, company_id, user, write=False, allowed_roles=None):
    company = db.get(Company, company_id)
    if company is None or not company.is_active:
        raise HTTPException(404, "Company not found")

    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True),
        )
    )

    if membership is None:
        raise HTTPException(
            403,
            "You are not an active member of this company",
        )

    if write and membership.role not in WRITE_ROLES:
        raise HTTPException(
            403,
            "You do not have permission to manage quotations",
        )

    if allowed_roles is not None and membership.role not in allowed_roles:
        raise HTTPException(
            403,
            "You do not have permission to view this data",
        )

    return membership


def get_rfq_or_404(db, company_id, rfq_id, lock=False):
    statement = select(ProcurementRFQ).where(
        ProcurementRFQ.id == rfq_id,
        ProcurementRFQ.company_id == company_id,
    )
    if lock:
        statement = statement.with_for_update()

    rfq = db.scalar(statement)
    if rfq is None:
        raise HTTPException(404, "RFQ not found")
    return rfq


def quotation_response(db, quotation):
    # Fail closed if the quotation's invitation cannot be resolved. A
    # quotation item must belong to the exact RFQ that owns its invitation;
    # an otherwise valid item ID from another RFQ must never be serialized.
    quotation_rfq_id = quotation.rfq_id
    items = []
    if quotation_rfq_id is not None:
        items = list(
            db.scalars(
                select(ProcurementQuotationItem)
                .join(
                    ProcurementRFQItem,
                    ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id,
                )
                .where(
                    ProcurementQuotationItem.quotation_id == quotation.id,
                    ProcurementQuotationItem.rfq_id == quotation_rfq_id,
                    ProcurementRFQItem.rfq_id == quotation_rfq_id,
                )
                .order_by(ProcurementQuotationItem.id)
            ).all()
        )

    rfq = db.scalar(select(ProcurementRFQ).where(
        ProcurementRFQ.id == quotation_rfq_id)) \
        if quotation_rfq_id else None
    project = db.scalar(select(Project).where(
        Project.id == rfq.project_id)) if rfq and rfq.project_id \
        else None
    return ProcurementQuotationOut(
        rfq_id=quotation_rfq_id,
        project_id=rfq.project_id if rfq else None,
        project_code=project.project_code if project else None,
        project_name=project.name if project else None,
        id=quotation.id,
        rfq_supplier_id=quotation.rfq_supplier_id,
        quotation_number=quotation.quotation_number,
        status=quotation.status,
        currency=quotation.currency,
        subtotal=quotation.subtotal,
        tax_amount=quotation.tax_amount,
        discount_amount=quotation.discount_amount,
        total_amount=quotation.total_amount,
        delivery_days=quotation.delivery_days,
        payment_terms=quotation.payment_terms,
        delivery_terms=quotation.delivery_terms,
        validity_until=quotation.validity_until,
        supplier_notes=quotation.supplier_notes,
        received_at=quotation.received_at,
        created_at=quotation.created_at,
        items=items,
    )


# ---------------------------------------------------------------------------
# Submit a supplier quotation
# ---------------------------------------------------------------------------

@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/suppliers/{rfq_supplier_id}/quotation",
    response_model=ProcurementQuotationOut,
    status_code=201,
)
def create_quotation(
    company_id: str,
    rfq_id: str,
    rfq_supplier_id: str,
    payload: ProcurementQuotationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, write=True)

    rfq = get_rfq_or_404(db, company_id, rfq_id, lock=True)

    if rfq.status != "issued":
        raise HTTPException(
            409,
            "Quotations can only be submitted for issued RFQs",
        )

    if rfq.closing_at is not None:
        closing_at = rfq.closing_at
        if closing_at.tzinfo is None:
            closing_at = closing_at.replace(tzinfo=timezone.utc)
        if closing_at <= now_utc():
            raise HTTPException(
                409,
                "The RFQ submission deadline has passed",
            )

    invitation = db.scalar(
        select(ProcurementRFQSupplier)
        .where(
            ProcurementRFQSupplier.id == rfq_supplier_id,
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementRFQSupplier.company_id == company_id,
        )
        .with_for_update()
    )

    if invitation is None:
        raise HTTPException(
            404,
            "Supplier invitation not found for this RFQ",
        )

    supplier = db.scalar(
        select(ProcurementSupplier).where(
            ProcurementSupplier.id == invitation.supplier_id,
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.is_active.is_(True),
        )
    )

    if supplier is None:
        raise HTTPException(
            404,
            "Supplier not found in this company or inactive",
        )

    existing = db.scalar(
        select(ProcurementQuotation).where(
            ProcurementQuotation.rfq_supplier_id == rfq_supplier_id
        )
    )
    if existing is not None:
        raise HTTPException(
            409,
            "A quotation has already been submitted for this invitation",
        )

    rfq_items = list(
        db.scalars(
            select(ProcurementRFQItem).where(
                ProcurementRFQItem.rfq_id == rfq_id
            )
        ).all()
    )

    allowed_ids = {item.id for item in rfq_items}
    submitted_ids = [item.rfq_item_id for item in payload.items]

    if len(submitted_ids) != len(set(submitted_ids)):
        raise HTTPException(
            422,
            "Duplicate RFQ item entries are not allowed",
        )

    if set(submitted_ids) != allowed_ids:
        raise HTTPException(
            422,
            "Quotation must include every RFQ item and no unrelated items",
        )

    if payload.currency != rfq.currency:
        raise HTTPException(
            422,
            "Quotation currency must match the RFQ currency",
        )

    # Quantity and unit must match the RFQ exactly. The award amount and
    # the purchase order copy the quoted quantity/line totals, and there
    # is no partial-quantity award flow, so a different quantity would
    # make comparison totals misleading and order the wrong amount.
    # A supplier offering a different pack size/quantity must be handled
    # by revising the RFQ, not by silently quoting another quantity.
    rfq_item_by_id = {item.id: item for item in rfq_items}
    for item in payload.items:
        rfq_item = rfq_item_by_id[item.rfq_item_id]
        if Decimal(str(item.quantity)) != Decimal(str(rfq_item.quantity)):
            raise HTTPException(
                422,
                (
                    "Quotation quantity must match the RFQ quantity "
                    f"({rfq_item.quantity} {rfq_item.unit}) for every item; "
                    f"got {item.quantity} for item {item.rfq_item_id}"
                ),
            )
        if item.unit.strip().casefold() != rfq_item.unit.strip().casefold():
            raise HTTPException(
                422,
                (
                    "Quotation unit must match the RFQ unit "
                    f"({rfq_item.unit}) for every item; "
                    f"got {item.unit} for item {item.rfq_item_id}"
                ),
            )

    line_items = []
    subtotal = Decimal("0")

    for item in payload.items:
        line_total = (item.quantity * item.unit_price).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
        subtotal += line_total
        line_items.append((item, line_total))

    subtotal = subtotal.quantize(CENT, rounding=ROUND_HALF_UP)
    tax_amount = payload.tax_amount.quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )
    discount_amount = payload.discount_amount.quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    if subtotal <= 0:
        raise HTTPException(
            422,
            "Quotation merchandise subtotal must be greater than zero",
        )

    if discount_amount > subtotal:
        raise HTTPException(
            422,
            "Discount cannot exceed the merchandise subtotal",
        )

    total_amount = (
        subtotal + tax_amount - discount_amount
    ).quantize(CENT, rounding=ROUND_HALF_UP)

    quotation = ProcurementQuotation(
        rfq_supplier_id=rfq_supplier_id,
        rfq_id=rfq_id,
        quotation_number=payload.quotation_number,
        status="submitted",
        currency=payload.currency,
        subtotal=subtotal,
        tax_amount=tax_amount,
        discount_amount=discount_amount,
        total_amount=total_amount,
        delivery_days=payload.delivery_days,
        payment_terms=payload.payment_terms,
        delivery_terms=payload.delivery_terms,
        validity_until=payload.validity_until,
        supplier_notes=payload.supplier_notes,
        received_at=now_utc(),
        entered_by=user.id,
    )

    try:
        db.add(quotation)
        db.flush()

        db.add_all(
            [
                ProcurementQuotationItem(
                    quotation_id=quotation.id,
                    rfq_item_id=item.rfq_item_id,
                    rfq_id=rfq_id,
                    quoted_description=item.quoted_description,
                    quoted_specification=item.quoted_specification,
                    quantity=item.quantity,
                    unit=item.unit,
                    unit_price=item.unit_price,
                    line_total=line_total,
                    currency=payload.currency,
                    lead_time_days=item.lead_time_days,
                    notes=item.notes,
                )
                for item, line_total in line_items
            ]
        )

        invitation.responded_at = now_utc()
        invitation.invitation_status = "responded"

        db.commit()
        db.refresh(quotation)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "A quotation already exists or the submitted data conflicts",
        )

    return quotation_response(db, quotation)


# ---------------------------------------------------------------------------
# List and retrieve quotations
# ---------------------------------------------------------------------------

@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}/quotations",
    response_model=list[ProcurementQuotationOut],
)
def list_quotations(
    company_id: str,
    rfq_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    get_rfq_or_404(db, company_id, rfq_id)

    statement = (
        select(ProcurementQuotation)
        .join(
            ProcurementRFQSupplier,
            ProcurementRFQSupplier.id
            == ProcurementQuotation.rfq_supplier_id,
        )
        .join(
            ProcurementSupplier,
            ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id,
        )
        .where(
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementQuotation.rfq_id == rfq_id,
            ProcurementSupplier.company_id == company_id,
        )
        .order_by(ProcurementQuotation.received_at.asc())
    )

    quotations = list(db.scalars(statement).all())
    return [
        quotation_response(db, quotation)
        for quotation in quotations
    ]


@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}/quotations/{quotation_id}",
    response_model=ProcurementQuotationOut,
)
def get_quotation(
    company_id: str,
    rfq_id: str,
    quotation_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    get_rfq_or_404(db, company_id, rfq_id)

    quotation = db.scalar(
        select(ProcurementQuotation)
        .join(
            ProcurementRFQSupplier,
            ProcurementRFQSupplier.id
            == ProcurementQuotation.rfq_supplier_id,
        )
        .join(
            ProcurementSupplier,
            ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id,
        )
        .where(
            ProcurementQuotation.id == quotation_id,
            ProcurementQuotation.rfq_id == rfq_id,
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementSupplier.company_id == company_id,
        )
    )

    if quotation is None:
        raise HTTPException(404, "Quotation not found")

    return quotation_response(db, quotation)


# ---------------------------------------------------------------------------
# Weighted quotation comparison
# ---------------------------------------------------------------------------

@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/quotations/compare",
)
def compare_quotations(
    company_id: str,
    rfq_id: str,
    payload: QuotationComparisonRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Compare submitted quotations using explicit, configurable weights.

    Supplier free-text is returned as data only. It is never interpreted
    as executable instructions or used to alter scoring rules.
    """

    require_company_access(db, company_id, user, write=True)
    get_rfq_or_404(db, company_id, rfq_id)

    rfq_items = list(
        db.scalars(
            select(ProcurementRFQItem).where(
                ProcurementRFQItem.rfq_id == rfq_id
            )
        ).all()
    )
    expected_item_ids = {item.id for item in rfq_items}

    rows = db.execute(
        select(
            ProcurementQuotation,
            ProcurementRFQSupplier,
            ProcurementSupplier,
        )
        .join(
            ProcurementRFQSupplier,
            ProcurementRFQSupplier.id
            == ProcurementQuotation.rfq_supplier_id,
        )
        .join(
            ProcurementSupplier,
            ProcurementSupplier.id
            == ProcurementRFQSupplier.supplier_id,
        )
        .where(
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementQuotation.rfq_id == rfq_id,
            ProcurementSupplier.company_id == company_id,
            ProcurementQuotation.status == "submitted",
        )
        .order_by(ProcurementQuotation.received_at.asc())
    ).all()

    if not rows:
        raise HTTPException(
            409,
            "There are no submitted quotations to compare",
        )

    quotations = [row[0] for row in rows]
    quotation_ids = {quotation.id for quotation in quotations}

    assessments = {
        item.quotation_id: item
        for item in payload.assessments
    }

    unknown_assessment_ids = set(assessments) - quotation_ids
    if unknown_assessment_ids:
        raise HTTPException(
            422,
            "An assessment references a quotation outside this RFQ",
        )

    weights = payload.weights.model_dump()
    if weights["payment_terms"] > 0 or weights["delivery_terms"] > 0:
        for quotation in quotations:
            assessment = assessments.get(quotation.id)
            if assessment is None:
                raise HTTPException(
                    422,
                    (
                        "Manual payment and delivery-term assessments "
                        "are required for every quotation when their "
                        "weights are enabled"
                    ),
                )
            if (
                weights["payment_terms"] > 0
                and assessment.payment_terms_score is None
            ):
                raise HTTPException(
                    422,
                    f"Payment terms score is required for quotation {quotation.id}",
                )
            if (
                weights["delivery_terms"] > 0
                and assessment.delivery_terms_score is None
            ):
                raise HTTPException(
                    422,
                    f"Delivery terms score is required for quotation {quotation.id}",
                )

    total_weight = sum(weights.values(), Decimal("0"))

    # Normalize every quotation to the RFQ quantities (unit price x RFQ
    # quantity) for price scoring. New quotations must already match the
    # RFQ quantity, but legacy rows may not; without normalization a
    # supplier quoting half the quantity looks half the price. Tax and
    # discount are absolute amounts as quoted, so the normalized total
    # is exact when quantities match and a close approximation (flagged
    # via quantity_mismatch) for legacy mismatched rows.
    rfq_quantity_by_id = {
        item.id: Decimal(str(item.quantity)) for item in rfq_items
    }

    def normalized_total(quotation, item_rows):
        if not item_rows:
            return (
                money(quotation.total_amount)
                if quotation.total_amount is not None
                else None
            )
        subtotal = sum(
            (
                Decimal(str(item.unit_price))
                * rfq_quantity_by_id.get(
                    item.rfq_item_id, Decimal(str(item.quantity))
                )
                for item in item_rows
            ),
            Decimal("0"),
        )
        return money(
            subtotal
            + Decimal(str(quotation.tax_amount or 0))
            - Decimal(str(quotation.discount_amount or 0))
        )

    items_by_quotation = {}
    for quotation in quotations:
        items_by_quotation[quotation.id] = list(
            db.scalars(
                select(ProcurementQuotationItem).where(
                    ProcurementQuotationItem.quotation_id == quotation.id
                )
            ).all()
        )

    normalized_by_quotation = {
        quotation.id: normalized_total(
            quotation, items_by_quotation[quotation.id]
        )
        for quotation in quotations
    }

    prices = [
        value
        for value in normalized_by_quotation.values()
        if value is not None
    ]
    lowest_price = min(prices) if prices else None

    delivery_values = [
        quotation.delivery_days
        for quotation in quotations
        if quotation.delivery_days is not None
    ]
    fastest_delivery = min(delivery_values) if delivery_values else None

    now = now_utc()
    results = []

    for quotation, invitation, supplier in rows:
        item_rows = items_by_quotation[quotation.id]

        quoted_item_ids = {
            item.rfq_item_id for item in item_rows
        }
        matched_item_count = len(
            quoted_item_ids.intersection(expected_item_ids)
        )
        completeness = (
            Decimal(matched_item_count) * Decimal("100")
            / Decimal(max(len(expected_item_ids), 1))
        )

        price_score = Decimal("0")
        normalized = normalized_by_quotation[quotation.id]
        if lowest_price is not None and normalized is not None:
            quoted_total = normalized
            if lowest_price == 0:
                price_score = (
                    Decimal("100") if quoted_total == 0 else Decimal("0")
                )
            elif quoted_total > 0:
                price_score = (
                    lowest_price * Decimal("100") / quoted_total
                )
            else:
                price_score = Decimal("0")

        delivery_score = Decimal("0")
        if (
            fastest_delivery is not None
            and quotation.delivery_days is not None
        ):
            if fastest_delivery == 0:
                delivery_score = (
                    Decimal("100")
                    if quotation.delivery_days == 0
                    else Decimal("0")
                )
            elif quotation.delivery_days > 0:
                delivery_score = (
                    Decimal(fastest_delivery)
                    * Decimal("100")
                    / Decimal(quotation.delivery_days)
                )
            else:
                delivery_score = Decimal("0")

        assessment = assessments.get(quotation.id)
        payment_score = (
            assessment.payment_terms_score
            if assessment and assessment.payment_terms_score is not None
            else Decimal("0")
        )
        delivery_terms_score = (
            assessment.delivery_terms_score
            if assessment and assessment.delivery_terms_score is not None
            else Decimal("0")
        )

        validity_score = Decimal("0")
        if quotation.validity_until is not None:
            validity_until = quotation.validity_until
            if validity_until.tzinfo is None:
                validity_until = validity_until.replace(
                    tzinfo=timezone.utc
                )
            if validity_until >= now:
                validity_score = Decimal("100")

        criterion_scores = {
            "price": score_value(price_score),
            "delivery": score_value(delivery_score),
            "payment_terms": score_value(payment_score),
            "delivery_terms": score_value(delivery_terms_score),
            "validity": score_value(validity_score),
            "completeness": score_value(completeness),
        }

        weighted_total = sum(
            (
                criterion_scores[name] * weight
                for name, weight in weights.items()
            ),
            Decimal("0"),
        ) / total_weight

        results.append(
            {
                "quotation_id": quotation.id,
                "rfq_supplier_id": invitation.id,
                "supplier_id": supplier.id,
                "supplier_name": supplier.name,
                "quotation_number": quotation.quotation_number,
                "currency": quotation.currency,
                "total_amount": quotation.total_amount,
                "normalized_total_amount": normalized,
                "quantity_mismatch": any(
                    Decimal(str(item.quantity))
                    != rfq_quantity_by_id.get(
                        item.rfq_item_id, Decimal(str(item.quantity))
                    )
                    for item in item_rows
                ),
                "entered_by": quotation.entered_by,
                "delivery_days": quotation.delivery_days,
                "payment_terms": quotation.payment_terms,
                "delivery_terms": quotation.delivery_terms,
                "validity_until": quotation.validity_until,
                "supplier_notes": quotation.supplier_notes,
                "item_count": len(item_rows),
                "matched_item_count": matched_item_count,
                "criteria_scores": criterion_scores,
                "assessment_notes": (
                    assessment.notes if assessment else None
                ),
                "weighted_score": score_value(weighted_total),
            }
        )

    results.sort(
        key=lambda item: (
            -item["weighted_score"],
            (
                item["normalized_total_amount"]
                if item["normalized_total_amount"] is not None
                else Decimal("Infinity")
            ),
            item["supplier_name"].casefold(),
        )
    )

    for rank, result in enumerate(results, start=1):
        result["rank"] = rank

    recommended = results[0] if results else None

    return {
        "rfq_id": rfq_id,
        "currency": rows[0][0].currency,
        "comparison_method": "weighted_scoring",
        "weights": weights,
        "total_weight": total_weight,
        "manual_assessment_required_for": [
            name
            for name in ("payment_terms", "delivery_terms")
            if weights[name] > 0
        ],
        "recommendation": (
            {
                "quotation_id": recommended["quotation_id"],
                "supplier_id": recommended["supplier_id"],
                "supplier_name": recommended["supplier_name"],
                "weighted_score": recommended["weighted_score"],
                "note": (
                    "This is a decision-support recommendation only. "
                    "It does not approve or award the supplier."
                ),
            }
            if recommended
            else None
        ),
        "results": results,
    }

# ---------------------------------------------------------------------------
# Company-scoped reusable quotation scoring profiles
# ---------------------------------------------------------------------------

PROFILE_MANAGER_ROLES = ("company_admin", "procurement_manager")


def _profile_manager(db: Session, company_id: str, user: User):
    membership = require_company_access(db, company_id, user, write=True)
    if membership.role not in PROFILE_MANAGER_ROLES:
        raise HTTPException(403, "Only company administrators and procurement managers can manage scoring profiles")
    return membership


def _profile_out(profile: ProcurementScoringProfile) -> dict:
    return {
        "id": profile.id,
        "company_id": profile.company_id,
        "name": profile.name,
        "weights": profile.weights,
        "is_default": profile.is_default,
        "created_by": profile.created_by,
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


def _lock_scoring_company(db: Session, company_id: str):
    # All profile writes lock the tenant row first, giving every write path
    # the same lock order and preventing competing default changes/deadlocks.
    company = db.scalar(select(Company).where(Company.id == company_id).with_for_update())
    if company is None:
        raise HTTPException(404, "Company not found")
    return company


def _set_default_profile(db: Session, company_id: str, profile_id: str | None):
    _lock_scoring_company(db, company_id)
    profiles = db.scalars(
        select(ProcurementScoringProfile)
        .where(ProcurementScoringProfile.company_id == company_id)
        .with_for_update()
    ).all()
    for row in profiles:
        row.is_default = row.id == profile_id


@router.get("/companies/{company_id}/quotation-scoring-profiles")
def list_quotation_scoring_profiles(
    company_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, write=False)
    profiles = db.scalars(
        select(ProcurementScoringProfile)
        .where(ProcurementScoringProfile.company_id == company_id)
        .order_by(ProcurementScoringProfile.is_default.desc(), ProcurementScoringProfile.name)
    ).all()
    return [_profile_out(row) for row in profiles]


@router.post(
    "/companies/{company_id}/quotation-scoring-profiles",
    status_code=201,
)
def create_quotation_scoring_profile(
    company_id: str,
    payload: ScoringProfileCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _profile_manager(db, company_id, user)
    _lock_scoring_company(db, company_id)
    weights = {key: str(value) for key, value in payload.weights.model_dump().items()}
    profile = ProcurementScoringProfile(
        company_id=company_id,
        name=payload.name,
        weights=weights,
        is_default=False,
        created_by=user.id,
    )
    try:
        db.add(profile)
        db.flush()
        if payload.is_default:
            _set_default_profile(db, company_id, profile.id)
        db.commit()
        db.refresh(profile)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A scoring profile with this name already exists in this company")
    return _profile_out(profile)


@router.put("/companies/{company_id}/quotation-scoring-profiles/{profile_id}")
def update_quotation_scoring_profile(
    company_id: str,
    profile_id: str,
    payload: ScoringProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _profile_manager(db, company_id, user)
    _lock_scoring_company(db, company_id)
    profile = db.scalar(
        select(ProcurementScoringProfile).where(
            ProcurementScoringProfile.company_id == company_id,
            ProcurementScoringProfile.id == profile_id,
        ).with_for_update()
    )
    if profile is None:
        raise HTTPException(404, "Scoring profile not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "No scoring profile changes were supplied")
    if "name" in changes:
        if changes["name"] is None:
            raise HTTPException(422, "Scoring profile name cannot be null")
        profile.name = changes["name"]
    if payload.weights is not None:
        profile.weights = {
            key: str(value)
            for key, value in payload.weights.model_dump().items()
        }
    try:
        if changes.get("is_default") is True:
            _set_default_profile(db, company_id, profile.id)
        elif changes.get("is_default") is False and profile.is_default:
            profile.is_default = False
        db.commit()
        db.refresh(profile)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A scoring profile with this name already exists in this company")
    return _profile_out(profile)


@router.post("/companies/{company_id}/quotation-scoring-profiles/{profile_id}/set-default")
def set_default_quotation_scoring_profile(
    company_id: str,
    profile_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _profile_manager(db, company_id, user)
    _lock_scoring_company(db, company_id)
    profile = db.scalar(
        select(ProcurementScoringProfile).where(
            ProcurementScoringProfile.company_id == company_id,
            ProcurementScoringProfile.id == profile_id,
        )
    )
    if profile is None:
        raise HTTPException(404, "Scoring profile not found")
    _set_default_profile(db, company_id, profile.id)
    db.commit()
    db.refresh(profile)
    return _profile_out(profile)


@router.delete("/companies/{company_id}/quotation-scoring-profiles/{profile_id}")
def delete_quotation_scoring_profile(
    company_id: str,
    profile_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _profile_manager(db, company_id, user)
    _lock_scoring_company(db, company_id)
    profile = db.scalar(
        select(ProcurementScoringProfile).where(
            ProcurementScoringProfile.company_id == company_id,
            ProcurementScoringProfile.id == profile_id,
        ).with_for_update()
    )
    if profile is None:
        raise HTTPException(404, "Scoring profile not found")
    db.delete(profile)
    db.commit()
    return {"deleted": True, "id": profile_id}

from app.procurement.awards import router as awards_router

router.include_router(awards_router)
