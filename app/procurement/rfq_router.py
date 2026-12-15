
"""RFQ lifecycle API for NOVA procurement."""

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.procurement.models import (
    Company,
    CompanyMembership,
    ProcurementRFQ,
    ProcurementRFQItem,
    ProcurementRFQSupplier,
    ProcurementSupplier,
    SupplierCategory,
    SupplierCategoryLink,
    SupplierContact,
    RFQAgentRun,
    RFQCommunicationLog,
    EmailSenderProfile,
    EmailSenderAudit,
    PurchaseRequest,
    PurchaseRequestItem,
)
from app.procurement.schemas import (
    ProcurementRFQCreate,
    ProcurementRFQItemOut,
    ProcurementRFQOut,
    ProcurementRFQSupplierOut,
)
from app.security import get_current_user
from app.procurement.project_models import Project, validate_project_id
from app.procurement.quotations import READ_ROLES
from app.config import settings
from app.procurement.communications import DeliveryNotConfigured, DeliveryFailed, integration_readiness, send_whatsapp_rfq, start_agent_team
# Compatibility export retained for existing delivery tests and integrations.
from app.procurement.communications import send_outlook_rfq
from app.procurement.email_fallback import send_rfq_email

router = APIRouter(prefix="/procurement", tags=["Procurement RFQs"])

RFQ_WRITE_ROLES = (
    "company_admin",
    "procurement_manager",
    "procurement_user",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_closing_date(closing_at: datetime | None) -> None:
    if closing_at is None:
        return

    if closing_at.tzinfo is None:
        raise HTTPException(
            status_code=422,
            detail="RFQ closing date must include a timezone",
        )

    if closing_at <= utc_now():
        raise HTTPException(
            status_code=422,
            detail="RFQ closing date must be in the future",
        )


def require_company_access(
    db: Session,
    company_id: str,
    user: User,
    write: bool = False,
    allowed_roles: tuple[str, ...] | None = None,
) -> CompanyMembership:
    company = db.get(Company, company_id)

    if company is None or not company.is_active:
        raise HTTPException(
            status_code=404,
            detail="Company not found",
        )

    membership = db.scalar(
        select(CompanyMembership).where(
            CompanyMembership.company_id == company_id,
            CompanyMembership.user_id == user.id,
            CompanyMembership.is_active.is_(True),
        )
    )

    if membership is None:
        raise HTTPException(
            status_code=403,
            detail="You are not an active member of this company",
        )

    if write and membership.role not in RFQ_WRITE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to manage RFQs",
        )

    if allowed_roles is not None and membership.role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to view this data",
        )

    return membership


def get_rfq_or_404(
    db: Session,
    company_id: str,
    rfq_id: str,
    for_update: bool = False,
) -> ProcurementRFQ:
    """Fetch an RFQ scoped to its company, optionally locking its row."""

    statement = select(ProcurementRFQ).where(
        ProcurementRFQ.id == rfq_id,
        ProcurementRFQ.company_id == company_id,
    )

    if for_update:
        statement = statement.with_for_update()

    rfq = db.scalar(statement)

    if rfq is None:
        raise HTTPException(
            status_code=404,
            detail="RFQ not found",
        )

    return rfq


def build_rfq_response(
    db: Session,
    rfq: ProcurementRFQ,
) -> ProcurementRFQOut:
    items = list(
        db.scalars(
            select(ProcurementRFQItem)
            .outerjoin(
                PurchaseRequestItem,
                PurchaseRequestItem.id == ProcurementRFQItem.source_purchase_request_item_id,
            )
            .outerjoin(
                PurchaseRequest,
                PurchaseRequest.id == PurchaseRequestItem.purchase_request_id,
            )
            .where(
                ProcurementRFQItem.rfq_id == rfq.id,
                (
                    ProcurementRFQItem.source_purchase_request_item_id.is_(None)
                    | (
                        (PurchaseRequestItem.purchase_request_id == rfq.purchase_request_id)
                        & (PurchaseRequest.id == rfq.purchase_request_id)
                        & (PurchaseRequest.company_id == rfq.company_id)
                    )
                ),
            )
            .order_by(ProcurementRFQItem.id)
        ).all()
    )

    suppliers = list(
        db.scalars(
            select(ProcurementRFQSupplier)
            .join(
                ProcurementSupplier,
                ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id,
            )
            .where(
                ProcurementRFQSupplier.rfq_id == rfq.id,
                ProcurementRFQSupplier.company_id == rfq.company_id,
                ProcurementSupplier.company_id == rfq.company_id,
            )
            .order_by(ProcurementRFQSupplier.created_at)
        ).all()
    )

    project = db.scalar(select(Project).where(
        Project.company_id == rfq.company_id,
        Project.id == rfq.project_id)) if rfq.project_id else None
    return ProcurementRFQOut(
        project_id=rfq.project_id,
        project_phase_id=rfq.project_phase_id,
        project_code=project.project_code if project else None,
        id=rfq.id,
        company_id=rfq.company_id,
        purchase_request_id=rfq.purchase_request_id,
        rfq_number=rfq.rfq_number,
        title=rfq.title,
        description=rfq.description,
        project_name=rfq.project_name,
        cost_center=rfq.cost_center,
        status=rfq.status,
        workflow_mode=rfq.workflow_mode,
        currency=rfq.currency,
        delivery_location=rfq.delivery_location,
        delivery_terms=rfq.delivery_terms,
        payment_terms=rfq.payment_terms,
        closing_at=rfq.closing_at,
        issued_at=rfq.issued_at,
        created_by=rfq.created_by,
        created_at=rfq.created_at,
        updated_at=rfq.updated_at,
        items=[
            ProcurementRFQItemOut.model_validate(item)
            for item in items
        ],
        suppliers=[
            _rfq_supplier_out(db, supplier) for supplier in suppliers
        ],
    )



def _delivery_status(log_status):
    """Map a communication-log status to the honest delivery_status."""
    if log_status == "sent":
        return "sent"
    if log_status == "not_configured":
        return "not_configured"
    if log_status in ("failed",):
        return "failed"
    return "pending"


def _rfq_supplier_out(db, invitation):
    """Invitation with supplier contact details auto-pulled from profile."""
    supplier = db.scalar(
        select(ProcurementSupplier).where(
            ProcurementSupplier.id == invitation.supplier_id,
            ProcurementSupplier.company_id == invitation.company_id,
        )
    )
    contact = None
    if invitation.contact_id:
        contact = db.scalar(
            select(SupplierContact).where(
                SupplierContact.id == invitation.contact_id,
                SupplierContact.supplier_id == invitation.supplier_id,
            )
        )
    if contact is None:
        contact = db.scalar(
            select(SupplierContact)
            .where(SupplierContact.supplier_id == invitation.supplier_id)
            .order_by(
                SupplierContact.is_primary.desc(), SupplierContact.created_at
            )
            .limit(1)
        )
    log = db.scalar(
        select(RFQCommunicationLog)
        .where(RFQCommunicationLog.rfq_supplier_id == invitation.id)
        .order_by(RFQCommunicationLog.created_at.desc())
        .limit(1)
    )
    data = ProcurementRFQSupplierOut.model_validate(invitation)
    if supplier is not None:
        data.supplier_name = supplier.name
        data.supplier_email = (contact.email if contact else None) or supplier.email
        data.supplier_whatsapp = (
            (contact.whatsapp if contact else None) or supplier.whatsapp
        )
        data.supplier_phone = (contact.phone if contact else None) or supplier.phone
        data.contact_person = (
            (contact.name if contact else None) or supplier.contact_person
        )
    data.delivery_status = _delivery_status(log.status if log else None)
    return data

@router.post(
    "/companies/{company_id}/rfqs",
    response_model=ProcurementRFQOut,
    status_code=status.HTTP_201_CREATED,
)
def create_rfq(
    company_id: str,
    payload: ProcurementRFQCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, write=True)

    purchase_request = db.scalar(
        select(PurchaseRequest).where(
            PurchaseRequest.id == payload.purchase_request_id,
            PurchaseRequest.company_id == company_id,
        )
    )

    if purchase_request is None:
        raise HTTPException(
            status_code=404,
            detail="Purchase request not found in this company",
        )

    if purchase_request.status != "approved":
        raise HTTPException(status_code=409, detail="Purchase request must be approved before creating an RFQ")
    if (purchase_request.source_type == "project_material"
            and purchase_request.transferred_at is None):
        raise HTTPException(status_code=409, detail="Project material request has not been transferred to Procurement")
    # Project provenance: inherited from the source request; an
    # explicit project may only confirm it, never reassign it.
    if payload.project_id:
        validate_project_id(db, company_id, payload.project_id)
        if (purchase_request.project_id
                and payload.project_id != purchase_request.project_id):
            raise HTTPException(
                status_code=422,
                detail="RFQ project must match the purchase "
                       "request project")
    rfq_project_id = purchase_request.project_id or payload.project_id
    rfq_project = db.scalar(select(Project).where(
        Project.company_id == company_id,
        Project.id == rfq_project_id)) if rfq_project_id else None

    request_items = list(
        db.scalars(
            select(PurchaseRequestItem).where(
                PurchaseRequestItem.purchase_request_id
                == purchase_request.id
            )
        ).all()
    )

    if not request_items:
        raise HTTPException(
            status_code=409,
            detail="Purchase request has no items",
        )

    validate_closing_date(payload.closing_at)

    if payload.supplier_category_id:
        category = db.scalar(
            select(SupplierCategory).where(
                SupplierCategory.id == payload.supplier_category_id,
                SupplierCategory.company_id == company_id,
                SupplierCategory.is_active.is_(True),
            )
        )
        if category is None:
            raise HTTPException(status_code=404, detail="Supplier category not found in this company")
        suppliers = list(
            db.scalars(
                select(ProcurementSupplier)
                .join(
                    SupplierCategoryLink,
                    (SupplierCategoryLink.supplier_id == ProcurementSupplier.id)
                    & (SupplierCategoryLink.company_id == ProcurementSupplier.company_id),
                )
                .where(
                    SupplierCategoryLink.company_id == company_id,
                    SupplierCategoryLink.category_id == category.id,
                    ProcurementSupplier.company_id == company_id,
                    ProcurementSupplier.is_active.is_(True),
                )
            ).all()
        )
        supplier_ids_in_category = {supplier.id for supplier in suppliers}
        unknown_exclusions = set(payload.excluded_supplier_ids) - supplier_ids_in_category
        if unknown_exclusions:
            raise HTTPException(status_code=422, detail="Excluded suppliers must belong to the selected category")
        excluded = set(payload.excluded_supplier_ids)
        suppliers = [supplier for supplier in suppliers if supplier.id not in excluded]
        if not suppliers:
            raise HTTPException(status_code=409, detail="The selected category has no active suppliers after exclusions")
    else:
        suppliers = list(
            db.scalars(
                select(ProcurementSupplier).where(
                    ProcurementSupplier.company_id == company_id,
                    ProcurementSupplier.id.in_(payload.supplier_ids),
                    ProcurementSupplier.is_active.is_(True),
                )
            ).all()
        )
        if len(suppliers) != len(payload.supplier_ids):
            raise HTTPException(
                status_code=422,
                detail="One or more suppliers are invalid or inactive",
            )

    rfq = ProcurementRFQ(
        company_id=company_id,
        purchase_request_id=purchase_request.id,
        rfq_number=(
            f"RFQ-{utc_now():%Y%m%d}-"
            f"{uuid4().hex[:8].upper()}"
        ),
        title=payload.title,
        description=payload.description,
        project_id=rfq_project_id,
        project_phase_id=purchase_request.project_phase_id,
        project_name=payload.project_name or (
            rfq_project.name if rfq_project else None),
        cost_center=payload.cost_center,
        status="draft",
        workflow_mode=payload.workflow_mode,
        currency=payload.currency,
        delivery_location=(payload.delivery_location
                           or purchase_request.delivery_location),
        delivery_terms=payload.delivery_terms,
        payment_terms=payload.payment_terms,
        closing_at=payload.closing_at,
        created_by=user.id,
        updated_by=user.id,
    )

    try:
        db.add(rfq)
        db.flush()

        rfq_items = [
            ProcurementRFQItem(
                rfq_id=rfq.id,
                source_purchase_request_item_id=item.id,
                source_purchase_request_id=purchase_request.id,
                project_phase_id=item.project_phase_id,
                item_description=item.item_description,
                specification=item.specification,
                category=item.category,
                quantity=item.quantity,
                unit=item.unit,
                currency=payload.currency,
                notes=item.notes,
            )
            for item in request_items
        ]

        invitations = [
            ProcurementRFQSupplier(company_id=company_id, rfq_id=rfq.id, supplier_id=supplier.id, invitation_status="pending", communication_channel=channel)
            for supplier in suppliers for channel in payload.channels
        ]
        db.add_all(rfq_items)
        db.add_all(invitations)
        if payload.workflow_mode == "ai_assisted":
            db.add_all([RFQAgentRun(rfq_id=rfq.id, agent_key=key, status="not_configured") for key in ("procurement_manager", "quotation_analysis", "negotiation", "purchase_orders", "supplier_follow_up", "inventory_demand_forecasting")])
        db.commit()
        db.refresh(rfq)

        if payload.workflow_mode == "ai_assisted":
            try:
                team = start_agent_team(
                    company_id=company_id,
                    purchase_request_id=purchase_request.id,
                    rfq_id=rfq.id,
                    request_number=purchase_request.request_number,
                    items=[item.item_description for item in request_items],
                    supplier_names=[supplier.name for supplier in suppliers],
                )
                for state in team.get("agents", []):
                    run = db.scalar(select(RFQAgentRun).where(
                        RFQAgentRun.rfq_id == rfq.id,
                        RFQAgentRun.agent_key == state.get("agent_key"),
                    ))
                    if run:
                        run.status = state.get("status", "not_configured")
                        run.result_summary = state.get("detail")
            except (DeliveryNotConfigured, DeliveryFailed):
                for run in db.scalars(select(RFQAgentRun).where(RFQAgentRun.rfq_id == rfq.id)).all():
                    run.status = "not_configured"
                    run.result_summary = "Agent runtime is not connected; configure the private NOVA agent gateway."
            db.commit()

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Could not create RFQ",
        )

    return build_rfq_response(db, rfq)


@router.get(
    "/companies/{company_id}/rfqs",
    response_model=list[ProcurementRFQOut],
)
def list_rfqs(
    company_id: str,
    rfq_status: str | None = None,
    project_id: str | None = None,
    purchase_request_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)

    statement = select(ProcurementRFQ).where(
        ProcurementRFQ.company_id == company_id
    )

    if rfq_status is not None:
        statement = statement.where(
            ProcurementRFQ.status == rfq_status
        )
    if project_id:
        statement = statement.where(
            ProcurementRFQ.project_id == project_id)
    if purchase_request_id:
        statement = statement.where(
            ProcurementRFQ.purchase_request_id == purchase_request_id)

    statement = statement.order_by(
        ProcurementRFQ.created_at.desc()
    )

    rfqs = list(db.scalars(statement).all())

    return [
        build_rfq_response(db, rfq)
        for rfq in rfqs
    ]


@router.get(
    "/companies/{company_id}/rfqs/{rfq_id}",
    response_model=ProcurementRFQOut,
)
def get_rfq(
    company_id: str,
    rfq_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES)
    rfq = get_rfq_or_404(db, company_id, rfq_id)

    return build_rfq_response(db, rfq)


@router.post("/companies/{company_id}/rfqs/{rfq_id}/issue", response_model=ProcurementRFQOut)
def issue_rfq(company_id: str, rfq_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_company_access(db, company_id, user, write=True)
    rfq = get_rfq_or_404(db, company_id, rfq_id, for_update=True)
    if rfq.status not in ("draft", "partially_issued"): raise HTTPException(status_code=409, detail="Only draft or partially issued RFQs can be issued or retried")
    items = list(db.scalars(
        select(ProcurementRFQItem)
        .outerjoin(
            PurchaseRequestItem,
            PurchaseRequestItem.id == ProcurementRFQItem.source_purchase_request_item_id,
        )
        .outerjoin(
            PurchaseRequest,
            PurchaseRequest.id == PurchaseRequestItem.purchase_request_id,
        )
        .where(
            ProcurementRFQItem.rfq_id == rfq.id,
            (
                ProcurementRFQItem.source_purchase_request_item_id.is_(None)
                | (
                    (PurchaseRequestItem.purchase_request_id == rfq.purchase_request_id)
                    & (PurchaseRequest.id == rfq.purchase_request_id)
                    & (PurchaseRequest.company_id == company_id)
                )
            ),
        )
    ).all())
    invitations = list(db.scalars(
        select(ProcurementRFQSupplier)
        .join(ProcurementSupplier, ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id)
        .where(
            ProcurementRFQSupplier.rfq_id == rfq.id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementSupplier.company_id == company_id,
        )
    ).all())
    if not items or not invitations: raise HTTPException(status_code=409, detail="RFQ must contain at least one item and one supplier")
    validate_closing_date(rfq.closing_at)
    failures = []
    sender_profiles = db.scalars(select(EmailSenderProfile).where(
        EmailSenderProfile.company_id == company_id,
        EmailSenderProfile.is_active.is_(True),
        EmailSenderProfile.verification_status == "verified",
    )).all()
    selected_sender = next((p for p in sender_profiles if p.assignment_key == "rfq"), None)
    if selected_sender is None:
        selected_sender = next((p for p in sender_profiles if p.is_default), None)
    effective_sender_email = selected_sender.email if selected_sender else (settings.ms_graph_sender_email or settings.smtp_from_email or "unconfigured")
    for invitation in invitations:
        key = "rfq:{}:supplier:{}:channel:{}".format(rfq.id, invitation.supplier_id, invitation.communication_channel)
        log = db.scalar(select(RFQCommunicationLog).where(
            RFQCommunicationLog.idempotency_key == key,
            RFQCommunicationLog.rfq_id == rfq.id,
            RFQCommunicationLog.rfq_supplier_id == invitation.id,
        ))
        if log and log.status == "sent": continue
        if log and log.status == "sending":
            failures.append("Delivery status is still being reconciled for supplier {}".format(invitation.supplier_id))
            continue
        supplier = db.scalar(select(ProcurementSupplier).where(ProcurementSupplier.id == invitation.supplier_id, ProcurementSupplier.company_id == company_id))
        if supplier is None: failures.append("Supplier record is missing"); continue
        channel = invitation.communication_channel
        contact = None
        if channel == "email":
            contact = db.scalar(select(SupplierContact).where(SupplierContact.supplier_id == supplier.id, SupplierContact.email.is_not(None)).order_by(SupplierContact.is_primary.desc(), SupplierContact.created_at).limit(1))
            recipient = (contact.email if contact else None) or supplier.email
        elif channel == "whatsapp":
            contact = db.scalar(select(SupplierContact).where(SupplierContact.supplier_id == supplier.id, SupplierContact.whatsapp.is_not(None)).order_by(SupplierContact.is_primary.desc(), SupplierContact.created_at).limit(1))
            recipient = (contact.whatsapp if contact else None) or supplier.whatsapp or (contact.phone if contact else None) or supplier.phone
        else: recipient = None
        if log is None:
            log = RFQCommunicationLog(rfq_id=rfq.id, rfq_supplier_id=invitation.id, channel=channel, recipient=recipient or "missing-recipient", idempotency_key=key, status="queued")
            db.add(log); db.commit()
        elif log.status in ("failed", "not_configured"):
            log.status = "queued"; log.error_summary = None; log.recipient = recipient or "missing-recipient"; db.commit()
        if not recipient:
            log.status = "failed"; log.error_summary = "No {} destination is registered for this supplier".format(channel); invitation.invitation_status = "failed"; db.commit(); failures.append(log.error_summary); continue
        log.status = "sending"; db.commit()
        try:
            if channel == "email":
                body = "Dear {},\n\nPlease submit your quotation for {}: {}.\nClosing date: {}.\nDelivery location: {}.\nPayment terms: {}.\n\nPlease reply with your technical and commercial offer.".format(supplier.name, rfq.rfq_number, rfq.title, rfq.closing_at.isoformat() if rfq.closing_at else "As stated in the RFQ", rfq.delivery_location or "To be confirmed", rfq.payment_terms or "Please state your terms")
                provider_id = send_rfq_email(recipient, "Request for Quotation {} - {}".format(rfq.rfq_number, rfq.title), body, sender_email=(selected_sender.email if selected_sender else None), sender_name=(selected_sender.sender_name if selected_sender else None))
            else:
                provider_id = send_whatsapp_rfq(recipient, rfq.rfq_number, rfq.title, rfq.closing_at.isoformat() if rfq.closing_at else "")
            log.status = "sent"; log.provider_message_id = provider_id; log.sent_at = utc_now(); invitation.invitation_status = "sent"; invitation.invited_at = utc_now()
            if channel == "email":
                db.add(EmailSenderAudit(company_id=company_id, rfq_id=rfq.id, sender_profile_id=(selected_sender.id if selected_sender else None), sender_email=effective_sender_email, recipient_email=recipient, status="sent", sent_at=utc_now()))
            db.commit()
        except (DeliveryNotConfigured, DeliveryFailed) as exc:
            # Honest status: an unconfigured channel (incl. WhatsApp
            # groundwork) is not_configured, never a fake "sent" and
            # distinct from a provider failure.
            log.status = (
                "not_configured"
                if isinstance(exc, DeliveryNotConfigured)
                else "failed"
            )
            log.error_summary = str(exc); invitation.invitation_status = "failed"
            if channel == "email":
                db.add(EmailSenderAudit(company_id=company_id, rfq_id=rfq.id, sender_profile_id=(selected_sender.id if selected_sender else None), sender_email=effective_sender_email, recipient_email=recipient, status=log.status))
            db.commit(); failures.append(str(exc))
    if failures:
        rfq.status = "partially_issued"
        rfq.updated_by = user.id
        db.commit()
        raise HTTPException(status_code=503, detail="Some invitations were not sent. Successful deliveries are recorded and will not be duplicated. Resolve configuration/contact issues and retry the RFQ. " + "; ".join(failures[:4]))
    rfq.status = "issued"; rfq.issued_at = utc_now(); rfq.updated_by = user.id; db.commit(); db.refresh(rfq)
    return build_rfq_response(db, rfq)

@router.get("/companies/{company_id}/rfqs/{rfq_id}/agent-status")
def get_rfq_agent_status(company_id: str, rfq_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES); rfq = get_rfq_or_404(db, company_id, rfq_id)
    runs = list(db.scalars(select(RFQAgentRun).where(RFQAgentRun.rfq_id == rfq.id).order_by(RFQAgentRun.agent_key)).all())
    return {"workflow_mode": rfq.workflow_mode, "runtime_configured": integration_readiness()["agents"], "agents": [{"agent_key": x.agent_key, "status": x.status, "result_summary": x.result_summary, "updated_at": x.updated_at} for x in runs]}

@router.get("/companies/{company_id}/rfqs/{rfq_id}/communications")
def get_rfq_communications(company_id: str, rfq_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES); rfq = get_rfq_or_404(db, company_id, rfq_id)
    logs = list(db.scalars(
        select(RFQCommunicationLog)
        .join(
            ProcurementRFQSupplier,
            (
                (ProcurementRFQSupplier.id == RFQCommunicationLog.rfq_supplier_id)
                & (ProcurementRFQSupplier.rfq_id == RFQCommunicationLog.rfq_id)
            ),
        )
        .join(
            ProcurementSupplier,
            ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id,
        )
        .where(
            RFQCommunicationLog.rfq_id == rfq.id,
            ProcurementRFQSupplier.company_id == company_id,
            ProcurementSupplier.company_id == company_id,
        )
        .order_by(RFQCommunicationLog.created_at.desc())
    ).all())
    audits = list(db.scalars(
        select(EmailSenderAudit)
        .outerjoin(
            EmailSenderProfile,
            EmailSenderProfile.id == EmailSenderAudit.sender_profile_id,
        )
        .where(
            EmailSenderAudit.rfq_id == rfq.id,
            EmailSenderAudit.company_id == company_id,
            (
                EmailSenderAudit.sender_profile_id.is_(None)
                | (EmailSenderProfile.company_id == company_id)
            ),
        )
        .order_by(EmailSenderAudit.created_at.desc())
    ).all())
    sender_by_recipient = {}
    for audit in audits:
        sender_by_recipient.setdefault(audit.recipient_email, {
            "sender_email": audit.sender_email,
            "sender_profile_id": audit.sender_profile_id,
            "sender_delivery_status": audit.status,
        })
    return [{"id": x.id, "rfq_supplier_id": x.rfq_supplier_id, "channel": x.channel, "recipient": x.recipient, "delivery_status": _delivery_status(x.status), "sender_email": sender_by_recipient.get(x.recipient, {}).get("sender_email"), "sender_profile_id": sender_by_recipient.get(x.recipient, {}).get("sender_profile_id"), "status": x.status, "provider_message_id": x.provider_message_id, "error_summary": x.error_summary, "created_at": x.created_at, "sent_at": x.sent_at} for x in logs]

@router.get("/companies/{company_id}/integration-readiness")
def get_integration_readiness(company_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_company_access(db, company_id, user, allowed_roles=READ_ROLES); ready = integration_readiness()
    return {"outlook": {"configured": ready["outlook"], "provider": "Microsoft Graph"}, "brevo": {"configured": ready["brevo"], "provider": "Brevo Transactional Email"}, "whatsapp": {"configured": ready["whatsapp"], "provider": "WhatsApp Business Cloud API", "template_required": True}, "agents": {"configured": ready["agents"], "provider": "Private NOVA agent gateway"}}

@router.post(
    "/companies/{company_id}/rfqs/{rfq_id}/close",
    response_model=ProcurementRFQOut,
)
def close_rfq(
    company_id: str,
    rfq_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_company_access(db, company_id, user, write=True)

    # Lock the RFQ before checking and changing its status.
    rfq = get_rfq_or_404(
        db,
        company_id,
        rfq_id,
        for_update=True,
    )

    if rfq.status != "issued":
        raise HTTPException(
            status_code=409,
            detail="Only issued RFQs can be closed",
        )

    rfq.status = "closed"
    rfq.updated_by = user.id

    db.commit()
    db.refresh(rfq)

    return build_rfq_response(db, rfq)
