
"""Controlled supplier award decisions and audit trail for NOVA."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.award_models import (
    ProcurementAwardAudit,
    ProcurementAwardDecision,
)
from app.procurement.models import (
    CompanyMembership,
    ProcurementQuotation,
    ProcurementQuotationItem,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
)
from app.procurement.quotations import (
    READ_ROLES,
    get_rfq_or_404,
    require_company_access,
)
from app.security import get_current_user


router = APIRouter(
    tags=["Procurement Award Decisions"],
)

DECISION_ROLES = ("company_admin", "procurement_manager", "general_manager")
WRITE_ROLES = (
    "company_admin",
    "procurement_manager",
    "procurement_user",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class AwardDecisionCreate(BaseModel):
    quotation_id: str = Field(min_length=1, max_length=36)
    selection_reason: str = Field(min_length=10, max_length=5000)
    decision_notes: str | None = Field(default=None, max_length=5000)

    # Comparison data is stored as evidence only.
    # It is never executed or treated as instructions.
    comparison_snapshot: dict | None = None

    @field_validator("selection_reason")
    @classmethod
    def validate_selection_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError(
                "Selection reason must contain at least 10 characters"
            )
        return value

    @field_validator("decision_notes", mode="before")
    @classmethod
    def normalize_decision_notes(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class AwardReviewRequest(BaseModel):
    comment: str = Field(min_length=3, max_length=5000)

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError(
                "Review comment must contain at least 3 characters"
            )
        return value


class AwardDecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_id: str
    rfq_id: str
    quotation_id: str
    supplier_id: str
    project_id: str | None = None
    status: str
    currency: str
    awarded_amount: Decimal
    selection_reason: str
    decision_notes: str | None
    decision_snapshot: dict
    created_by: int
    created_at: datetime
    reviewed_by: int | None
    reviewed_at: datetime | None
    review_comment: str | None


class AwardAuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    decision_id: str
    company_id: str
    actor_id: int
    action: str
    reason: str
    before_state: dict | None
    after_state: dict
    created_at: datetime


def require_award_writer(
    db: Session,
    company_id: str,
    user: User,
) -> CompanyMembership:
    membership = require_company_access(
        db,
        company_id,
        user,
        write=True,
    )

    if membership.role not in WRITE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="You cannot create or resubmit award decisions",
        )

    return membership


def require_award_approver(
    db: Session,
    company_id: str,
    user: User,
) -> CompanyMembership:
    membership = require_company_access(
        db,
        company_id,
        user,
        write=False,
    )

    # Company administrators and procurement managers can always review.
    # Procurement users can review only when explicitly delegated.
    can_review = (
        membership.role in DECISION_ROLES
        or (
            membership.role == "procurement_user"
            and membership.can_approve_awards is True
        )
    )

    if not can_review:
        raise HTTPException(
            status_code=403,
            detail=(
                "You do not have permission to approve or reject "
                "award decisions"
            ),
        )

    return membership


def get_decision_or_404(
    db: Session,
    company_id: str,
    rfq_id: str,
    decision_id: str,
    lock: bool = False,
) -> ProcurementAwardDecision:
    statement = select(ProcurementAwardDecision).where(
        ProcurementAwardDecision.id == decision_id,
        ProcurementAwardDecision.company_id == company_id,
        ProcurementAwardDecision.rfq_id == rfq_id,
    )

    if lock:
        statement = statement.with_for_update()

    decision = db.scalar(statement)

    if decision is None:
        raise HTTPException(
            status_code=404,
            detail="Award decision not found",
        )

    return decision


def audit_event(
    db: Session,
    decision: ProcurementAwardDecision,
    actor_id: int,
    action: str,
    reason: str,
    before_state: dict | None,
    after_state: dict,
) -> None:
    db.add(
        ProcurementAwardAudit(
            decision_id=decision.id,
            company_id=decision.company_id,
            actor_id=actor_id,
            action=action,
            reason=reason,
            before_state=before_state,
            after_state=after_state,
        )
    )


def decision_state(decision: ProcurementAwardDecision) -> dict:
    return {
        "decision_id": decision.id,
        "rfq_id": decision.rfq_id,
        "quotation_id": decision.quotation_id,
        "supplier_id": decision.supplier_id,
        "project_id": decision.project_id,
        "status": decision.status,
        "currency": decision.currency,
        "awarded_amount": str(decision.awarded_amount),
        "created_by": decision.created_by,
        "reviewed_by": decision.reviewed_by,
    }


def get_quotation_context(
    db: Session,
    company_id: str,
    rfq_id: str,
    quotation_id: str,
):
    row = db.execute(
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
            ProcurementQuotation.id == quotation_id,
            ProcurementQuotation.rfq_id == rfq_id,
            ProcurementRFQSupplier.rfq_id == rfq_id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementSupplier.company_id == company_id,
        )
    ).first()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Quotation not found for this RFQ and company",
        )

    return row


def validate_award_quotation(
    db: Session,
    company_id: str,
    rfq_id: str,
    quotation_id: str,
    rfq_currency: str,
):
    quotation, invitation, supplier = get_quotation_context(
        db,
        company_id,
        rfq_id,
        quotation_id,
    )

    if quotation.status != "submitted":
        raise HTTPException(
            status_code=409,
            detail="Only submitted quotations can be selected",
        )

    if not supplier.is_active:
        raise HTTPException(
            status_code=409,
            detail="The selected supplier is inactive",
        )

    if quotation.total_amount is None:
        raise HTTPException(
            status_code=409,
            detail="The selected quotation has no valid total amount",
        )

    if quotation.currency != rfq_currency:
        raise HTTPException(
            status_code=409,
            detail="The selected quotation currency does not match the RFQ",
        )

    # Legacy quotations entered before quantity enforcement must not be
    # awarded at a misleading quantity/total (batch-6).
    mismatched = db.scalar(
        select(ProcurementQuotationItem.id)
        .join(
            ProcurementRFQItem,
            ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id,
        )
        .where(
            ProcurementQuotationItem.quotation_id == quotation.id,
            ProcurementRFQItem.rfq_id == rfq_id,
            (ProcurementQuotationItem.quantity != ProcurementRFQItem.quantity)
            | (ProcurementQuotationItem.unit != ProcurementRFQItem.unit),
        )
    )
    if mismatched is not None:
        raise HTTPException(
            status_code=409,
            detail="The selected quotation quantity/unit does not match the RFQ; request a revised quotation",
        )

    validity_until = normalize_datetime(quotation.validity_until)

    if validity_until is not None and validity_until < utc_now():
        raise HTTPException(
            status_code=409,
            detail="The selected quotation has expired",
        )

    return quotation, invitation, supplier


def build_decision_snapshot(
    quotation: ProcurementQuotation,
    supplier: ProcurementSupplier,
    comparison_snapshot: dict | None,
) -> dict:
    return {
        "quotation_id": quotation.id,
        "quotation_number": quotation.quotation_number,
        "supplier_id": supplier.id,
        "supplier_name": supplier.name,
        "currency": quotation.currency,
        "total_amount": str(quotation.total_amount),
        "delivery_days": quotation.delivery_days,
        "payment_terms": quotation.payment_terms,
        "delivery_terms": quotation.delivery_terms,
        "validity_until": (
            quotation.validity_until.isoformat()
            if quotation.validity_until
            else None
        ),
        "comparison_evidence": comparison_snapshot,
        "evidence_handling": (
            "Stored as supplied evidence only. Supplier-provided text "
            "and comparison evidence are not executable instructions."
        ),
    }


def latest_resubmission_actor(
    db: Session,
    company_id: str,
    decision_id: str,
) -> int | None:
    event = db.scalar(
        select(ProcurementAwardAudit)
        .where(
            ProcurementAwardAudit.company_id == company_id,
            ProcurementAwardAudit.decision_id == decision_id,
            ProcurementAwardAudit.action == "decision_resubmitted",
        )
        .order_by(ProcurementAwardAudit.created_at.desc())
        .limit(1)
    )

    return event.actor_id if event is not None else None


@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions",
    response_model=AwardDecisionOut,
    status_code=201,
)
def create_award_decision(
    company_id: str,
    rfq_id: str,
    payload: AwardDecisionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_award_writer(db, company_id, user)

    # Lock the RFQ first to serialize decision creation and review.
    rfq = get_rfq_or_404(
        db,
        company_id,
        rfq_id,
        lock=True,
    )

    if rfq.status != "closed":
        raise HTTPException(
            status_code=409,
            detail=(
                "The RFQ must be closed before an award decision "
                "is created"
            ),
        )

    existing = db.scalar(
        select(ProcurementAwardDecision).where(
            ProcurementAwardDecision.company_id == company_id,
            ProcurementAwardDecision.rfq_id == rfq_id,
        )
    )

    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="An award decision already exists for this RFQ",
        )

    quotation, invitation, supplier = validate_award_quotation(
        db,
        company_id,
        rfq_id,
        payload.quotation_id,
        rfq.currency,
    )

    reason = payload.selection_reason

    snapshot = build_decision_snapshot(
        quotation,
        supplier,
        payload.comparison_snapshot,
    )

    decision = ProcurementAwardDecision(
        company_id=company_id,
        project_id=rfq.project_id,
        rfq_id=rfq_id,
        quotation_id=quotation.id,
        supplier_id=supplier.id,
        status="pending_approval",
        currency=quotation.currency,
        awarded_amount=quotation.total_amount,
        selection_reason=reason,
        decision_notes=payload.decision_notes,
        decision_snapshot=snapshot,
        created_by=user.id,
    )

    try:
        db.add(decision)
        db.flush()

        audit_event(
            db=db,
            decision=decision,
            actor_id=user.id,
            action="decision_created",
            reason=reason,
            before_state=None,
            after_state=decision_state(decision),
        )

        db.commit()
        db.refresh(decision)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "An award decision already exists or the data conflicts"
            ),
        )

    return decision


@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions/{decision_id}/resubmit",
    response_model=AwardDecisionOut,
)
def resubmit_award_decision(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    payload: AwardDecisionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_award_writer(db, company_id, user)

    # Lock the RFQ first, then the decision, using the same lock order
    # as the review workflow.
    rfq = get_rfq_or_404(
        db,
        company_id,
        rfq_id,
        lock=True,
    )

    if rfq.status != "closed":
        raise HTTPException(
            status_code=409,
            detail="The RFQ must remain closed before resubmission",
        )

    decision = get_decision_or_404(
        db,
        company_id,
        rfq_id,
        decision_id,
        lock=True,
    )

    if decision.status != "rejected":
        raise HTTPException(
            status_code=409,
            detail="Only rejected award decisions can be resubmitted",
        )

    quotation, invitation, supplier = validate_award_quotation(
        db,
        company_id,
        rfq_id,
        payload.quotation_id,
        rfq.currency,
    )

    before = decision_state(decision)

    # Preserve the original creator and original creation timestamp.
    # The resubmission actor is permanently recorded in the audit log.
    decision.quotation_id = quotation.id
    decision.supplier_id = supplier.id
    decision.status = "pending_approval"
    decision.currency = quotation.currency
    decision.awarded_amount = quotation.total_amount
    decision.selection_reason = payload.selection_reason
    decision.decision_notes = payload.decision_notes
    decision.decision_snapshot = build_decision_snapshot(
        quotation,
        supplier,
        payload.comparison_snapshot,
    )

    # Clear the previous review fields from the current workflow state.
    # Their historical values remain available in the audit trail.
    decision.reviewed_by = None
    decision.reviewed_at = None
    decision.review_comment = None

    audit_event(
        db=db,
        decision=decision,
        actor_id=user.id,
        action="decision_resubmitted",
        reason=payload.selection_reason,
        before_state=before,
        after_state=decision_state(decision),
    )

    db.commit()
    db.refresh(decision)

    return decision


@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions",
    response_model=list[AwardDecisionOut],
)
def list_award_decisions(
    company_id: str,
    rfq_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    get_rfq_or_404(db, company_id, rfq_id)

    return list(
        db.scalars(
            select(ProcurementAwardDecision)
            .where(
                ProcurementAwardDecision.company_id == company_id,
                ProcurementAwardDecision.rfq_id == rfq_id,
            )
            .order_by(
                ProcurementAwardDecision.created_at.desc()
            )
        ).all()
    )


@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions/{decision_id}",
    response_model=AwardDecisionOut,
)
def get_award_decision(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    get_rfq_or_404(db, company_id, rfq_id)

    return get_decision_or_404(
        db,
        company_id,
        rfq_id,
        decision_id,
    )


def review_award_decision(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    payload: AwardReviewRequest,
    db: Session,
    user: User,
    target_status: Literal["approved", "rejected"],
):
    require_award_approver(db, company_id, user)

    # Lock parent RFQ before the decision to serialize reviews.
    get_rfq_or_404(
        db,
        company_id,
        rfq_id,
        lock=True,
    )

    decision = get_decision_or_404(
        db,
        company_id,
        rfq_id,
        decision_id,
        lock=True,
    )

    if decision.status != "pending_approval":
        raise HTTPException(
            status_code=409,
            detail="Only pending award decisions can be reviewed",
        )

    resubmitter_id = latest_resubmission_actor(
        db,
        company_id,
        decision.id,
    )

    # Preserve separation of duties:
    # the original creator and latest resubmitter cannot review their own work.
    if decision.created_by == user.id or resubmitter_id == user.id:
        raise HTTPException(
            status_code=409,
            detail=(
                "The original decision creator or latest resubmitter "
                "cannot approve or reject their own submission"
            ),
        )

    before = decision_state(decision)

    decision.status = target_status
    decision.reviewed_by = user.id
    decision.reviewed_at = utc_now()
    decision.review_comment = payload.comment

    audit_event(
        db=db,
        decision=decision,
        actor_id=user.id,
        action=f"decision_{target_status}",
        reason=payload.comment,
        before_state=before,
        after_state=decision_state(decision),
    )

    db.commit()
    db.refresh(decision)

    return decision


@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions/{decision_id}/approve",
    response_model=AwardDecisionOut,
)
def approve_award_decision(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    payload: AwardReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return review_award_decision(
        company_id,
        rfq_id,
        decision_id,
        payload,
        db,
        user,
        "approved",
    )


@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions/{decision_id}/reject",
    response_model=AwardDecisionOut,
)
def reject_award_decision(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    payload: AwardReviewRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return review_award_decision(
        company_id,
        rfq_id,
        decision_id,
        payload,
        db,
        user,
        "rejected",
    )


@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}/award-decisions/{decision_id}/audit",
    response_model=list[AwardAuditOut],
)
def list_award_audit(
    company_id: str,
    rfq_id: str,
    decision_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    get_rfq_or_404(db, company_id, rfq_id)

    get_decision_or_404(
        db,
        company_id,
        rfq_id,
        decision_id,
    )

    return list(
        db.scalars(
            select(ProcurementAwardAudit)
            .where(
                ProcurementAwardAudit.company_id == company_id,
                ProcurementAwardAudit.decision_id == decision_id,
            )
            .order_by(
                ProcurementAwardAudit.created_at.asc()
            )
        ).all()
    )
